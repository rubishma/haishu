"""Black-box accounting regressions. The fixture only reads and writes CLI files."""
import unittest

from tests import test_acceptance as cli


class EvidenceIdentity(unittest.TestCase):
    def setUp(self):
        self.case = cli.Acceptance()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.credits = self.case.data["credits"]

    def test_credit_identity_cannot_reuse_a_settlement(self):
        first, second = self.credits
        second["settlement"] = first["settlement"]
        before = self.case.invoke("2026-12-07")
        self.case.totals(before, confirmed=600, applied=400, outstanding=200)
        for _ in range(2):
            run = self.case.invoke("2026-12-18")
            meta = self.case.meta(run)
            self.assertEqual(meta["outcome"], "REVIEW")
            self.case.totals(run, confirmed=600, applied=0, outstanding=600, net=2000)
            rejected = cli.read_rows(run / "rejected.csv")
            self.assertEqual({r["row"] for r in rejected if r["code"] == "SHARED_PROOF"},
                             {"2", "3"})
            self.credits.reverse()
        repeat = self.case.invoke("2026-12-07")
        self.case.totals(repeat, confirmed=600, applied=400, outstanding=200)

    def test_changed_proof_cannot_hide_an_identity_conflict(self):
        first, second = self.credits
        self.credits.append(dict(second, settlement=first["settlement"]))
        run = self.case.invoke("2026-12-18")
        self.case.totals(run, confirmed=600, applied=0, outstanding=600, net=2000)
        self.assertEqual(self.case.meta(run)["outcome"], "REVIEW")

    def test_repeat_rows_keep_one_copy_per_credit(self):
        self.credits.extend(list(reversed(self.credits)))
        run = self.case.invoke("2026-12-18")
        self.case.totals(run, confirmed=600, applied=600, outstanding=0, net=1400)
        self.assertEqual(self.case.meta(run)["outcome"], "COMPLETE")
