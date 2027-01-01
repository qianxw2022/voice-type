# -*- coding: utf-8 -*-
"""voice_type 电脑端自动升级（2026-11-09；2027-01-01 升级源改回 1044290.cn，安装包走 Gitee 免费发行版）。

机制：
  启动 5 秒后静默检查 https://1044290.cn/version.json（config.update_base_url 可覆盖），比较 pc.version 与本机 APP_VERSION，
  发现新版 → 弹窗（立即升级 / 暂不升级）。
  立即升级 → 下载 setup（带进度）→ sha256 校验 → 生成 bat helper → 主程序退出 →
  helper 等 3 秒（主程序退出、文件锁释放）→ Inno 静默安装 /VERYSILENT → 启动新 exe → 自删。
「暂不升级」记住版本号（exe 目录 update_skip.txt），下次出新版本才再提示。
任何失败静默或回调 error，绝不影响程序启动与使用。
"""
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import urllib.request

from PySide6.QtCore import QObject, Signal

from . import paths
from .i18n import tr
from .version import APP_VERSION

# 2027-01-01：默认升级源改为 Gitee 仓库 raw/main/version.json（主）+ 1044290.cn（备）。
# 旧的阿里云 OSS version.json 从未上传（404），导致新装机器「强制更新」报没有新版本/取不到版本信息。
# 安装包本体不在站点/仓库里：version.json 的 pc.url（或按版本号推导）指向 Gitee 发行版附件（免费，无 OSS 流量费）。
VERSION_URL = "https://1044290.cn/version.json"
SITE = "https://1044290.cn"
GITEE_RELEASE_BASE = "https://gitee.com/qianxw5395/voice-type/releases/download"
# 主源：Gitee 仓库 main 分支的 version.json（国内直连快、稳定；1044290.cn 经 Cloudflare 经常握手超时）
GITEE_VERSION_URL = "https://gitee.com/qianxw5395/voice-type/raw/main/version.json"
GITEE_VERSION_SITE = "https://gitee.com/qianxw5395/voice-type/raw/main"


def resolve_download_url(pc, ver="", site=""):
    """把 version.json 的 pc 段解析成安装包完整下载 URL。

    1. pc["url"] 或 pc["file"] 是绝对 http(s) 地址 → 直接用；
    2. file 是相对路径 → 按版本号推导 Gitee 发行版附件：
       v261001.24-cn(20270101_xxxx) → {GITEE_RELEASE_BASE}/v261001.24/<file>
       （1044290.cn 站点不托管 exe，公网下载走 Gitee 免费附件）；
    3. 推导不出 → site + file（局域网/自建站点场景）。
    """
    url = str(pc.get("url") or "").strip() or str(pc.get("file") or "").strip()
    if not url:
        return ""
    if url.startswith(("http://", "https://")):
        return url
    m = re.match(r"^(v\d{6}\.\d+)", str(ver or "").strip())
    if m:
        return f"{GITEE_RELEASE_BASE}/{m.group(1)}/{url.lstrip('/')}"
    return (site.rstrip("/") + "/" + url.lstrip("/")) if site else url


def resolve_update_sources(cfg=None):
    """返回候选更新源列表 [(version_json_url, site_base), ...]，**内网优先，Gitee 主源，官网兜底**。

    顺序：环境变量 VT_UPDATE_URL/VT_UPDATE_SITE → config.update_base_url →
    Gitee 仓库 raw/main/version.json（主源，国内稳定）→ 1044290.cn（备用）。
    自动更新/强制更新时逐源尝试：内网站点通就下载，不通（局域网断/异地不可达）
    自动落到公网 OSS。这样新机器装好后，无论局域网是否通畅都能升级到最新版。
    """
    sources = []
    env_url = os.environ.get("VT_UPDATE_URL", "").strip()
    if env_url:
        env_site = os.environ.get("VT_UPDATE_SITE", "").strip()
        sources.append((env_url, env_site or env_url.rsplit("/", 1)[0]))
    base = ""
    try:
        if cfg is not None:
            base = (getattr(cfg, "update_base_url", "") or "").strip()
    except Exception:
        base = ""
    if base:
        base = base.rstrip("/")
        sources.append((base + "/version.json", base))
    sources.append((GITEE_VERSION_URL, GITEE_VERSION_SITE))
    sources.append((VERSION_URL, SITE))
    # 去重保序（同一 URL 只留一个）
    seen, uniq = set(), []
    for s in sources:
        if s[0] not in seen:
            seen.add(s[0])
            uniq.append(s)
    return uniq


