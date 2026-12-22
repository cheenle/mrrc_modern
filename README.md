# MRRC Modern

**MRRC Modern Web Control Server** — 多机型业余电台远程控制：Python FastAPI 服务端 +
浏览器 UI + 原生 iOS / Android 客户端。（旧文档里的 “MRRC Web Control” 是同一个项目；
`server.py`、SDD 与本站页面均自称 *MRRC Modern*。）

Web-based remote control for Yaesu FT-710/FT-991A and Icom IC-7300/MK2 (hardware-verified), additional Icom/Yaesu profiles, Xiegu G7250/G90, Kenwood TS-590S/TS-450SAT, and Expert Electronics **SunSDR2 DX**. SunSDR2 DX is a native UDP backend: control, spectrum and 48 kHz RX/TX audio all use the network, with no serial port or USB sound card. On MCU 97, the SSB path uses the current vendor boot with the configured sample-rate index, 1210-byte `0x0041` replies (800-byte high-16-bit I/Q plus a 400-byte auxiliary block) and an explicit `0x0032=0` before each key-up to clear latched CW keying. PTT preserves the selected RF Power, and each TX audio session starts with a clean modulator even though the SEC heartbeat pacer is already running. SEC key-up has an independent, cancellable 100 ms confirmation retry; the power meter follows live forward power and only falls back to peak power when the radio quantizes low-power forward readings to zero. Experimental models keep transmit disabled until `MRRC_ALLOW_UNVERIFIED_TX=1`. SunSDR reception also includes FM broadcast (88–108 MHz/WFM), airband (108–137 MHz/AM) and 2 m (144–146 MHz/NFM), with 384 kHz IQ selected for WFM by default (768 kHz remains optional). All clients share Opus audio, waterfall, frequency/mode/filter control, telemetry, safe PTT, memories, recording and FT8.

Three client surfaces talk to the same server over the same authenticated WebSocket protocol:

