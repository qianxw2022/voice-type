# -*- coding: utf-8 -*-
"""首次使用：模型下载对话框。

流程：main.py 在 engine.start() 之前调用 ensure_models(cfg)。
  1. 按配置算出缺失模型；没有缺失直接返回 True。
  2. 弹窗列出缺失模型 + 预计大小，用户点「开始下载」才联网。
  3. 后台线程下载（可取消），进度条显示总进度。
  4. 成功后返回 True 继续启动；失败可重试。
"""
import threading

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel,
    QMessageBox, QProgressBar, QPushButton, QVBoxLayout,
)

from .. import model_manager, paths
from ..i18n import tr


class _DownloadWorker(QThread):
    progress = Signal(int, int, str)   # done, total, label
    done = Signal(bool, str)           # ok, message

    def __init__(self, specs, base_url, parent=None):
        super().__init__(parent)
        self._specs = list(specs)
        self._base_url = base_url
        self._cancel = threading.Event()

    def cancel(self):
        self._cancel.set()

    def run(self):
        try:
            model_manager.download_and_install(
                self._specs, self._base_url,
                on_progress=lambda d, t, l: self.progress.emit(d, t, l),
                cancel=self._cancel,
            )
            self.done.emit(True, "")
        except model_manager.Cancelled:
            self.done.emit(False, tr("已取消下载"))
        except Exception as e:
            self.done.emit(False, str(e))


