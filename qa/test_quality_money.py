"""CLI black-box regressions for cent precision, evidence time and timezone offsets."""
import unittest

from tests import test_acceptance as cli


class QualityMoney(unittest.TestCase):
    def setUp(self):
        self.case = cli.Acceptance()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.data = self.case.data

    def test_same_credit_reformatted_and_replayed(self):
        # A single signed amount remains four dollars, even if a later export drops trailing zeros.
        self.data['credits'].append(dict(self.data['credits'][0], signed_amount='-4'))
        for _ in range(2):
            result = self.case.invoke('2026-12-07')
            self.case.totals(result,confirmed=600,applied=400,outstanding=200,net=1600)
            self.assertFalse(cli.read_rows(result/'rejected.csv'))
            self.data['credits'].reverse()

    def test_same_receipt_reformatted_and_replayed(self):
        self.data['receipts'].append(dict(self.data['receipts'][0], accepted='006.0'))
        result = self.case.invoke('2026-12-18')
        self.case.totals(result,confirmed=600,applied=600,outstanding=0,net=1400)
        self.assertFalse(cli.read_rows(result/'rejected.csv'))

    def test_actual_revision_remains_quarantined_on_knowledge_date(self):
        self.data['credits'].append(dict(self.data['credits'][0],
            signed_amount='-4.01',recorded='2027-01-01'))
        for cutoff, applied in [('2026-12-31',600),('2027-01-01',200),('2026-12-31',600)]:
            result = self.case.invoke(cutoff)
            self.case.totals(result,confirmed=600,applied=applied,outstanding=600-applied)
            self.assertEqual({r['code'] for r in cli.read_rows(result/'rejected.csv')},
                             {'REVISION_PENDING'} if applied==200 else set())

    def test_one_cent_rollover_and_reversal(self):
        first, second = self.data['credits']
        first['signed_amount'] = '-5.99'
        second.update(signed_amount='-0.01',effective='2026-12-31',recorded='2027-01-01')
        self.data['reversals'] = [dict(reversal='R',credit=second['credit'],
            effective='2027-01-01',recorded='2027-01-02',proof='REV')]
        for cutoff, paid in [('2026-12-31',599),('2027-01-01',600),('2027-01-02',599)]:
            result = self.case.invoke(cutoff)
            self.case.totals(result,applied=paid,outstanding=600-paid,net=2000-paid)

    def test_invalid_offset_minutes(self):
        for key, field in [('parcels','shipped_at'),('orders','due_at')]:
            row = self.data[key][0]
            old = row[field]
            for zone in ['-08:75','+00:60']:
                with self.subTest(key=key,zone=zone):
                    row[field] = old[:-6]+zone
                    result = self.case.invoke('2026-12-18',expected=2)
                    self.assertIn('INVALID',{r['code'] for r in cli.read_rows(result/'rejected.csv')})
            row[field] = old

    def test_large_legal_rate_total_is_exact_in_cli(self):
        # 91 * 99,999,999,999,999 cents is odd, beyond a JavaScript precise integer.
        self.case.without_finance()
        self.data['orders'][0]['qty'] = '91'
        parcel, item = self.data['parcels'][0], self.data['items'][0]
        self.data['parcels'] = [dict(parcel,parcel='P'+str(i),track='T'+str(i)) for i in range(91)]
        self.data['items'] = [dict(item,parcel='P'+str(i),units='1') for i in range(91)]
        self.data['invoice'] = [dict(self.data['invoice'][0],parcel='P0',track='T0',amount='0.00')]
        self.data['controls'][0].update(rows='1',sum='0.00')
        self.data['rates'][0]['base'] = '999999999999.99'
        result = self.case.invoke('2026-12-18')
        self.case.totals(result,raw=0,due=9099999999999909,short=9099999999999909,excess=0)
        self.assertIn('$90,999,999,999,999.09',(result/'report.html').read_text(encoding='utf-8'))

    def test_equal_amount_different_source_stays_conflicting(self):
        # Same identifier and amount, but distinct source lines or proof, must not be merged.
        self.data['credits'].append(dict(self.data['credits'][0], signed_amount='-4', ref_line='NOV-02'))
        self.data['receipts'].append(dict(self.data['receipts'][0], accepted='6', basis='OTHER'))
        result = self.case.invoke('2026-12-07')
        self.case.totals(result,confirmed=None,applied=0,outstanding=None)
        self.assertEqual({(r['file'],r['row']) for r in cli.read_rows(result/'rejected.csv')
                          if r['code']=='REVISION_PENDING'},
                         {('receipts.csv','2'),('receipts.csv','3'),('credits.csv','2'),('credits.csv','4')})

    def test_invisible_references_cannot_validate_evidence(self):
        for name, field, bad in [('invoice','line','NOV-\u200b01'),('parcels','proof','\u200b'),('receipts','basis','\u0301'),
                                 ('credits','settlement','\ufeff'),
                                 ('rates','clause','\u202e')]:
            with self.subTest(table=name, field=field):
                row = self.data[name][0]
                old, row[field] = row[field], bad
                try:
                    result = self.case.invoke('2026-12-18',expected=2)
                    self.assertIn(name+'.csv',{r['file'] for r in cli.read_rows(result/'rejected.csv')
                                               if r['code'] in ('INVALID','INVALID_FINANCE')})
                finally:
                    row[field] = old

    def test_future_bad_proof_does_not_erase_earlier_partial(self):
        self.data['credits'][1]['settlement'] = '\u200b'
        result = self.case.invoke('2026-12-07')
        self.case.totals(result,confirmed=600,applied=400,outstanding=200)
        self.case.invoke('2026-12-18',expected=2)
