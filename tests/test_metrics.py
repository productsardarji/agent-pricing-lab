"""Unit tests for the success metrics in pricing/workbench.sql.

Each test loads a tiny run log written by hand, so the right answer can be
worked out on paper, then checks the SQL gets the same number.

  python3 -m unittest discover tests
"""
import os
import sys
import unittest

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "pricing"))
import lab  # noqa: E402

COLS = ["run_id", "sample", "agent_version", "email_id", "format", "email_class", "tier", "mode", "path",
        "model_calls", "tool_calls", "input_tokens", "cached_input_tokens", "output_tokens", "lines", "decision",
        "outcome", "expected", "lines_correct", "flags", "review_kind", "source"]


def row(eid, cls, decision, outcome, expected, lines_correct, review_kind, version="v2", path=None):
    path = path or ("rules" if cls == "structured" else "model")
    return dict(run_id=f"t-{version}-{eid}", sample="volume", agent_version=version, email_id=eid, format="test",
                email_class=cls, tier="mid", mode="router", path=path, model_calls=int(path == "model"), tool_calls=1,
                input_tokens=0, cached_input_tokens=0, output_tokens=0, lines=1, decision=decision, outcome=outcome,
                expected=expected, lines_correct=lines_correct, flags="", review_kind=review_kind, source="test")


# Five emails, worked out by hand with the default minutes (8 by hand, 3 to check
# a draft, 20 to fix a wrong order) and the Growth mix (40% plain language):
#   neat, entered right                saves 8
#   neat, clean but held with a draft  saves 5     -> neat average 6.5
#   plain, entered right               saves 8
#   plain, entered wrong               saves -12   -> plain average -2
#   not an order                       saves 0 (a person reads it either way)
#   M1 = 0.6 x 6.5 + 0.4 x -2 = 3.1 minutes per order email
RUNS = [
    row("E1", "structured", "touchless", "touchless_correct", "touchless_ok", 1, "none"),
    row("E2", "structured", "review", "review", "touchless_ok", 0, "check_draft"),
    row("E3", "unstructured", "touchless", "touchless_correct", "touchless_ok", 1, "none"),
    row("E4", "unstructured", "touchless", "touchless_wrong", "touchless_ok", 0, "fix_wrong_order"),
    row("E5", "not_an_order", "review", "review", "must_review", 1, "triage", path="rules"),
]


def metrics_for(runs):
    con = lab.connect()
    con.execute("DELETE FROM runs")
    for r in runs:
        con.execute(f"INSERT INTO runs ({', '.join(COLS)}) VALUES ({', '.join('?' * len(COLS))})", [r[c] for c in COLS])
    lab.run_all(con)
    cur = con.execute("SELECT * FROM metrics WHERE tier = 'mid' AND agent_version = 'v2'")
    return dict(zip([c[0] for c in cur.description], cur.fetchone()))


class Metrics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = metrics_for(RUNS)

    def test_m1_minutes_saved_per_order_email(self):
        self.assertAlmostEqual(self.m["m1"], 3.1)

    def test_d1_d2_clean_emails_entered_right(self):
        self.assertAlmostEqual(self.m["d1"], 0.5)          # 1 of 2 clean neat emails
        self.assertAlmostEqual(self.m["d2"], 0.5)          # 1 of 2 clean plain emails (the wrong one doesn't count)

    def test_d3_held_emails_with_a_draft(self):
        self.assertAlmostEqual(self.m["d3"], 1.0)          # the only held order email had a draft

    def test_g1_wilson_upper_bound(self):
        # 1 wrong of 3 entered: point 33.3%, Wilson 95% upper bound 79.2%
        self.assertEqual((self.m["wrong_n"], self.m["entered_n"]), (1, 3))
        self.assertAlmostEqual(self.m["g1"], 0.7923, places=4)

    def test_g4_and_c1(self):
        self.assertEqual(self.m["g4"], 1.0)                # the one must-check email was held
        self.assertEqual(self.m["c1"], 0.0)                # no correct plain-language order was held

    def test_zero_wrong_needs_about_380_orders_to_clear_1_percent(self):
        many = [row(f"N{i}", "structured", "touchless", "touchless_correct", "touchless_ok", 1, "none") for i in range(381)]
        self.assertLessEqual(metrics_for(many)["g1"], 0.01)
        self.assertGreater(metrics_for(many[:370])["g1"], 0.01)


if __name__ == "__main__":
    unittest.main()
