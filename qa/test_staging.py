"""Stage-only tests: no database, external files or network."""
import csv
import io
import json
from pathlib import Path
import unittest

from haishu.web.staging import stage, FILE_LIMIT


SAMPLES = Path(__file__).resolve().parents[1]/'outputs'/'第一阶段_v1.0_20261226'/'复现'/'单据'


def table(raw):
    return list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))


def encode(rows):
    f = io.StringIO()
    w = csv.DictWriter(f,fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
    return f.getvalue().encode('utf-8')


class StageImport(unittest.TestCase):
    def setUp(self):
        self.files = {p.name:p.read_bytes() for p in SAMPLES.glob('*.csv')}
        self.alt = self.files.pop('alternative.csv')

    def snapshot(self, day='2026-12-18'):
        data = stage(self.files,day)
        self.assertFalse(data['blocked'],data['issues'])
        self.assertEqual(json.loads(json.dumps(data)),data)
        return data

    def test_snapshot(self):
        b = self.snapshot()
        self.assertEqual((b['account'],b['invoice'],b['shop']), ('AC1','INV11','S1'))
        self.assertEqual(len(b['tickets']), 1)
        t = b['tickets'][0]
        self.assertEqual((t['parcel'],t['fee'],t['code'],t['cap_cents']),
                         ('P02','BASE','EXCESS',600))
        self.assertEqual(t['lines'],['NOV-02','NOV-04'])
        self.assertEqual(b['tables']['invoice'][3]['_row'],5)
        self.assertEqual([c['amount_cents'] for c in b['candidates']['credits']],[400,200])
        self.assertEqual(b['candidates']['receipts'][0]['ticket_key'],t['key'])

    def test_reorder_and_key(self):
        a = self.snapshot()
        for name, raw in self.files.items():
            self.files[name] = encode(table(raw)[::-1])
        b = self.snapshot()
        self.assertEqual(a['fingerprint'],b['fingerprint'])
        self.assertEqual(a['tickets'],b['tickets'])
        self.assertNotEqual(a['files']['invoice']['sha256'],b['files']['invoice']['sha256'])
        rates = table(self.files['rates.csv'])
        rates[1]['base'] = '6.10'
        self.files['rates.csv'] = encode(rates)
        c = self.snapshot()
        self.assertNotEqual(c['fingerprint'],a['fingerprint'])
        self.assertIn(a['tickets'][0]['key'],[t['key'] for t in c['tickets']])

    def test_month_end(self):
        for day, count in [('2026-11-30',0),('2026-12-06',0),('2026-12-07',1),
                           ('2026-12-17',1),('2026-12-18',2)]:
            with self.subTest(day=day):
                self.assertEqual(len(self.snapshot(day)['candidates']['credits']),count)

    def test_duplicate_source(self):
        rows = table(self.files['credits.csv'])
        self.files['credits.csv'] = encode(rows+rows)
        self.assertEqual(len(self.snapshot()['candidates']['credits']),2)
        rows[1]['settlement'] = rows[0]['settlement']
        self.files['credits.csv'] = encode(rows)
        b = self.snapshot()
        self.assertFalse(b['candidates']['credits'])
        self.assertIn('SHARED_PROOF',[t['code'] for t in b['tickets']])

    def test_padded_credit_uses_finance_precision(self):
        raw = self.files['credits.csv']
        self.files['credits.csv'] = raw.replace(b'-4.00', b'-0000000000004.00')
        b = self.snapshot()
        self.assertEqual([c['amount_cents'] for c in b['candidates']['credits']], [400, 200])
        self.assertEqual(b['summary']['applied_cents'], 600)

    def test_orphan_and_overcredit(self):
        rows = table(self.files['credits.csv'])
        rows[1]['ref_line'] = 'not-found'
        rows[0]['signed_amount'] = '-6.01'
        self.files['credits.csv'] = encode(rows+rows)
        b = self.snapshot()
        self.assertFalse(b['candidates']['credits'])
        self.assertEqual({t['code'] for t in b['tickets'] if not t['cap_cents']},
                         {'UNASSIGNED_CREDIT','OVER_CREDIT'})

    def test_reversal(self):
        self.files['reversals.csv'] = encode([dict(reversal='undo',credit='DEC-08',
             effective='2026-12-19',recorded='2026-12-19',proof='void')])
        self.assertEqual(len(self.snapshot()['candidates']['credits']),2)
        c = self.snapshot('2026-12-19')['candidates']
        self.assertEqual([r['credit'] for r in c['credits']],['DEC-07'])
        self.assertEqual(c['reversals'][0]['amount_cents'],200)

    def test_correction_and_prior_credit(self):
        self.files['alternative.csv'] = self.alt
        initial = self.snapshot('2026-11-26')
        self.assertEqual(initial['summary']['due_cents'],2000)
        self.assertEqual(initial['tables']['alternative'][0]['known_on'],'2026-11-26')
        self.assertFalse(initial['tickets'])
        b = self.snapshot()
        self.assertFalse(b['candidates']['receipts'])
        self.assertTrue(b['tickets'])
        self.assertFalse(any(t['cap_cents'] for t in b['tickets']))
        self.files['alternative.csv'] = encode([dict(table(self.alt)[0],proof='W3')])
        b = self.snapshot()
        self.assertFalse(any(t['cap_cents'] for t in b['tickets']))
        self.assertIn('CORRECTION_PENDING',{t['code'] for t in b['tickets']})

    def test_missing_and_negative(self):
        rates = table(self.files.pop('rates.csv'))
        b = self.snapshot()
        self.assertFalse(any(t['cap_cents'] for t in b['tickets']))
        self.assertFalse(any(b['candidates'].values()))
        rates[0]['base'] = '15.00'
        self.files['rates.csv'] = encode(rates)
        b = self.snapshot()
        self.assertIn('SHORT',{t['code'] for t in b['tickets']})
        self.assertFalse(any(t['cap_cents'] for t in b['tickets']))

    def test_conflicting_reversal_holds_credit(self):
        self.files['reversals.csv'] = encode([dict(reversal='undo',credit='DEC-07',
             effective='2026-12-19',recorded='2026-12-19',proof='')])
        b = self.snapshot('2026-12-19')
        self.assertEqual([r['credit'] for r in b['candidates']['credits']],['DEC-08'])
        self.assertIn('INVALID_REVERSAL',{t['code'] for t in b['tickets']})

    def test_large_attachment(self):
        items = table(self.files['items.csv'])
        sales = table(self.files['orders.csv'])
        lines = table(self.files['invoice.csv'])
        self.files['items.csv'] = encode(items+[dict(items[1],item=str(i)) for i in range(750)])
        self.files['orders.csv'] = encode(sales+[dict(sales[0],qty='1',item=str(i)) for i in range(750)])
        self.files['invoice.csv'] = encode(lines+[dict(lines[1],line=str(i),amount='0.00') for i in range(750)])
        control = table(self.files['controls.csv'])[0]
        self.files['controls.csv'] = encode([dict(control,rows='754')])
        b = stage(self.files,'2026-12-18')
        self.assertTrue(b['blocked'])
        self.assertIn('LINK_LIMIT',{r['code'] for r in b['issues']})

    def test_block(self):
        inv = self.files['invoice.csv']
        for name, raw in [('../x.csv',b'x'), ('INVOICE.CSV',inv), ('invoice.csv',inv+b'\x00'),
                          ('invoice.csv',inv.replace(b'amount',b'line')),
                          ('invoice.csv',b'x'*(FILE_LIMIT+1)),
                          ('invoice.csv',encode(table(inv)+table(inv)))]:
            with self.subTest(name=name):
                b = stage({**self.files,name:raw},'2026-12-18')
                self.assertTrue(b['blocked'])
                self.assertFalse(b['tickets'])
                self.assertFalse(any(b['candidates'].values()))
        self.assertTrue(stage(self.files,'2026-02-29')['blocked'])
        self.assertTrue(stage({},'2026-12-18')['blocked'])


if __name__ == '__main__':
    unittest.main()
