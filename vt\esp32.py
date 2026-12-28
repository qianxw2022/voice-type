# -*- coding: utf-8 -*-
"""ESP32 无线麦克风采集（阶段 D：电脑端主动连接 ESP32 热点 TCP 推流）。

ESP32-S3 固件 W1 = WiFi AP(HearingAid-Mic) + TCP server 192.168.4.1:8080，
持续推送 16kHz/16bit/单声道 PCM（实测 8.00s/128000 样本 = 精确 16000Hz）。

与 audio.MicCapture 接口对齐（start/stop/set_active/on_audio），供 engine 按
cfg.input_source == "esp32" 创建。持续推流进 engine._audio_loop 状态机：
空闲走唤醒词(KWS/ASR)，听写走 ASR，停顿自动结束 —— 免手持无线听写。

断开自动重连（ESP32 重启/信号波动），stop 时 shutdown 打断阻塞 read。
"""
import socket
import threading
import time

import numpy as np

from .config import Config


class Esp32Capture:
    """常驻 ESP32 采集（TCP client 出站连接）。

    on_audio(audio: np.float32) 每块回调（16kHz 单声道 [-1,1]）。
    用 set_active() 控制是否喂入：False 时仍收流但丢弃（与 MicCapture 语义一致）。
    """

    def __init__(self, cfg: Config, on_audio):
        self.cfg = cfg
        self.on_audio = on_audio
        self._lock = threading.Lock()
        self._running = False
        self._active = False
        self._thread = None
        self._sock = None
        self._connected = False   # 当前是否处于已连接状态（供 UI 状态轮询）

    def is_connected(self):
        """返回当前是否已连接 ESP32（成功 connect 后置 True，断开/异常置 False）。"""
        with self._lock:
            return self._connected

    def start(self):
        """启动采集线程（常驻，断线自动重连）。"""
        self._running = True
        self._thread = threading.Thread(target=self._run, name="vt-esp32", daemon=True)
        self._thread.start()

    def set_active(self, active: bool):
        """采集开关：False 时仍连接收流但丢弃（省不了资源，用于控制路由）。"""
        self._active = active

    def _run(self):
        while self._running:
            sock = None
            try:
                sock = socket.create_connection(
                    (self.cfg.esp32_host, self.cfg.esp32_port), timeout=3
                )
                sock.settimeout(0.4)  # 读超时=暂无数据，继续等（保持重连检测灵敏）
                with self._lock:
                    self._sock = sock
                    self._connected = True
                print(f"[esp32] 已连接 {self.cfg.esp32_host}:{self.cfg.esp32_port}")
                self._read_loop(sock)
            except socket.timeout:
                # connect 超时（ESP32 未开机/热点未连）：静默重连
                pass
            except Exception as e:
                print(f"[esp32] 连接/读流异常: {e}")
            finally:
                if sock is not None:
                    try:
                        sock.close()
                    except Exception:
                        pass
                with self._lock:
                    self._sock = None
                    self._connected = False
                if self._running:
                    time.sleep(1.2)  # 重连间隔

    def _read_loop(self, sock):
        while self._running:
            try:
                data = sock.recv(8192)
            except socket.timeout:
                continue  # 暂无数据
            except OSError:
                break  # stop 时 shutdown 打断，或连接异常：退出读循环
            if not data:
                break  # 对方关闭
            if not self._active:
                continue  # 未激活：丢弃
            arr = np.frombuffer(data, dtype=np.int16)
            if arr.size == 0:
                continue
            try:
                self.on_audio(arr.astype(np.float32) / 32768.0)
            except Exception as e:
                print(f"[esp32] on_audio error: {e}")

    def stop(self):
        self._running = False
        self._active = False
        with self._lock:
            if self._sock is not None:
                try:
                    self._sock.shutdown(socket.SHUT_RDWR)
                    self._sock.close()
                except Exception:
                    pass
                self._sock = None
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
