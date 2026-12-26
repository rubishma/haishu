"""Independent synthetic fixtures for phase two financial controls."""
import copy
import unittest

from haishu.finance import settle


class FinancialProjection(unittest.TestCase):
    def setUp(self):
        self.limit = {("A", "I", "L"): ("G", 800), ("A", "I", "M"): ("G", 800)}
        self.ack = dict(receipt="R", account="A", invoice="I", line="L",
                        accepted="8.00", currency="USD", basis="OK",
                        on_date="2025-11-28", _row=2)
        self.first = dict(credit="C1", account="A", ref_invoice="I", ref_line="L",
                          signed_amount="-5.00", currency="USD", effective="2025-12-02",
                          recorded="2025-12-03", settlement="S", _row=2)
        self.second = dict(self.first, credit="C2", signed_amount="-3", settlement="T",
                           effective="2025-12-05", recorded="2025-12-06", _row=3)
        self.undo = dict(reversal="U", credit="C2", effective="2025-12-06",
                         recorded="2025-12-08", proof="P", _row=2)
        self.t = dict(receipts=[self.ack], credits=[self.first, self.second],
                      reversals=[self.undo])

    def calc(self, day="2025-12-31"):
        balances, issues, totals = settle(self.t, day, self.limit)
        self.issues = issues
        self.codes = {i["code"] for i in issues}
        self.balances = balances
        return totals

    def test_known_time_and_no_mutation(self):
        before = copy.deepcopy(self.t)
        for day, expected, status in [
            ("2025-11-27", None, None), ("2025-11-30", 800, "待抵扣"),
            ("2025-12-02", 800, "待抵扣"), ("2025-12-03", 300, "部分抵扣"),
            ("2025-12-06", 0, "结清"), ("2025-12-08", 300, "重开"),
            ("2025-12-07", 0, "结清")
        ]:
            with self.subTest(day=day):
                t = self.calc(day)
                self.assertFalse(self.issues)
                self.assertEqual(t["outstanding_cents"], expected)
                self.assertEqual(t["reversed"], status == "重开")
                self.assertEqual(self.balances[0]["status"] if self.balances else None, status)
        self.assertEqual(self.t, before)

    def test_repeat_idempotent(self):
        expected = self.calc()
        for name, rows in self.t.items():
            self.t[name] = [dict(r, _row=9) for r in reversed(rows)] + rows
        self.assertEqual(self.calc(), expected)
        self.assertFalse(self.issues)

    def test_orphan_does_not_reduce_balance(self):
        self.second["ref_line"] = ""
        self.t["reversals"] = []
        self.t["credits"].append(dict(self.first, _row=5))
        self.assertEqual(self.calc()["outstanding_cents"], 300)
        self.assertEqual(self.codes, {"UNASSIGNED_CREDIT"})
        self.assertEqual(self.issues[0]["row"], 3)

    def test_unsupported_acknowledgements(self):
        for change, code in [({"basis": ""}, "MISSING_BASIS"),
                             ({"accepted": "8.01"}, "OVER_ACCEPTED"),
                             ({"account": "Z"}, "UNMATCHED_RECEIPT")]:
            with self.subTest(change=change):
                self.t["receipts"] = [dict(self.ack, **change)]
                t = self.calc()
                self.assertIsNone(t["confirmed_cents"])
                self.assertEqual(t["applied_cents"], 0)
                self.assertIn(code, self.codes)

    def test_claim_cannot_exceed_charge(self):
        self.t["invoice"] = [dict(account="A", invoice="I", line="L", amount="6.00")]
        self.assertIsNone(self.calc()["confirmed_cents"])
        self.assertIn("OVER_ACCEPTED", self.codes)

    def test_same_group_limit(self):
        self.t["receipts"].append(dict(self.ack, receipt="R2", line="M", accepted="1"))
        self.assertIsNone(self.calc()["confirmed_cents"])
        self.assertIn("OVER_ACCEPTED", self.codes)
        self.ack["accepted"] = "7.00"
        self.assertEqual(self.calc()["confirmed_cents"], 800)
        self.assertEqual(len(self.balances), 2)

    def test_multiple_receipts_for_one_line(self):
        self.ack["accepted"] = "2.50"
        self.t["receipts"].append(dict(self.ack, receipt="R2"))
        self.assertIsNone(self.calc()["confirmed_cents"])
        self.assertIn("AMBIGUOUS", self.codes)

    def test_conflicting_version_does_not_leak_into_prior_snapshot(self):
        self.t["credits"].append(dict(self.first, recorded="2025-12-30", signed_amount="-1"))
        self.assertEqual(self.calc("2025-12-03")["applied_cents"], 500)
        self.assertFalse(self.issues)
        self.assertEqual(self.calc()["applied_cents"], 0)
        self.assertIn("REVISION_PENDING", self.codes)

    def test_bad_dates_money_and_currency_block(self):
        for k, v in (("currency", "EUR"), ("effective", "2025-12-04"),
                     ("recorded", "2025-02-29"), ("signed_amount", "-0.001"),
                     ("signed_amount", "1e3"), ("signed_amount", "5.00"),
                     ("signed_amount", "-0.00"), ("credit", "")):
            with self.subTest(k=k, v=v):
                self.t["credits"] = [dict(self.first, **{k: v})]
                self.assertEqual(self.calc()["applied_cents"], 0)
                self.assertEqual(self.issues[0]["severity"], "BLOCK")

    def test_same_day_overflow_order_independent(self):
        self.second.update(recorded=self.first["recorded"], effective=self.first["effective"],
                           signed_amount="-4")
        self.t["reversals"] = []
        for _ in range(2):
            self.assertEqual(self.calc()["applied_cents"], 0)
            self.assertEqual(self.codes, {"OVER_CREDIT"})
            self.t["credits"].reverse()

    def test_bad_or_missing_evidence(self):
        self.first["settlement"] = ""
        self.undo["proof"] = ""
        self.assertEqual(self.calc()["applied_cents"], 300)
        self.assertEqual(self.codes, {"UNASSIGNED_CREDIT", "INVALID_REVERSAL"})

    def test_duplicate_reversal(self):
        self.t["reversals"].append(dict(self.undo, reversal="U2"))
        self.assertEqual(self.calc()["outstanding_cents"], 300)
        self.assertEqual(self.codes, {"DUPLICATE_REVERSAL"})

    def test_invalid_reversal_cannot_close(self):
        self.undo["effective"] = "2025-12-04"
        self.assertEqual(self.calc()["applied_cents"], 800)
        self.assertEqual(self.balances[0]["status"], "待复核")
        self.assertEqual(self.codes, {"INVALID_REVERSAL"})

    def test_replacement_after_reversal(self):
        self.t["credits"].append(dict(self.second, credit="C3", settlement="T2",
                                      recorded="2025-12-09"))
        t = self.calc()
        self.assertFalse(t["reversed"])
        self.assertEqual(t["outstanding_cents"], 0)
        self.assertFalse(self.issues)

    def test_cent_math(self):
        self.first["signed_amount"] = "-0.01"
        self.second["signed_amount"] = "-7.99"
        self.assertEqual(self.calc("2025-12-07")["outstanding_cents"], 0)
        self.assertEqual(self.calc()["outstanding_cents"], 799)

    def test_no_input(self):
        self.t = {}
        self.assertEqual(self.calc(), dict(confirmed_cents=None, applied_cents=0,
                                           outstanding_cents=None, reversed=False))
        self.assertFalse(self.issues)


if __name__ == "__main__":
    unittest.main()