def resolve_update_source(cfg=None):
    """返回主更新源 (version_json_url, site_base)。

    与 resolve_update_sources 同构但只取第一个（主源：内网配置了就走内网，否则公网 OSS）。
    保留给 http_server._online_setup_info 等只需要单一主源的调用方。
    """
    sources = resolve_update_sources(cfg)
    return sources[0]


def parse_ver(v):
    d, t = 0, 0
    try:
        s = str(v or "").strip()
        # §9.7 规范 v261001.11(20261227_1037)：按括号内构建时间比较新旧
        # （首次发布日期+次数仅作展示；与旧格式 VyyyyMMdd_HHmm 跨格式比较也以构建时间为序）
        m = re.search(r"\((\d{8})[_-](\d{4})\)", s)
        if m:
            return (int(m.group(1)), int(m.group(2)))
        s = s.lstrip("Vv")  # 旧格式：去掉 V/v 前缀
        if len(s) >= 8:
            d = int(s[:8])
        if "_" in s:
            t = int(s.split("_")[1])
    except Exception:
        pass
    return (d, t)


def newer(a, b):
    return parse_ver(a) > parse_ver(b)


def _skip_path():
    return paths.PC_DIR / "update_skip.txt"


class Updater(QObject):
    check_done = Signal(bool, str, str)  # has, latest, current
    progress = Signal(int)  # 0-100
    state_changed = Signal(str)  # 状态文本（"下载中…"/"安装中…"）
    force_result = Signal(bool, str, str)  # 强制更新结果 (is_new, latest, current)

    def __init__(self, parent=None, cfg=None):
        super().__init__(parent)
        self.cfg = cfg
        self._sources = resolve_update_sources(cfg)
        self._ver_url, self._site = self._sources[0]
        print(f"[upd] Updater init: cfg.update_base_url={getattr(cfg,'update_base_url','<missing>')!r} "
              f"sources={self._sources}")
        self._skip_ver = ""
        self._load_skip()

    def _load_skip(self):
        try:
            p = _skip_path()
            if p.exists():
                self._skip_ver = io.open(p, encoding="utf-8").read().strip()
        except Exception:
            pass

    def _save_skip(self):
        try:
            io.open(_skip_path(), "w", encoding="utf-8").write(self._skip_ver)
        except Exception:
            pass

    # ---------- 检查 ----------
    def check_async(self):
        threading.Thread(target=self._check, daemon=True).start()

    def _fetch_json(self):
        """逐候选源拉取 version.json：内网优先，失败自动落到 1044290.cn。

        成功后把 self._ver_url/self._site 更新为成功源，后续 _upgrade 下载
        安装包时用同一源（避免 version.json 来自内网、安装包却去 OSS 的错配）。
        """
        last_err = None
        for ver_url, site in self._sources:
            try:
                req = urllib.request.Request(ver_url, headers={"User-Agent": "vt-updater"})
                with urllib.request.urlopen(req, timeout=10) as r:
                    j = json.loads(r.read().decode("utf-8"))
                self._ver_url, self._site = ver_url, site
                print(f"[upd] _fetch_json: 成功源={ver_url}")
                return j
            except Exception as e:
                last_err = e
                print(f"[upd] _fetch_json: 源 {ver_url} 不可用（{e}），尝试下一源")
        raise last_err if last_err else RuntimeError(tr("无可用更新源"))

    def _check(self):
        has, latest, current = False, "", APP_VERSION
        try:
            print(f"[upd] _check: 请求 {self._ver_url}")
            j = self._fetch_json()
            pc = j.get("pc", {})
            latest = str(pc.get("version", ""))
            current = APP_VERSION
            has = bool(latest) and newer(latest, current) and latest != self._skip_ver
            print(f"[upd] _check: latest={latest} current={current} has={has}")
        except Exception as e:
            print(f"[upd] _check 异常: {e}")
        self.check_done.emit(has, latest, current)

    # ---------- 弹窗 ----------
    def prompt(self, parent, latest, current):
        print(f"[upd] prompt 弹窗: latest={latest} current={current}")
        from PySide6.QtWidgets import QMessageBox

        box = QMessageBox(parent)
        box.setWindowTitle(tr("发现新版本"))
        box.setText(
            tr("发现新版本 v%s\n当前版本 v%s\n\n"
               "是否立即升级？（自动下载安装，完成后自动重启）") % (latest, current)
        )
        btn_up = box.addButton(tr("立即升级"), QMessageBox.AcceptRole)
        box.addButton(tr("暂不升级"), QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is btn_up:
            self.start_upgrade()
        else:
            self._skip_ver = latest
            self._save_skip()

    # ---------- 升级 ----------
    def start_upgrade(self):
        print(f"[upd] start_upgrade 调用（下载+安装）")
        threading.Thread(target=self._upgrade, daemon=True).start()

    # ---------- 强制更新（设置界面按钮）----------
    def force_update(self):
        """强制重装：无条件从官网下载当前发布版、静默安装并立即重启。

        与「自动更新」不同，这里忽略 update_skip.txt，也**不比较版本新旧**——
        用户点「强制更新」就是要重装到官网当前发布的版本（例如修复后重新发布、
        版本号未变时也能重装到位）。结果经 force_result 信号回传，下载进度/状态
        经 progress / state_changed。设置界面「强制更新」按钮调用。
        """
        threading.Thread(target=self._force_update, daemon=True).start()

    def _force_update(self):
        try:
            j = self._fetch_json()
            pc = j.get("pc", {})
            latest = str(pc.get("version", ""))
            current = APP_VERSION
            # 无条件重装：不再要求 latest > current。发 force_result(True,...) 让 UI
            # 进入「升级中」状态并禁止重复点击（语义为「正在强制重装」，非「发现新版」）。
            self.force_result.emit(True, latest, current)
            self.start_upgrade()  # 下载 → 校验 → helper 静默安装 → 自动重启新 exe
        except Exception as e:
            self.state_changed.emit(tr("强制更新失败：%s") % e)
            self.force_result.emit(False, "", APP_VERSION)

    def _upgrade(self):
        try:
            print(f"[upd] _upgrade 开始, ver_url={self._ver_url} site={self._site}")
            j = self._fetch_json()
            pc = j.get("pc", {})
            url = resolve_download_url(pc, str(pc.get("version", "")), self._site)
            if not url:
                raise RuntimeError(tr("version.json 缺少下载地址"))
            sha = pc.get("sha256", "")
            dst = os.path.join(tempfile.gettempdir(), "vt_setup_new.exe")
            self.state_changed.emit(tr("正在下载新版本…"))
            self._download(url, dst, sha)
            self.state_changed.emit(tr("下载完成，准备安装…"))
            self._launch_helper(dst)
        except Exception as e:
            self.state_changed.emit(tr("升级失败：%s") % e)

    def _download(self, url, dst, sha):
        print(f"[upd] _download 开始 url={url} dst={dst}")
        # 下载地址可能是 Gitee 发行版附件（302 → foruda CDN），urllib 默认跟随重定向
        req = urllib.request.Request(url, headers={"User-Agent": "vt-updater"})
        with urllib.request.urlopen(req, timeout=30) as r:
            total = int(r.headers.get("Content-Length") or 0)
            h = hashlib.sha256()
            done = 0
            with open(dst, "wb") as f:
                while True:
                    chunk = r.read(65536)
                    if not chunk:
                        break
                    f.write(chunk)
                    h.update(chunk)
                    done += len(chunk)
                    if total:
                        self.progress.emit(int(done * 100 / total))
        if sha:
            if h.hexdigest().lower() != sha.lower():
                try:
                    os.remove(dst)
                except OSError:
                    pass
                raise RuntimeError(tr("sha256 校验失败，已删除下载文件"))

    def _launch_helper(self, setup):
        # helper：主程序退出后静默安装并启动新 exe。
        # 2026-11-16：exe 路径用 paths.PC_DIR（当前安装目录），
        # 修复硬编码 LOCALAPPDATA\VoiceType 导致非默认安装目录（如 D:\VoiceType）更新后启动失败。
        exe = str(paths.PC_DIR / "voice_type.exe")
        exe_dir = str(paths.PC_DIR)
        setup_dir = os.path.dirname(setup)
        bat = os.path.join(tempfile.gettempdir(), "vt_upgrade_helper.cmd")
        # 日志落到 %TEMP%，便于确认安装/重启是否成功（无窗口时唯一的排查线索）
        log = os.path.join(tempfile.gettempdir(), "vt_upgrade_helper.log")
        # 关键：bat 里的 %date%/%time%/%errorlevel% 是 CMD 变量，必须用 f-string 拼接，
        # **不能用 % 格式化**——%d/%t 会被 Python 当成格式符，抛
        # "TypeError: %d format: a real number is required, not str"，导致升级在
        # 下载完成后静默失败、既不安装也不重启（2026-11-19 实测坑）。
        install_log = os.path.join(tempfile.gettempdir(), "vt_upgrade_install.log")
        # 2026-11-19: 守护会在更新窗口期反复拉起 voice_type 占住 exe/dll，
        # 导致 Inno 替换失败(exit=5 拒绝访问)并回滚。本机=pbbmonh, server=sysmonh。
        # 装前停掉所有检测到的守护、装后恢复；都没有则整段跳过。
        guards = []   # [(进程名, exe路径)]
        for gname in ("pbbmonh.exe", "sysmonh.exe"):
            try:
                ps = ("Get-CimInstance Win32_Process | Where-Object "
                      "{{ $_.Name -eq '{gname}' }} | Select-Object -ExpandProperty ExecutablePath")
                r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                                   capture_output=True, encoding="mbcs", errors="replace",
                                   creationflags=subprocess.CREATE_NO_WINDOW, timeout=15)
                for line in (r.stdout or "").splitlines():
                    line = line.strip()
                    if line.lower().endswith(gname) and os.path.isfile(line):
                        guards.append((gname, line))
                        break
            except Exception:
                pass

        lines = [
            "@echo off",
            # ping 自循环等待，替代 timeout（CREATE_NO_WINDOW 下 timeout 会因无 stdin 立即失败）
            "ping -n 4 127.0.0.1 >nul 2>&1",
        ]
        if guards:
            lines += [f'taskkill /IM {gname} /F >nul 2>&1' for gname, _ in guards]
            lines.append('ping -n 2 127.0.0.1 >nul 2>&1')
        lines += [
            f'echo [%date% %time%] start install >> "{log}"',
            f'cd /d "{setup_dir}"',
            f'"{setup}" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG="{install_log}"',
            f'echo [%date% %time%] install exit=%errorlevel% >> "{log}"',
            # start 用 /D 指定工作目录，确保 installer [Run] 与这里都能正确拉起 exe
            f'start "" /D "{exe_dir}" "{exe}"',
            f'echo [%date% %time%] started exe >> "{log}"',
        ]
        for gname, gpath in guards:
            lines += [
                f'start "" "{gpath}"',
                f'echo [%date% %time%] guard restored: {gname} >> "{log}"',
            ]
        lines.append('del "%~f0"')
        # encoding=mbtcs 兼容中文路径（ascii 会在非 ASCII 用户目录抛异常导致升级失败）
        io.open(bat, "w", encoding="mbcs").write("\r\n".join(lines))
        subprocess.Popen(["cmd", "/c", bat], creationflags=subprocess.CREATE_NO_WINDOW)
        self.state_changed.emit(tr("正在退出并安装…"))
        # 主程序立即退出（helper 3 秒后接管，此时文件锁已释放）
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(0)
