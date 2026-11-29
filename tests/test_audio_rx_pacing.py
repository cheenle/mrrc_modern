"""RX 音频循环的节拍与追平：一个慢 tick 不许把音频丢掉。

2026-11-16 现场（W103D + SCU-LAN10，手机经公网入口听）：客户端只收到
**37.9 帧/秒**，而单元产出 50 帧/秒 —— 差的 24% 被 `read_rx_chunk` 的
「读时裁到 5 块」丢掉了，听感就是持续卡顿。两条断言在这里钉住：

* `_drain_rx_chunks` 一次把积压读光（有上限），不是一次只取一块；
* 循环按墙钟排节拍（`interval - 已用时`），不是「干完活再固定睡 20 ms」。
"""
import time
import unittest

import server


class DrainTests(unittest.TestCase):
    def queue_of(self, blocks):
        q = list(blocks)
        def read():
            return q.pop(0) if q else None
        return q, read

    def test_one_queued_block_comes_back_alone(self):
        _q, read = self.queue_of([b"a" * 960])
        self.assertEqual(server._drain_rx_chunks(read), b"a" * 960)

    def test_an_empty_queue_is_none(self):
        _q, read = self.queue_of([])
        self.assertIsNone(server._drain_rx_chunks(read))

    def test_a_backlog_is_taken_in_order_and_up_to_the_cap(self):
        blocks = [bytes([i]) * 10 for i in range(8)]
        q, read = self.queue_of(blocks)
        out = server._drain_rx_chunks(read)
        self.assertEqual(out, b"".join(blocks[:server.RX_DRAIN_MAX_CHUNKS]))
        self.assertEqual(len(q), 8 - server.RX_DRAIN_MAX_CHUNKS,
                         "超出上限的部分留给下一个 tick，不能一次发一大坨")

    def test_the_cap_is_a_short_burst_not_a_second_of_audio(self):
        self.assertLessEqual(server.RX_DRAIN_MAX_CHUNKS * 20, 100,
                             "追平上限超过 100 ms 就是又加了一层延迟")


class PacingTests(unittest.TestCase):
    def test_the_loop_sleeps_to_an_absolute_deadline(self):
        """The tick must borrow from the next one, not lose what it overran.

        `interval - work` looks right but assumes `sleep()` returns what it was
        asked for; on this box a 20 ms request measures 20.6 ms, which cost
        1.4 ticks/s — 29 ms of audio every second, i.e. 0.97x real time and a
        client jitter buffer that drains every few seconds (2026-11-29).
        """
        import inspect
        source = inspect.getsource(server._audio_rx_loop)
        self.assertIn("_next_tick += interval", source,
                      "the deadline must accumulate so a slow tick is repaid")
        self.assertIn("_next_tick - _now_tick", source,
                      "the sleep must target the accumulated deadline")
        self.assertIn("_now_tick - _next_tick > 0.5", source,
                      "an idle/TX gap must re-anchor instead of bursting")
        self.assertNotIn("interval - (time.monotonic() - _tick_started)", source,
                         "the relative form loses the overrun every tick")
        self.assertNotIn("await asyncio.sleep(interval)\n", source.replace(" ", " "),
                         "尾部固定 sleep 会把慢 tick 拖成丢音频")

    def test_the_loop_reads_through_the_draining_helper(self):
        import inspect
        source = inspect.getsource(server._audio_rx_loop)
        self.assertIn("_drain_rx_chunks(audio.read_rx_chunk", source)
        self.assertNotIn("pcm = audio.read_rx_chunk()", source)