| Surface | What it is | Where |
| ------- | ---------- | ----- |
| **Browser** | Mobile-first responsive UI (optimized for iPhone/iOS Safari), also the operator surface for every desktop OS | served by `server.py` at `http://<host>:8888` |
| **Android** | Native Kotlin + Jetpack Compose client, signed APK, Android 8.0+ | [download](https://www.vlsc.net/mrrc_modern/downloads/MRRC-Modern-Android.apk) · source `FT710Android/` |
| **iOS** | Native SwiftUI client, iOS 17+, iPhone | source `FT710Mobile/` (no public distribution yet) |

The radio model is selected at server startup via `MRRC_RADIO_MODEL` (`ft710`, `ic7300`, `ic7300mk2`, `ic705`, `ic7610`, `ic7760`, `ftdx10`, `ftdx101d`, `ftdx101mp`, `ftx1`, `ft891`, `ft991a`, `g7250`, `sunsdr2dx`, `flex`). The default is `ft710`.

![FT-710 Web Control Screenshot](IMG_8888.PNG)

## Quick Start

### macOS / Linux

```bash
cd mrrc_modern
pip install -r requirements.txt

# FT-710 (Yaesu CAT, 38400 baud):
# macOS (Enhanced COM Port):
MRRC_RADIO_MODEL=ft710 MRRC_SERIAL_PORT=/dev/cu.usbserial-0121DB3A0 python3 server.py
# Linux:
MRRC_RADIO_MODEL=ft710 MRRC_SERIAL_PORT=/dev/ttyUSB0 python3 server.py

# IC-7300 (Icom CI-V, 115200 8N1, default address 0x94):
# macOS:
MRRC_RADIO_MODEL=ic7300 MRRC_SERIAL_PORT=/dev/cu.usbserial-A1234567 MRRC_BAUD_RATE=115200 python3 server.py
# Linux:
MRRC_RADIO_MODEL=ic7300 MRRC_SERIAL_PORT=/dev/ttyUSB0 MRRC_BAUD_RATE=115200 python3 server.py
```

`MRRC_RADIO_MODEL` defaults to `ft710`, so it may be omitted for the FT-710. For IC-7300/MK2 scope data, set the radio menu to `CI-V USB Port = Unlink from [REMOTE]` and explicitly select `CI-V USB Baud Rate = 115200` (not Auto). Open `http://localhost:8888` in a browser. **Default password: change it immediately** — see [SECURITY_GUIDE.md](SECURITY_GUIDE.md).

### Box-assisted terminal flashing

A box can flash embedded terminals over USB and provision them in the same job:

- `/passport` — ESP32-C3 Passport firmware and Wi-Fi/server NVS.
- `/watch` — ESP32-S3 AMOLED Watch firmware (16 MB/DOUT), Wi-Fi/server settings,
  the box's current public TLS certificate, mic gain, volume and backlight.

Both pages verify the published firmware SHA-256, exclude the radio's own serial
ports, write the merged image at `0x0`, then write and read back NVS before
reporting success.  Passwords never appear in the job log.  Watch settings can
later be edited at `http://<watch-ip>/config`.

### Windows Desktop Installer

Windows 11/12 users can install the desktop package — no Python install
required. The installer runs a user-launched desktop app with an embedded
Python runtime; closing the launcher window stops the server.

**Download v1.29.32 Stable** (105,681,580 bytes, SHA-256
`82dc64e1baa99f407d5712142aa39c1e84113c2d2945cc84d7af4027fea3fd64`):

- Fast mirror: <https://www.vlsc.net/mrrc_modern/downloads/MRRC-Modern-Setup.exe>
- Versioned mirror: <https://www.vlsc.net/mrrc_modern/downloads/MRRC-Modern-v1.29.32-Windows-x64-Setup.exe>
- GitHub repository: <https://github.com/cheenle/mrrc_modern>

After install, edit `%LOCALAPPDATA%\MRRC-Modern\mrrc_modern.env` (Start Menu →
`Edit Configuration`) to set `MRRC_RADIO_MODEL`, the serial port, and web
password, then launch `MRRC Modern` from the Start Menu. Build and
installation details are in [docs/WINDOWS_INSTALLER_GUIDE.md](docs/WINDOWS_INSTALLER_GUIDE.md).

Key Windows package paths:

```text
packaging\windows\build.ps1
dist\windows\MRRC-Modern-Setup.exe
%LOCALAPPDATA%\MRRC-Modern\mrrc_modern.env
```

### macOS Desktop Installer

Apple-silicon Macs (macOS 11+) can install the desktop package — no Python
install required. The app lives in the menu bar (no Dock icon), starts the
server itself, and opens the browser.

**Download v1.29.32 Stable** (102,029,268 bytes, SHA-256
`13773bc7fe9b60f8cc48933e560da6188f74c0662e609b450a523c263a096113`):

- <https://www.vlsc.net/mrrc_modern/downloads/MRRC-Modern-v1.29.32-arm64.dmg>

Two things to know before the first launch (full guide:
[docs/MACOS_INSTALLER_GUIDE.md](docs/MACOS_INSTALLER_GUIDE.md)):

1. **Right-click → Open** the first time. The bundle is ad-hoc signed, so macOS
   offers "cannot verify the developer" once. A "**is damaged and can't be
   opened**" dialog is a *different* and unbypassable condition: it means the
   package predates v1.18.1, whose signature never actually succeeded.
2. **Allow the microphone when asked.** macOS files audio *input* (the radio's
   USB sound card) under the microphone permission class. When it is missing,
   CoreAudio still opens the capture stream and fills it with zeros — control,
   spectrum and PTT all work, RX plays silence, and no error is logged anywhere.
   The grant is bound to the build, so **each upgrade asks once again**.

### Android App (sideload APK)

Native client for Android 8.0+ (`minSdk 26`, Kotlin + Jetpack Compose, Opus via JNI/NDK).
The signed APK lives at a **stable URL that always points at the latest build**; the current
version, byte size and SHA-256 are printed on the
[download page](https://www.vlsc.net/mrrc_modern/zh/) next to the button, so verify against
that rather than trusting a number copied into a document:

- Stable URL: <https://www.vlsc.net/mrrc_modern/downloads/MRRC-Modern-Android.apk>
- Versioned mirror: `…/downloads/MRRC-Modern-v<version>-Android.apk`

Install: allow “install unknown apps” for your browser/file manager, open the APK, then log in
with the same `MRRC_WEB_PASSWORD` (or the listen-only password) you use in the browser — either
straight to the radio's LAN address (`192.168.x.x:8888`) or through Cloud Hub
(`https://<callsign>.mrrc.vlsc.net/`, port 443).

The app covers the same ground as the browser UI: frequency/mode/filter/ATT/PRE, VFO A/B and
split, memory channels (6 slots — `MEM_CHANNEL_COUNT`), NR/NB/AN/COMP/ATU, RF power and gain sliders,
an esp32-watch-style scope panel (adaptive floor/peak trace + newest-on-top 2 dp waterfall rows,
three-point frequency scale, TX meters replace the plot while keying) with click-to-QSY,
an arc S-meter, PWR/ALC/SWR/Id/Vd meters, touch-and-hold PTT with the same
safety interlocks as the web client, server-side recordings, the optional ATR-1000 tuner row,
the Cloud Hub onboarding wizard, and a foreground service so RX audio keeps running in the
background. Two client-side behaviours worth knowing:

- **Spectrum bandwidth tiers** (server AD-025): the settings page offers full / mid / low
  profiles (~151 → ~38 → ~19 kbps). The server only sends the narrower frames to clients that
  declare the capability, so an older client is unaffected byte-for-byte.
- **Backgrounding pauses the spectrum channel only.** `/WSspectrum` runs at ~30 fps in
  1701-byte frames (~51 kB/s ≈ 180 MB/hour), so the app closes it when it goes to the
  background and reopens it on return; RX audio, PTT and control are untouched, and a paused
  spectrum is excluded from the "am I connected" predicate so background RX cannot be torn
  down by its own power-saving.

Building from source needs JDK 17, the Android SDK and the NDK (for the Opus JNI shim):
[FT710Android/BUILD_GUIDE.md](FT710Android/BUILD_GUIDE.md). Development reference (protocol
facts, invariants, release discipline): [FT710Android/CLAUDE.md](FT710Android/CLAUDE.md).

### Radio Box Image (ZTE W103D)

The same server, preinstalled on an Armbian image for a ZTE W103D (Amlogic
S905L3A, 2 GB / 32 GB). Published as a download (~1.25 GB, version listed on the
[download page](https://www.vlsc.net/mrrc_modern/zh/)):

- <https://www.vlsc.net/mrrc_modern/downloads/MRRC-Modern-w103d.img.gz>
  (the version-less alias the download cards use; the current build is
  1.29.31, 1,303,903,859 bytes)
- Raspberry Pi image (rebuilt at 1.29.31 from the same tree):
  <https://www.vlsc.net/mrrc_modern/downloads/MRRC-Modern-rpi64.img.xz>
  (538,532,640 bytes)

Rebuild it locally when you need a version that is not published yet (needs Docker running):

```bash
packaging/box/build-image.sh      # -> dist/w103d/MRRC-Modern-<ver>-w103d.img.gz
```

Flash the result to a USB stick and boot the box from it (`reboot update`); the
eMMC stays untouched until you decide otherwise, so a trial costs nothing. All
fifteen registry radio models are then selectable on the box itself:

```bash
mrrc-radio list                   # verified vs experimental, per model
mrrc-radio use ft710              # probes the serial port, writes the config, restarts
```

The eleven hardware-unverified models connect **receive-only** until you set
`MRRC_ALLOW_UNVERIFIED_TX=1` (AD-019). Cloud Hub onboarding — public
`https://<callsign>.mrrc.vlsc.net/` entry, transmit included — runs from the
settings page.

**Got a box that is already flashed (a seller-prepared / OEM unit)?** Start at
[docs/W103D_USER_GUIDE.md](docs/W103D_USER_GUIDE.md): what is in the box, the factory
passwords, the five-minute acceptance, and troubleshooting.

Operator page (flashing, first boot, Cloud Hub, troubleshooting):
[packaging/box/README.md](packaging/box/README.md). Build manual:
[docs/w103d_pack.md](docs/w103d_pack.md).

### Environment Variables

| Variable | Default | Description |
| ---------- | --------- | ------------- |
| `MRRC_RADIO_MODEL` | `ft710` | Registered backend key, including `g7250` and `sunsdr2dx` |
| `MRRC_SUNSDR_HOST` | *(empty)* | SunSDR2 DX radio IP/hostname; required for the network backend |
| `MRRC_SUNSDR_LOCAL_HOST` | *(empty = auto)* | Optional local UDP bind address for SunSDR2 DX |
| `MRRC_SUNSDR_CONTROL_PORT` / `MRRC_SUNSDR_IQ_PORT` | `50001` / `50002` | SunSDR2 DX UDP ports; normally unchanged |
| `MRRC_SUNSDR_SAMPLE_RATE` | `78125` | SunSDR2 DX IQ rate: legacy `39062`/`78125`/`156250`/`312500`; MCU 97 also `48000`/`96000`/`192000`/`384000`/`768000` |
| `MRRC_SUNSDR_SEC` | off | MCU 97 / ExpertSDR3 2.0 protected control channel. Use `1` with `MRRC_SUNSDR_SAMPLE_RATE=96000` and `MRRC_SUNSDR_IF_OFFSET=0`; runtime tuning shares the SEC-wrapped command path, starts immediately once the channel exists, and fails closed when it does not |
| `MRRC_SUNSDR_IF_OFFSET` | `30500` | Demodulator IF offset in Hz; use `0` for the validated MCU 97 profile |
| `MRRC_G7250_LAN_IP` | *(empty = off)* | Xiegu G7250 LAN IQ address (e.g. `192.168.3.199`); settable in the ☰ → connection dialog (“网口 IQ 地址”) or here. Set it to get the radio's real spectrum: the G7250 has no CI-V `0x27` scope, so its waterfall comes from a UDP IQ stream on port 50001 (the server sends 14-byte tune frames to 50002). Leave it unset and the model runs with the synthetic S-meter waterfall. Firewall must allow inbound **UDP 50001** |
| `MRRC_G7250_CIV_ADDR` | *(empty = probe)* | Pins the G7250's CI-V address. Unset, the backend probes `0xA4` → `0x88` → `0x70` and keeps the one that answers |
| `MRRC_G90_CIV_ADDR` | *(empty = probe)* | Pins the G90's CI-V address. Unset, the backend probes `0x70` (the vendor manual's default) → `0x88` (Hamlib's default) and keeps the one that answers |
| `MRRC_TS450_RTSCTS` | `1` | TS-450SAT hardware flow control. The CAT manual specifies RTS/CTS at 4800 8N2; set `0` when the USB-TTL converter does not wire CTS |
| `MRRC_SCU_LAN` | *(empty = off)* | **Yaesu over the customer's SCU-LAN10** (FTDX101MP/D, FTDX10, FT-710): one switch moves CAT, the spectrum and RX audio onto the unit's UDP 50000-50003, so the box needs neither serial port nor sound card. Transmit stays refused until the unit's TX audio frame is characterised. Needs `_HOST`/`_USER`/`_PASS`; the radio menu must have **CAT RATE 38400**, CAT TIMEOUT 10 ms, CAT RTS ON. Settable in **/settings → SCU-LAN10** (with a handshake-only “test connection”); see [docs/scu_lan.md](docs/scu_lan.md) |
| `MRRC_SCU_LAN_HOST` | *(empty)* | The unit's IPv4 address (the protocol has no IPv6) |
| `MRRC_SCU_LAN_USER` / `MRRC_SCU_LAN_PASS` | *(empty)* | Login set in the unit (factory `defaultuser`/`defaultuser`). A wrong credential is *silent* — the unit answers nothing |
| `MRRC_SCU_LAN_PORT` | `50000` | Base UDP port; the unit listens on `+0..+3` (configurable 49990-50009 on the unit) |
| `IC7300_CIV_ADDR` | `0x94` | IC-7300 CI-V address |
| `IC7300MK2_CIV_ADDR` | `0xB6` | IC-7300MK2 CI-V address |
| `MRRC_SERIAL_PORT` | `/dev/cu.SLAB_USBtoUART` | CAT/CI-V serial port (FT-710 Enhanced COM Port or IC-7300 USB CI-V port) |
| `MRRC_BAUD_RATE` | backend default | Serial baud: FT-710 `38400`; all Icom models `115200`; explicit value overrides the default |
| `MRRC_SERIAL_TIMEOUT` | `1.0` | Per-query serial read timeout in seconds. Bounds how long a non-responding background poll can hold the serial lock and so block a user command such as PTT; normal responses arrive in <50 ms |
| `MRRC_RECORDINGS_DIR` | `<runtime>/recordings` | Where recorded QSO MP3s live (packaged installs: the per-user data dir) |
| `MRRC_CONFIG_FILE` | `<user data dir>/mrrc_modern.env` | The config file the server reads and the setup dialog writes. The launchers set it explicitly; a bare `Server` start resolves it next to `MRRC_MEM_FILE`. Since v1.25.0 a **packaged** start also loads this file into the environment before any constant is computed, so starting the server without its launcher honours the same host/port it would have — previously a bare start bound `:::8888` while the file said `MRRC_WEB_HOST=127.0.0.1`. |
| `MRRC_NO_CONFIG_FILE` | off | Set to `1`/`true`/`yes` to stop that load. It only ever happens for a frozen build or when `MRRC_CONFIG_FILE` names a file explicitly, so source checkouts, systemd and CI are unaffected; real environment variables always win over file values (the loader only fills keys that are missing). |
| `MRRC_RECORDINGS_BITRATE` | `64` | MP3 bitrate for recordings (kbps, 16 kHz mono) |
| `MRRC_RECORDINGS_MAX_SESSION_MIN` | `240` | Stop a forgotten recording after N minutes (0 = unlimited; never deletes files) |
| `MRRC_RECORDINGS_MIN_FREE_MB` | `200` | Refuse a new recording below this much free disk (0 = off; never deletes recordings) |
| `MRRC_LOG_DIR` | `<user data dir>/logs` | Where log files are written. The launchers set it explicitly — a bare start on a packaged install would otherwise have no logs at all |
| `MRRC_ALLOW_UNVERIFIED_TX` | off | Enable transmit on hardware-unverified models (the experimental Icom/Yaesu profiles, Xiegu G7250/G90, SunSDR2 DX). Off = keying refused; releases are never blocked |
| `MRRC_SUPPORT_URL` | `https://www.vlsc.net/mrrc_modern/support/` | Receiver the 🐞 diagnostics flow uploads bundles to (`api/create` + PUT). The hosted endpoint is behind HTTP Basic Auth, so this default is the project's own receiver — point it at your own instance if you self-host |
| `MRRC_CQ_FILE` | `static/audio/cq.wav` | Recording played by the one-touch CQ key (any 16-bit WAV; normalised to 48 kHz mono at startup, 30 s max) |
| `MRRC_WEB_PORT` | `8888` | Web server port |
| `MRRC_WEB_PASSWORD` | `changeme_please_use_strong_password!` | Login password (**must change** — startup logs a loud warning while the default is active) |
| `MRRC_LISTEN_PASSWORD` | *(empty = off)* | Optional listen-only password: logging in with it opens `/listen` — frequency/mode tuning, memory recall, S-meter, waterfall and RX audio only. Transmit and every device setting are refused server-side (WS gate + 4003 on `/WSaudioTX`/`/WSatr1000` + read-only REST). This instance is also public at `https://www.vlsc.net/mrrc_modern/listen` via `deploy_listen_proxy.sh` (IPv6 reverse proxy) |
| `MRRC_WEB_HOST` | `::` | Bind address (IPv6 dual-stack) |
| `MRRC_LOGIN_MAX_ATTEMPTS` | `5` | Login attempts allowed per client IP inside `MRRC_LOGIN_WINDOW_S`. **`0` switches the limit off** (startup logs a one-line warning). Relax it on a box where every client arrives as `127.0.0.1` — behind a plaintext relay that loopback bucket also holds the Cloud Hub tunnel, so fumbles on the local door lock the public entry too |
| `MRRC_LOGIN_WINDOW_S` | `300` | Window for the above (5 minutes) |
| `MRRC_SSL_CERT` | `<user data dir>/certs/fullchain.pem` | TLS certificate used when the server is started with `--ssl-cert`; the desktop launcher bootstraps a self-signed pair on first run |
| `MRRC_SSL_KEY` | `<user data dir>/certs/localhost.key` | Private key matching `MRRC_SSL_CERT` |
| `MRRC_SESSION_METRICS_INTERVAL_S` | `300` | Interval of the `Session metrics:` INFO line (listener/operator concurrency + uplink kbps); `0` disables the line, `GET /api/session_metrics` keeps working |
| `MRRC_SESSION_METRICS_WINDOW_S` | `3600` | Window for the listener-concurrency peak reported alongside it |
| `MRRC_PTT_MAX_TX_SECONDS` | `0` (off) | Safety watchdog: force RX after this many seconds of continuous transmit (guards zombie-but-connected clients; 0 keeps the radio never interrupting an operator's transmission) |
| `MRRC_REMOTE_SESSION_TX_HEARTBEAT_S` | `0` (off) | TX-phase liveness gate: while transmitting, the keying session must keep proving it is alive — a `txhb` beat (the web UI sends one every 500 ms) **or an uplink audio frame from the keying socket itself**; if it goes silent in both senses for this many seconds the server unkeys locally, covering links that die without a TCP close (dropped NAT, Wi-Fi switch). Audio counts because `txhb` shares one socket with 50 frames/s of PCM and is the packet a congested link loses first (2026-11-19). Only clients that send `txhb` are ever gated, and streaming audio never declares that capability; the cloud hub enables this |
| `MRRC_FTDI_LIB_DIR` | *(auto)* | Directory containing FTDI libraries |
| `MRRC_FT4222_CLK_DIV` | `6` | SPI clock divider (1=fastest, 9=slowest). Default CLK_DIV_64 matches wfview |
| `MRRC_SCOPE_PORT` | *(optional)* | Scope serial port (Standard COM Port, for SCU-LAN10 models) |
| `MRRC_SCOPE_BAUD` | `115200` | Scope serial baud rate |
| `MRRC_AUDIO_RX_DEVICE` | *(auto)* | Audio input device (index or name substring, e.g. `"USB Audio"` or `"3"`; Windows package pre-locks `USB Audio`) |
| `MRRC_AUDIO_TX_DEVICE` | *(auto)* | Audio output device (index or name substring) |
| `MRRC_MEM_FILE` | `mem_channels.json` | Memory-channel JSON path; Windows launcher stores this under `%LOCALAPPDATA%` |
| `MRRC_ATR1000_HOST` | *(empty = disabled)* | ATR1000 networked tuner host; empty disables the linkage entirely |
| `MRRC_ATR1000_PORT` | `60001` | ATR1000 tuner WebSocket port |

When the tuner is enabled, transmitting into SWR > 2.0 (measured power ≥ 5 W for 1.5 s)
starts one automatic full tune — the UI shows「ATR: SWR x.x 自动调谐中…」and the result as a toast.
30 s cooldown, and 3 tries per frequency before it gives up until the frequency changes or the SWR
recovers. The resulting relays are stored only when the match improves (≥ 0.02 and ≤ 1.8), so later
visits to that frequency start from the tuned values. **The auto tune never keys the radio** — it
only acts while you are already transmitting. Learning now follows measured power (≥ 3 W) rather than
the server's TX signal, so transmissions from the radio's own PTT or external software are learned too.

All applicable variables also accept legacy `FT710_*` aliases (for example,
`FT710_SERIAL_PORT`); `config.py` reads `MRRC_*` first and falls back automatically.

### CLI Arguments

| Argument | Default | Description |
| ---------- | --------- | ------------- |
| `--port` | `8888` | Web server port |
| `--serial-port` | `/dev/cu.SLAB_USBtoUART` | CAT serial port |
| `--baud` | backend default | CAT/CI-V serial baud rate (FT-710 38400; IC-7300/MK2 115200) |
| `--password` | *(env default)* | Login password |
| `--host` | `::` | Bind address (IPv6 dual-stack) |
| `--ssl-cert` | `certs/fullchain.pem` | SSL certificate file |
| `--ssl-key` | `certs/radio.vlsc.net.key` | SSL private key file |
| `--no-ssl` | *(flag)* | Disable SSL (plain HTTP) |

## Architecture

```
Browser (iPhone / Desktop / Tablet)
  ↕ HTTP + WebSocket (4 channels: control, audio RX, audio TX, spectrum;
                     + optional /WSatr1000 when the ATR1000 tuner is enabled)
MRRC Server (Python FastAPI + Uvicorn)
  └── Pluggable Radio Backend (selected by MRRC_RADIO_MODEL)
      ├── ft710: Serial CAT (USB Enhanced COM Port, 38400 baud)
      │           + FT4222 SPI spectrum (scope_pipe subprocess)
      │           + S-meter fallback
      │           + 44.1 kHz USB audio (resampled to/from 48 kHz)
      └── ic7300 / ic7300mk2: CI-V serial (USB CI-V, 115200 8N1)
                              + CI-V 0x27 spectrum (same serial port)
                              + 48 kHz USB audio (native)
Yaesu FT-710 or Icom IC-7300 Radio
```

### WebSocket Endpoints

| Endpoint | Protocol | Description |
| ---------- | ---------- | ------------- |
| `/WSradio` | JSON text | Control commands, state updates, memory management |
| `/WSaudioRX` | Binary tagged + text | RX audio: 1-byte codec tag (0x00=PCM48, 0x01=Opus48, 0x02=PCM16 16kHz) + payload. A socket opts into PCM16 with `{"type":"audioCaps","profile":"pcm16"}`; undeclared sockets keep the legacy stream byte-for-byte (AD-038) |
| `/WSaudioTX` | Binary tagged + text | TX mic uplink: tagged audio frames (same three tags) + text control (`audioCaps` negotiation, `s:` stop, `m:` settings). PCM16 TX is accepted only when the backend + soxr support it; a conversion failure forces RX (AD-038) |
| `/WSspectrum` | Binary | Spectrum frames: v1=851B (1B ver + 850B wf1), v2=1701B (+850B wf2), ~30fps. Frame size is per-connection tiered — see the *Spectrum bandwidth tiers* row under **Visualizations** |
| `/WSatr1000` | JSON text | Optional ATR1000 tuner state + tune assist (closed with code 4000 when disabled) |
| `/WSterminal` | JSON text + channel-tagged binary | Single-socket client (AD-039): control/RX/TX/spectrum on one WebSocket. Text is the `/WSradio` protocol (plus `spectrumCaps` to subscribe); binary frames are **1 channel byte + the exact legacy body** (`0x00` RX audio, `0x01` TX audio, `0x02` spectrum). Media backpressure on this socket drops frames and keeps the session; the four endpoints above are unchanged |

### Dual-Mode Spectrum

- **FT-710 FT4222 SPI mode**: Reads raw 4096-byte scope frames from the FTDI FT4222 chip via platform FTDI libraries (`libft4222.dylib` / `libft4222.so` / `FT4222.dll`). Provides true 850-point FFT spectrum waterfall.
- **IC-7300 CI-V 0x27 mode**: Enables both scope display (`27 10 01`) and waveform-data output (`27 11 01`), receives 475-bin scope frames on the same CI-V serial port through a bounded 44-segment newest-data queue, scales/upsamples to 850 points, and feeds the same waterfall. Center metadata uses center/half-span; Fixed and SCROLL modes use lower/upper edges. The WebSocket loop runs at 30 Hz and sends real data only when a new complete frame arrives.
- **S-meter fallback**: Generates a synthetic multi-peak spectrum from CAT S-meter readings — still provides real-time band activity visualization when hardware scope data is unavailable.

### Audio Pipeline

Opus runs at 48 kHz end-to-end on the default path. The backend-specific USB audio rate is handled just before capture/after playback. Since AD-038 a socket may negotiate **PCM16** (`{"type":"audioCaps","profile":"pcm16"}` → tag `0x02`, 16 kHz Int16 mono, 641 B/20 ms, 256 kbps per direction): RX shares one soxr LQ 48→16 conversion per tick for all PCM16 listeners (no Opus encode when they are the only listeners), and TX carries its input rate explicitly to the backend's device-rate bridge. Everything below describes the unchanged legacy default.

**RX Audio:**

```
Radio USB Audio → PyAudio capture (per-backend rate)
  → Resample if needed (FT-710: 44.1k→48k; IC-7300: already 48k)
    → Opus encode (64kbps) → /WSaudioRX tagged frames
      → Browser WASM OpusDecoder → AudioWorklet 'rx-player'
        (jitter buffer: 220ms prebuffer, 90ms recovery) → Speakers
```

**TX Audio:**

```
Microphone → getUserMedia (48kHz) → ScriptProcessor (512buf, ~10.7ms)
  → Float32→Int16 → Opus Worker encode (48kHz, 960-sample frames, 64kbps CBR)
    → /WSaudioTX tagged frames (1B tag 0x01 + Opus packet)
      → Server TxOpusDecoder (48kHz) → Int16 PCM (960 samples/20ms)
        → Resample if needed (FT-710: 48k→44.1k; IC-7300: pass-through)
          → _tx_queue (jitter buffer: 60ms pre-buffer, 400ms hard cap)
            → PyAudio playback (per-backend rate, mono) → Radio USB Audio Input
```

FT-710: the TX chain resamples from Opus 48kHz to the radio's native 44.1kHz USB audio rate using linear interpolation at an exact 160:147 ratio — frame boundaries stay phase-continuous so no periodic clicks.

IC-7300: the radio's USB audio is already 48kHz, so no resampling is required. Startup and stream-open logs show the selected device's PortAudio host API, advertised default rate, actual opened rate, and channel count; a healthy IC RX/TX path reports `actual=48000Hz`.

**TX audio stability (v1.2):**

- **Jitter buffer**: Pre-buffers 60ms before first DAC write to absorb WebSocket jitter; hard cap at 400ms with oldest-first drop bounds latency under Wi-Fi stalls. Every dropped frame is counted as `queue_drops` in the PTT-release session log so a slow Windows output path cannot hide behind otherwise healthy decode/write counters.
- **Graceful PTT release**: On PTT off, queued audio is written to the device buffer and `Pa_StopStream` blocks until the DAC finishes playing — word-endings survive before RF drops (TX_DRAIN=50ms).
- **`start_tx` is awaited** (not background): avoids a race where the drain loop queues mic frames before the PortAudio stream opens and `start_tx` clears the queue, which would cause SSB zero-power (no modulation).
- **Dual write-lock**: `_tx_write_lock` serializes the periodic drain-loop and the graceful stop so only one thread writes the PortAudio stream at a time (PortAudio blocking I/O is not thread-safe per stream).
- **Single-owner TX**: Only one `/WSaudioTX` client reaches the radio. The PTT-ing client claims ownership; a same-session replacement socket takes over a half-open page-reload socket, while a different session cannot steal merely by connecting.

Opus falls back to Int16 PCM when libopus is unavailable (server or browser).
Windows packages search `opus.dll`, `_internal\opus.dll`, and
`vendor\opus\windows\bin\x64\opus.dll`.

## Project Structure

```
mrrc_modern/
├── server.py                    # FastAPI app: lifespan, auth, 4 WebSockets (+optional /WSatr1000), REST, CLI
├── config.py                    # Protocol-neutral constants + shared UI helpers
├── env_store.py                 # The one writer of the config/env file (lock + atomic replace, keeps
│                                #   comments, collapses a duplicated key so a save is always readable)
├── radio_state.py               # RadioState dataclass with dirty-field change tracking
├── poll_scheduler.py            # Backend-agnostic adaptive background polling
├── session_metrics.py           # Session concurrency + uplink metering (pure logic, stdlib only)
├── audio_handler.py             # PyAudio capture/playback + Opus encode + per-backend device detection
├── opus_rx.py                   # libopus ctypes wrapper (RxOpusEncoder + TxOpusDecoder)
├── audio_profile.py             # Per-socket PCM16 audio profile: caps parse/replies + 0x02 tag (AD-038)
├── audio_resample.py            # 44.1↔48 kHz legacy SRC + streaming soxr LQ bridges / PCM16 framing (AD-038)
├── recorder.py                  # Server-side QSO recorder (MP3)
├── cq_player.py                 # One-touch CQ playback: WAV normalisation + grant/abort state
├── scope_handler.py             # Spectrum container: real FFT + S-meter Gaussian fallback
├── spectrum_profile.py          # Spectrum wire-frame tiers (AD-025: full / mid / low)
├── atr1000_client.py            # ATR-1000 tuner WebSocket client (asyncio-native)
├── atr1000_tuner.py             # ATR-1000 LC-learning store (tuned relays per frequency)
├── cloud_hub.py                 # Cloud Hub onboarding, driven from inside the app
├── upgrade_core.py              # Update-channel core (manifest + patch handling)
├── support_bundle.py            # Diagnostics bundle: collect → redact → summarise → package
├── support_answers.py           # Answer cards for the support chain's second half
├── support_board.py             # Field-driven-engineering loop board (public kanban + operator decisions)
├── launcher_log.py              # Launcher-side startup tee
├── launcher_net.py              # Ask the running server which URL the browser should get
├── net_tls.py                   # Outbound TLS trust for the packaged app
├── net_wifi.py                  # NetworkManager adapter for the box's STA side (scan / join / address)
├── ssl_bootstrap.py             # Self-signed TLS bootstrap for the desktop launcher
├── pi_web_proxy.py              # HTTP Basic Auth reverse proxy for pi-web
├── ft710_power.py               # FT-710 power control straight over the serial port (no server needed)
├── power_restart_via_ws.py      # Power-cycle the FT-710 through the running server
├── cat_controller.py            # Compatibility shim — moved to backends/ft710/cat_controller.py
├── scope_pipe.py                # Compatibility shim — moved to backends/ft710/scope_pipe.py
├── scope_frame.py               # Compatibility shim — moved to backends/ft710/scope_frame.py
├── scope_libraries.py           # Compatibility shim — moved to backends/ft710/scope_libraries.py
├── requirements.txt             # fastapi, uvicorn, pyserial, websockets, pyaudio, numpy
├── start.sh / stop.sh           # Start / stop the server in the background
├── _diag_*.py _probe_*.py       # One-off bench scripts (CI-V / FT4222 / audio probes); never imported by the server
├── backends/                    # Pluggable radio backends
│   ├── __init__.py              # create_backend() + model/connection registry (18 models)
│   ├── base.py                  # RadioBackend ABC + capabilities + audio/scope hooks
│   ├── ft710/                   # Yaesu FT-710: CAT, FT4222 SPI scope, 44.1 kHz
│   ├── ic7300/                  # Shared Icom CI-V core + IC-7300 / MK2 / 705 / 7610 / 7760 profiles
│   ├── yaesu/                   # Yaesu ASCII-CAT family: FTDX10 / 101D / 101MP / FTX-1F / FT-891 / FT-991A
│   │   └── scu_lan/             # SCU-LAN10 network transport (CAT/scope/audio over UDP, MRRC_SCU_LAN=1)
│   ├── xiegu/                   # Xiegu G7250 (LAN IQ) + G90 (serial only, 0x26 data mode): shared CI-V core
│   ├── kenwood/                 # Kenwood ASCII-CAT family: TS-590S (USB) + TS-450SAT (4800 8N2 RTS/CTS)
│   └── sunsdr/                  # SunSDR2 DX: native UDP control/IQ + 48 kHz DSP audio
├── static/                      # Browser UI (plain ES modules + PWA, no build step)
│   ├── index.html               # Main SPA shell (mobile-first responsive)
│   ├── listen.html / listen.js  # Listen-only UI (MRRC_LISTEN_PASSWORD)
│   ├── setup.html               # 首次上线引导 (/setup)
│   ├── settings.html            # 盒子设置页 (/settings)
│   ├── box_api.js               # /setup 与 /settings 共用的客户端
│   ├── support.html             # 🐞 diagnostics + support flow
│   ├── ft710.css                # Dark amber theme, iPhone safe-area support
│   ├── ft710_main.js            # WebSocket client (4 channels), state, audio, spectrum
│   ├── ft710_ui.js              # All UI rendering: waterfall, S-meter, meters, controls
│   ├── rx_worklet_processor.js  # AudioWorklet RX playback with jitter buffer
│   ├── tx_capture_worklet.js    # AudioWorklet mic capture
│   ├── tx_opus_worker.js        # Web Worker Opus encoder for TX
│   ├── manifest.json / sw.js    # PWA manifest + service worker (offline cache)
│   ├── audio/cq.wav             # Default one-touch CQ recording
│   └── modules/                 # ptt_manager.js, settings_manager.js, opus_codec.js,
│                                # opus_wasm.js, atr1000.js, cloud_hub.js
├── windows/ macos/ linux/       # Per-OS launchers (first run, config file, TLS bootstrap)
├── packaging/                   # Release pipelines
│   ├── windows/                 # PyInstaller ×3 + Inno Setup → MRRC-Setup.exe
│   ├── macos/                   # .app bundle
│   ├── box/ rpi/                # W103D / Raspberry Pi images (Docker + pi-gen)
│   ├── pyinstaller/             # Shared PyInstaller specs
│   └── patch/                   # Hot-fix channel payloads
├── website/                     # Source of the public site (downloads, answer pages, guide)
├── FT710Android/                # Native Android client (Kotlin + Compose) — BUILD_GUIDE.md, CLAUDE.md
├── FT710Mobile/                 # Native iOS client (SwiftUI, iOS 17+) — docs/, CLAUDE.md
├── dev_tools/                   # Dev-only scripts: bench, bundle inspection, support autopilot
├── SDD/                         # Software Design Description (15-chapter TeamSD docs)
├── docs/                        # Additional documentation
├── tests/                       # Unit tests — tests/README.md is the authority on scope and totals
├── lib/                         # FTDI FT4222 / D2XX libraries
├── mem_channels.json            # Persistent memory channels (default path; the launchers relocate it)
└── logs/ build/ dist/ certs/    # Runtime + build outputs — not tracked in git
```

## Features

### Radio Control

Exact controls depend on the selected backend (`MRRC_RADIO_MODEL`).

| Feature | Implementation |
| --------- | --------------- |
| Frequency | 8-digit display, ±1k/±5k tuning, step cycling 10Hz–25kHz |
| Mode | Cycle button; modal picker. FT-710: LSB→USB→CW→AM→FM→RTTY→DATA. IC-7300: mode set appropriate to Icom UI modes |
| Band | Cycle button through supported amateur bands (e.g., 160m→6m; IC-7300 may include 70 MHz where region permits) |
| VFO | A/B toggle, A=B copy, Split toggle (FT-710 only for direct VFO-B select) |
| Filter | Cycle through curated filter widths (FT-710: voice/narrow CAT indices; IC-7300: FIL1–FIL3) |
| ATT / PRE | FT-710: OFF→6dB→12dB→18dB / OFF→AMP1→AMP2. IC-7300: ATT on/off |
| PTT | Touch-and-hold TX, release RX; PTT watchdog; dead-man switch; graceful audio drain before RF drop |
| CQ | One-touch CQ call: the **server** keys the radio, plays the packaged CQ recording once and unkeys (`cqState` broadcast; abort with a second press, initiator disconnect or any external unkey) |
| TUNE | Antenna tuner activation (FT-710 external/ATU; IC-7300 internal ATU) |
| Wake Lock | ☀ toggle: screen stays on during operation (Wake Lock API + video/audio fallback for iOS) |
| Fullscreen | ⛶ toggle: hides browser chrome for a dedicated control surface |
| NR / NB / AN | Independent toggle switches (AN not available on IC-7300) |
| Compressor / ATU | Toggle switches |
| RF Power | Slider |
| AF Gain | Slider |
| Mic Gain | Slider |
| NR / NB Level | Individual sliders |

### Visualizations

| Feature | Implementation |
| --------- | --------------- |
| FFT Spectrum | 33px real-time amplitude-vs-frequency polyline, cyan (#06b6d4), EMA-smoothed (α=0.30, 2× boost), horizontal + vertical grid |
| Waterfall | 850-point real-time spectrum, 120-row history, 6 colormaps (Jet/Hot/Cold/Thermal/Night/Gray) |
| Spectrum bandwidth tiers | Spectrum data is sent per-connection at one of three profiles — `full` / `mid` / `low` ≈ 151 / 38 / 19 kbps — chosen in the client's settings. The server only applies a narrower profile to a client that declares the capability, so a client which never declares one receives byte-identical frames to before (SDD AD-025) |
| Frequency scale | Auto-scaled labels below waterfall + vertical grid lines on FFT plot |
| S-Meter | Canvas horizontal bar, S1–S9+60 gradient, dBm digital readout |
| Multi-meter | Up to 5 real-time horizontal bar meters: PWR (W), ALC, SWR, Id (A), Vd (V). IC-7300 does not report Id/Vd |

### Audio

| Feature | Implementation |
| --------- | --------------- |
| RX Audio | PyAudio capture → Opus 64kbps → AudioWorklet playback |
| TX Audio | Browser mic (48kHz) → Opus 64kbps CBR → server TxOpusDecoder → resample when required (FT-710: 48→44.1k; IC-7300: pass-through 48k) → PyAudio playback. Jitter buffer (60ms pre-buffer / 400ms cap) + graceful PTT drain |
| Codec | Tagged frames: Opus (64kbps CBR TX, 64kbps RX) with Int16 PCM48 fallback; negotiated sockets use PCM16 (`0x02`, 16 kHz Int16 mono — AD-038) |
| Bandwidth | Opus ~64kbps (12× smaller than 768kbps PCM48); PCM16 = 256kbps per direction (641 B/20 ms) — measure Wi-Fi/uplink headroom on public paths |

### Yaesu SCU-LAN10 (network wiring, AD-035)

If the customer already owns a Yaesu **SCU-LAN10**, the box needs no serial port and no sound card:
`MRRC_SCU_LAN=1` plus the unit's address and login moves CAT, the spectrum and RX audio onto its
UDP 50000-50003. That is the only way the FTDX101MP/D, FTDX10 and FT-710 expose a real waterfall to
us — their USB port carries CAT and audio only, and the LAN unit owns that port.

- The box is a **client**: outbound only, no port forwarding, no inbound rule, IPv4 only.
- Session is **exclusive** — starting Yaesu's own FT-Control takes it over, and the box re-handshakes when it comes back.
- **Transmit is refused** in this mode until the unit's 668-byte TX audio frame is characterised: keying would put a silent carrier on air. Release is never gated.
- Byte budget is ~1.4 Mbit/s inbound (spectrum 822 kbit/s + audio 542 kbit/s), so a wired box is the recommended wiring.

Operator guide (接线、抄参数、卡片在哪、排障): [docs/SCU_LAN10_USER_GUIDE.md](docs/SCU_LAN10_USER_GUIDE.md); field/engineering reference: [docs/scu_lan.md](docs/scu_lan.md).

### Remote Access Roles

| Feature | Implementation |
| --------- | --------------- |
| Operator | Full control, authenticated with `MRRC_WEB_PASSWORD` — every control in the tables above |
| Listen-only | A **second, independent password** (`MRRC_LISTEN_PASSWORD`, empty = off) logs into `/listen`: frequency and mode tuning, memory recall, S-meter, waterfall and RX audio with browser-side volume. Enforced **server-side**, not by hiding buttons: the `/WSradio` role gate passes only `ping`/`get`/`memLoadAll`/`memRecall` and `set` on `freq`/`vfo_a_freq`/`vfo_b_freq`/`mode`, `/WSaudioTX` and `/WSatr1000` close with 4003, and non-GET `/api/*` returns 403 (except logout). Setting both passwords to the same value grants full control. `deploy_listen_proxy.sh` publishes it on a public host (idempotent nginx block, direct IPv6 reverse proxy) |

### Antenna Bench (NanoVNA-H, AD-030)

Rules out the antenna itself instead of inferring it from reflected power. A NanoVNA-H on the box's USB
shows up at `/Nano` (logged in with the normal password; listen-only and SDR sessions are refused).

| Feature | Implementation |
| --------- | --------------- |
| Hardware | NanoVNA-H / H4 (`0483:5740` ChibiOS CDC-ACM → `/dev/ttyACM0`), found by `MRRC_NANO_PORT` → `by-id` → `/dev/ttyACM*`, and never the radio's CAT port |
| Speed | 401 points across 1–54 MHz in **1.0–1.3 s** (binary `scan_bin` frame, 4.8 KB); 101 points in 0.32 s |
| Traces | SWR vs frequency (log axis), Smith chart, `\|Z\|`, `R+jX`; resonance plateaus marked, an isolated 1.00 flagged red as a reading glitch rather than a match |
| Data | Raw complex S11 only (everything else is derived), saved as JSON with atomic writes; overlays for dry/wet comparison; CSV and Touchstone `s1p` export |
| Safety | Refused while the radio transmits (the VNA sees the antenna), one operation at a time, device sweep restored after every scan, `tcxo`/destructive commands kept out of the page |
| Field use | One click configures the device **itself** for standalone work: 1–54 MHz / 401 points, a single S11 SWR trace (1.0 per division), grid values, marker mid-span — then writes SAVE slot 4, so on the antenna you power up and `RECALL 4`. Trace format and sweep live outside `config`, so only `save`/`recall` survives a power cycle |
| Baseline | `docs/nano/field-baseline.json` is a captured known-good state; *Compare with baseline* lists every drift (sweep, trace, marker, measurement settings) |
| Knobs | `MRRC_NANO` (on/off), `MRRC_NANO_PORT`, `MRRC_NANO_DIR`, `MRRC_NANO_ALLOW_FLASH` (web firmware upgrade, off by default) |
| Manual | [`docs/nano_vna.md`](docs/nano_vna.md) — calibration steps, field preset, baseline, the three ways into DFU, troubleshooting |

### SDR Receiver (box only, AD-029)

A public web receiver on the box, completely separate from radio control: its own password, its own
cookie, its own page. Nothing about the radio (frequency, mode, PTT) is visible from it, and it keeps
running while you transmit.

| Feature | Implementation |
| --------- | --------------- |
| Hardware | SDRplay **RSP1** on the box (`1df7:2500`), through the vendor Hardware API 3.15 — the ARM64 build that ships inside `Hardware API Linux`. SDRconnect is **not** an option: SDRplay confirmed the original RSP1 is unsupported there (measured: `valid_devices` = `"IQ File"` only) |
| Range | 10 kHz – 2 GHz, one 2.4 MHz window at a time (tunable to 4.8 MHz), 1 Hz resolution |
| Sharing | Anyone may retune the centre; a **30 s hold** makes the last tuner's choice stick, and everyone keeps their own demod offset. Listeners on the same `(offset, mode, bandwidth)` **share one demodulator** — ten people on 7.074 USB cost one |
| Demodulation | AM / USB / LSB / CW / NFM / WFM, native two-stage channelizer (`sdr_dsp.c`, 0.086–0.151 core per channel measured on the W103D) |
| Audio | 32 kbps Opus, played through the same `rx_worklet_processor.js` as the radio |
| Capacity | 50 listeners / 8 demodulators by default; spectrum drops 1024 → 512 bins past 12 listeners |
| Knobs | `MRRC_SDR` (on/off), `MRRC_SDR_PASSWORD`, `MRRC_SDR_MAX_CLIENTS`, `MRRC_SDR_MAX_CHANNELS`, `MRRC_SDR_SAMPLE_RATE`, `MRRC_SDR_GAIN_DB`, `MRRC_SDR_LNA` |

Install prerequisites on the box (the image does this): `blacklist msi2500/msi001` (the kernel DVB
driver otherwise claims the dongle and its SDR path is broken — tuning pinned at 15 MHz, samples ~all
zero), the `66-sdrplay.rules` udev rule, and `sdrplay.service`. Operator manual:
[`docs/sdr_receiver.md`](docs/sdr_receiver.md).

### Native Clients

The browser is not the only surface — two native clients speak the same protocol and are bound by the
same server-side rules (a listen-only login is refused identically on all three):

| Client | Stack | Covers | Notes |
| --------- | ------- | -------- | ------- |
| **Android** — `FT710Android/` | Kotlin + Jetpack Compose, `minSdk 26` (Android 8.0+), Opus via JNI/NDK | Frequency / mode / filter / ATT / PRE, VFO A/B + split, memory channels, the DSP toggles, RF power and gain sliders, esp32-watch-style scope panel (adaptive trace + newest-on-top waterfall, TX panel while keying) with tap-to-QSY, arc S-meter, PWR/ALC/SWR/Id/Vd meters, hold-to-talk PTT, server-side recordings, the ATR-1000 row, Cloud Hub onboarding | Runs a foreground service so RX audio survives backgrounding. Since `/WSspectrum` costs ~180 MB/hour at 30 fps, the app **closes the spectrum channel when it goes to the background** and reopens it on return — RX audio, PTT and control are untouched, and a paused spectrum is deliberately excluded from the “am I connected” predicate so background RX can never be torn down by its own power saving |
| **iOS** — `FT710Mobile/` | SwiftUI, iOS 17+, iPhone | Same control set over the same four channels | No public distribution yet; build from source — [docs/IOS_BUILD_GUIDE.md](docs/IOS_BUILD_GUIDE.md) |

Both reach the server either directly on the LAN (`http://<host>:8888`) or through Cloud Hub, and both
authenticate with `MRRC_WEB_PASSWORD` (or the listen-only password, with the same refusals).

### Support & Diagnostics

The menu's **🐞 Report a problem** entry builds a **redacted diagnostics bundle** on the server and can
upload it to this project's own receiver (or save it locally when the machine is offline):

| Feature | Implementation |
| --------- | --------------- |
| Bundle contents | Log tails (bounded, line-aligned), an allow-list-redacted config snapshot, environment/radio/audio state (device table with host API, real rates), browser-side context, and `diagnostics/summary.txt` with auto-triage conclusions |
| Never included | Passwords, private keys, tokens, recordings, memory channels and ATR learning data — the allow-list drops everything else and every collected text passes a secret-value filter (the hit count is published in `manifest.json`) |
| Server-side logs | `MRRC_LOG_DIR` holds a rotating `server.log` (2 MB × 2) plus a launcher tee of the startup window; packaged installs finally keep logs |
| Report loop | `dev_tools/support_autopilot.py` polls the receiver, analyses each bundle with a read-only agent (repo as cwd, incident history consulted) and publishes answer cards to the [answers page](https://www.vlsc.net/mrrc_modern/answers/) — drafts by default, and "needs more info" never publishes |
| Board decisions | Classified cards are scheduled / rejected / returned-to-backlog by the operator on the authenticated [operations page](https://www.vlsc.net/mrrc_modern/support/board/) (same Support credentials as the receiver; the `X-MRRC-Decision` header doubles as the CSRF gate). Decisions queue durably on the receiver, the Mac applies them once a minute (`support_autopilot --sync-decisions` cron) as the sole state authority, and acknowledges a decision only after the public board page **and** the private state mirror have published (a failed publish leaves a durable marker that forces a republish) |
| Update check | `GET /api/update/check` compares the running version with the generated `latest.json` (size/SHA-256 come from the artifacts themselves); download and install follow in the next slice |

## Polling Strategy

5-tier background polling at 38400 baud (~296 bytes/sec total):

| Tier | Rate | Commands | Fields |
| ------ | ------ | ---------- | -------- |
| 1 | 100ms | `FA;` `MD0;` `SM0;` | VFO freq, mode, S-meter |
| 2A | 500ms (TX only) | `RM4;` `RM5;` `RM6;` | ALC, Power, SWR (zeroed on RX transition) |
| 2B | 500ms | `TX;` | PTT status (also triggers TX-meter zero-reset on TX→RX transition) |
| 3 | 2s | `SH0;` `AG;` `PC;` `PA0;` `RA0;` `NB0;` `NR0;` `BC;` `AC;` `PS;` | Filter, gains, preamp, att, NR, NB, AN, tuner, power |
| 4 | 5s | `RM7;` `RM8;` `PR;` | Drain current, voltage, compressor |

User set commands call `skip_next_poll()` for the affected field, and poll loops re-check that
skip AFTER each in-flight query response — a response that was already on the wire when the
command arrived is discarded as stale instead of snapping the UI back to the old value.
Filter width sets are additionally verified by an `SH0;` read-back ~150 ms after `SH00<NN>;`
(logged as `Filter read-back: index=N (requested M)`).

## WebSocket Protocol

All WebSocket endpoints authenticate with the session token resolved in this order: `Authorization: Bearer <token>` (native clients), the `mrrc_auth` cookie (set at login; the browser attaches it to the same-origin handshake automatically), then the deprecated `?token=` query param (still honoured for already-installed native builds, logged once per process — it puts a 30-day credential into access logs, browser history and Referer).

### `/WSradio` (JSON text) — auth via `mrrc_auth` cookie / `Authorization: Bearer`

**Server → Client:**

| Message | Description |
| --------- | ------------- |
| `{"type":"fullState","data":{...},"bands":[...],"modes":[...]}` | Initial full state |
| `{"type":"stateUpdate","fields":{...},"dirty":[...]}` | Partial changed-fields update |
| `{"type":"value","field":"freq","value":7050000}` | Single value reply |
| `{"type":"memChannels","channels":[...]}` | Memory channels sync |
| `{"type":"cqState","cq":{"state":"calling",...}}` | One-touch CQ snapshot (`idle`/`calling`/`complete`/`aborted`), on change + at 1 Hz while calling |
| `{"type":"pong"}` | PING response |

**Client → Server:**

| Message | Example |
| --------- | --------- |
| `{"type":"set","field":"freq","value":14200000}` | Set VFO-A frequency |
| `{"type":"set","field":"mode","value":"USB"}` | Set mode |
| `{"type":"set","field":"ptt","value":true}` | PTT on/off |
| `{"type":"set","field":"cq","value":true}` | One-touch CQ call: `true` starts a call, `false` aborts it |
| `{"type":"set","field":"filter","value":5}` | Set filter width index |
| `{"type":"set","field":"nr","value":true}` | Toggle NR |
| `{"type":"get","field":"fullState"}` | Request full state |
| `{"type":"memSave","channels":[...]}` | Save memories |

## REST API

| Endpoint | Method | Description |
| ---------- | -------- | ------------- |
| `/api/status` | GET | Full radio state JSON (44+ fields) |
| `/api/mem_channels` | GET | Memory channels |
| `/api/mem_channels` | POST | Save memory channels `{"channels":[...]}` |
| `/api/auth/login` | POST | Login `{"password":"..."}` → sets cookie (rate-limited) |
| `/api/auth/logout` | POST | Logout → clears cookie |
| `/api/auth/check` | GET | Check auth status |
| `/api/health` | GET | Health check with uptime, radio connection status |
| `/api/session_metrics` | GET | Measured listener/operator concurrency, peak (lifetime + window), uplink bytes/kbps — counts only, no identifiers (AD-023) |

## Security

- **Login rate limiting**: Max 5 attempts per 5 minutes per IP
- **Strong password enforcement**: Warnings for weak passwords
- **Auth tokens**: Per-session WebSocket authentication
- **HTTPS/SSL**: Supported via Let's Encrypt or custom certs
- **Health monitoring**: `/api/health` endpoint for uptime and connection status

## Safety

- **PTT dead-man switch**: Touch-and-hold to TX, immediate release on touch-end
- **Triple TX0 verify**: 3× CAT `TX;` query after release at 200ms intervals
- **Server-side forced RX**: When last WebSocket client disconnects during TX, server sends `TX0;`
- **Browser unload beacon**: `beforeunload` + `pagehide` events force `TX0;` on tab close
- **TX audio stop**: Audio stream stopped before RF on PTT release
- **One-touch CQ**: the only automated TX source — one carrier per call, mic frames dropped while it runs, PTT/TUNE refused, and the call dies with its initiating client; the CQ asset missing/corrupt disables the key with a startup warning instead of failing silently

## Tests

```bash
cd mrrc_modern
.venv/bin/python -m unittest discover -s tests -v
```

The suite is `unittest` (pytest is not a declared dependency). Case and module counts are not
restated here — **`tests/README.md` is the authority**; this line once claimed "633 tests across 31
modules" and stayed wrong long after the suite had outgrown it several times over. Quoting a total
here only re-arms the same trap.

The native Android client carries its own JVM unit suite, run with Gradle rather than unittest and
therefore kept out of the totals above:

```bash
cd FT710Android && ./gradlew testDebugUnitTest testReleaseUnitTest
```

The CI-V tests prove documented frame construction/parsing, command order, and asynchronous state behavior without hardware; USB driver enumeration, radio ACK timing, real scope cadence, RF/tuner/power behavior, and RX/TX audio quality still require the physical-radio checklist in [`IC-7300_硬件验收清单.md`](IC-7300_硬件验收清单.md).

## Requirements

- **Python 3.10+** (uses `from __future__ import annotations` for forward references)
- Core: `fastapi`, `uvicorn[standard]`, `pyserial`, `websockets`, `pyaudio`, `numpy`
- **libopus** (optional, for compressed audio): `brew install opus` (macOS) or `apt install libopus0` (Linux)
- **Radio** connected via USB
  - FT-710: Enhanced COM Port for CAT (38400 baud) + optional FT4222 for real scope + 44.1kHz USB audio
  - IC-7300: USB CI-V port (115200 8N1, default address 0x94) + 48kHz USB audio; no FTDI libraries required
- **For real FT4222 scope data (FT-710 only)**:
  - `libft4222.dylib` from wfview app bundle in `lib/`
  - `libftd2xx.dylib` in `lib/`
  - `ftd2xx.cfg` installed to `/usr/local/lib/` with `DetachKernelDriver=1`
- **Browser**: Safari 15+ (iOS), Chrome, Firefox (WebSocket + Web Audio + Canvas)
- **Android client** (optional): Android 8.0+ (`minSdk 26`). Building it from source needs JDK 17, the Android SDK and the NDK for the Opus JNI shim — [FT710Android/BUILD_GUIDE.md](FT710Android/BUILD_GUIDE.md)

## Documentation

| Document | Description |
| ---------- | ------------- |
| [SECURITY_GUIDE.md](SECURITY_GUIDE.md) | Security configuration, password policies, rate limiting |
| [QUICKSTART.md](QUICKSTART.md) | Step-by-step setup guide |
| [DEPENDENCIES.md](DEPENDENCIES.md) | Cross-platform dependency and driver guide |
| [docs/WINDOWS_INSTALLER_GUIDE.md](docs/WINDOWS_INSTALLER_GUIDE.md) | Windows desktop installer, FTDI DLLs, FT4222 packaging |
| [docs/MACOS_INSTALLER_GUIDE.md](docs/MACOS_INSTALLER_GUIDE.md) | macOS install/use guide: Gatekeeper dialogs, microphone permission, data locations, update & uninstall, troubleshooting |
| [docs/G7250_USER_GUIDE.md](docs/G7250_USER_GUIDE.md) | 协谷 G7250 接入说明：USB(CI-V) 与网口(IQ) 两条线、真频谱怎么开、发射门禁与首次上车检查清单 |
| [docs/G90_USER_GUIDE.md](docs/G90_USER_GUIDE.md) | 协谷 G90 接入说明：CAT 在哪个口、必须 data 模式（USB-D/LSB-D）、外接声卡、发射门禁与首次上车检查清单 |
| [docs/SUNSDR2DX_USER_GUIDE.md](docs/SUNSDR2DX_USER_GUIDE.md) | SunSDR2 DX 网络连接、四档 IQ、48 kHz 收发、诊断与发射门禁 |
| [docs/OPERATION_GUIDE.md](docs/OPERATION_GUIDE.md) | 操作指南：界面每个按钮/功能的编号图解与说明（button-by-button Web UI guide, Chinese; also published as `guide.html`） |
| [FIXES_SUMMARY.md](FIXES_SUMMARY.md) | Detailed fix documentation (v2.0.0 + TX analysis) |
| [FINAL_VERIFICATION.md](FINAL_VERIFICATION.md) | Verification report |
| [EXECUTIVE_SUMMARY.md](EXECUTIVE_SUMMARY.md) | Executive summary (中文) |
| [COMPLETION_REPORT.md](COMPLETION_REPORT.md) | Completion report (中文) |
| [docs/TX_LINK_ANALYSIS.md](docs/TX_LINK_ANALYSIS.md) | TX audio chain deep analysis |
| [docs/IOS_APP_SUMMARY.md](docs/IOS_APP_SUMMARY.md) | iOS App current status summary (2026-07-20) |
| [docs/IOS_APP_ANALYSIS.md](docs/IOS_APP_ANALYSIS.md) | iOS App deep analysis (P0–P2 issues) |
| [docs/IOS_APP_FIX_GUIDE.md](docs/IOS_APP_FIX_GUIDE.md) | iOS App fix roadmap |
| [docs/IOS_BUILD_GUIDE.md](docs/IOS_BUILD_GUIDE.md) | iOS build guide (real device) |
| [docs/IOS_FIXES_PROGRESS.md](docs/IOS_FIXES_PROGRESS.md) | iOS fix verification log |
| [docs/IOS_OPUS_INTEGRATION.md](docs/IOS_OPUS_INTEGRATION.md) | iOS Opus status & TX enablement |
| [docs/IOS_TESTING_GUIDE.md](docs/IOS_TESTING_GUIDE.md) | iOS testing guide |
| [docs/superpowers/specs/2026-08-16-ft710-android-app-design.md](docs/superpowers/specs/2026-08-16-ft710-android-app-design.md) | FT710 Android App 设计 |
| [docs/superpowers/specs/2026-12-18-android-scope-watch-layout-design.md](docs/superpowers/specs/2026-12-18-android-scope-watch-layout-design.md) | Android 频谱/瀑布对齐 esp32-watch 布局（v1.1.37） |
| [FT710Android/docs/scope-watch-layout.md](FT710Android/docs/scope-watch-layout.md) · [mockup v1.1.37](FT710Android/docs/ui-mockup-v1.1.37.svg) | Android 当前 scope 面板说明与设计图（`FT710Android/docs/README.md` 为索引） |
| [FT710Android/CLAUDE.md](FT710Android/CLAUDE.md) | Android 客户端开发参考 |
| [FT710Android/BUILD_GUIDE.md](FT710Android/BUILD_GUIDE.md) | Android 构建指南 |
| [tests/README.md](tests/README.md) | Authoritative test-suite scope, totals and per-module breakdown |
| [FT710Mobile/README.md](FT710Mobile/README.md) | iOS client (SwiftUI) — features, build and status |
| [packaging/box/README.md](packaging/box/README.md) | W103D / Raspberry Pi image build: first boot, provisioning, eMMC install |
| [SDD/](SDD/) | Software Design Description (15 chapters) |
| [FT-710_CAT_Knowledge_Base.md](FT-710_CAT_Knowledge_Base.md) | CAT command reference |

## Backend Selection

Set `MRRC_RADIO_MODEL` before starting the server:

All fourteen entries below are registered in `backends/__init__.py`; that registry — not this table — is what the connection dialog and `/api/setup` validate against.

| Model | Value | CAT bus | Spectrum source | USB audio | Status |
| ------- | ------- | --------- | ----------------- | ----------- | -------- |
| Yaesu FT-710 | `ft710` (default) | Yaesu CAT at `MRRC_SERIAL_PORT`, 38400 | FT4222 SPI, else S-meter fallback | 44.1 kHz | hardware-verified |
| Icom IC-7300 | `ic7300` | CI-V 115200 8N1, addr `0x94` | CI-V `0x27` frames, else S-meter fallback | 48 kHz | hardware-verified |
| Icom IC-7300MK2 | `ic7300mk2` | CI-V 115200 8N1, addr `0xB6` | CI-V `0x27` frames, else S-meter fallback | 48 kHz | hardware-verified |
| Icom IC-705 | `ic705` | CI-V 115200 8N1, addr `0xA4` | CI-V `0x27` frames, else S-meter fallback | 48 kHz | experimental |
| Icom IC-7610 | `ic7610` | CI-V 115200 8N1, addr `0x98` | CI-V `0x27` frames, else S-meter fallback | 48 kHz | experimental |
| Icom IC-7760 | `ic7760` | CI-V 115200 8N1, addr `0xB2` | CI-V `0x27` frames, else S-meter fallback | 48 kHz | experimental |
| Yaesu FTDX10 | `ftdx10` | Yaesu ASCII CAT, 38400 (or the SCU-LAN10 tunnel) | S-meter fallback; **real sweep** when `MRRC_SCU_LAN=1` | 44.1 kHz (from the unit when networked) | experimental |
| Yaesu FTDX101D | `ftdx101d` | Yaesu ASCII CAT, 38400 (or the SCU-LAN10 tunnel) | S-meter fallback; **real sweep** when `MRRC_SCU_LAN=1` | 44.1 kHz (from the unit when networked) | experimental |
| Yaesu FTDX101MP | `ftdx101mp` | Yaesu ASCII CAT, 38400 (or the SCU-LAN10 tunnel) | S-meter fallback; **real sweep** when `MRRC_SCU_LAN=1` | 44.1 kHz (from the unit when networked) | experimental |
| Yaesu FTX-1F | `ftx1` | Yaesu ASCII CAT, 38400 | S-meter fallback (no scope protocol) | 44.1 kHz | experimental |
| Yaesu FT-891 | `ft891` | Yaesu ASCII CAT, 38400 | S-meter fallback (no scope protocol) | **none** — USB is CAT-only | experimental |
| Yaesu FT-991A | `ft991a` | Yaesu ASCII CAT, backend default | S-meter fallback (no scope protocol) | 44.1 kHz | hardware-verified |
| Xiegu G7250 | `g7250` | Icom CI-V, 115200 8N1, address auto-probed (`0xA4`/`0x88`/`0x70`) | LAN IQ stream (UDP 50001, ±24 kHz) when `MRRC_G7250_LAN_IP` is set, else S-meter fallback | 48 kHz (built-in USB sound card) | experimental |
| Xiegu G90 | `g90` | Icom CI-V, **19200 8N1 fixed**, address auto-probed (`0x70`/`0x88`/`0xA4`, all attested); attenuator is a switch (`11 01/00`), mode sets go through `26` because USB-D/LSB-D is a data flag; **no power meter** (`15 11` returns 255/000 per the vendor manual) | none — S-meter fallback (no CI-V `0x27`) | **none** — USB is CAT only; an external interface into the ACC port is required | experimental |
| Expert Electronics SunSDR2 DX | `sunsdr2dx` | Native UDP 50001 | LAN IQ, four spans up to ±156.25 kHz | **none** — 48 kHz network DSP audio | experimental |
| Kenwood TS-590S | `ts590` | Kenwood ASCII CAT, 115200 8N1 over the radio's USB (menu 62; 4800 pairs with 2 stop bits); `SM0`, mode read `SF0`, filters `SH`/`FW`, ATU `AC100`/`AC110`/`AC111` | none — S-meter fallback (no scope output) | 48 kHz built-in USB sound card (`USB AUDIO CODEC`; **menu 63 must be USB** for TX audio) | experimental |
| Kenwood TS-450SAT | `ts450` | Kenwood ASCII CAT, **4800 8N2 + RTS/CTS** on the 6-pin CAT port (`MRRC_TS450_RTSCTS=0` if CTS is not wired); `SM`, mode read via `IF;`, filters via `FL` codes; no `PS`, no ATU over CAT | none — S-meter fallback (no scope output) | **none** — external USB sound card required | experimental |

**experimental** means the model has not completed hardware acceptance: transmit is refused until `MRRC_ALLOW_UNVERIFIED_TX=1`, and unproven meter calibration is listed in `unverified_meters`. FT-891 needs an external audio interface and has no internal ATU. SunSDR2 DX has no serial/USB-audio setup, no internal ATU and no reverse-power telemetry, so it never invents SWR.

CI-V addresses are configurable only for the two verified Icom models: `IC7300_CIV_ADDR` (default `0x94`) and `IC7300MK2_CIV_ADDR` (default `0xB6`); the IC-705/IC-7610/IC-7760 addresses are profile constants. The G7250's address is not published by Xiegu, so it is **discovered** at connect time; `MRRC_G7250_CIV_ADDR` overrides the probe. The G90 answers on `0x70` (measured units), `0x88` (Hamlib's default) or `0xA4` (the vendor extended manual's own preamble), so it is discovered too; `MRRC_G90_CIV_ADDR` pins it. The backend selects each model's CI-V Transceive item independently of the configurable address — the G7250 records none, so that step is skipped rather than guessed. The three Yaesu hybrid models also accept a **network wiring**: with `MRRC_SCU_LAN=1` the box talks to the customer's SCU-LAN10 over UDP instead of a serial port, which is the only way those radios expose a real spectrum to us (the alternative is a hand-built ACC/SPI adapter). The radio keeps its own profile, CAT command set and PTT rules — only the transport changes — and transmit stays refused until the unit's TX audio frame is characterised. Setup and troubleshooting: [docs/scu_lan.md](docs/scu_lan.md). Legacy `FT710_*` configuration aliases remain accepted, but new deployments should use `MRRC_*`.

## SDD Documentation

See [`SDD/`](SDD/) for the complete Software Design Description (15 chapters, IBM TeamSD v2.3.2 aligned):

- Executive summary, business direction, project definition
- System context, NFRs, use cases, subject area model
- Architecture decisions (10 ADs), architecture overview
- Service model, component model, operational model
- Feasibility assessment, version history, PTT safety architecture

## License

Personal / hobby project. FT-710 is a trademark of Yaesu Musen Co., Ltd. IC-7300 is a trademark of Icom Inc.
