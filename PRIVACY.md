# Privacy Policy — VoiceType (VT)

**Effective date:** 2026-12-28

VoiceType is an **offline** voice input application for Windows. This policy explains what data the
application handles and where it goes.

---

## TL;DR

- **Speech recognition is 100% local.** Audio and recognized text **never leave your device**.
- **No accounts. No cloud processing. No telemetry. No analytics. No ads.**
- Only local settings and logs are written to your machine.

---

## 1. Audio / Speech

When you hold a hotkey and speak, your microphone audio is captured and recognized **on your own
computer** using locally installed models (sherpa-onnx). Your audio is **never uploaded, streamed to,
or processed by any server** — ours or anyone else's.

VoiceType has **no network dependency** for recognition. If you use a phone or ESP32 as a remote
microphone, audio is transmitted over **your local network (LAN / ZeroTier / WebSocket)** only to
your own VoiceType instance; it still never reaches the internet.

## 2. Recognized text

Recognized text is injected directly into the application window you are focused on. It is **not
transmitted anywhere** by VoiceType. (It only goes to the app you're typing into, as if you had
typed it yourself.)

## 3. Data stored locally

VoiceType stores only the following on your machine (in `%APPDATA%\VoiceType\` or the installation
data folder):

- **Settings** (`vt_config.json`) — your preferences (hotkeys, model choice, mic gain, etc.)
- **Voiceprint data** (`vt_speaker.json`) — only if you enable speaker verification
- **Homophone whitelist** (`vt_whitelist.json`) — only if you add custom words
- **Logs** (`logs\`) — diagnostics, useful for bug reports

None of this is transmitted anywhere.

## 4. Microphone permission

VoiceType requires microphone access to function. On Windows you can grant/revoke mic access at
**Settings → Privacy → Microphone**. Recognition simply won't work if access is denied.

## 5. Updates

VoiceType can check for updates by downloading a small `version.json` and (if you choose to update)
the installer from the project's release location. This is the **only** network request VoiceType
makes, and it is optional. It does **not** send any of your data; it only fetches the latest
version information and installer.

## 6. Third-party components

VoiceType uses the following open-source libraries, each with its own license:

- [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) — offline speech recognition
- [PySide6 / Qt](https://www.qt.io/) — GUI framework
- [keyboard](https://github.com/boppreh/keyboard) — global hotkeys
- [sounddevice](https://python-sounddevice.readthedocs.io/) — audio capture

All run locally. None of them transmit your data.

## 7. Children

This application is not directed at children and does not knowingly collect any data from anyone.

## 8. Changes

If this policy changes, the new version will be posted here with an updated effective date.

---

**Contact:** via the GitHub repository's Issues page.
