# SunSDR2 DX SEC Runtime Tuning Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make MRRC's native SunSDR2 DX backend send ExpertSDR3 2.0.2 runtime frequency changes through the established SEC channel immediately, without the legacy 10-second plaintext branch.

**Architecture:** Keep one native protocol owner in `backends/sunsdr/engine.py`. Reuse `_send_runtime_cmd()` for SEC RX/TX tuning so inner framing, CRC, AEAD wrapping and counters stay in one path; preserve the non-SEC legacy path byte-for-byte.

**Tech Stack:** Python 3, asyncio, existing `backends.sunsdr.sec` / `sec_boot`, pytest/unittest, REA 6.7.0 evidence, Markdown/SDD and the existing website SDD generator.

**Spec:** `docs/superpowers/specs/2026-12-18-sunsdr2dx-sec-runtime-design.md`

## Global Constraints

- Target identity is ExpertSDR3 2.0.2 with `libSunSDR2dx.dylib` SHA-256 `040024c75f6e19825ef3812c43a88405be14d069366e35c1bf636f39b9706a39`.
- SEC RX/TX frequency commands are `0x0005` and `0x000F`; each payload is frequency Hz × 10 as unsigned 64-bit little-endian.
- Reuse `_send_runtime_cmd()`; do not create a second SEC wrapping or counter path.
- SEC enabled with no established channel returns `False` and sends no legacy/plaintext substitute.
- Non-SEC legacy ordering remains RX frequency → TX frequency → DRIVE with unchanged bytes.
- Do not change boot templates, PTT/release behavior, drive mapping, TX IQ format or first-`start_tx()` session semantics.
- PTT0 remains fire-and-forget and never waits for `_boot_lock`.
- No TCI runtime dependency, new package, new product module or unrelated refactor.
- Preserve all existing uncommitted workspace changes. Edit only the relevant blocks; do not reset, clean, commit or push.
- Follow TDD: observe the expected failure before the minimal implementation, then run the same test to see it pass.
- Requirements traceability: UC-003 and SC2 govern tuning behavior; NFR-051/NFR-067 require explicit verification limits; NFR-052 keeps the native path free of TCI middleware; AD-019 and SDD chapter 15 preserve transmit gates and release behavior.

## Review Focus

- **SEC channel absent:** a tuning request must fail without packets or local frequency/IF mutation; Task 1 adds `test_sec_qsy_without_channel_fails_closed`.
- **Immediately after boot:** a request inside the historical 10-second window must still produce two SEC frames; Task 1's main QSY test sets `_last_boot_ts` to the current clock.
- **Partial transport failure:** both sends are attempted, the result is false and local state is retained; Task 1 adds `test_sec_qsy_partial_send_failure_preserves_state`.
- **Legacy firmware selected:** SEC-off calls retain three legacy commands and their payload bytes; Task 1 runs the existing `ControlTests.test_set_frequency_sends_rx_tx_drive_in_order` unchanged.
- **No hidden ACK wait:** tuning returns after transport submission rather than claiming radio execution; Task 1 injects an `_await_sec_cmd` function that raises if called.

---

### Task 1: SEC Runtime Frequency Correction

**Files:**
- Modify: `backends/sunsdr/engine.py:1262-1308`
- Test: `tests/test_sunsdr2dx_sec.py:303-337`
- Modify documentation strings in: `backends/sunsdr/engine.py:1-45, 1262-1317`

**Interfaces:**
- Consumes: existing `SunSDREngine._send_runtime_cmd(cmd: int, payload: bytes = b"", *, seq: int = 0, arg: int = 0) -> bool`, `_sec_state()`, `_boot_lock`, and test helpers `_channel()` / `_unseal_one()`.
- Produces: `SunSDREngine.set_frequency(freq_hz: Union[int, float]) -> bool` with SEC fail-closed behavior and unchanged legacy behavior. No new public interface.

- [ ] **Step 1: Replace the plaintext QSY test with an immediate SEC QSY test**

In `tests/test_sunsdr2dx_sec.py`, replace `test_sec_qsy_sends_plaintext_rx_and_tx_freq` with:

```python
def test_sec_qsy_wraps_rx_and_tx_freq_without_time_gate():
    from backends.sunsdr.engine import SunSDREngine

    async def run():
        engine = SunSDREngine(host="", sample_rate=96000)
        ch = _channel()
        engine._sec_state()["channel"] = ch
        engine._last_boot_ts = time.monotonic()
        engine._if_offset = 24_100.0
        engine.demodulator.if_offset_hz = 24_100.0
        sent = []
        events = []
        engine._send_control = lambda data: sent.append(data) or True
        engine.on_event = lambda name, payload: events.append((name, payload))

        async def forbidden_wait(cmd, timeout=2.0):
            raise AssertionError("SEC QSY submits to transport without an ACK wait")

        engine._await_sec_cmd = forbidden_wait
        with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1"}):
            assert await engine.set_frequency(7_200_000)

        assert len(sent) == 2
        assert all(raw[:4] == b"\x32\xff\x02\x00" for raw in sent)
        inners = [_unseal_one(ch, raw) for raw in sent]
        expected = struct.pack("<Q", 72_000_000)
        assert [struct.unpack_from("<H", raw, 2)[0] for raw in inners] == [0x0005, 0x000F]
        assert [raw[18:] for raw in inners] == [expected, expected]
        assert engine.freq == 7_200_000.0
        assert engine._lo_freq == 7_200_000.0
        assert engine._if_offset == 0.0
        assert engine.demodulator.if_offset_hz == 0.0
        assert events == [
            ("frequency", {"freq_hz": 7_200_000.0}),
            ("lo_frequency", {"freq_hz": 7_200_000.0}),
        ]

    asyncio.run(run())
```

- [ ] **Step 2: Add the missing-channel and partial-failure regressions**

Add immediately after the main QSY test:

```python
def test_sec_qsy_without_channel_fails_closed():
    from backends.sunsdr.engine import SunSDREngine

    async def run():
        engine = SunSDREngine(host="", sample_rate=96000)
        engine._freq = 7_050_000.0
        engine._if_offset = 24_100.0
        engine.demodulator.if_offset_hz = 24_100.0
        sent = []
        engine._send_control = lambda data: sent.append(data) or True
        with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1"}):
            assert not await engine.set_frequency(7_200_000)
        assert sent == []
        assert engine.freq == 7_050_000.0
        assert engine._if_offset == 24_100.0
        assert engine.demodulator.if_offset_hz == 24_100.0

    asyncio.run(run())


def test_sec_qsy_partial_send_failure_preserves_state():
    from backends.sunsdr.engine import SunSDREngine

    async def run():
        engine = SunSDREngine(host="", sample_rate=96000)
        ch = _channel()
        engine._sec_state()["channel"] = ch
        engine._last_boot_ts = time.monotonic() - 11.0
        engine._freq = 7_050_000.0
        engine._if_offset = 24_100.0
        engine.demodulator.if_offset_hz = 24_100.0
        sent = []

        def send_second_fails(data):
            sent.append(data)
            return len(sent) == 1

        engine._send_control = send_second_fails
        with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1"}):
            assert not await engine.set_frequency(7_200_000)
        assert len(sent) == 2
        assert all(raw[:4] == b"\x32\xff\x02\x00" for raw in sent)
        assert engine.freq == 7_050_000.0
        assert engine._if_offset == 24_100.0
        assert engine.demodulator.if_offset_hz == 24_100.0

    asyncio.run(run())
```

- [ ] **Step 3: Run the three tests and confirm the current implementation fails**

Run:

```bash
.venv/bin/python -m pytest -q \
  tests/test_sunsdr2dx_sec.py::test_sec_qsy_wraps_rx_and_tx_freq_without_time_gate \
  tests/test_sunsdr2dx_sec.py::test_sec_qsy_without_channel_fails_closed \
  tests/test_sunsdr2dx_sec.py::test_sec_qsy_partial_send_failure_preserves_state
```

Expected: FAIL. The first and third receive plaintext rather than SEC frames; the missing-channel test observes legacy fallback packets and an incorrectly updated frequency.

- [ ] **Step 4: Replace only the SEC branch of `set_frequency()`**

Use this implementation in `backends/sunsdr/engine.py`, retaining the existing legacy branch below it:

