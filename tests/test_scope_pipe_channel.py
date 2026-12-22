"""The scope pipe's frame channel must carry frames, and nothing else.

Field incident, 2026-12-10 (bundle ``20261210-081114-7799``): the box reported
「没有瀑布图了？」.  A stale ``MRRC_SUNSDR_SAMPLE_RATE=96000`` (legal on the
tree that had been running, not on the one a source-tarball update installed)
made ``config.py`` print one warning **to stdout** at import time — and for
``backends/ft710/scope_pipe.py`` stdout *is* the length-prefixed spectrum frame
stream.  The parent read ``Warn`` as a frame length, tore the pipe down and
restarted it: 66 times in 86 s, 1472 ``bad frame length`` lines, and every
spectrum frame lost to the S-meter fallback.

Two invariants are pinned here:

* an env-var warning never goes to stdout (``config`` is imported by a process
  whose stdout is a protocol channel);
* the pipe's frame channel is a dup of fd 1 taken before any application module
  is imported, with fd 1 itself pointed at stderr — so *any* future ``print()``
  in the import graph lands in the log instead of inside a frame.
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def run_child(code: str, **env_overrides: str) -> subprocess.CompletedProcess:
    """Run `code` in a fresh interpreter with a predictable environment.

    ``HOME`` is redirected so ``config.load_user_config_into_environ()`` cannot
    pick up the developer's real env file and change what the child prints.
    """
    with tempfile.TemporaryDirectory() as home:
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": home,
            "PYTHONPATH": str(REPO),
            "PYTHONIOENCODING": "utf-8",
        }
        if os.name == "nt":
            # Windows Python needs SYSTEMROOT to locate its system DLLs; without
            # it the child starts but imports fail. Decode explicitly as UTF-8
            # below: the child speaks UTF-8 because of PYTHONIOENCODING, while
            # text=True would decode its output with the GBK locale and turn a
            # valid warning into a UnicodeDecodeError (stderr becomes None).
            env["SystemRoot"] = os.environ.get("SystemRoot", r"C:\Windows")
            env["SYSTEMROOT"] = env["SystemRoot"]
        env.update(env_overrides)
        return subprocess.run([sys.executable, "-c", code], cwd=str(REPO),
                              env=env, capture_output=True, encoding="utf-8",
                              errors="replace", timeout=180)


class ConfigWarningsGoToStderrTests(unittest.TestCase):
    """`config.py` prints its env-var warnings on stderr, never on stdout."""

    def test_an_invalid_env_value_does_not_touch_stdout(self):
        proc = run_child("import config\n", MRRC_SUNSDR_SAMPLE_RATE="12345")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "",
                         f"config wrote to stdout: {proc.stdout!r}")
        self.assertIn("Warning: MRRC_SUNSDR_SAMPLE_RATE must be one of", proc.stderr)

    def test_all_four_helpers_keep_stdout_clean(self):
        code = (
            "import config\n"
            "config._env_int('MRRC_TEST_INT', 5)\n"
            "config._env_port('MRRC_TEST_PORT', 5000)\n"
            "config._env_choice('MRRC_TEST_CHOICE', 5, (1, 2, 3))\n"
            "config._env_float('MRRC_TEST_FLOAT', 1.5)\n"
        )
        proc = run_child(code, MRRC_TEST_INT="ten", MRRC_TEST_PORT="70000",
                         MRRC_TEST_CHOICE="9", MRRC_TEST_FLOAT="fast")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "",
                         f"a helper wrote to stdout: {proc.stdout!r}")
        for name in ("MRRC_TEST_INT", "MRRC_TEST_PORT",
                     "MRRC_TEST_CHOICE", "MRRC_TEST_FLOAT"):
            self.assertIn(f"Warning: {name}", proc.stderr)


class ScopePipeFrameChannelTests(unittest.TestCase):
    """Importing the pipe must leave fd 1 pointing at stderr."""

    def test_frame_channel_is_a_dup_not_fd_one(self):
        code = ("import backends.ft710.scope_pipe as p, sys\n"
                "sys.stderr.write('FRAME_FD=%d\\n' % p._FRAME_FD)\n")
        proc = run_child(code, MRRC_SUNSDR_SAMPLE_RATE="12345")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("FRAME_FD=", proc.stderr)
        self.assertNotIn("FRAME_FD=1", proc.stderr,
                         "the pipe kept writing frames to fd 1 — a print() "
                         "would corrupt the stream again")
        self.assertEqual(proc.stdout, "",
                         f"the pipe's import chain wrote to stdout: {proc.stdout!r}")

    def test_package_import_does_not_pull_the_backend(self):
        """`-m backends.ft710.scope_pipe` must not import pyserial/config."""
        code = ("import backends.ft710, sys\n"
                "print('eager' if 'backends.ft710.backend' in sys.modules else 'lazy')\n"
                "from backends.ft710 import FT710Backend\n"
                "print(FT710Backend.__name__)\n")
        proc = run_child(code)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.splitlines(), ["lazy", "FT710Backend"])

    def test_frames_still_reach_the_parent_pipe(self):
        """The redirect moved the channel, it did not close it."""
        code = ("import sys\n"
                "import backends.ft710.scope_pipe as p\n"
                "p._write_frames(b'\\x00\\x00\\x00\\x00')\n"
                "p._write_frames(b'FRAME')\n"
                "sys.stdout.flush()\n")
        proc = run_child(code)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "\x00\x00\x00\x00FRAME")


class FrameHeaderDiagnosisTests(unittest.TestCase):
    """A non-frame header is logged as what it *is*, not as a number."""

    def test_text_header_is_rendered_readably(self):
        from backends.ft710.scope_producer import _describe_header
        text = _describe_header(b"Warn")
        self.assertIn("5761726e", text)
        self.assertIn("'Warn'", text)
        self.assertIn("stdout", text)          # names the channel it landed on

    def test_binary_header_falls_back_to_hex(self):
        from backends.ft710.scope_producer import _describe_header
        self.assertIn("0x000006a5", _describe_header(b"\x00\x00\x06\xa5"))


class TextOnThePipeIsOneDesyncTests(unittest.IsolatedAsyncioTestCase):
    """One polluted header is one diagnostic, not 1472 `bad frame length` lines."""

    class TextStream:
        def __init__(self, chunks):
            self._chunks = list(chunks)

        async def read(self, _n):
            return self._chunks.pop(0) if self._chunks else b""

        async def readline(self):
            return b""

    class TextProcess:
        pid = 4242
        returncode = 1

        def __init__(self):
            # Four-byte reads of one warning line, then EOF.
            self.stdout = TextOnThePipeIsOneDesyncTests.TextStream(
                [b"Warn", b"ing:", b""])
            self.stderr = TextOnThePipeIsOneDesyncTests.TextStream([])

    async def test_desync_is_named_once_and_stops_the_reader(self):
        from unittest.mock import patch
        import backends.ft710.scope_producer as scope_producer

        producer = scope_producer.FT710ScopeProducer(Path("."), scope=None)
        warnings = []

        def fake_warning(msg, *args):
            warnings.append(msg % args if args else msg)

        with patch.object(scope_producer.logger, "warning", fake_warning):
            await producer._read_pipe(self.TextProcess())

        desyncs = [w for w in warnings if "desync" in w]
        self.assertEqual(len(desyncs), 1, warnings)
        self.assertIn("Warn", desyncs[0])
        self.assertFalse(any("bad frame length" in w for w in warnings))


if __name__ == "__main__":
    unittest.main()