class ModelDownloadDialog(QDialog):
    def __init__(self, specs, base_url, parent=None, allow_skip=False, manifest=None):
        super().__init__(parent)
        self._specs = list(specs)
        self._base_url = base_url
        self._allow_skip = allow_skip
        self._worker = None
        self._downloading = False
        # 模型清单（用于显示每个模型的原始下载地址）；取不到则回退 key.zip
        self._entries = (manifest or {}).get("models") or {}
        self._checks = {}   # key -> QCheckBox（语音识别模型必需且不可取消）

        self.setWindowTitle(tr("首次使用 · 下载语音模型"))
        self.setModal(True)
        self.setMinimumWidth(580)

        root = QVBoxLayout(self)

        title = QLabel(tr("<b>首次使用需要下载语音模型</b>"))
        title.setStyleSheet("font-size:16px;")
        root.addWidget(title)

        mb = model_manager.total_mb(self._specs)
        desc = QLabel(
            tr("安装包只包含程序，大模型需要单独下载。<br>"
               "请勾选要现在下载的模型（语音识别模型为必需），取消勾选的模型之后可在"
               "「文件 → 模型下载」中再下；<br>"
               "全部 %d 个模型约 <b>%d MB</b>，保存到程序目录的 <code>models/</code> 下，<br>"
               "下载完成后启动不再需要联网。<br>"
               "每个模型下方给出了<b>原始下载地址</b>，也可复制后用浏览器手动下载。")
            % (len(self._specs), mb)
        )
        desc.setWordWrap(True)
        root.addWidget(desc)

        # 每个模型一张卡片：勾选框（必需模型锁定勾选）+ 原始下载地址（可选中/复制）
        base = base_url.rstrip("/")
        for s in self._specs:
            entry = self._entries.get(s.key) or {}
            url = model_manager.entry_link(base, entry) or f"{base}/{s.key}.zip"
            box = QFrame()
            box.setFrameShape(QFrame.StyledPanel)
            vb = QVBoxLayout(box)
            vb.setContentsMargins(10, 8, 10, 8)
            cb = QCheckBox(f"{tr(s.title)}" + tr("    约 %d MB") % s.approx_mb +
                           (tr("    （%s）") % tr(s.note) if s.note else "") +
                           (tr("（必需）") if s.essential else ""))
            cb.setChecked(True)
            if s.essential:
                cb.setEnabled(False)
            cb.setStyleSheet("font-weight:bold;")
            self._checks[s.key] = cb
            vb.addWidget(cb)
            urlrow = QHBoxLayout()
            url_lab = QLabel(url)
            url_lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
            url_lab.setStyleSheet("color:#2874a6;")
            url_lab.setToolTip(tr("模型原始下载地址：可选中复制，也可复制到浏览器手动下载"))
            copy_btn = QPushButton(tr("复制地址"))
            copy_btn.setFixedWidth(80)
            copy_btn.clicked.connect(lambda _=False, u=url: QApplication.clipboard().setText(u))
            urlrow.addWidget(url_lab, 1)
            urlrow.addWidget(copy_btn)
            vb.addLayout(urlrow)
            root.addWidget(box)
        root.addStretch(1)

        self.status = QLabel(tr("保存位置：%s") % paths.MODELS_DIR)
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color:#666;")
        root.addWidget(self.status)

        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setValue(0)
        self.bar.setVisible(False)
        root.addWidget(self.bar)

        btns = QHBoxLayout()
        btns.addStretch(1)
        self.skip_btn = QPushButton(tr("跳过（降级运行）") if allow_skip else tr("退出"))
        self.start_btn = QPushButton(tr("开始下载"))
        self.start_btn.setDefault(True)
        btns.addWidget(self.skip_btn)
        btns.addWidget(self.start_btn)
        root.addLayout(btns)

        self.start_btn.clicked.connect(self._start)
        self.skip_btn.clicked.connect(self._skip)

        # 磁盘空间提醒
        need = int(mb * 1.15) + 50
        free = model_manager.free_space_mb(paths.MODELS_DIR)
        if free >= 0 and free < need:
            self.status.setText(
                tr("⚠ 磁盘剩余空间可能不足：需要约 %d MB，剩余 %d MB。\n保存位置：%s")
                % (need, free, paths.MODELS_DIR))
            self.status.setStyleSheet("color:#c0392b;")

    # ------------------------------------------------------------ 交互
    def selected_specs(self):
        """当前勾选的模型列表（必需模型始终勾选）。"""
        return [s for s in self._specs if self._checks[s.key].isChecked()]

    def _start(self):
        if self._downloading:
            return
        sel = self.selected_specs()
        if not sel:
            QMessageBox.information(self, tr("下载语音模型"), tr("请至少勾选一个模型"))
            return
        self._downloading = True
        self.start_btn.setEnabled(False)
        self.skip_btn.setText(tr("取消下载"))
        self.bar.setVisible(True)
        self.bar.setValue(0)
        self.status.setStyleSheet("color:#666;")
        self.status.setText(tr("正在连接模型服务器…"))

        self._worker = _DownloadWorker(sel, self._base_url, self)
        self._worker.progress.connect(self._on_progress)
        self._worker.done.connect(self._on_done)
        self._worker.start()

    def _skip(self):
        if self._downloading and self._worker is not None:
            self._worker.cancel()
            self.status.setText(tr("正在取消…"))
            return
        self.reject()

    def _on_progress(self, done, total, label):
        if total > 0:
            self.bar.setValue(min(1000, int(done * 1000 / total)))
            self.status.setText(
                f"{label}    {done / 1048576:.1f} / {total / 1048576:.1f} MB")
        else:
            self.status.setText(label)

    def _on_done(self, ok, msg):
        self._downloading = False
        if ok:
            self.accept()
            return
        self.bar.setVisible(False)
        self.start_btn.setEnabled(True)
        self.skip_btn.setText(tr("跳过（降级运行）") if self._allow_skip else tr("退出"))
        self.status.setText(tr("下载未完成"))
        QMessageBox.warning(self, tr("下载失败"), msg or tr("未知错误"))

    def closeEvent(self, ev):
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(5000)
        super().closeEvent(ev)


def download_models_interactive(specs, cfg, parent=None, allow_skip=False):
    """弹出下载对话框（带清单与原始地址），全部下载成功返回 True。"""
    base_url = model_manager.resolve_base_url(cfg)
    if not base_url:
        QMessageBox.warning(parent, tr("缺少模型"),
                            tr("未配置模型下载地址（models_url.txt / models_base_url）。"))
        return False
    manifest = None
    try:
        manifest = model_manager.fetch_manifest(base_url)
    except Exception:
        manifest = None
    dlg = ModelDownloadDialog(specs, base_url, parent, allow_skip=allow_skip, manifest=manifest)
    return dlg.exec() == QDialog.Accepted


