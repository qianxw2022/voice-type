# -*- coding: utf-8 -*-
"""WebSocket 服务端：接收手机端音频流（16k PCM）。

阶段 A：做好服务端，手机 App（阶段 B）接入后，音频进入 engine 的
听写/监听路由（与本机麦克风等价）。

协议（手机端 -> 电脑端）：
  - 二进制帧：int16 或 float32 PCM，16kHz 单声道
  - 文本帧 JSON：{"type":"start"} / {"type":"stop"} / {"type":"ping"}
"""
import asyncio
import json
import socket
import threading

import numpy as np
import websockets

from .config import Config


def get_lan_ip():
    """获取局域网 IP。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
    except Exception:
        ip = "127.0.0.1"
    finally:
        s.close()
    return ip


class PhoneServer:
    """手机音频流 WebSocket 服务端。"""

    def __init__(self, cfg: Config, engine):
        self.cfg = cfg
        self.engine = engine
        self._loop = None
        self._thread = None
        self._server = None
        self._stop_evt = threading.Event()
        self.port = cfg.ws_port
        # 手机配对成功回调（2026-12-31 用户要求）：手机连上并开始广播音频时触发。
        # 由「手机连接」窗口订阅：收到后自动关闭二维码、回到主界面。
        # 在 WS 事件循环线程调用，订阅方需自行切到 UI 线程。
        self.on_phone_connected = None
        # 2027-01-01：手机连接状态 + 多个订阅者
        # （主界面自动勾选「手机」、手机扫码配对窗口自动关闭都要听）
        self.phone_connected = False
        self._conn_listeners = []

    def add_connected_listener(self, cb):
        if cb and cb not in self._conn_listeners:
            self._conn_listeners.append(cb)

    def remove_connected_listener(self, cb):
        try:
            self._conn_listeners.remove(cb)
        except ValueError:
            pass

    def _notify_connected(self):
        cbs = list(self._conn_listeners)
        if self.on_phone_connected:
            cbs.append(self.on_phone_connected)
        for cb in cbs:
            try:
                cb()
            except Exception as e:
                print(f"[server] connected listener error: {e}", flush=True)

    def start(self):
        self._thread = threading.Thread(target=self._run, name="vt-ws", daemon=True)
        self._thread.start()

    def _run(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._stop_evt.clear()
        try:
            # 2027-01-01 修复：8090 被其它程序占用（如 mic_tcp_sender.py 裸 TCP 服务）时，
            # 旧代码只打印一次「启动失败」就放弃 → 手机扫码连到占用者的裸 TCP，
            # 永远等不到 101 握手，手机端显示「连接已断开」。改为每 3 秒重试绑定，
            # 占用解除后自动恢复监听（无需重启本程序）。
            # websockets>=14: serve() 是同步函数返回可 await 的 Server，需在 running loop 内 await 启动
            async def _serve():
                # 2026-12-31 断连修复：服务端默认 ping_interval=20s + ping_timeout=20s，
                # 手机空闲（后台/锁屏/WiFi 休眠）时若不及时回 pong，服务端约 40s 主动
                # 掐断连接（close_code=1006），表现为「手机电脑频繁断联」。
                # 改为 ping_timeout=None：仍每 20s 发心跳 ping（供依赖服务端心跳保活的
                # 客户端维持连接），但**不再因 pong 超时杀连接**——空闲连接不会被
                # 服务端定时掐断，断连与否由手机端/网络决定（手机重连即恢复）。
                server = websockets.serve(
                    self._handler, "0.0.0.0", self.port,
                    ping_interval=20, ping_timeout=None)
                return await server
            while not self._stop_evt.is_set():
                try:
                    self._server = self._loop.run_until_complete(_serve())
                    break
                except OSError as e:
                    print(f"[server] 启动失败（端口 {self.port} 被占用？3 秒后重试）: {e}", flush=True)
                    self._stop_evt.wait(3)
            if self._stop_evt.is_set():
                return
            print(f"[server] WebSocket 监听 0.0.0.0:{self.port}")
            self._loop.run_forever()
        except Exception as e:
            print(f"[server] 启动失败: {e}")

    async def _handler(self, ws):
        import time
        t0 = time.time()
        n_msg = 0
        n_audio = 0
        got_audio = False
        try:
            async for message in ws:
                try:
                    if isinstance(message, (bytes, bytearray)):
                        n_msg += 1
                        n_audio += 1
                        if not got_audio:
                            got_audio = True
                            # 手机配对成功：连上并开始广播音频 → 通知 UI（自动收起二维码 + 勾选「手机」）
                            self.phone_connected = True
                            self._drop_logged = False
                            src = getattr(self.engine.cfg, "input_source", "mic")
                            print(f"[server] 手机已连上并开始推流（输入源={src}）", flush=True)
                            if src != "phone":
                                print("[server] 注意：当前输入源不是「手机」，手机音频暂不进引擎；"
                                      "已通知界面自动勾选「手机」", flush=True)
                            self._notify_connected()
                        self._on_audio(message)
                    else:
                        n_msg += 1
                        self._on_message(message)
                except Exception as e:
                    print(f"[server] handler error: {e}")
        finally:
            if got_audio:
                self.phone_connected = False
            # 2026-12-31 诊断：断开时打印存活时长/收帧数/关闭码，定位频繁断线根因
            print(f"[server] 连接结束：存活 {time.time() - t0:.2f}s，"
                  f"共收 {n_msg} 条（音频 {n_audio}），close_code={ws.close_code} "
                  f"reason={ws.close_reason!r}", flush=True)

    def _on_audio(self, data):
        """接收 PCM 字节。自动识别 int16/float32。"""
        arr = np.frombuffer(data, dtype=np.uint8)
        if arr.size == 0:
            return
        # 2027-01-01 重复识别修复（"我我再再试试语音输入法"）：手机 App 连上后会持续
        # 广播音频，但只有「手机 / 网络」音源（input_source=="phone"）才应进引擎。
        # input_source=="mic" 时本机麦克风已在采集，旧代码无条件把手机流也 feed 进去，
        # 两路同一句话同时进 ASR/KWS → 每个字被识别两遍（字字重复）。
        if getattr(self.engine.cfg, "input_source", "mic") != "phone":
            # 2027-01-01 诊断：手机在推流但输入源不是「手机」→ 音频被丢弃（以前静默丢弃，难排查）
            if not getattr(self, "_drop_logged", False):
                self._drop_logged = True
                print("[server] 手机音频被丢弃：当前输入源不是「手机」", flush=True)
            return
        # 尝试按 float32 或 int16 解释
        # 手机端约定发送 int16 16k（更常见）；也支持 float32
        if arr.size % 4 == 0:
            f32 = np.frombuffer(data, dtype=np.float32)
            # float32 样本通常 |v|<=1；若全在 [-1,1] 且非零视为 float32
            if f32.size and np.all(np.abs(f32) <= 1.0) and np.any(f32 != 0):
                self.engine.feed_audio(f32.astype(np.float32))
                return
        i16 = np.frombuffer(data, dtype=np.int16)
        if i16.size:
            # 2027-01-01 诊断：打印手机音频 RMS（每 ~2s 一条），确认静音/音量水平
            try:
                f = i16.astype(np.float32) / 32768.0
                rms = float(np.sqrt(np.mean(f.astype(np.float64) ** 2)))
                self._dbg_n = getattr(self, "_dbg_n", 0) + 1
                if self._dbg_n % 16 == 0:
                    print(f"[server] 手机音频 rms={rms:.4f} bytes={i16.size}", flush=True)
            except Exception:
                pass
            self.engine.feed_audio(i16.astype(np.float32) / 32768.0)

    def _on_message(self, text):
        try:
            msg = json.loads(text)
        except Exception:
            return
        t = msg.get("type")
        if t == "start":
            # 走信号转主线程：ws 线程绝不能直接执行 toggle（inject 可能阻塞）
            self.engine.request_listen(True)
        elif t == "stop":
            self.engine.request_listen(False)
        elif t == "space":
            # 手机端「空格」按钮：人为插入一个空格（跨线程走信号）
            self.engine.request_insert_space()

    def stop(self):
        self._stop_evt.set()
        if self._loop:
            if self._server is not None:
                async def _shutdown():
                    await self._server.close()
                    await self._server.wait_closed()
                    self._loop.stop()
                try:
                    asyncio.run_coroutine_threadsafe(_shutdown(), self._loop)
                except Exception:
                    self._loop.call_soon_threadsafe(self._loop.stop)
            else:
                self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread:
            self._thread.join(timeout=2)
            self._thread = None
