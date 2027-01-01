# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec：把 voice_type 电脑端打包成 onedir 应用。

用法：pyinstaller vt.spec --clean --noconfirm
产物：dist/voice_type/  (voice_type.exe + _internal\ + 资源文件\)

设计（参考 saymore isay.spec + 体积优化）：
- onedir 而非 onefile：启动快，模型/资源就地就绪，便于 Inno Setup 打进安装目录。
- windowed（pythonw）：无控制台闪现。
- 模型（models/）不打包进 _internal，由 Inno Setup 直接拷到 {app}\models。
- 体积优化：排除不需要的 Qt 模块（QtQuick/Qml/Pdf/OpenGL/VirtualKeyboard）、
  opengl32sw.dll（软件渲染，语音应用不需要）、PIL._avif、portaudio 多 ABI、
  Qt 多余语言翻译（只留 zh_CN）。
- hidden imports：sherpa_onnx 含子模块动态导入。
- upx=False：sherpa-onnx/onnxruntime 原生 DLL 用 UPX 常出问题。
"""
import os
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

hidden = []
hidden += collect_submodules('sherpa_onnx')
# 同音字白名单（vt.whitelist）用 pypinyin 做拼音匹配；它由 try/except 导入，
# 静态分析不一定收全子模块 → 显式收集，避免打包后"依赖缺失、功能退化"
hidden += collect_submodules('pypinyin')
# 语义意图分类（vt.semantic）用 onnxruntime；显式收集，避免打包后 onnxruntime 缺失导致启动崩溃
hidden += collect_submodules('onnxruntime')

datas = []
# 第三方带数据的包（自动收集）
datas += collect_data_files('sherpa_onnx')
# 项目资源：图标
datas += [('资源文件', '资源文件')]
datas += [('资源文件/app_ico.ico', '.')]
# 浮窗图标资源（vt/assets：麦克风剪影 mic_cut.png + 兔子图标回退）
datas += [('vt/assets', 'vt/assets')]

# ---- 二进制过滤：去掉不用的原生 DLL ----
_DROP_BIN = {
    # Qt 未用到的模块 DLL（全小写，与 name.lower() 比较）
    # 注意：不排除 opengl32sw.dll！本机是老显卡(ATI HD4300/4500)+虚拟/远程环境，
    # GPU(D3D/OpenGL) 初始化可能间歇失败，Qt 需要 opengl32sw.dll 软件渲染兜底，
    # 否则窗口内容可能渲染异常（文字重叠/空白）。2026-11-14 用户反馈重叠后保留。
    'qt6quick.dll', 'qt6qml.dll', 'qt6qmlmeta.dll', 'qt6qmlmodels.dll',
    'qt6qmlworkerscript.dll', 'qt6pdf.dll', 'qt6opengl.dll', 'qt6virtualkeyboard.dll',
    # portaudio 多 ABI：只留 64bit 标准版
    'libportaudio32bit.dll', 'libportaudio32bit-asio.dll',
    'libportaudio64bit-asio.dll', 'libportaudioarm64.dll', 'libportaudioarm64-asio.dll',
    'libportaudio.dylib',
    # PIL 未用格式（avif 最大）
    '_avif.cp313-win_amd64.pyd',
}

def _filter_binaries(binaries):
    out = []
    for item in binaries:
        name = Path(item[0]).name.lower()
        if name in _DROP_BIN:
            continue
        out.append(item)
    return out

# ---- 数据过滤：Qt 翻译只留 zh_CN ----
def _filter_datas(data):
    out = []
    for item in data:
        p = item[0].replace('\\', '/').lower()
        # Qt 翻译 .qm：只保留 zh_CN
        if p.endswith('.qm') and '/translations/' in p:
            if 'zh_cn' not in p:
                continue
        out.append(item)
    return out

a = Analysis(
    ['main.py'],
    pathex=['.'],
    binaries=[],
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'torch', 'torchvision', 'torchaudio', 'transformers', 'datasets',
        'peft', 'accelerate', 'bitsandbytes', 'safetensors',
        'matplotlib', 'jupyter', 'IPython', 'notebook',
        'sklearn', 'scipy', 'pandas',
        'tests', 'unittest',
        # Qt 未用模块（排除模块，配合 binaries 过滤）
        'PySide6.QtWebEngine', 'PySide6.QtWebEngineWidgets', 'PySide6.QtQml',
        'PySide6.QtQuick', 'PySide6.Qt3DCore', 'PySide6.QtCharts',
        'PySide6.QtDataVisualization', 'PySide6.QtMultimedia',
        'PySide6.QtPdf', 'PySide6.QtPdfWidgets', 'PySide6.QtOpenGL',
        'PySide6.QtOpenGLWidgets', 'PySide6.QtVirtualKeyboard',
        # websockets 只用新 asyncio API（websockets.serve），不需要 legacy（legacy.auth 引入 cryptography 9.4MB）
        'websockets.legacy',
        # cryptography 仅被 websockets.legacy.auth 引用（已排除），运行时无代码 import，安全排除（省 9.4MB _rust.pyd）
        'cryptography', 'bcrypt',
    ],
    noarchive=False,
)
# 应用过滤
a.binaries = _filter_binaries(a.binaries)
a.datas = _filter_datas(a.datas)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='voice_type',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    windowed=True,
    icon='资源文件/app_ico.ico',
    disable_windowed_traceback=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='voice_type',
)
