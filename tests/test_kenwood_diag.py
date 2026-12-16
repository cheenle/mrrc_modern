"""Diagnostic script CLI and identity judgement (no radio attached)."""
import unittest

from _diag_kenwood import build_parser, evaluate_identity, probes_for


class ParserTests(unittest.TestCase):
    def test_model_choices_and_port(self):
        args = build_parser().parse_args(["--model", "ts590", "--port", "/dev/ttyUSB0"])
        self.assertEqual(args.model, "ts590")
        self.assertEqual(args.port, "/dev/ttyUSB0")

    def test_bad_model_rejected(self):
        with self.assertRaises(SystemExit):
            build_parser().parse_args(["--model", "ft710", "--port", "x"])


class IdentityTests(unittest.TestCase):
    def test_matches(self):
        ok, msg = evaluate_identity("021", "021", "Kenwood TS-590S")
        self.assertTrue(ok, msg)

    def test_mismatch_names_both(self):
        ok, msg = evaluate_identity("023", "021", "Kenwood TS-590S")
        self.assertFalse(ok)
        self.assertIn("023", msg)
        self.assertIn("021", msg)

    def test_silent(self):
        ok, msg = evaluate_identity(None, "010", "Kenwood TS-450SAT")
        self.assertFalse(ok)


class ProbeListTests(unittest.TestCase):
    def test_ts590_reads_sm0_and_ex_menus(self):
        cmds = [c for c, _t in probes_for("ts590")]
        self.assertIn("SM0", cmds)
        self.assertIn("EX0630000", cmds)
        self.assertIn("PC", cmds)
        self.assertIn("AC", cmds)

    def test_ts450_reads_old_sm_and_fl(self):
        cmds = [c for c, _t in probes_for("ts450")]
        self.assertIn("SM", cmds)
        self.assertIn("FL", cmds)
        self.assertIn("IF", cmds)
        self.assertNotIn("SM0", cmds)
        self.assertNotIn("PS", cmds)

    def test_probes_are_read_only(self):
        for model in ("ts590", "ts450"):
            for cmd, _t in probes_for(model):
                for forbidden in ("TX", "AC111", "PC0", "PC1", "PS1"):
                    if cmd == forbidden:
                        self.fail(f"{model}: probe {cmd} is not read-only")


if __name__ == "__main__":
    unittest.main()
