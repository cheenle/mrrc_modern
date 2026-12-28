# MRRC Modern / `mrrc_modern` SDD — Software Design Description

> Remote radio control, media, receive sharing and field-appliance design record
> IBM Team Solution Design (TeamSD) v2.3.2 aligned documentation set

## Purpose

This SDD is the canonical design record for the `mrrc_modern` codebase: a Python FastAPI service connecting browsers, native clients and embedded terminals to serial and network radios through pluggable backends. It records requirements, architecture, decisions, service/component boundaries, operational behavior, verification status, known gaps and evolution history.

Runtime facts are derived from the current `server.py`, `backends/*`, audio/state/polling/scope modules, `ft8/`, SDR/Nano/box operations modules and `static/`. Dated design documents under `docs/superpowers/` are not treated as implemented merely because they exist; Chapter 8 and the issue list distinguish **accepted**, **implemented**, **field-exercised** and **whole-model verified**.

## Document Index

| # | Chapter | ART Code | File |
| --- | --- | --- | --- |
| 1 | Executive Summary | - | [01-executive-summary.md](01-executive-summary.md) |
| 2 | Business Direction | BUS 411 | [02-business-direction.md](02-business-direction.md) |
| 3 | Project Definition | ENG 343 | [03-project-definition.md](03-project-definition.md) |
| 4 | System Context | APP 011 | [04-system-context.md](04-system-context.md) |
| 5 | Non-Functional Requirements | ART 0507 | [05-non-functional-requirements.md](05-non-functional-requirements.md) |
| 6 | Use Case Model | ART 0508 | [06-use-case-model.md](06-use-case-model.md) |
| 7 | Subject Area Model | APP 408 | [07-subject-area-model.md](07-subject-area-model.md) |
| 8 | Architecture Decisions | ART 0513 | [08-architecture-decisions.md](08-architecture-decisions.md) |
| 9 | Architecture Overview | ART 0512 | [09-architecture-overview.md](09-architecture-overview.md) |
| 10 | Service Model | ART 0582 | [10-service-model.md](10-service-model.md) |
| 11 | Component Model | ART 0515 | [11-component-model.md](11-component-model.md) |
| 12 | Operational Model | ART 0522 | [12-operational-model.md](12-operational-model.md) |
| 13 | Feasibility Assessment | ART 0530 | [13-feasibility-assessment.md](13-feasibility-assessment.md) |
| 14 | Version History | - | [14-version-history.md](14-version-history.md) |
| 15 | PTT Safety Architecture | ART 0535 | [15-ptt-safety-architecture.md](15-ptt-safety-architecture.md) |

## Related Design Records

| Record | Authority |
| --- | --- |
| [MRRC Cloud Hub SDD](../../mrrc_hub/SDD/README.md) | Public remote access: tunnel/gateway/registry/tickets/leases/certificates/portal/OTA/audit |
| [Fleet Hub design review](../../mrrc_hub/docs/2026-09-30-fleet-hub-design-review.md) | Code-evidence review of the instance-side remote-access boundary |
| `docs/superpowers/specs/` | Dated feature designs; implementation status must be checked against code and this SDD |
| `docs/legacy/sdd/original-sdd/` | Legacy predecessor architecture |

**Boundary:** radio control/media, public SDR/Nano/box operations and instance-side safety are owned here. Cloud access/registry/lease internals are owned by `mrrc_hub/SDD/`. Hub IDs use the `-H` infix to avoid collisions.

## Quick Facts

