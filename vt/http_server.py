# -*- coding: utf-8 -*-
"""8091 内置下载页：扫码/浏览器打开，提供电脑端安装包下载 + 连接信息。

二维码编码 http://IP:http_port（下载页），页面只给电脑端安装包按钮和 ws 连接地址。
手机端 APK 统一走阿里云 OSS 直链（PHONE_APK_OSS_URL，2026-12-29 起，参照 SubtitleHear
「手机字幕」安装法）；/vt-phone.apk 与 /qr 仅保留作局域网内备用直链。
"""
import http.server
import threading
from pathlib import Path

from .config import Config
from .server import get_lan_ip


# ---- 线上版本信息：本地没有安装包时的兜底下载源 ----
# 安装版的 PC_DIR = exe 所在目录（D:\VoiceType），下面没有 installer\output，
# 所以 _default_setup() 永远返回 None，页面会退化成「未构建」提示。
# 这里改为：本地找不到时去线上 version.json 取最新下载地址，
# 让扫码打开本页的手机/新电脑仍能下到与站点一致的版本。
_ONLINE_VER_URL = "https://voice-type-dist.oss-cn-shanghai.aliyuncs.com/version.json"
_ONLINE_SITE = "https://voice-type-dist.oss-cn-shanghai.aliyuncs.com/"
_ONLINE_TTL = 300          # 缓存 5 秒*60，避免每次请求都联网
_online_cache = {"ts": 0.0, "url": None, "ver": None}

# 手机端 APK：统一走阿里云 OSS 直链（2026-12-29 参照 SubtitleHear「手机字幕」安装法）。
# 对象实际为 .bin，响应头 Content-Disposition 已用 RFC5987 把扩展名点编码成 %2Eapk，
# 浏览器扫码下载后保存为「VT语音输入法手机端.apk」，可直接安装（绕开 OSS 对字面 .apk 的
# ApkDownloadForbidden 限制）。二维码/下载按钮/分享页都只编码这一条直链，不做 HTML 落地页。
PHONE_APK_OSS_URL = "https://voice-type-dist.oss-cn-shanghai.aliyuncs.com/vt/phone/vt-phone-latest.bin"


def _online_setup_info(cfg=None):
    """返回 (下载URL, 版本号)；取不到返回 (None, None)。结果缓存 _ONLINE_TTL 秒。

    站点前缀优先用 resolve_update_source 的 site（内网部署时指向内网站点），
    而不是 version.json 里的 base（后者可能仍指向公网 OSS）。
    """
    import time
    now = time.time()
    if _online_cache["url"] and now - _online_cache["ts"] < _ONLINE_TTL:
        return _online_cache["url"], _online_cache["ver"]
    try:
        from .updater import resolve_update_source
        ver_url, site = resolve_update_source(cfg)
        import json
        import urllib.request
        req = urllib.request.Request(ver_url, headers={"Cache-Control": "no-cache"})
        with urllib.request.urlopen(req, timeout=5) as r:
            j = json.load(r)
        f = (j.get("pc") or {}).get("file") or ""
        ver = (j.get("pc") or {}).get("version") or ""
        if site and f:
            url = (site.rstrip("/") + f) if f.startswith("/") else f
            _online_cache.update(ts=now, url=url, ver=ver)
            return _online_cache["url"], _online_cache["ver"]
    except Exception:
        pass
    return None, None


def _pc_button_html(href, ver_txt):
    """电脑端下载按钮 + 浏览器拦截提示（本地与线上兜底共用）。"""
    return f"""<p><a href="{href}" style="font-size:19px;color:#fff;background:#3C8DBC;
padding:12px 26px;text-decoration:none;border-radius:8px;line-height:1.7;display:inline-block">⬇ 下载电脑端安装包<span style="font-size:0.62em;opacity:0.85">{ver_txt}</span></a></p>
<p style="color:#888;font-size:13px">若浏览器提示「已阻止 / 文件不安全」，点提示中的「<b>保留</b> / <b>仍要下载</b>」；下载后双击安装，若 SmartScreen 提示，点「更多信息」→「仍要运行」。</p>"""


