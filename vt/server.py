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
        self.port = cfg.ws_port

    def start(self):
        self._thread = threading.Thread(target=self._run, name="vt-ws", daemon=True)
        self._thread.start()

    def _run(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            # websockets>=14: serve() 是同步函数返回可 await 的 Server，需在 running loop 内 await 启动
            async def _serve():
                server = websockets.serve(self._handler, "0.0.0.0", self.port)
                return await server
            self._server = self._loop.run_until_complete(_serve())
            print(f"[server] WebSocket 监听 0.0.0.0:{self.port}")
            self._loop.run_forever()
        except Exception as e:
            print(f"[server] 启动失败: {e}")

    async def _handler(self, ws):
        async for message in ws:
            try:
                if isinstance(message, (bytes, bytearray)):
                    self._on_audio(message)
                else:
                    self._on_message(message)
            except Exception as e:
                print(f"[server] handler error: {e}")

    def _on_audio(self, data):
        """接收 PCM 字节。自动识别 int16/float32。"""
        arr = np.frombuffer(data, dtype=np.uint8)
        if arr.size == 0:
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