def ensure_models(cfg, parent=None):
    """确保当前配置需要的模型都在（只强制语音识别模型；其余可选，可暂不下载）。

    按需下载（2027-01-01）：首次启动默认提示下载全部必需模型，但标点/语义/唤醒等
    可选模型可取消勾选先跳过（记入 cfg.models_skipped，不再重复提示），之后可在
    「文件 → 模型下载」或启用相关功能时再下载。返回 False 表示无法继续启动。
    """
    try:
        model_manager.cleanup_partials()
    except Exception:
        pass

    req_missing = model_manager.required_missing(cfg)
    if not req_missing:
        return True
    essential_missing = [s for s in req_missing if s.essential]
    skipped = set(getattr(cfg, "models_skipped", None) or [])
    ask = [s for s in req_missing if s.essential or s.key not in skipped]
    if not ask:
        return True   # 只剩已选「暂不下载」的可选模型缺失 → 降级运行

    base_url = model_manager.resolve_base_url(cfg)
    if not base_url:
        if not essential_missing:
            return True   # 仅可选模型缺失且无下载地址 → 降级运行
        QMessageBox.critical(
            parent, tr("缺少语音模型"),
            tr("当前配置需要的语音模型不存在，且未配置模型下载地址。\n\n"
               "请把模型手动放到：\n%s\n\n"
               "或配置模型服务器地址后重新启动（任选其一）：\n"
               "  1. vt_config.json 里填 models_base_url\n"
               "  2. 在程序目录新建 models_url.txt，内容为服务器地址\n"
               "  3. 设置环境变量 VT_MODELS_URL") % paths.MODELS_DIR)
        return False

    # 预取模型清单：用于显示每个模型的原始下载地址（取不到则回退 key.zip）
    manifest = None
    try:
        manifest = model_manager.fetch_manifest(base_url)
    except Exception:
        manifest = None

    dlg = ModelDownloadDialog(ask, base_url, parent,
                              allow_skip=not essential_missing,
                              manifest=manifest)
    if dlg.exec() == QDialog.Accepted:
        chosen = dlg.selected_specs()
        chosen_keys = {s.key for s in chosen}
        # 未勾选的可选模型记为「暂不下载」，下次启动不再提示
        cfg.models_skipped = sorted((skipped | {s.key for s in ask if not s.essential}) - chosen_keys)
        try:
            cfg.save()
        except Exception:
            pass
        still = [s for s in model_manager.required_specs(cfg) if s.essential and not model_manager.is_present(s)]
        if still:
            QMessageBox.critical(
                parent, tr("模型仍不完整"),
                tr("语音识别模型仍然缺失，程序无法启动：\n") +
                "\n".join(tr(s.title) for s in still))
            return False
        return True

    # 用户取消/关闭：ASR 缺失则无法运行；仅可选模型缺失则记跳过并降级继续
    if essential_missing:
        return False
    cfg.models_skipped = sorted(skipped | {s.key for s in ask})
    try:
        cfg.save()
    except Exception:
        pass
    return True


