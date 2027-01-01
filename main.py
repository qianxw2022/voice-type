# -*- coding: utf-8 -*-
"""voice_type（vt）电脑端入口。

用法：
    python main.py            # 启动 GUI
    python main.py --selftest # 运行自检（加载模型，不启动 GUI）
"""
import os
import sys

from vt import paths
from vt.config import Config


def main():
    paths.ensure_dirs()
    cfg = Config.load()

    # 双语界面（2027-01-01）：按配置 ui_lang（""=跟随系统 / zh / en）设定语言，
    # 必须在创建任何界面之前调用（i18n.tr 在控件构造时求值）。
    try:
        from vt import i18n as _i18n
        _i18n.apply_config(cfg)
    except Exception as _e:
        print(f"[i18n] 应用界面语言失败: {_e}")

    # 诊断日志：把 print() 输出落盘到 logs/vt.log，便于排查运行期问题
    try:
        _logf = open(paths.log_path(), "a", encoding="utf-8")
        try:
            _logf.reconfigure(line_buffering=True)   # 行缓冲，实时落盘
        except Exception:
            pass
        sys.stdout = _logf
        sys.stderr = _logf
    except Exception:
        pass

    # 崩溃黑匣子（2026-12-17）：未捕获异常/线程异常/原生崩溃全部落盘 logs/
    # （必须在 stdout/stderr 重定向之后调用，黑匣子与 vt.log 同目录）
    try:
        from vt import crashlog
        crashlog.install()
    except Exception:
        pass

    if "--selftest" in sys.argv:
        return selftest(cfg)
    if "--download-models" in sys.argv:
        return download_models_cli(cfg)

    # 开机启动自愈（2026-12-21）：配置勾选 → 确保 HKCU Run 指向当前 exe；
    # 未勾选 → 清除残留启动项。放在 GUI/单实例之前，保证每次启动三者一致。
    try:
        from vt import autostart
        autostart.repair(cfg)
    except Exception as _e:
        print(f"[autostart] 启动自愈失败: {_e}")

    # 单实例保护（2026-11-19）：两实例会各自注册全局热键 F3，按一次键两份
    # 同时听写注入 → 屏幕上整句重复多遍。先抢锁（抢不到=已有实例，直接退出），
    # 拿到锁后再清掉旧版本/守护多拉的残留实例。锁须保持引用到程序退出。
    from vt import single_instance
    _instance_lock = single_instance.ensure_single()
    if _instance_lock is None:
        return 0

    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import Qt

    from vt.engine import VoiceEngine
    from vt.ui.main_window import MainWindow
    from vt.server import PhoneServer
    from vt.http_server import ApkHttpServer
    from vt.hotkey import HotkeyManager

    app = QApplication(sys.argv)
    app.setApplicationName("voice_type")
    # 任务栏/窗口图标（遵循图标规则：frozen 用 exe 目录/资源文件/app_ico.ico）
    try:
        from PySide6.QtGui import QIcon
        _icon = paths.icon_path()
        if _icon.exists():
            app.setWindowIcon(QIcon(str(_icon)))
    except Exception:
        pass

    # 轻量安装包：首次使用按当前配置下载缺失模型（弹窗确认后才联网）
    from vt.ui.model_download_dialog import ensure_models
    if not ensure_models(cfg):
        return 0

    # 启动提示（2026-12-29 用户反馈）：双击快捷方式后模型加载约 10s 无反馈，
    # 用户疑虑"是不是没双击"。engine.start() 前显示置顶小窗「vt输入法启动中...」，
    # 麦克风浮窗就绪（overlay.show_idle）后关闭。
    from vt.ui.startup_tip import StartupTip
    _startup_tip = StartupTip()
    # 2026-12-31 用户要求：不要显示黑底工作台（含此黑底启动提示窗），不再 show_tip()

    engine = VoiceEngine(cfg)
    engine.start()
    # 实时识别结果 → 浮窗实时字幕（浮窗始终置顶、不抢焦点，最可靠的反馈）
    engine.partial_text.connect(engine.overlay.set_partial)
    # 实时识别结果 → 字幕浮窗（勾选「字幕」后兔头上方显示识别文字）
    engine.partial_text.connect(engine.subtitle.set_text)

    win = MainWindow(cfg, engine)
    # 浮窗为主入口：启动即显示话筒胶囊；双击话筒打开主界面。
    # 2026-12-04：改用 MainWindow.open_window()——窗口最小化到任务栏时
    # show()+raise_()+activateWindow() 不还原，双击无反应；open_window 统一处理。
    engine.overlay.open_main.connect(win.open_window)
    engine.overlay.toggle_request.connect(engine.toggle)   # 双击话筒 / 快捷键触发听写切换
    # 浮窗右键菜单「退出」→ 与主界面「退出」按钮同一退出路径（关模态框 + 兜底 + os._exit）
    engine.overlay.quit_request.connect(win._exit_app)
    # 浮窗右键菜单「重启」→ 退出当前进程并拉起新实例（2026-12-22 起）
    engine.overlay.restart_request.connect(win._restart_app)
    engine.overlay.pause_toggled.connect(engine.set_paused)  # 右键菜单「暂停/启用」
    engine.overlay.show_idle()
    _startup_tip.dismiss()   # 麦克风浮窗就绪，关闭「vt输入法启动中...」提示
    # 启动即按配置显示字幕浮窗（subtitle_enabled=True 时；原仅设置界面勾选时
    # 才调用，重启后字幕从不显示 —— 2026-12-02 修复）
    engine.apply_subtitle()
    print(f"[subtitle] 启动应用字幕配置: enabled={cfg.subtitle_enabled}")

    # 自动升级（2026-11-09）：启动 5 秒后静默检查，发现新版弹窗提示
    from vt.updater import Updater
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QProgressDialog
    updater = Updater(cfg=cfg)
    app._updater = updater  # 防 GC

    # 「自动升级」进度框：**延迟创建**。2026-11-26 修复装完自动运行卡 0%：
    # 启动即创建 QProgressDialog 会被 Qt 窗口系统在启动几秒后自动显示（showEvent，
    # 父窗口隐藏也弹），导致「正在检查更新… 0%」卡死挡主窗口。改为**需要时才创建**
    # （_begin_check 检查 / 下载进度时），auto_check_update=False 时根本不创建、不显示。
    _updDlg = None

    def _ensure_updDlg():
        nonlocal _updDlg
        if _updDlg is None:
            _updDlg = QProgressDialog("正在检查更新…", None, 0, 100, win)
            _updDlg.setWindowTitle("自动升级")
            _updDlg.setWindowModality(Qt.WindowModal)
            _updDlg.setAutoClose(False)
            _updDlg.setAutoReset(False)
            # 注：QProgressDialog 没有 setAutoShow()（会 AttributeError）。防自动显示
            # 已由「延迟创建 + 需要时才 show()」保证（_begin_check 手动 show）。
            _updDlg.setValue(0)
            _updDlg.hide()
            app._updDlg = _updDlg
        return _updDlg

    def _close_check_dlg():
        # 关闭"正在检查更新…"框（幂等：已关再关无副作用）
        if _updDlg is not None:
            _updDlg.cancel()
            _updDlg.hide()

    def _begin_check():
        # 开始检查：显示"正在检查更新…"进度框
        d = _ensure_updDlg()
        print(f"[upd] _begin_check 触发, ver_url={updater._ver_url}")
        d.setLabelText("正在检查更新…")
        d.setValue(0)
        d.show()
        updater.check_async()
        # 兜底：15 秒内仍无结果视为无新版，强制关闭检查框（防 DNS/网络挂起卡死）
        QTimer.singleShot(15000, _close_check_dlg)

    def _on_check_done(has, latest, cur):
        # 检查结束：无论有无新版本，都关闭检查框（修复"正在检查更新…"卡死）
        _close_check_dlg()
        if has:
            updater.prompt(win, latest, cur)

    updater.check_done.connect(_on_check_done)
    def _on_progress(p):
        d = _ensure_updDlg()
        if not d.isVisible():
            d.show()
        d.setValue(p)
    updater.progress.connect(_on_progress)

    def _on_state(s):
        d = _ensure_updDlg()
        d.setLabelText(s)
        d.setValue(0)
    updater.state_changed.connect(_on_state)
    # 开机自动检查更新：文件菜单「开机检查新版本」可关闭（False=启动后不自动检查，仅手动「强制更新」）
    print(f"[upd] cfg.auto_check_update={getattr(cfg,'auto_check_update','<missing>')!r} "
          f"update_base_url={getattr(cfg,'update_base_url','')!r} CONFIG_PATH={paths.CONFIG_PATH}")
    if getattr(cfg, "auto_check_update", True):
        print("[upd] auto_check_update=True -> 5s 后触发检查")
        QTimer.singleShot(5000, _begin_check)

    # 全局快捷键：按住说话（按下开始听写，松开停止；回调在 keyboard 线程，转主线程）
    hm = HotkeyManager(
        cfg,
        on_press=lambda: engine.request_listen(True),
        on_release=lambda: engine.request_listen(False),
    )
    hm.start()
    # 设置界面改「激活快捷键」时需要能重新挂钩子（settings_form 通过它调 reregister）
    engine.hotkey_manager = hm

    # WebSocket 服务端（手机音频流）
    server = None
    if cfg.ws_enabled:
        server = PhoneServer(cfg, engine)
        server.start()
        # 2026-12-31：「手机连接」窗口需订阅「手机已连上」回调自动收起二维码
        engine.phone_server = server
        # 2027-01-01 修复：手机一连上（不论扫码窗口是否开着、是否自动重连）→
        # 主界面自动勾选「手机」复选框（音源切到手机）。旧代码只在扫码窗口打开
        # 期间收到「首帧音频」才触发，窗口一关/手机自动重连成功就永远不切音源。
        try:
            server.add_connected_listener(lambda: win.sig_phone_connected.emit())
        except Exception as _e:
            print(f"[phone] 订阅手机连接回调失败: {_e}", flush=True)

    # 8091 下载页（电脑端安装包 + 连接信息；手机 APK 统一走阿里云 OSS 直链，/vt-phone.apk 仅局域网备用）
    http_srv = None
    if cfg.http_enabled:
        http_srv = ApkHttpServer(cfg, ws_port=cfg.ws_port)
        http_srv.start()

    def cleanup():
        # 逐步打日志：一旦「点退出」仍卡住，vt.log 里最后一条就是卡点
        print("[exit] cleanup 开始", flush=True)
        if server:
            server.stop()
            print("[exit] ws 服务端已停", flush=True)
        if http_srv:
            http_srv.stop()
            print("[exit] http 服务已停", flush=True)
        hm.stop()
        print("[exit] 热键已解绑", flush=True)
        engine.stop()
        print("[exit] 引擎已停，cleanup 完成", flush=True)

    app.aboutToQuit.connect(cleanup)
    ret = app.exec()
    # 事件循环已退出、aboutToQuit 的 cleanup 已执行；但残留的非守护线程或未释放
    # 句柄仍可能让进程挂住（表现为「点退出没反应」）。这里强制终止，
    # 确保「退出」一定杀掉进程（2026-11-24 起）。
    print(f"[exit] Qt 事件循环已退出 ret={ret}，强制终止进程", flush=True)
    os._exit(ret & 0xFF)