class WallClockBudgetTests(unittest.TestCase):
    """The drain must be capped by elapsed time, not by what the buffer holds.

    Field 2026-11-29 09:42 (box 192.168.1.217, terminal on PCM48):

        Terminal media losses: 570s, audio 50.0 frames/s,
        598.5s of audio = 1.05x realtime, dropped 1435 (28.7s)
        Terminal media losses: 350s, audio 50.0 frames/s,
        387.9s of audio = 1.11x realtime, dropped 1895 (37.9s)

    `_drain_rx_chunks` read until the device buffer was empty, and
    `read_rx_chunk()` hands over up to four blocks per call while the box's host
    buffer is 100 ms deep.  A tick that ran 20.6 ms therefore emitted 21 ms on
    average (the shape line said so: "48.6 ticks/s, 21 ms of audio per tick"),
    which the per-socket queue could only absorb by dropping its oldest frames.
    """

    BLOCK_20MS = b"\x00\x00" * 960        # 20 ms of int16 at 48 kHz

    def _queue(self, n):
        q = [self.BLOCK_20MS] * n

        def read():
            return q.pop(0) if q else None
        return q, read

    def test_a_zero_budget_takes_one_block(self):
        _q, read = self._queue(8)
        self.assertEqual(server._drain_rx_chunks(read, budget_s=0.0),
                         self.BLOCK_20MS,
                         "an on-time tick takes exactly the block it owes")

    def test_a_20ms_budget_pays_back_one_block(self):
        """Half the catch-up rule: 20 ms of debt buys exactly one extra block.

        The first version rounded `budget / block` and therefore granted *no*
        extra block at 20 ms — a loop ticking every 20.9 ms could never repay
        the 0.9 ms it was short and ran 0.93x real time (2026-11-29: the client
        jitter buffer drained every few seconds).
        """
        _q, read = self._queue(8)
        self.assertEqual(len(server._drain_rx_chunks(read, budget_s=0.020)),
                         2 * len(self.BLOCK_20MS))

    def test_a_5ms_budget_does_not_buy_a_block(self):
        _q, read = self._queue(8)
        self.assertEqual(len(server._drain_rx_chunks(read, budget_s=0.005)),
                         len(self.BLOCK_20MS))

    def test_a_30ms_budget_starts_paying_back(self):
        """Half of a block of debt is enough to hand over one more.

        The first version charged the budget only against blocks 2..N, so a
        catch-up needed 40 ms of debt to move one block and the loop could
        never repay a 20.6 ms tick that carried 20 ms of audio — it ran 0.97x
        real time and the client's jitter buffer drained (2026-11-29).
        """
        _q, read = self._queue(8)
        self.assertEqual(len(server._drain_rx_chunks(read, budget_s=0.030)),
                         2 * len(self.BLOCK_20MS))

    def test_a_late_tick_may_catch_up(self):
        _q, read = self._queue(8)
        got = server._drain_rx_chunks(read, budget_s=0.080)
        self.assertEqual(len(got), 4 * len(self.BLOCK_20MS),
                         "a tick that is 80 ms late may take 80 ms — starving "
                         "the device buffer is the 2026-11-16 defect")

    def test_the_cap_still_applies_to_a_huge_budget(self):
        _q, read = self._queue(8)
        got = server._drain_rx_chunks(read, budget_s=5.0)
        self.assertEqual(len(got),
                         server.RX_DRAIN_MAX_CHUNKS * len(self.BLOCK_20MS),
                         "the burst cap is independent of the budget")

    def test_no_budget_keeps_the_original_behaviour(self):
        _q, read = self._queue(8)
        got = server._drain_rx_chunks(read)
        self.assertEqual(len(got),
                         server.RX_DRAIN_MAX_CHUNKS * len(self.BLOCK_20MS))

    def test_an_empty_device_is_still_none(self):
        self.assertIsNone(server._drain_rx_chunks(lambda: None, budget_s=0.020))

    def test_the_loop_charges_the_read_against_the_clock(self):
        """Structural: the budget must come from elapsed time, not a constant."""
        import inspect
        source = inspect.getsource(server._audio_rx_loop)
        self.assertIn("budget_s=max(0.0, -_emit_debt_s)", source,
                      "the RX loop must cap each tick by its wall-clock debt")
        self.assertIn("_emit_debt_s += len(pcm) / 2 / RX_RATE", source,
                      "sent audio has to be charged back to the debt")
        self.assertIn("if _gap_s > 0.25:", source,
                      "a long gap (idle or transmitting) must re-anchor instead "
                      "of bursting to catch up")


class LoopShapeTests(unittest.TestCase):
    """循环的**形状**（一 tick 带多少音频）必须能被看出来。

    2026-11-23：在一条健康 LAN 链路上量到——盒子每 ~100 ms 突发送 5 帧，平均
    仍是 50 帧/秒。所有计数器都是平均，所以这个失真在日志里完全不可见；发现它靠
    的是一台客户端在节点上量到达节奏。这条线把它变成一行 INFORMATION。
    """

    def test_a_realtime_loop_says_so(self):
        line = server._rx_loop_shape(3000, 60.0, 60.0, 1.2, 8.0, 3.0)
        self.assertIn("50.0 ticks/s", line)
        self.assertIn("20 ms of audio per tick", line)
        self.assertIn("real-time", line)

    def test_a_quantized_loop_is_named(self):
        # 现场那一份：10 tick/s、每 tick 100 ms、读占 80 ms。
        line = server._rx_loop_shape(600, 60.0, 60.0, 80.0, 95.0, 100.0)
        self.assertIn("10.0 ticks/s", line)
        self.assertIn("100 ms of audio per tick", line)
        self.assertIn("QUANTIZED burst", line)

    def test_a_backlog_is_named_too(self):
        # 一 tick 半秒音频：循环已经比电台慢了，不是拍而是积压。
        line = server._rx_loop_shape(60, 60.0, 30.0, 300.0, 400.0, 500.0)
        self.assertIn("500 ms of audio per tick", line)
        self.assertIn("backlog", line)

    def test_it_never_divides_by_zero(self):
        self.assertIn("0 ms of audio per tick", server._rx_loop_shape(0, 0.0, 0.0, 0, 0, 0))

    def test_the_loop_reports_its_shape(self):
        import inspect
        src = inspect.getsource(server._audio_rx_loop)
        self.assertIn('logger.info("%s", _rx_loop_shape(', src,
                      "形状行没接线，下次又只能靠客户端量")
        self.assertGreater(src.index('logger.info("%s", _rx_loop_shape('),
                           src.index("_drain_rx_chunks(audio.read_rx_chunk"),
                           "读的计时必须包住真实的那次读（"
                           "报告点得在它后面）")


if __name__ == "__main__":
    unittest.main()