| Attribute | Value |
| --- | --- |
| Document ID | SDD-MRRC-MODERN-2026-001 |
| SDD Version | V3.53 |
| Baseline Date | 2026-12-28 |
| Status | V3.53 fixes the 2026-12-28 IC-705 field feedback: CI-V mode bytes corrected to hex (DV 0x17, IC-7610 PSK 0x12/0x13), per-model `ui_modes` puts WFM/DV into the IC-705 web mode cycle, the Bluetooth remote gains 2 m/70 cm band edges and a 500 MHz tuning cap (UV keys step instead of snapping to 60 MHz / 0.03 MHz) plus the Xiaomi 2717:32b8 key layout (▲▼ tune, ◀▶ band, menu mode), and the image ships uhid/hidp preload plus docs/s905x2_boxes.md for S905X2 boxes. The rest of this row is the prior record: V3.52 adds the RTL-SDR receive-only radio backend (AD-047: `backends/rtlsdr/`, transport "usb", shared `sdr_dsp` channelizer, `librtlsdr0` + udev + DVB blacklist, `libsdr_dsp.so` built outside the `MRRC_SDR` gate). The rest of this row is the prior record: V3.51 is the full desktop + box-image catch-up release: Windows/macOS installers rebuilt at v1.29.32 with every box-line change through 1.29.31 · FP117 (P2P direct link AD-046, IC-7610 DTR/RTS release, IC-705 field fixes, SunSDR2 DX TX/RX/WDSP updates, Kenwood TS-590S/TS-450SAT, G90, SWR SCAN/CW decoder, ATR-1000 rewrite, audio-device loss recovery), and both W103D and Raspberry Pi images rebuilt at 1.29.31. The rest of this row is the prior record: V3.50 delivers P2P direct link (AD-046): box agent p2p_nat.py/p2p_agent.py (UPnP IGD + public IPv6 discovery, per-instance LE certificate CSR/install, /api/p2p, MRRC_P2P_STATIC_IPV4 ipv4_static candidate, MRRC_P2P=0 off) and Linux box dual-stack :: bind; WS token subprotocol mrrc-token.<token>; web p2p_transport.js and Android/iOS discovery with instant relay fallback. Field-verified on ba4eg (IPv6, 5 WS direct) and bg2hco (ipv4_static). Box delivery is 1.29.31 · FP117 (source 8,896,183 B / SHA-256 69bd031b…; hotfix 241,391 B / SHA-256 291b5288…, requires 1.29.30). Android release is 1.1.47 (versionCode 50, phone + car). The rest of this row is the prior record: V3.47 fixes the IC-7610 “transmits as soon as connected” field report: the full CI-V connect trace contains no TX command, but pyserial asserts DTR/RTS on every serial open (SerialBase starts True and posix/win32 push both lines) and an Icom whose menu USB SEND=RTS (or USB Keying=DTR/RTS) keys the transmitter off the line alone. A new stdlib serial_lines.release_modem_lines() drives both lines low immediately after every serial open (Icom/Yaesu/Kenwood controllers, first-run probes; RTS left to the kernel under rtscts), with 12 new tests across 7 modules (4948 / 221). The rest of this row is the prior V3.46 record: V3.46 fixes the IC-705 field report: CivController gains NB/NR level read-back (0-10 / 1-15, plus 2 s polling and initial sync, capability-gated so the G90 is not queried), the AGC-T slider is hidden behind a new has_agc_threshold capability (Flex-only; server refuses cleanly instead of raising AttributeError), and the FT8 switch no longer fails a completed transition: set_filter_width uses the cached mode instead of an extra 0x04 query, 3-byte [mode, data, filter] replies parse the filter from the last byte, FT8 always ensures the engine is running, and broadcast failures no longer turn a switched mode into 500 mode_switch_failed. The web toast and the FT8 page start button now surface reason/detail. Tests 4936 / 220 modules (+25 unittest). The rest of this row is the prior V3.45 record: V3.45 fixes SunSDR RX/WDSP on W103D: first-use NR/AN initialization moves off the event loop, and the post-demod processor now actually processes audio. Two regressions went red before the fix; 267 related tests plus 3 subtests pass, including real libwdsp. The field's +13 dB RX gain is independently confirmed to clip heavily and should be reduced. The same revision adds 88–108 MHz WFM, 108–137 MHz AM airband and 144–146 MHz NFM, with 384 kHz IQ by default for WFM (768 kHz remains optional). The SunSDR SPAN selector now uses its real 48–768 kHz table, and rejected changes no longer update the UI. High-rate AM/FM audio filtering now runs after 48 kHz resampling, with a zero-IF fast path; W103D WFM benchmark fell from 14.05 to 4.22 ms per block. V3.44 corrects the SunSDR MCU 97 voice-TX wire format: current `cell` sessions use 1210-byte `0x0041` replies containing 800 bytes of high-16-bit int16 I/Q plus a 400-byte zero auxiliary block. The previous 24-bit-packed stream and bare 810-byte direct variant measured 0 W in the MRRC session; the corrected production path produced 7.07 W peak with zero drops/underruns. The listener confirmed normal CQ voice; whole-model verification remains open, and the TX gate is unchanged. Box delivery is 1.29.29 · FP115. V3.43 validates the SunSDR MCU 97 CQ chain on the radio: SEC PTT now retries through an independent, cancellable 100 ms timer instead of waiting for the 500 ms keepalive tick, and the main power meter uses live forward power with a peak fallback only when low-power forward readings quantize to zero. Real CQ produced PTT confirmation at 103 ms, first audio at 108 ms and 1468 transmitted packets with no drops or underruns; four red-first regressions bring the SunSDR lane to 246 tests plus 3 subtests. High-SWR/over-nominal peak observations and subjective audio remain unaccepted, and the TX gate is unchanged. The same revision also accepts both `start;` and the current TCI `ready;` hello terminator with bounded reads; the real client read 64 hello keys, and 11 TCI tests pass. V3.42 corrects the ExpertSDR3 2.0.2 evidence chain and makes native SunSDR MCU 97 runtime tuning reuse `_send_runtime_cmd()` for immediate SEC-wrapped `0x0005 + 0x000F` frames. The former 10-second plaintext branch is gone; a missing channel fails closed without local state mutation, while legacy firmware keeps its original three-command path. Three regressions were red before the fix and green afterward, with 242 SunSDR tests plus 3 subtests passing; no new radio or RF acceptance is claimed. V3.41 fixes three SunSDR MCU 97 TX details: PTT preserves the operator's RF Power instead of forcing `0xFF`, SEC boot propagates the configured sample-rate index while retaining the template duplex bit, and TX audio-session idempotence is separate from the resident heartbeat pacer so the first over resets its queue and modulator. The regressions are offline and byte/state-level; no new RF acceptance is claimed. V3.40 adds the Kenwood ASCII-CAT family (AD-045): `ts590` (TS-590S, USB virtual COM 115200 8N1 + built-in USB sound card) and `ts450` (TS-450SAT, 6-pin CAT 4800 8N2 + RTS/CTS, external sound card) in a new `backends/kenwood/` package — a shared `KenwoodCatController` with the Yaesu transport skeleton and Kenwood wire forms, every per-model difference as profile data, no scope stream (S-meter waterfall) and `verified=False` / TX gated until real-radio acceptance on the W103D box. V3.39 brings two capabilities of the SQ9PD FT-710 Mod V3.1 to the remote UI: a server-side **SWR SCAN** (`swr_scan.py`, WS `swrScan` — 101 points, TX2 carrier, RM6/RM5, 30 s cap, restores mode→frequency→power→tuner→clarifier, refuses PTT/TUNE/CQ while running, operator retune aborts) and a **CW decoder** (`cw_decoder.py`, WS `cwDecode` — 48 kHz RX audio → Morse text with tone/WPM/DEC LVL 1–9 on the RX loop, CW modes only, listeners may toggle). V3.38 hardens the audio handler against a vanished USB sound card (box `MRRC-BG1SB`, bundle `20261214-201622-835d`): a PortAudio re-init that enumerates zero devices no longer retries `pa.open()` with the stale index (systemd had recorded `status=11/SEGV`), and a missing device is re-enumerated with a throttled re-init from `start_tx` and from the RX loop (`maybe_recover_audio`, 10 s) so RX/TX recover without a server restart; the false "almost no audio / microphone silent?" TX-session warning now uses `written`/uplink frames instead of a `frames` key `tx_stats()` never had. V3.36 adds the Xiegu G90 (offline specification, no unit in hand): a documented CI-V radio that needs two wire forms the profile did not have — the attenuator is a switch (`11 01`/`11 00`) and every mode set goes through `26 <vfo> <mode> <data> <filter>` because USB-D/LSB-D is a data flag and only a data mode routes ACC LINE IN to the transmitter. Both are profile data; the other nine CI-V models keep their bytes unchanged. The controller probes `26 00` once at connect (set commands are fire-and-forget, so a refusal has no return value), falls back to `01` and says what that costs. 19200 fixed, no CI-V `0x27` (S-meter waterfall), TX gated. V3.35 closed the SunSDR MCU 97 SSB network-TX chain: inner payloads start after the 18-byte header, the then-current `0x0041` reply interpretation was superseded by V3.44's 1210-byte int16-I/Q-plus-auxiliary layout, and every SSB key-up first clears latched CW keying with `0x0032=0`. The current vendor boot is the SEC default. With no temporary environment overrides, silence measured 0 W and CQ measured 84 W peak / 79.8 W mean with release to zero and successful re-keying. Subjective audio, FT8 and other modulation acceptance remain open; the AD-019 transmit gate is unchanged. Box delivery is 1.29.30 · FP116 (source 8,882,261 B / SHA-256 761be973…; hotfix 338,367 B / SHA-256 fbfb0f28…, requires 1.29.29). |
| Verified Models | Yaesu FT-710 / FT-991A; Icom IC-7300 / IC-7300MK2 |
| TX-gated Models | Icom IC-705 / IC-7610 / IC-7760; Yaesu FTDX10 / FTDX101D / FTDX101MP / FTX-1F / FT-891; Xiegu G7250 / G90; SunSDR2 DX; FlexRadio; Kenwood TS-590S / TS-450SAT; RTL-SDR (permanent — no transmitter) |
| Backend Selection | `MRRC_RADIO_MODEL=ft710\|ic7300\|ic7300mk2\|ic705\|ic7610\|ic7760\|ftdx10\|ftdx101d\|ftdx101mp\|ftx1\|ft891\|ft991a\|g7250\|g90\|sunsdr2dx\|flex\|ts590\|ts450\|rtlsdr` |
| Runtime | Python 3.12+ source/desktop, FastAPI/Uvicorn, asyncio, NumPy/SciPy; PyAudio only for sound-card backends |
| Client Surfaces | Mobile SPA, `/listen`, `/sdr`, `/terminal`, iOS/Android and embedded WS clients |
| Core Transport | `/WSradio`, `/WSaudioRX`, `/WSaudioTX`, `/WSspectrum`, `/WSterminal`; optional `/WSatr1000`, `/WSsdr`, `/WSft8` |
| Main Audio | 48 kHz internal mono bus, Opus48/PCM48 legacy client tags plus negotiated AD-038 `0x02` PCM16; recording storage 16 kHz MP3 |
| Default Entry | `https://localhost:8888` with first-run self-signed or enrolled certificate |
| Current Released Box Source | v1.29.31 · FP117 (P2P direct link, AD-046) |

