"""Small independent fixtures for the six-file disk-backed calculator."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from haishu.web import large_engine as engine
from haishu.web.staging import stage
from qa.scale_data import generate

SAMPLE = Path(__file__).resolve().parents[1]/'outputs'/'第一阶段_v1.0_20261226'/'复现'/'单据'


class LargeSnapshot(unittest.TestCase):
    def setUp(self):
        self.files = {k:(SAMPLE/(k+'.csv')).read_text(encoding='utf-8-sig')
                      for k in ('controls','rates','orders','items','parcels','invoice')}

    def result(self, when='2026-12-18', **changes):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for k, text in {**self.files, **changes}.items():
                if text is not None:
                    (folder/(k+'.csv')).write_bytes(text.encode())
            return engine.calculate(folder, when, 'S1')

    def test_split_and_sparse_evidence(self):
        data = self.result()
        s = data['summary']
        self.assertEqual((s['raw_cents'],s['due_cents'],s['excess_cents'],s['short_cents']),
                         (2000,1400,600,0))
        self.assertEqual(data['counts']['invoice'],4)
        self.assertEqual([r['_row'] for r in data['tables']['invoice']],[3,5])
        self.assertEqual([r['parcel'] for r in data['tables']['parcels']],['P02'])
        self.assertEqual(data['tickets'][0]['source_rows'],[3,5])
        self.assertEqual(data['tickets'][0]['orders'],['H1001'])
        self.assertEqual(data['results']['fulfillment'][0]['shipped'],3)
        self.assertEqual(data['results']['charges'][0]['row'],3)
        self.assertEqual(data['results']['charges'][0]['amount_cents'],600)
        self.assertEqual(json.loads(data['results']['charges'][0]['allocations']),[['H1001','L01',1]])
        self.assertFalse(any(data['candidates'].values()))
        self.assertEqual(json.loads(json.dumps(data)),data)

    def test_zero_total_keeps_positive_and_negative(self):
        b = self.result(invoice=self.files['invoice'].replace('6.00','0.00',1),
                        controls=self.files['controls'].replace('20.00','14.00'))
        s = b['summary']
        self.assertEqual((s['raw_cents'],s['due_cents'],s['excess_cents'],s['short_cents']),
                         (1400,1400,600,600))
        self.assertEqual({(t['parcel'],t['code'],t['cap_cents']) for t in b['tickets']},
                         {('P01','SHORT',0),('P02','EXCESS',600)})

    def test_missing_and_absent_fees(self):
        bill = self.files['invoice'].splitlines()
        lines = '\n'.join([bill[0],bill[2],bill[3]])
        with self.assertRaises(ValueError):
            self.result(invoice=lines)
        b = self.result(invoice=lines,controls=self.files['controls'].replace('4,20.00','2,8.00'))
        t, = b['tickets']
        self.assertEqual((t['parcel'],t['code'],t['lines'],t['orders']),('P01','SHORT',[],['H1001']))
        self.assertEqual(b['summary']['short_cents'],600)

    def test_canonical_order_and_date_are_distinct(self):
        initial = self.result()
        def invert(s):
            head,*rows = s.splitlines()
            return '\r\n'.join(','.join(reversed(row.split(','))) for row in (head,*reversed(rows)))
        shuffled = self.result(**{k:invert(v) for k,v in self.files.items()})
        self.assertEqual(shuffled['fingerprint'],initial['fingerprint'])
        self.assertNotEqual(shuffled['files']['invoice']['sha256'],initial['files']['invoice']['sha256'])
        self.assertEqual(shuffled['tickets'][0]['source_rows'],[4,2])
        self.assertNotEqual(self.result('2026-11-25')['fingerprint'],initial['fingerprint'])
        revised = self.result(parcels=self.files['parcels'].replace('Z02','Z42'))
        self.assertNotEqual(revised['fingerprint'],initial['fingerprint'])
        with self.assertRaises(ValueError):
            self.result('2026-11-24')

    def test_tariff_boundary_and_cents(self):
        packs = self.files['parcels'].replace('11-18T15:00:00','11-30T23:59:59')
        packs = packs.replace('11-18T16:00:00','12-01T00:00:00')
        b = self.result(parcels=packs, invoice=self.files['invoice'].replace('11-25','12-02'),
                        controls=self.files['controls'].replace('11-25','12-02'))
        self.assertEqual(b['summary']['due_cents'],1500)
        self.assertEqual(b['results']['findings'][0]['rate'],'V2')
        b = self.result(rates=self.files['rates'].replace('6.00,2.00','6.01,2.02'))
        s = b['summary']
        self.assertEqual((s['due_cents'],s['excess_cents'],s['short_cents']),(1404,599,3))

    def test_every_business_key_unique(self):
        for k in ('invoice','orders','items','parcels'):
            f = self.files[k]
            with self.subTest(k=k), self.assertRaisesRegex(ValueError,'业务键重复'):
                self.result(**{k:f.rstrip()+'\n'+f.splitlines()[1]})

    def test_reject_invalid_evidence(self):
        cases = [('parcels','Z01',''),('parcels','W1','W2'),('invoice','USD','EUR'),
                 ('items','SALE','RESEND'),('items','S1','S2'),('orders','S1','S2'),
                 ('items','P01','P99'),('items','H1001','X'),('items',',2,SALE',',1,SALE'),
                 ('invoice','T01','T99'),('invoice','P01','P99'),('invoice','P01',''),
                 ('invoice','6.00','6.001'),
                 ('invoice','BASE','EXTRA'),('controls','COMPLETE','PARTIAL'),
                 ('invoice','11-25','11-17'),('orders','KIT','X'*257),
                 ('rates','2026-11-01','2026-11-23'),('rates','C1-1/C1-2',''),
                 ('invoice','T01','"T0\n1"')]
        for k,old,new in cases:
            with self.subTest(k=k,old=old,new=new),self.assertRaises(ValueError):
                self.result(**{k:self.files[k].replace(old,new,1)})
        with self.assertRaises(ValueError):
            self.result(rates=self.files['rates']+self.files['rates'].splitlines()[1])
        with self.assertRaises(ValueError):
            self.result(rates=None)
        with self.assertRaises(ValueError):
            self.result(credits='unsupported')

    def test_expansion_limits(self):
        for key,value in [('MAX_ROWS',3),('MAX_FINDINGS',0),('MAX_GROUP',1),
                          ('MAX_LINKS',1),('MAX_EVIDENCE',16)]:
            with self.subTest(key=key),patch.object(engine,key,value),self.assertRaises(ValueError):
                self.result()

    def test_generated_fixture_and_small_stage_agree(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            expected = generate(folder,250,5)
            small = stage({p.name:p.read_bytes() for p in folder.glob('*.csv')},'2026-12-18')
            data = engine.calculate(folder,'2026-12-18','S1')
            self.assertEqual(data['counts'],expected['counts'])
            self.assertEqual(data['files'],small['files'])
            self.assertEqual(data['summary'],small['summary'])
            self.assertEqual(data['summary']['raw_cents'],130000)
            self.assertEqual(len(data['tickets']),4)
            self.assertEqual([{k:v for k,v in t.items() if k!='source_rows'} for t in data['tickets']],
                             small['tickets'])
            self.assertEqual(data['results']['findings'],
                             [r for r in small['results']['findings'] if r['code']!='OK'])
            with self.assertRaises(ValueError):
                engine.calculate(folder,'2026-12-18','S1')


if __name__ == '__main__':
    unittest.main()
