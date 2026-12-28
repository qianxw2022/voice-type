# -*- coding: utf-8 -*-
"""环境噪音谱减降噪（纯 numpy，无 scipy 依赖）。

算法参考：qxw-server 自研项目 T5 的 NR_降噪.py（2026-12-14 已实测标定）：
  - compute_profile：STFT 分帧（n_fft=1024, hop=256, hanning），逐频点取所有帧中位数 → 噪音频谱。
  - denoise_spectral：谱门限降噪，gain=clip((mag-thresh)/mag, floor, 1)，时间/频率向平滑，ISTFT 重建。
  - 标定参数：floor 0.30、over_sub 1.0（避免激进谱减产生"音乐噪声"损伤语音；
    实测 T5 录音 CER 曾从 42.9% 恶化到 85.7%，调轻后回到 42.9%）。不要调回 0.06/1.25。

DenoiseStream：流式降噪（引擎里按 40ms/640 样本块喂入）。帧级 weighted overlap-add（WOLA），
输出与输入采样率/位深一致、输出率≈输入率、固定约 n_fft-hop 样本延迟、无爆音。
"""
import numpy as np

N_FFT = 1024
HOP = 256
WIN = np.hanning(N_FFT + 1)[:-1].astype(np.float64)  # hanning（与 NR_降噪.py 一致）
WIN2 = WIN ** 2


# ------------------------------------------------------------------ STFT/ISTFT
def _stft(x, n_fft=N_FFT, hop=HOP):
    win = WIN
    n_frames = 1 + (len(x) - n_fft) // hop
    if n_frames <= 0:
        return None, None, win
    idx = np.arange(n_fft)[None, :] + hop * np.arange(n_frames)[:, None]
    frames = x[idx] * win
    return np.fft.rfft(frames, axis=1), idx, win


def _istft(spec, idx, win, out_len, n_fft=N_FFT):
    """overlap-add 重建（win**2 归一化），与 NR_降噪.py 第 91-101 行一致。"""
    frames = np.fft.irfft(spec, axis=1)
    win2 = win ** 2
    out = np.zeros(out_len)
    norm = np.zeros(out_len)
    for i in range(frames.shape[0]):
        s = idx[i]
        out[s] += frames[i] * win2
        norm[s] += win2
    norm[norm < 1e-8] = 1e-8
    return out / norm


# ------------------------------------------------------------------ 噪音频谱
def compute_profile(x, sr=16000):
    """从纯环境噪音录音计算噪音频谱。

    返回 (noise, n_fft, hop)：noise 长度 n_fft//2+1（逐频点中位数，抗脉冲）。
    输入不足一窗返回 (None, n_fft, hop)。
    """
    x = np.asarray(x, dtype=np.float64)
    n_fft, hop = N_FFT, HOP
    spec, idx, win = _stft(x, n_fft, hop)
    if spec is None:
        return None, n_fft, hop
    mag = np.abs(spec)
    noise = np.median(mag, axis=0)          # 逐频点中位数（抗脉冲）
    return np.maximum(noise, 1e-6), n_fft, hop


def save_profile(path, noise, sr, n_fft=N_FFT, hop=HOP):
    """保存噪音频谱到 .npz。"""
    np.savez(path, noise=np.asarray(noise, dtype=np.float64),
             sr=int(sr), n_fft=int(n_fft), hop=int(hop))


def load_profile(path):
    """读取噪音频谱，返回 (noise, sr, n_fft, hop)；失败返回 None。"""
    try:
        d = np.load(str(path))
        return d["noise"], int(d["sr"]), int(d["n_fft"]), int(d["hop"])
    except Exception:
        return None


# ------------------------------------------------------------------ 谱减降噪
def _smooth_gain(gain, smooth_t=5, smooth_f=3):
    """时间向 + 频率向平滑：gain 只降不升（取相邻 min），防音乐噪声。"""
    if smooth_t > 1:                        # 时间向（沿帧 axis0）
        for _ in range(smooth_t - 1):
            gain[1:] = np.minimum(gain[1:], gain[:-1])
    if smooth_f > 1:                        # 频率向（沿频点 axis1）
        for _ in range(smooth_f - 1):
            gain[:, 1:] = np.minimum(gain[:, 1:], gain[:, :-1])
    return gain


def denoise_spectral(x, sr, noise_profile, over_sub=1.0, floor=0.30,
                     smooth_t=5, smooth_f=3):
    """整段谱门限降噪（离线用；引擎流式用 DenoiseStream）。

    x: float64 [-1,1]；noise_profile: compute_profile 的 noise（长 n_fft//2+1）。
    参数 floor 0.30 / over_sub 1.0 为 2026-12-14 实测标定值。
    """
    x = np.asarray(x, dtype=np.float64)
    n_fft, hop = N_FFT, HOP
    spec, idx, win = _stft(x, n_fft, hop)
    if spec is None or noise_profile is None or len(noise_profile) != spec.shape[1]:
        return x
    mag = np.abs(spec)
    noise = np.maximum(noise_profile, 1e-6)
    thresh = noise[None, :] * over_sub
    gain = np.clip((mag - thresh) / np.maximum(mag, 1e-9), 0.0, 1.0)
    gain = np.maximum(gain, floor)
    gain = _smooth_gain(gain, smooth_t, smooth_f)
    return _istft(spec * gain, idx, win, len(x), n_fft)


