# VoiceType (VT) — Offline Voice Input for Windows

> Turn speech into text, **entirely on your PC**. No cloud, no account, no audio ever leaves your machine.
>
> Built on [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) streaming ASR (Python + PySide6).

VoiceType is a desktop voice input method for Windows. Hold a hotkey and speak — your words are
recognized **locally** and typed into whatever window has focus, as if you were typing. No keyboard
needed.

Unlike cloud voice input (Gboard, built-in dictation, etc.), VoiceType never sends your audio
anywhere. The speech models live on your disk, recognition happens on your CPU, and your words
never leave your computer. It works offline, on a plane, behind a firewall.

---

## ✨ Highlights

- **100% offline streaming recognition** — sherpa-onnx zipformer, words appear as you speak
- **Multiple input sources** — your PC microphone, a **phone used as a wireless mic** (WebSocket),
  or an **ESP32 wireless mic**
- **Global hotkeys (hold-to-talk)** — F2 / F3 / F4 registered at once; if one clashes with another
  app, use another key instantly, no need to reopen settings
- **Automatic punctuation** — commas, periods, question marks added for you
- **Voiceprint speaker verification**, **homophone correction**, **semantic commands**
- **Cross-machine voice injection** — speak on one PC and have the text land in a remote
  machine's input box (great for RDP / remote desktop)
- **Real-time subtitle preview** floating window
- **Bilingual UI (Chinese / English)** — tick *English interface* in Settings → Other (follows the
  Windows display language by default; restart to apply)

---

## 🔒 Why "fully offline" matters

Your voice is private. There is no server to trust, no audio to upload, no transcript stored in the
cloud, and no telemetry. This makes VoiceType a good fit for:

- People who care about privacy and don't want speech sent to a cloud service
- Users in restricted networks, air-gapped machines, or regions with unreliable internet
- Anyone who wants dictation that never waits on a network round-trip

---

## ⬇️ Install

1. Download the latest `vt-setup-*.exe` from **Releases**.
2. Run it and follow the installer.

> **Rust-kernel edition:** the prebuilt installer assets (`vt-setup-v*.exe`) are built from the
> "REST half-refactor" project: the Python UI (PySide6) talks over local REST
> (`127.0.0.1:17890`) to a native Rust kernel (`vt_kernel.exe`) that handles audio capture, ASR,
> wake word, punctuation and text injection. The installer bundles all speech models (fully
> offline after install). The source in this repository is the pure-Python implementation
> (same UI and features, no Rust kernel required).

> **Unsigned build note:** this build is currently **not code-signed**. Windows SmartScreen may show
> *"Windows protected your PC"*. Click **More info → Run anyway** to proceed. (A code-signing
> certificate is planned once donations allow.)

---

## 🚀 Quick start

1. Launch VoiceType. A small floating mic capsule appears.
2. **Hold `F3`** (or `F2` / `F4`) and speak. Release to stop — the recognized text is typed into
   your focused window.
3. Open **Settings** to change hotkeys, recognition model, input source, and more.

Settings → hotkeys accepts several keys at once (comma/space separated), e.g. `F2,F3,F4`.

---

## 🌐 Languages & models

| Model | Description |
|---|---|
| Chinese · Fast (14M, 2023) | Quick, lightweight Chinese recognition |
| Chinese · Accurate (2025) | Higher-accuracy Chinese streaming model |
| Chinese-English bilingual (2026 streaming) | Mixed Chinese + English input |
| English | English streaming model (see roadmap below) |

Models are downloaded on first use (a small setup package downloads them on demand), or can be
bundled for offline install.

---

## 🧩 Cross-machine voice injection (RDP-friendly)

VoiceType's audio-source abstraction treats a remote mic as a **network microphone**. You can feed
16 kHz mono PCM into its TCP/WebSocket port and it recognizes it as if it were a local mic — then
injects the text into the **remote** machine's focused window, bypassing RDP's unreliable
clipboard/keyboard forwarding entirely.

```
[PC A] you speak ──audio (LAN/ZeroTier)──► [PC B] VoiceType: recognize → inject locally
```

Speak once, and text appears in the remote window — no mic needed on PC B.

---

## 💛 Donate

VoiceType is free and open source, made by an independent developer. If it saves you time and you'd
like to support its continued development, please consider a small donation:

**PayPal:** [paypal.me/qian564](https://paypal.me/qian564)

**USDT (TRC20):** *(address coming soon — set up a wallet if you prefer crypto)*

Every contribution — however small — directly supports maintenance, new languages, and a
code-signing certificate so Windows stops warning about unsigned builds. Thank you!

---

## 🔐 Privacy

See **[PRIVACY.md](PRIVACY.md)**. In short:

- Speech recognition is **100% local**. Audio and recognized text **never leave your device**.
- No accounts, no cloud processing, **no telemetry / analytics**.
- Only local settings and logs are stored on your machine (in `%APPDATA%\VoiceType\`).

---

## 🛠️ Build from source

```powershell
# install deps
pip install -r requirements.txt
# run from source
python main.py
# build installer (PyInstaller + Inno Setup)
./build.ps1
```

---

## 📄 License

MIT (to be confirmed / see LICENSE file).
