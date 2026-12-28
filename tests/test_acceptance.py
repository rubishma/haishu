"""端到端验收。只通过 CLI、CSV 和 JSON 观察行为，不导入核算模块。

金额均为整数美分，预期由题面逐项列出。每项测试使用隔离目录，
仅重传、历史回看和失败恢复场景在同一测试内复用结果目录。
"""
import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "outputs" / "第一阶段_v1.0_20261226" / "复现" / "单据"
DAY = "2026-11-25"


def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def write_rows(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


class Acceptance(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="haishu_")
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name) / "模拟输入"
        self.out = Path(tmp.name) / "核查结果"
        self.source.mkdir()
        self.data = {p.stem: read_rows(p) for p in SAMPLE.glob("*.csv")}
        self.runs = set()

    def without_finance(self):
        for key in ("receipts", "credits"):
            self.data.pop(key, None)

    def basic(self):
        self.without_finance()
        self.data["invoice"] = self.data["invoice"][:2]
        self.data["parcels"][1].update(remote="0", proof="Z01")
        self.data["controls"][0].update(rows="2", sum="12.00")

    def invoke(self, day=DAY, expected=0, invoice=None, correction=False):
        for key, rows in self.data.items():
            write_rows(self.source / (key + ".csv"), rows)
        cmd = [sys.executable, "-B", "-m", "haishu", "reconcile",
               "--source", str(self.source), "--as-of", day, "--out", str(self.out)]
        if invoice is not None:
            cmd += ["--invoice", str(invoice)]
        if correction:
            cmd += ["--correction", str(self.source / "alternative.csv")]
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                              encoding="utf-8-sig", timeout=30,
                              env=dict(os.environ, PYTHONUTF8="1"))
        self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
        self.assertTrue(proc.stdout.strip(), proc.stderr)
        location = Path(json.loads(proc.stdout.strip().splitlines()[-1])["run_dir"])
        self.assertTrue(location.is_absolute())
        self.assertTrue(location.is_dir())
        self.assertEqual(location.resolve().parent, self.out.resolve())
        self.assertNotIn(location, self.runs, "历史批次不可被后续批次覆盖")
        self.runs.add(location)
        meta = self.meta(location)
        if expected:
            self.assertTrue(any(r["code"] for r in read_rows(location / "rejected.csv")))
        else:
            self.assertIsInstance(meta["summary"], dict)
            self.assertIsInstance(meta["replay"], bool)
            for name in ("findings", "charges", "balances", "rejected"):
                self.assertTrue((location / (name + ".csv")).is_file(), name)
        return location

    @staticmethod
    def meta(location):
        return json.loads((location / "batch.json").read_text(encoding="utf-8-sig"))

    def totals(self, run, **expected):
        summary = self.meta(run)["summary"]
        for key, value in expected.items():
            self.assertEqual(summary[key + "_cents"], value, (key, summary))

    def discrepancies(self, run):
        findings = read_rows(run / "findings.csv")
        return sorted((r["parcel"], r["fee"], r["code"], int(r["delta_cents"]))
                      for r in findings if r["code"] in ("EXCESS", "SHORT"))

    def test_A01_two_parcels_one_order(self):
        self.basic()
        run = self.invoke()
        self.totals(run, raw=1200, due=1200, delta=0, applied=0, net=1200)
        self.assertEqual(self.discrepancies(run), [])

    def test_A02_charge_conflict_is_not_a_duplicate_import(self):
        run = self.invoke()
        self.totals(run, raw=2000, due=1400, delta=600, confirmed=None, applied=0,
                    outstanding=None, net=2000)
        self.assertCountEqual([r["line"] for r in read_rows(run / "charges.csv")],
                              ["NOV-01", "NOV-02", "NOV-03", "NOV-04"])
        self.assertEqual(self.discrepancies(run), [("P02", "BASE", "EXCESS", 600)])

    def test_A03_replay_renamed_reordered_twice(self):
        original = self.invoke()
        self.assertFalse(self.meta(original)["replay"])
        backup = (original / "batch.json").read_bytes()
        renamed = self.source.parent / "改名 调序.csv"
        for order in ((2, 1, 3, 0), (3, 0, 2, 1)):
            write_rows(renamed, [self.data["invoice"][i] for i in order])
            rerun = self.invoke(invoice=renamed)
            self.assertTrue(self.meta(rerun)["replay"])
            self.totals(rerun, raw=2000, due=1400, delta=600)
            self.assertEqual(len(read_rows(rerun / "charges.csv")), 4)
            self.assertEqual(self.discrepancies(rerun), [("P02", "BASE", "EXCESS", 600)])
        self.assertEqual((original / "batch.json").read_bytes(), backup)

    def test_A04_reshipment_requires_corroboration(self):
        self.without_finance()
        old = self.invoke()
        history = (old / "findings.csv").read_bytes()
        self.data["alternative"][0]["proof"] = "W3"
        pending = self.invoke("2026-11-26", correction=True)
        self.assertNotEqual(self.meta(pending)["summary"]["due_cents"], 2000)
        self.assertTrue(read_rows(pending / "rejected.csv") or self.discrepancies(pending))
        self.data["alternative"][0]["proof"] = "W3+MAP3"
        revised = self.invoke("2026-11-26", correction=True)
        self.totals(revised, raw=2000, due=2000, delta=0)
        self.assertEqual(self.discrepancies(revised), [])
        self.assertEqual((old / "findings.csv").read_bytes(), history)
        self.totals(old, due=1400, delta=600)

    def test_A05_rate_gap_and_overlap_prevent_financial_confirmation(self):
        rates = self.data["rates"]
        overlap = dict(rates[0], version="V91", base="8.00")
        for code, rows in (("RATE_MISSING", rates[1:]), ("RATE_OVERLAP", rates + [overlap])):
            with self.subTest(code=code):
                self.data["rates"] = rows
                run = self.invoke("2026-12-07")
                self.totals(run, raw=2000, due=None, delta=None, applied=0, confirmed=None)
                codes = {r["code"] for r in read_rows(run / "findings.csv")}
                self.assertIn(code, codes)

    def test_A06_local_midnight_selects_new_rate(self):
        self.basic()
        # 同一 UTC 日期，仓库当地日不同。旧包 6 美元，新包 7 美元。
        self.data["parcels"][0]["shipped_at"] = "2026-11-30T23:59:59-08:00"
        self.data["parcels"][1]["shipped_at"] = "2026-12-01T00:00:00-08:00"
        self.data["orders"][0]["due_at"] = "2026-12-01T16:00:00-08:00"
        for row in self.data["invoice"]:
            row["bill_date"] = "2026-12-02"
        self.data["invoice"][1]["amount"] = "7.00"
        self.data["controls"][0].update(issued="2026-12-02", sum="13.00")
        run = self.invoke("2026-12-02")
        self.totals(run, raw=1300, due=1300, delta=0)
        self.assertEqual(self.discrepancies(run), [])

    def test_A07_historical_cutoffs_and_reopening_month_end_view(self):
        first = None
        for day, paid in (("11-30", 0), ("12-06", 0), ("12-07", 400),
                          ("12-17", 400), ("12-18", 600), ("11-30", 0)):
            run = self.invoke("2026-" + day)
            self.totals(run, raw=2000, due=1400, confirmed=600, applied=paid,
                        outstanding=600-paid, net=2000-paid)
            if first is None:
                first = run
                snapshot = (first / "balances.csv").read_bytes()
        self.assertEqual((first / "balances.csv").read_bytes(), snapshot)

    def test_A16_opposite_deltas_survive_zero_total(self):
        self.basic()
        self.data["invoice"] = [dict(self.data["invoice"][0], amount="12.00")]
        self.data["controls"][0]["rows"] = "1"
        run = self.invoke()
        self.totals(run, raw=1200, due=1200, delta=0)
        self.assertEqual(self.discrepancies(run), [
            ("P01", "BASE", "EXCESS", 600), ("P02", "BASE", "SHORT", -600)])

    def test_new_identifiers_new_rates_and_cents(self):
        self.without_finance()
        for table in ("orders", "items"):
            for row in self.data[table]:
                row.update(order_id="001998", item="A-8")
        for table in ("items", "parcels", "invoice"):
            for row in self.data[table]:
                row["parcel"] = "BOX-" + row["parcel"]
        self.data["rates"][0].update(base="3.13", remote="1.05")
        for i, row in enumerate(self.data["invoice"]):
            row.update(invoice="B99", line="INV-" + str(10+i),
                       amount=("3.13", "3.13", "1.05", "0.87")[i])
        self.data["controls"][0].update(invoice="B99", sum="8.18")
        run = self.invoke()
        self.totals(run, raw=818, due=731, delta=87, net=818)
        self.assertEqual(self.discrepancies(run), [("BOX-P02", "BASE", "EXCESS", 87)])

    def test_bad_currency_and_invalid_amounts(self):
        for field, bad in (("currency", "EUR"), ("amount", "6.001"),
                           ("amount", "NaN"), ("amount", "-6.00")):
            with self.subTest(field=field, value=bad):
                row = self.data["invoice"][0]
                old, row[field] = row[field], bad
                try:
                    self.invoke(expected=2)
                finally:
                    row[field] = old

    def test_missing_column(self):
        for row in self.data["invoice"]:
            del row["amount"]
        self.invoke(expected=2)

    def test_control_count_and_sum(self):
        for key, bad in (("rows", "3"), ("sum", "20.01")):
            with self.subTest(key=key):
                control = self.data["controls"][0]
                old, control[key] = control[key], bad
                try:
                    self.invoke(expected=2)
                finally:
                    control[key] = old

    def test_same_line_revised_does_not_replace_accepted_batch(self):
        old = self.invoke()
        snapshot = (old / "charges.csv").read_bytes()
        self.data["invoice"][3]["amount"] = "8.00"
        self.data["controls"][0]["sum"] = "22.00"
        rejected = self.invoke(expected=2)
        self.assertIn("REVISION_PENDING", {r["code"] for r in read_rows(rejected / "rejected.csv")})
        self.assertEqual((old / "charges.csv").read_bytes(), snapshot)
        self.data["invoice"][3]["amount"] = "6.00"
        self.data["controls"][0]["sum"] = "20.00"
        recovered = self.invoke()
        self.assertTrue(self.meta(recovered)["replay"])
        self.totals(recovered, raw=2000, due=1400, delta=600)


if __name__ == "__main__":
    unittest.main()