# ------------------------------------------------------------------ 流式降噪
class DenoiseStream:
    """流式谱减降噪（帧级 WOLA）。

    process(block) 喂入 40ms/640 样本块（float32 [-1,1]），返回处理后的块
    （float32，长度 ≈ 输入长度；固定约 n_fft-hop 样本延迟，无爆音）。
    未选/未采样时引擎不应调用本类（noise_denoise_enabled 且已采样才用）。
    """

    # 完全重叠 COLA 和（hanning^2, hop=n_fft/4）：完全重叠区每 hop 的 win^2 平移和 = 常数。
    # 归一化用它而非逐点 win^2，避免窗口边缘（win→0）逐点除以极小值放大音乐噪声瞬态。
    COLA = float(np.sum(WIN2)) / HOP   # = 1.5（win^2 和 384 / hop 256）

    def __init__(self, noise_profile, sr=16000, n_fft=N_FFT, hop=HOP,
                 over_sub=1.0, floor=0.30, smooth_t=5, smooth_f=3):
        self.noise_profile = np.asarray(noise_profile, dtype=np.float64)
        self.sr = sr
        self.n_fft = n_fft
        self.hop = hop
        self.win = WIN
        self.over_sub = over_sub
        self.floor = floor
        self.smooth_t = smooth_t
        self.smooth_f = smooth_f
        self._in = np.zeros(0, dtype=np.float32)     # 输入累积
        self._out = np.zeros(0, dtype=np.float64)    # overlap-add 输出累积（已乘合成窗）
        self._norm = np.zeros(0, dtype=np.float64)   # win**2 累积归一化
        # 归一化下限：完全重叠 COLA 的 0.99（边缘 norm 更小时用常数，窗锥形衰减而非爆音）
        self._cola_thresh = self.COLA * 0.99

    def _frame_gain(self, mag):
        """单帧增益：谱门限 + 频点向平滑（时间向由调用方跨帧做）。"""
        noise = np.maximum(self.noise_profile, 1e-6)
        thresh = noise * self.over_sub
        gain = np.clip((mag - thresh) / np.maximum(mag, 1e-9), 0.0, 1.0)
        gain = np.maximum(gain, self.floor)
        # 频率向平滑（单帧 1D，向后取 min）
        if self.smooth_f > 1:
            for _ in range(self.smooth_f - 1):
                gain[1:] = np.minimum(gain[1:], gain[:-1])
        return gain

    def process(self, block):
        x = np.asarray(block, dtype=np.float32).ravel()
        if x.size == 0:
            return np.zeros(0, dtype=np.float32)
        self._in = np.concatenate([self._in, x])
        n_fft, hop = self.n_fft, self.hop
        out = np.zeros(0, dtype=np.float32)
        win = self.win

        while len(self._in) >= n_fft:
            frame = self._in[:n_fft].astype(np.float64) * win
            spec = np.fft.rfft(frame)
            mag = np.abs(spec)
            gain = self._frame_gain(mag)
            # 合成：irfft 后乘合成窗 win；WOLA 累积用 win^2 归一化（完全重叠区精确）
            frame_out = np.fft.irfft(spec * gain, n=n_fft) * win
            if len(self._out) < n_fft:
                pad = n_fft - len(self._out)
                self._out = np.concatenate([self._out, np.zeros(pad)])
                self._norm = np.concatenate([self._norm, np.zeros(pad)])
            self._out[:n_fft] += frame_out
            self._norm[:n_fft] += WIN2
            # 前 hop 已完成 → 归一化输出。用 COLA 常数下限防窗口边缘爆音
            # （首/尾帧未完全重叠时 norm<COLA，窗锥形自然衰减而非逐点除以 ~0）。
            seg = self._out[:hop] / np.maximum(self._norm[:hop], self._cola_thresh)
            out = np.concatenate([out, seg.astype(np.float32)])
            self._out = self._out[hop:]
            self._norm = self._norm[hop:]
            self._in = self._in[hop:]
        return out

    def flush(self):
        """丢弃内部缓冲（切换音源/关闭降噪时调用，避免把旧噪音残留喂出）。"""
        self._in = np.zeros(0, dtype=np.float32)
        self._out = np.zeros(0, dtype=np.float64)
        self._norm = np.zeros(0, dtype=np.float64)