class ModelManageDialog(QDialog):
    """文件菜单 → 模型下载：列出全部模型，勾选未安装的下载（不依赖当前配置）。

    解决「模型缺失只能重装」：用户可随时打开本对话框，勾选任意未下载的模型
    （含备用/未启用的，如 2026 双语、14M 快速、英文、声纹等）下载，无需重装。
    """

    def __init__(self, cfg, parent=None, manifest=None):
        super().__init__(parent)
        self._cfg = cfg
        self._base_url = model_manager.resolve_base_url(cfg)
        self._worker = None
        self._downloading = False
        self._entries = (manifest or {}).get("models") or {}
        self._checks = {}

        self.setWindowTitle(tr("模型管理"))
        self.setModal(True)
        self.setMinimumWidth(660)

        root = QVBoxLayout(self)
        head = QLabel(tr("<b>模型下载 / 管理</b>"))
        head.setStyleSheet("font-size:15px;")
        root.addWidget(head)

        if not self._base_url:
            root.addWidget(QLabel(tr(
                "⚠ 未配置模型服务器地址（models_base_url / models_url.txt / VT_MODELS_URL）。")))
        else:
            root.addWidget(QLabel(tr(
                "勾选要下载的模型（未安装的默认勾选），点「下载所选」。已安装的不可勾选。")))
        root.addWidget(QLabel(tr("下载后可随时在设置里切换使用（如中英双语 2026、14M 快速版、英文、声纹）。")))

        base = (self._base_url or "").rstrip("/")
        for key, spec in model_manager.REGISTRY.items():
            present = model_manager.is_present(spec)
            entry = self._entries.get(key) or {}
            url = model_manager.entry_link(base, entry) if base else ""
            if base and not url:
                url = f"{base}/{key}.zip"
            box = QFrame()
            box.setFrameShape(QFrame.StyledPanel)
            vb = QVBoxLayout(box)
            vb.setContentsMargins(10, 6, 10, 6)
            state = tr("✓ 已安装") if present else tr("（未下载）")
            cb = QCheckBox(f"{tr(spec.title)}" + tr("    约 %d MB") % spec.approx_mb + f"    {state}")
            cb.setChecked(not present)
            cb.setEnabled(not present)
            self._checks[key] = cb
            vb.addWidget(cb)
            if url:
                row = QHBoxLayout()
                lab = QLabel(url)
                lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
                lab.setStyleSheet("color:#2874a6;font-size:11px;")
                lab.setToolTip(tr("模型原始下载地址：可选中复制，也可复制到浏览器手动下载"))
                cbtn = QPushButton(tr("复制地址"))
                cbtn.setFixedWidth(80)
                cbtn.clicked.connect(lambda _=False, u=url: QApplication.clipboard().setText(u))
                row.addWidget(lab, 1)
                row.addWidget(cbtn)
                vb.addLayout(row)
            root.addWidget(box)

        self.status = QLabel(f"{tr('保存位置')}: {paths.MODELS_DIR}")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color:#666;")
        root.addWidget(self.status)

        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setValue(0)
        self.bar.setVisible(False)
        root.addWidget(self.bar)

        btns = QHBoxLayout()
        self.sel_all = QPushButton(tr("全选未安装"))
        self.sel_none = QPushButton(tr("全不选"))
        self.dl_btn = QPushButton(tr("下载所选"))
        self.dl_btn.setDefault(True)
        self.close_btn = QPushButton(tr("关闭"))
        btns.addWidget(self.sel_all)
        btns.addWidget(self.sel_none)
        btns.addStretch(1)
        btns.addWidget(self.dl_btn)
        btns.addWidget(self.close_btn)
        root.addLayout(btns)

        self.sel_all.clicked.connect(self._select_all)
        self.sel_none.clicked.connect(self._select_none)
        self.dl_btn.clicked.connect(self._start)
        self.close_btn.clicked.connect(self.reject)

    # ---- 全选/全不选 ----
    def _select_all(self):
        for cb in self._checks.values():
            if cb.isEnabled():
                cb.setChecked(True)

    def _select_none(self):
        for cb in self._checks.values():
            cb.setChecked(False)

    # ---- 下载 ----
    def _start(self):
        if self._downloading:
            return
        if not self._base_url:
            QMessageBox.warning(self, tr("模型下载"), tr("未配置模型服务器地址，无法下载。"))
            return
        sel = [s for k, s in model_manager.REGISTRY.items()
               if self._checks[k].isChecked() and not model_manager.is_present(s)]
        if not sel:
            QMessageBox.information(self, tr("模型下载"), tr("没有选中需要下载的模型。"))
            return
        self._downloading = True
        self.dl_btn.setEnabled(False)
        self.sel_all.setEnabled(False)
        self.sel_none.setEnabled(False)
        self.bar.setVisible(True)
        self.bar.setValue(0)
        self.status.setStyleSheet("color:#666;")
        self.status.setText(tr("正在连接模型服务器…"))
        self._worker = _DownloadWorker(sel, self._base_url, self)
        self._worker.progress.connect(self._on_progress)
        self._worker.done.connect(self._on_done)
        self._worker.start()

    def _on_progress(self, done, total, label):
        if total > 0:
            self.bar.setValue(min(1000, int(done * 1000 / total)))
            self.status.setText(
                f"{label}    {done / 1048576:.1f} / {total / 1048576:.1f} MB")
        else:
            self.status.setText(label)

    def _on_done(self, ok, msg):
        self._downloading = False
        self.dl_btn.setEnabled(True)
        self.sel_all.setEnabled(True)
        self.sel_none.setEnabled(True)
        self.bar.setVisible(False)
        if ok:
            self.status.setText(tr("下载完成"))
            self.status.setStyleSheet("color:#2e7d32;")
            for k, cb in self._checks.items():
                p = model_manager.is_present(model_manager.REGISTRY[k])
                cb.setChecked(not p)
                cb.setEnabled(not p)
            # 按需下载：已下载的模型从「暂不下载」列表移除
            try:
                skipped = set(getattr(self._cfg, "models_skipped", None) or [])
                skipped -= {k for k in self._checks if model_manager.is_present(model_manager.REGISTRY[k])}
                self._cfg.models_skipped = sorted(skipped)
                self._cfg.save()
            except Exception:
                pass
            QMessageBox.information(self, tr("模型下载"), tr("所选模型已下载完成。"))
        else:
            self.status.setText(tr("下载未完成"))
            self.status.setStyleSheet("color:#666;")
            QMessageBox.warning(self, tr("下载失败"), msg or tr("未知错误"))

    def closeEvent(self, ev):
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(5000)
        super().closeEvent(ev)