def download_models_cli(cfg):
    """命令行下载缺失模型（无 GUI）：python main.py --download-models"""
    from vt import model_manager
    missing = model_manager.missing_specs(cfg)
    if not missing:
        print("[models] 当前配置需要的模型都已存在")
        return 0
    base = model_manager.resolve_base_url(cfg)
    print(f"[models] 缺少 {len(missing)} 个模型，约 {model_manager.total_mb(missing)} MB")
    for s in missing:
        print(f"  - {s.title}（{s.key}）")
    if not base:
        print("[models] 未配置 models_base_url / VT_MODELS_URL，无法下载")
        return 1
    print(f"[models] 从 {base} 下载…")

    last = [-1]

    def _p(done, total, label):
        pct = int(done * 100 / total) if total else 0
        if pct != last[0]:
            last[0] = pct
            print(f"  {pct:3d}%  {done/1048576:.1f}/{total/1048576:.1f} MB  {label}", flush=True)

    try:
        model_manager.download_and_install(missing, base, on_progress=_p)
    except Exception as e:
        print(f"[models] 下载失败：{e}")
        return 1
    print("[models] 完成")
    return 0


def selftest(cfg):
    """自检：加载 ASR + KWS 模型，验证路径与依赖。"""
    print("=== voice_type 自检 ===")
    print("Python:", sys.version)
    # 依赖
    for mod in ["sherpa_onnx", "numpy", "sounddevice", "keyboard", "pyperclip", "qrcode"]:
        try:
            __import__(mod)
            print(f"[OK] {mod}")
        except Exception as e:
            print(f"[FAIL] {mod}: {e}")
            return 1
    # 模型路径
    ap = paths.asr_paths()
    kp = paths.kws_paths()
    for k, v in list(ap.items()) + list(kp.items()):
        if not v:          # 可选字段（如 bpe_vocab）为空属正常
            continue
        ok = __import__("os").path.isfile(v)
        print(f"[{'OK' if ok else 'FAIL'}] {v}")
    # ASR 加载
    try:
        from vt.asr import StreamAsr
        a = StreamAsr(cfg)
        print("[OK] ASR 加载")
    except Exception as e:
        print(f"[FAIL] ASR: {e}")
        return 1
    # KWS 加载
    try:
        from vt.kws import WakeWordKws
        k = WakeWordKws(cfg)
        k.start()
        k.stop()
        print("[OK] KWS 加载")
    except Exception as e:
        print(f"[FAIL] KWS: {e}")
        return 1
    print("=== 自检通过 ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
