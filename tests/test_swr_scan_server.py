"""Server wiring for the remote SWR SCAN (swrScan message, gates, conflicts).

The pure sweep state machine is covered in test_swr_scan.py; these tests pin
the server side: who may start it, what refuses a start, how a conflicting
operator command aborts it, the initiator-disconnect rule and the fullState /
broadcast shapes.
"""
import asyncio
import json
import types
import unittest

import server
import swr_scan
from radio_state import RadioState


class _WS:
    def __init__(self):
        self.messages = []

    async def send_text(self, text):
        self.messages.append(json.loads(text))

    def errors(self):
        return [m for m in self.messages if m.get("type") == "error"]

    def scans(self):
        return [m for m in self.messages if m.get("type") == "swrScan"]


class _FakeCat:
    def __init__(self):
        self.connected = True
        self.calls = []
        self.freq_a = 7_050_000
        self.freq_b = 7_100_000
        self.mode = 0x01
        self.power = 100
        self.tune_on = False
        self.tuner_state = 0

    async def query(self, cmd, timeout=None):
        self.calls.append(("query", cmd))
        if cmd == "PC":
            return f"PC{self.power:03d}"
        if cmd == "AC":
            return f"AC00{self.tuner_state}"
        if cmd in ("CF000", "CF001"):
            return "CF0000000" if cmd == "CF000" else "CF001+0000"
        if cmd == "TX":
            return "TX2" if self.tune_on else "TX0"
        if cmd == "ST":
            return "ST0"
        if cmd == "KP":
            return "KP040"
        return None

    async def get_frequency(self, vfo="A", timeout=None):
        return self.freq_b if vfo == "B" else self.freq_a

    async def set_frequency(self, hz, vfo="A"):
        self.calls.append(("set_frequency", hz, vfo))
        if vfo == "B":
            self.freq_b = hz
        else:
            self.freq_a = hz
        return True

    async def get_mode(self, timeout=None):
        return self.mode

    async def set_mode(self, num):
        self.calls.append(("set_mode", num))
        self.mode = num
        return True

    async def set_rf_power(self, w):
        self.calls.append(("set_rf_power", w))
        self.power = w
        return True

    async def set_tune(self, on):
        self.calls.append(("set_tune", on))
        self.tune_on = bool(on)
        return True

    async def set_tuner(self, v):
        self.calls.append(("set_tuner", v))
        self.tuner_state = v
        return True

    async def get_meter(self, meter, timeout=None):
        return 100 if meter == "RM6" else 80

    async def set(self, cmd):
        self.calls.append(("set", cmd))
        return True

    async def set_ptt(self, on):
        self.calls.append(("set_ptt", on))
        self.tune_on = bool(on)
        return True


class _FakeBackend:
    def __init__(self, swr_scan_ok=True):
        self.capabilities = types.SimpleNamespace(
            has_swr_scan=swr_scan_ok, tx_gated=False)
        self.bands = [{"name": "40m", "start": 7_000_000, "end": 7_300_000}]

    def state_tables(self):
        return {"raw_to_swr": lambda raw: raw / 50.0}


class _FakeScheduler:
    def __init__(self):
        self.exclusive = False
        self.begin_calls = 0
        self.end_calls = 0

    def begin_exclusive(self):
        self.exclusive = True
        self.begin_calls += 1

    def end_exclusive(self):
        self.exclusive = False
        self.end_calls += 1

    def note_user_command(self):
        pass

    def skip_next_poll(self, *a, **k):
        pass


class SwrScanServerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._saved = (server.radio, server.cat, server.backend, server.scheduler,
                       server.ctrl_clients, server._swr_scan, server._swr_scan_task,
                       server._cq_player, swr_scan.SETTLE_S, swr_scan.KEY_HOLD_S,
                       swr_scan.UNKEY_GAP_S)
        server.radio = RadioState()
        server.cat = _FakeCat()
        server.backend = _FakeBackend()
        server.scheduler = _FakeScheduler()
        server._swr_scan = None
        server._swr_scan_task = None
        # The sweep must not sleep for real in a unit test.
        swr_scan.SETTLE_S = 0.0
        swr_scan.KEY_HOLD_S = 0.0
        swr_scan.UNKEY_GAP_S = 0.0

    def tearDown(self):
        (server.radio, server.cat, server.backend, server.scheduler,
         server.ctrl_clients, server._swr_scan, server._swr_scan_task,
         server._cq_player, swr_scan.SETTLE_S, swr_scan.KEY_HOLD_S,
         swr_scan.UNKEY_GAP_S) = self._saved

    async def test_start_runs_a_full_sweep_and_broadcasts_snapshots(self):
        ws = _WS()
        server.ctrl_clients = {ws}
        await server._handle_swr_scan_message(ws, {
            "type": "swrScan", "action": "start",
            "bw": 100_000, "power": 5, "tuner": "thru",
        })
        self.assertIsNotNone(server._swr_scan_task)
        await server._swr_scan_task
        self.assertEqual(server._swr_scan.status, "done")
        self.assertEqual(len(server._swr_scan.points), swr_scan.POINTS)
        scans = ws.scans()
        self.assertGreaterEqual(len(scans), 2)
        self.assertEqual(scans[0]["swrScan"]["status"], "scanning")
        self.assertEqual(scans[-1]["swrScan"]["status"], "done")
        self.assertEqual(server.scheduler.begin_calls, 1)
        self.assertEqual(server.scheduler.end_calls, 1)
        self.assertFalse(server.scheduler.exclusive)
        # radio restored
        self.assertEqual(server.cat.freq_a, 7_050_000)
        self.assertEqual(server.cat.mode, 0x01)
        self.assertFalse(server.cat.tune_on)

    async def test_unsupported_backend_is_refused(self):
        server.backend = _FakeBackend(swr_scan_ok=False)
        ws = _WS()
        await server._handle_swr_scan_message(ws, {"action": "start"})
        self.assertTrue(ws.errors())
        self.assertIsNone(server._swr_scan)

    async def test_not_connected_is_refused(self):
        server.cat.connected = False
        ws = _WS()
        await server._handle_swr_scan_message(ws, {"action": "start"})
        self.assertIn("Radio not connected", ws.errors()[0]["message"])

    async def test_start_while_transmitting_is_refused(self):
        server.radio.update(tx_status=1)
        ws = _WS()
        await server._handle_swr_scan_message(ws, {"action": "start"})
        self.assertTrue(any("正在发射" in e["message"] for e in ws.errors()))
        self.assertIsNone(server._swr_scan)

    async def test_bad_bandwidth_is_refused(self):
        ws = _WS()
        await server._handle_swr_scan_message(ws, {"action": "start", "bw": 12345})
        self.assertTrue(any("参数无效" in e["message"] for e in ws.errors()))

    async def test_conflicting_set_command_aborts_the_sweep(self):
        ws = _WS()
        server._swr_scan = swr_scan.SwrScan(server.cat, swr_from_raw=lambda r: r / 50.0)
        server._swr_scan.status = "scanning"
        await server._execute_set_command("freq", 7_100_000, ws)
        self.assertTrue(server._swr_scan._stop_requested)
        self.assertEqual(server._swr_scan._stop_code, swr_scan.ERR_TUNE)
        self.assertTrue(any("已中止 SWR 扫描" in e["message"] for e in ws.errors()))
        self.assertNotIn(("set_frequency", 7_100_000, "A"), server.cat.calls)

    async def test_ptt_while_scanning_is_refused(self):
        ws = _WS()
        server._swr_scan = swr_scan.SwrScan(server.cat, swr_from_raw=lambda r: r / 50.0)
        server._swr_scan.status = "scanning"
        await server._execute_set_command("ptt", True, ws)
        self.assertTrue(any("SWR 扫描进行中" in e["message"] for e in ws.errors()))
        self.assertNotIn(("set_ptt", True), server.cat.calls)
        self.assertFalse(server._swr_scan._stop_requested)

    async def test_stop_requests_an_abort(self):
        server._swr_scan = swr_scan.SwrScan(server.cat, swr_from_raw=lambda r: r / 50.0)
        server._swr_scan.status = "scanning"
        await server._handle_swr_scan_message(_WS(), {"action": "stop"})
        self.assertTrue(server._swr_scan._stop_requested)

    async def test_initiator_disconnect_aborts_only_its_own_sweep(self):
        owner = _WS()
        other = _WS()
        scan = swr_scan.SwrScan(server.cat, swr_from_raw=lambda r: r / 50.0)
        scan.status = "scanning"
        scan.owner = owner
        server._swr_scan = scan
        await server._swr_scan_abort_if_client_gone(other)
        self.assertFalse(scan._stop_requested)
        await server._swr_scan_abort_if_client_gone(owner)
        self.assertTrue(scan._stop_requested)

    async def test_full_state_carries_swr_scan_and_cw_decode(self):
        server.backend = None
        msg = server._full_state_message(server.radio.to_dict(), [])
        self.assertIn("swrScan", msg)
        self.assertIn("cwDecode", msg)
        self.assertIsNone(msg["swrScan"])
        self.assertIn("enabled", msg["cwDecode"])


class PollExclusivePauseTests(unittest.TestCase):
    def test_exclusive_pause_blocks_until_ended(self):
        from poll_scheduler import PollScheduler
        sched = PollScheduler(cat=object(), state=RadioState())
        self.assertFalse(asyncio.run(sched._polling_paused()))
        sched.begin_exclusive()
        self.assertTrue(asyncio.run(sched._polling_paused()))
        sched.end_exclusive()
        self.assertFalse(asyncio.run(sched._polling_paused()))


if __name__ == "__main__":
    unittest.main()