## System at a Glance

```text
Browser / native client / embedded terminal
  | HTTPS + authenticated WS (legacy channels or AD-039 single socket)
  v
FastAPI/Uvicorn MRRC server
  | Dirty RadioState + seven-tier polling + media/scope fan-out
  | Recording / CQ / FT8 / listen / SDR / Nano / box operations
  v
Active backend selected by MRRC_RADIO_MODEL
  ├─ FT-710: ASCII CAT + FT4222 scope_pipe + USB audio
  ├─ Icom/Xiegu: shared CI-V core + 0x27 scope + USB audio
  │    └─ G7250 optional RS-BA1 three-socket LAN transport
  ├─ Yaesu: profile-driven ASCII CAT + USB/external audio
  │    └─ optional SCU-LAN10 CAT + scope + dual-RX audio, TX refused
  ├─ Kenwood: profile-driven ASCII CAT (TS-590S 115200 8N1 / TS-450SAT 4800 8N2 RTS/CTS)
  ├─ SunSDR2 DX: native UDP engine + DSP audio/FFT
  └─ FlexRadio: SmartSDR TCP + VITA UDP + owned pan/slice audio/FFT
```

## Capability Summary

| Area | Status | Notes |
| --- | --- | --- |
| Radio control | Implemented | Backend-specific commands, capability-driven UI and read-back/status authority |
| Spectrum waterfall | Implemented | SPI/CI-V/SCU/SunSDR/Flex real sources and S-meter fallback; AD-025 socket tiers |
| RX/TX audio | Backend-dependent | 48 kHz main bus, bounded queues and network adapters; SCU-LAN10 TX refused |
| Metering/memories | Implemented | Real backend values only; persistent JSON memories |
| Recording/CQ/FT8 | Implemented | Incremental MP3, finite CQ, native FT8 worker and fast/deep cascade |
| Authentication/roles | Implemented | Persistent operator/listen tokens, independent SDR role, cookie/Bearer transport |
| Terminal multiplex | Implemented | AD-039 channel prefix + legacy body, shared PTT/TX ownership and one-shot disconnect release |
| PCM16 audio profile | Implemented offline | AD-038 `audioCaps`/`0x02` implemented for RX/TX; ESP32 and radio acceptance pending |
| Box operations | Implemented on supported boxes | Setup/settings, Wi-Fi/Bluetooth/local control/speaker, performance and remote help |
| Public SDR/NanoVNA | Implemented with device guards | Independent device processes/ports and authorization boundaries |
| Support/update/Cloud Hub | Implemented with platform scope | Redacted bundles, desktop manifest checks, box apply/state, explicit tunnel errors |
| PTT safety | Implemented | Layered release and ownership; process death still requires radio hardware TOT |