```python
    async def set_frequency(self, freq_hz: Union[int, float]) -> bool:
        """Tune RX and TX through the active 2.0 SEC channel, or use legacy CAT."""
        freq = float(freq_hz)
        async with self._boot_lock:
            if self._sec_mode():
                if self._sec_state().get("channel") is None:
                    logger.warning(
                        "SunSDR engine: SEC frequency change refused — channel is not established")
                    return False
                body = struct.pack(
                    "<Q", int(round(freq * 10.0)) & 0xFFFFFFFFFFFFFFFF)
                rx_ok = self._send_runtime_cmd(0x0005, body)
                tx_ok = self._send_runtime_cmd(0x000F, body)
                if not (rx_ok and tx_ok):
                    logger.warning(
                        "SunSDR engine: SEC frequency send failed (RX=%s TX=%s)",
                        rx_ok, tx_ok)
                    return False
                self._freq = freq
                self._lo_freq = float(freq)
                self._if_offset = 0.0
                self._dds_freq = freq
                self.demodulator.if_offset_hz = 0.0
                self._emit("frequency", {"freq_hz": freq})
                self._emit("lo_frequency", {"freq_hz": float(freq)})
                return True
            ok = self._send_control(build_rx_frequency(freq))
            ok = self._send_control(self._tx_freq_frame(freq)) and ok
            ok = self._send_control(self._drive_frame(self._drive_pct)) and ok
        self._freq = freq
        return ok
```

Do not add an ACK wait, a time check, a drive write or a plaintext fallback to the SEC branch.

- [ ] **Step 5: Update comments that describe the removed behavior**

At the top of `engine.py`, qualify the old `RX_FREQ, TX_FREQ, DRIVE` ordering as the legacy path. Remove comments in `set_frequency()` claiming that `writeRetry` bypasses `Link::execute()` and remove the `guard10s` diagnostic vocabulary. Rename the section comment `TX（明文内层帧）` to `TX（2.0 内层帧；运行时统一封装）` so it no longer contradicts `_send_runtime_cmd()`.

- [ ] **Step 6: Run the new tests and legacy compatibility test**

Run:

```bash
.venv/bin/python -m pytest -q \
  tests/test_sunsdr2dx_sec.py::test_sec_qsy_wraps_rx_and_tx_freq_without_time_gate \
  tests/test_sunsdr2dx_sec.py::test_sec_qsy_without_channel_fails_closed \
  tests/test_sunsdr2dx_sec.py::test_sec_qsy_partial_send_failure_preserves_state
.venv/bin/python -m unittest \
  tests.test_sunsdr2dx_engine.ControlTests.test_set_frequency_sends_rx_tx_drive_in_order
```

Expected: all PASS. The legacy test remains unchanged.

- [ ] **Step 7: Run the complete SunSDR unit group**

Run:

```bash
.venv/bin/python -m pytest -q \
  tests/test_sunsdr2dx_sec.py tests/test_sunsdr2dx_engine.py \
  tests/test_sunsdr2dx_dsp.py tests/test_sunsdr2dx_backend.py
```

Expected: all selected tests PASS. Do not modify unrelated tests to silence a failure.

### Task 2: Protocol, SDD and Website Synchronization

**Files:**
- Modify: `docs/sunsdr2dx-2.0.2-code-findings.md`
- Modify: `docs/sunsdr2dx-protocol.md`
- Modify: `docs/sunsdr2dx-command-table.md`
- Modify: `docs/SUNSDR2DX_USER_GUIDE.md`
- Modify: `README.md`, `AGENTS.md`
- Modify: `SDD/08-architecture-decisions.md`, `SDD/09-architecture-overview.md`, `SDD/14-version-history.md`, `SDD/README.md`
- Modify: `tests/README.md`
- Generate: `website/sdd/*.html`
- Modify version cards if required by consistency tests: `website/sdd.html`, `website/zh/sdd.html`, `website/index.html`, `website/zh/index.html`

**Interfaces:**
- Consumes: Task 1 behavior and the spec's REA evidence IDs.
- Produces: documentation that consistently describes SEC-wrapped runtime tuning and the current SDD version, without claiming new RF acceptance.

- [ ] **Step 1: Correct the protocol evidence narrative**

In `docs/sunsdr2dx-2.0.2-code-findings.md` §7 and `docs/sunsdr2dx-protocol.md` §11.5, replace the direct-plaintext conclusion with this substance:

```markdown
2026-12-18 对同一 2.0.2 二进制的复核补上了旧分析漏掉的一层：
`writeRetry` 只构造内层帧，随后 `Cmd::exchange()` 通过观察者虚调用进入
`ee::sdr::Link::execute()`（0xa5b74）。SEC 通道活动时，`cmd <= 0x3F` 且
`cmd != Channel::code()` 的命令进入 `Channel::wrap()`。因此当前厂商运行时
RX/TX 调谐走 SEC；MRRC 的 `set_frequency()` 复用 `_send_runtime_cmd()`，
不再有启动 10 秒时间窗或明文替代分支。早期明文实验保留为历史设备兼容观察，
不再描述为厂商 2.0.2 的调用链。
```

Keep the old field measurements identifiable as historical observations. Do not claim that the new SEC path has passed new on-air testing.

- [ ] **Step 2: Record exact REA identity and preserve TX boundaries**

In `docs/sunsdr2dx-command-table.md`, add the REA plist/Mach-O evidence IDs, the plugin SHA-256, and the `exchange → Link::execute → Channel::wrap` chain. Keep the current `cell`-verified 24-bit TX contract unchanged. In `docs/sunsdr2dx-2.0.2-code-findings.md`, ensure the old 810 B/int16 section points to the later correction and cannot be read as current production guidance.

- [ ] **Step 3: Update operator and architecture records**

Update the SunSDR sections in `docs/SUNSDR2DX_USER_GUIDE.md`, `README.md` and `AGENTS.md` to state that MCU 97 runtime tuning uses the same SEC runtime entry as PTT and no 10-second delay exists. Amend AD-033 and SDD chapter 9 with the same rule. Add a dated SDD version-history entry and advance the current SDD version from V3.41 to V3.42 in `SDD/README.md` and the affected SDD front matter. State that verification is offline until new radio acceptance is performed.

Update `tests/README.md` using the counts printed by the test runs; Task 1 replaces one test and adds two, so `test_sunsdr2dx_sec.py` increases from 38 to 40 pytest cases if no other test is added.

- [ ] **Step 4: Regenerate and verify documentation artifacts**

Run:

```bash
python3 website/build_sdd.py
.venv/bin/python -m unittest tests.test_sdd_docs_consistency tests.test_release_artifacts
```

Expected: generator completes successfully and all 49 consistency/release tests PASS. If version-card tests identify a stale website version, update the four website entry files listed above to V3.42 / 2026-12-18 and rerun the same command.

### Task 3: Final Verification and Workspace Audit

**Files:**
- Verify only; no new product files.

**Interfaces:**
- Consumes: Tasks 1 and 2.
- Produces: explicit offline verification results and a clean account of unrelated pre-existing failures.

- [ ] **Step 1: Compile and run repository checks**

Run:

```bash
.venv/bin/python -m py_compile backends/sunsdr/engine.py backends/sunsdr/sec_boot.py
python3 .agents/skills/sdd-guardian/harness/sdd_context.py check \
  backends/sunsdr/engine.py tests/test_sunsdr2dx_sec.py
git diff --check
```

Expected: compilation succeeds, guardian prints `clean — no constraint violations`, and diff check has no output.

- [ ] **Step 2: Run the full test suite**

Run:

```bash
.venv/bin/python -m unittest discover -s tests
```

Expected: no failure attributable to this change. Compare any failure with the existing baseline: event-loop retry storm, assistant-KB freshness, packaging exclusion parity, and the plain-HTTP website anchor were already known before this task. Do not fix those unrelated failures in this plan; report them separately and do not describe the full suite as green if they remain.

- [ ] **Step 3: Audit the delivered diff without changing user files**

Run:

```bash
git status --short
git diff -- backends/sunsdr/engine.py tests/test_sunsdr2dx_sec.py \
  docs/sunsdr2dx-2.0.2-code-findings.md docs/sunsdr2dx-protocol.md \
  docs/sunsdr2dx-command-table.md docs/SUNSDR2DX_USER_GUIDE.md \
  README.md AGENTS.md SDD tests/README.md website
```

Confirm that the earlier power/boot/TX-session fixes remain intact and no runtime JSON or unrelated board page was overwritten. Report the new spec, plan and verification evidence. No commit or push is part of this plan.