class ApkHttpServer:
    """提供 PC 安装包下载与连接信息页；/vt-phone.apk 仅保留作局域网装手机端备用直链。"""

    def __init__(self, cfg: Config, ws_port: int, apk_path=None):
        self.cfg = cfg
        self.port = getattr(cfg, "http_port", 8091)
        self.ws_port = ws_port
        # APK 路径：优先显式指定，否则在 phone 工程构建输出里找
        self.apk_path = apk_path or self._default_apk()
        self._httpd = None
        self._thread = None

    def _default_apk(self):
        from . import paths
        # 安装版：APK 随安装包放在 {app}\phone\（setup.iss 打包）；开发版：项目 phone 目录；再兜底 {app} 下
        for d in (paths.PC_DIR / "phone", paths.PROJECT_DIR / "phone", paths.PC_DIR):
            if d.is_dir():
                cands = list(d.rglob("*.apk"))
                if cands:
                    return max(cands, key=lambda p: p.stat().st_mtime)
        return None

    @staticmethod
    def _default_setup():
        """电脑端安装包：pc/installer/output 下最新的 Setup exe。"""
        from . import paths
        out_dir = paths.PC_DIR / "installer" / "output"
        if not out_dir.is_dir():
            return None
        cands = list(out_dir.glob("*.exe"))
        if not cands:
            return None
        return max(cands, key=lambda p: p.stat().st_mtime)

    def start(self):
        ip = get_lan_ip()
        handler = self._make_handler(ip)
        try:
            self._httpd = http.server.ThreadingHTTPServer(("0.0.0.0", self.port), handler)
            self._thread = threading.Thread(target=self._httpd.serve_forever, name="vt-http", daemon=True)
            self._thread.start()
            print(f"[http] 下载页服务 http://{ip}:{self.port}")
            return True
        except Exception as e:
            print(f"[http] 启动失败: {e}")
            self._httpd = None
            return False

    def _make_handler(self, ip):
        apk = self.apk_path
        setup = self._default_setup()
        ws_port = self.ws_port
        http_port = self.port
        apk_name = "vt.apk"
        cfg_obj = self.cfg
        # 安装包文件名（带版本），下载时用英文名 vt
        setup_name = setup.name if setup else "vt-Setup.exe"

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def do_GET(self):
                if self.path.startswith("/vt-phone.apk") or self.path.startswith("/apk"):
                    self._serve_apk()
                elif self.path.startswith("/phone-install"):
                    self._serve_phone_install(ip, http_port)
                elif self.path.startswith("/setup") or self.path.startswith("/pc"):
                    self._serve_setup()
                elif self.path.startswith("/qr"):
                    self._serve_qr(ip, http_port)
                else:
                    self._serve_page(ip, http_port, ws_port, apk, setup, setup_name)

            def _serve_page(self, ip, http_port, ws_port, apk, setup, setup_name):
                # 电脑端安装包按钮（主推：新电脑浏览器打开本页即下载）
                if setup and Path(setup).is_file():
                    # 版本号：从安装包文件名提取（如 vt-Setup-20261109.exe → 20261109），小字标注
                    _ver = ""
                    try:
                        import re as _re
                        _m = _re.search(r"Setup[-_]?(\d+)", setup_name or "")
                        if _m:
                            _ver = _m.group(1)
                    except Exception:
                        pass
                    _ver_txt = f"（windows{('，版本 ' + _ver) if _ver else ''}）"
                    pc_btn = _pc_button_html("/setup", _ver_txt)
                else:
                    # 本地没有安装包（安装版必然如此：PC_DIR 下无 installer\output）
                    # -> 回退到更新源的 version.json 下载地址，保证扫码后能下到当前版本
                    _url, _over_ver = _online_setup_info(cfg_obj)
                    if _url:
                        _ver_txt = f"（windows，版本 {_over_ver}）" if _over_ver else "（windows）"
                        pc_btn = _pc_button_html(_url, _ver_txt)
                    else:
                        # 线上也取不到（无网/超时）-> 兜底指向官网首页，仍可手动下载
                        pc_btn = f"""<p><a href="{_ONLINE_SITE}" style="font-size:19px;color:#fff;background:#3C8DBC;
padding:12px 26px;text-decoration:none;border-radius:8px;line-height:1.7;display:inline-block">⬇ 到官网下载电脑端安装包</a></p>
<p style="color:#888;font-size:13px">本机未找到安装包且暂时取不到线上版本，已指向官网；若浏览器提示「已阻止」，点「<b>保留</b> / <b>仍要下载</b>」。</p>"""
                body = f"""<!DOCTYPE html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>VT·语音输入法 · 下载</title></head>
<body style="font-family:sans-serif;text-align:center;padding:24px">
<h2>VT·语音输入法</h2>
<p>手机作为无线麦克风，连接后按住说话即可输入文字到电脑。</p>
<h3 style="color:#3C8DBC">电脑端（Windows）</h3>
{pc_btn}
<hr style="margin:20px auto;border:none;border-top:1px solid #ddd;width:80%">
<p style="font-size:14px">本页地址（浏览器可打开）：<br><b>http://{ip}:{http_port}</b></p>
<p style="font-size:14px">App 内连接地址（填在 App 的「电脑端地址」，<b>不是网址，浏览器打不开</b>）：<br><b>ws://{ip}:{ws_port}</b></p>
</body></html>"""
                self._send(200, "text/html; charset=utf-8", body.encode("utf-8"))

            def _serve_setup(self):
                if setup is None or not Path(setup).is_file():
                    self._send(404, "text/plain; charset=utf-8",
                               "电脑端安装包未构建（请先运行 pc\\build.ps1）".encode("utf-8"))
                    return
                # 660MB 安装包必须流式发送，不能 read_bytes() 一次性进内存
                size = Path(setup).stat().st_size
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(size))
                # RFC 5987 编码中文文件名，避免各浏览器下载名乱码
                from urllib.parse import quote
                fn = quote(setup_name)
                self.send_header("Content-Disposition",
                                 f"attachment; filename=\"setup.exe\"; filename*=UTF-8''{fn}")
                self.end_headers()
                try:
                    with open(setup, "rb") as f:
                        while True:
                            chunk = f.read(1 << 20)   # 1MB 分块
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                except Exception:
                    pass   # 对端中断下载（正常）

            def _serve_phone_install(self, ip, http_port):
                """手机端安装页（「手机扫码安装」二维码直接编码 OSS 直链，2026-12-29）。

                参照 SubtitleHear「手机字幕」安装法：手机端 APK 统一由阿里云 OSS 分发，
                二维码直接编码 OSS 最新版直链（.bin，响应头 Content-Disposition 已 RFC5987
                编码成 .apk），扫码即直接下载 APK，不再跳转 Gitee 网页。本页仅供手机/浏览器
                直接打开时用，下载按钮同样指向 OSS 直链——所有下载均走 OSS。
                """
                body = f"""<!DOCTYPE html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>手机端安装 · VT语音输入法</title></head>
<body style="font-family:sans-serif;text-align:center;padding:24px;background:#fff">
<h2 style="color:#2E7D32">VT·语音输入法 · 手机端</h2>
<p style="color:#666;font-size:14px">把手机变成电脑的无线麦克风</p>
<p style="margin:26px 0"><a href="{PHONE_APK_OSS_URL}" style="font-size:21px;color:#fff;background:#4CAF50;
padding:14px 34px;text-decoration:none;border-radius:10px;display:inline-block">⬇ 下载手机端 APK（阿里云 OSS）</a></p>
<div style="text-align:left;max-width:420px;margin:0 auto;font-size:14px;color:#333;line-height:1.9">
<p style="color:#E65100;font-weight:bold">安装步骤：</p>
<p>1. 点上方按钮下载 APK（若提示「文件不安全 / 已阻止」，点「<b>保留 / 仍要下载</b>」）</p>
<p>2. 下载完成后从通知栏或文件管理器打开 <b>VT语音输入法手机端.apk</b></p>
<p>3. 首次安装会要求「<b>允许安装未知应用</b>」——请允许（本 APK 由阿里云 OSS 分发）</p>
<p>4. 安装后打开 App，点「<b>扫码连接</b>」扫电脑端「手机连接」二维码即可</p>
</div>
<p style="margin-top:26px;color:#888;font-size:13px">电脑连接地址（填 App 内，非网址）：<br><b>ws://{ip}:{ws_port}</b></p>
<p style="color:#aaa;font-size:12px">本页地址 http://{ip}:{http_port}/phone-install</p>
</body></html>"""
                self._send(200, "text/html; charset=utf-8", body.encode("utf-8"))

            def _serve_apk(self):
                if apk is None or not Path(apk).is_file():
                    self._send(404, "text/plain; charset=utf-8", "APK 未构建（请先构建手机端）".encode("utf-8"))
                    return
                data = Path(apk).read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.android.package-archive")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Content-Disposition", "attachment; filename=vt-phone.apk")
                self.end_headers()
                self.wfile.write(data)

            def _serve_qr(self, ip, http_port):
                try:
                    from . import qr
                    png = qr.make_qr_png_bytes(f"http://{ip}:{http_port}")
                    self._send(200, "image/png", png)
                except Exception as e:
                    self._send(500, "text/plain", str(e).encode())

            def _send(self, code, ctype, data):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except Exception:
                    pass

        return Handler

    def stop(self):
        if self._httpd:
            try:
                self._httpd.shutdown()
            except Exception:
                pass
            self._httpd = None
