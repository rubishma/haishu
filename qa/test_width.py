"""Black-box synthetic CSV layout tests, no carrier-specific compatibility claim.

Run python -B -m unittest qa.test_width -v. Fresh test directories are kept in
work/scale-data so the raw inputs, command log and accounting snapshots are auditable.
"""
import csv
import hashlib
import json
import subprocess
import sys
import unittest
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]

# An independent fixture: no imports from the layout adapter or accounting engine.
SUPPORT = {
    'orders': 'shop,order_id,item,sku,qty,cancelled,due_at\n' + ''.join(
        f'S1,O{i},L,S{i},1,0,2026-11-24T11:00:00-08:00\n' for i in (1,2,3)),
    'parcels': 'warehouse,parcel,carrier,track,shipped_at,remote,proof,service\n' + ''.join(
        f'W1,P{i},C1,T{i},2026-11-10T11:00:00-08:00,0,Z{i},SHIP{i}\n' for i in (1,2,3)),
    'items': 'shop,order_id,item,warehouse,parcel,units,kind\n' + ''.join(
        f'S1,O{i},L,W1,P{i},1,SALE\n' for i in (1,2,3)),
    'rates': 'carrier,service,version,start,stop,currency,base,remote,clause\n' + ''.join(
        f'C1,SHIP{i},V{i},2026-11-01,2026-12-01,USD,{i}0.00,0.00,CT{i}\n' for i in (1,2,3)),
    'controls': 'account,invoice,rows,sum,currency,coverage,issued\nAC1,SIM1,3,63.00,USD,COMPLETE,2026-11-26\n',
    'receipts': 'receipt,account,invoice,line,currency,accepted,on_date,basis\n'
                'ACK1,AC1,SIM1,L2,USD,3.00,2026-11-28,PROOF1\n',
}
CREDIT = ('credit,account,ref_invoice,ref_line,signed_amount,currency,effective,recorded,settlement\n'
          'CR1,AC1,SIM1,L2,-3.00,USD,2026-12-02,2026-12-04,SET1\n')


def wide(layout):
    width = int(layout[1:])
    # Positions are zero-based only in this independent producer.
    slots = [0,1,4,16,40,78,91,width-46,width-5,width-1]
    def project(data, header=False):
        row = [f'reserved_{k:03}' if header else '' for k in range(1,width+1)]
        for index, value in zip(slots, data):
            row[index] = value
        return row
    rows = []
    if layout[0] == 'H':
        labels = 'synthetic_layout account invoice line parcel track fee amount currency bill_date'
        rows.append(project(labels.split(), True))
    for i, price in enumerate(('10.00','23.00','30.00'),1):
        rows.append(project([f'SYNTH-{width}','AC1','SIM1',f'L{i}',f'P{i}',f'T{i}',
                             'BASE',price,'USD','2026-11-26']))
    return rows


class Width(unittest.TestCase):
    def setUp(self):
        self.home = ROOT / 'work' / 'scale-data' / ('width-'+uuid4().hex[:10])
        self.source = self.home / 'input'
        self.out = self.home / 'results'
        self.source.mkdir(parents=True)
        self.original = self.source / 'wide.csv'
        for k,v in SUPPORT.items():
            (self.source / (k+'.csv')).write_text(v, encoding='ascii')
        print(self.id(),self.home.name,flush=True)

    def write(self, rows):
        with self.original.open('w',encoding='utf-8-sig',newline='') as stream:
            csv.writer(stream).writerows(rows)

    def invoke(self, layout, as_of='2026-12-18', expected=0):
        args = ['-X','utf8','-B','-m','haishu.wide','--layout',layout,'--source',str(self.source),
                '--out',str(self.out),'--as-of',as_of]
        data = self.original.read_bytes()
        proc = subprocess.run([sys.executable]+args, cwd=ROOT, capture_output=True,
                              text=True, encoding='utf8',timeout=30)
        with (self.home / 'commands.jsonl').open('a',encoding='utf8') as stream:
            record = dict(command=args,code=proc.returncode,expected=expected,
                          stdout=proc.stdout,stderr=proc.stderr)
            stream.write(json.dumps(record,ensure_ascii=False)+'\n')
        self.assertEqual(proc.returncode,expected,proc.stdout+proc.stderr)
        self.assertEqual(self.original.read_bytes(),data)
        if not proc.stdout:
            self.assertNotEqual(expected,0)
            return None
        result = json.loads(proc.stdout)
        dest = Path(result['run_dir'])
        mapping = json.loads(Path(result['synthetic_mapping']).read_text('utf8'))
        batch = json.loads((dest / 'batch.json').read_text('utf8'))
        self.assertEqual(mapping['source_sha256'],hashlib.sha256(data).hexdigest())
        self.assertEqual(mapping['mapped_sha256'],batch['inputs']['invoice']['sha256'])
        self.assertEqual(mapping['input_first_data_row'],1 if layout=='N270' else 2)
        self.assertEqual(mapping['rows'],3)
        return batch, dest

    def test_three_layouts_and_independent_credit(self):
        for i, layout in enumerate(['H250','H270','N270']):
            with self.subTest(layout=layout):
                self.write(wide(layout))
                batch, dest = self.invoke(layout)
                self.assertEqual(batch['outcome'],'COMPLETE')
                self.assertEqual(batch['new_charge_count'],0 if i else 3)
                self.assertEqual(batch['replay'],i>0)
                with (dest/'findings.csv').open(encoding='utf-8-sig') as f:
                    actual = [(r['parcel'],int(r['actual_cents']),int(r['due_cents']),r['code'])
                              for r in csv.DictReader(f)]
                self.assertEqual(actual,[('P1',1000,1000,'OK'),('P2',2300,2000,'EXCESS'),
                                         ('P3',3000,3000,'OK')])
                summary = batch['summary']
                self.assertEqual([summary[k] for k in ('raw_cents','due_cents','confirmed_cents',
                    'applied_cents','outstanding_cents','net_cents','status')],
                    [6300,6000,300,0,300,6300,'待抵扣'])
        (self.source/'credits.csv').write_text(CREDIT,encoding='ascii')
        before,_ = self.invoke('N270',as_of='2026-12-03')
        self.assertEqual(before['summary']['outstanding_cents'],300)
        for layout in ['N270','N270','H250','H270']:
            self.write(wide(layout))
            batch,dest = self.invoke(layout)
            self.assertEqual((batch['new_charge_count'],batch['actual_rows']),(0,3))
            summary = batch['summary']
            self.assertEqual([summary[k] for k in ('raw_cents','due_cents','confirmed_cents',
                'applied_cents','outstanding_cents','net_cents','status')],
                [6300,6000,300,300,0,6000,'结清'])
            with (dest/'balances.csv').open(encoding='utf-8-sig') as f:
                balance, = csv.DictReader(f)
            self.assertEqual((balance['line'],balance['credits']),('L2','CR1'))

    def test_bad_layouts_never_publish(self):
        wrong = wide('H250')
        wrong[0][1],wrong[0][4] = wrong[0][4],wrong[0][1]
        shifted = wide('N270')
        shifted[0][204],shifted[0][224] = shifted[0][224],''
        mixed = wide('H270')
        mixed[-1].pop()
        unknown = wide('H270')
        unknown[1][100] = 'unmapped'
        for layout, rows in [('H250',wrong), ('H270',wide('H260')), ('N270',shifted),
                             ('H270',mixed), ('N270',wide('H270')), ('H250',wide('N250')),
                             ('H270',unknown), ('H260',wide('H260'))]:
            self.write(rows)
            self.assertIsNone(self.invoke(layout,expected=2))
            self.assertFalse((self.out/'latest.json').exists())

    def test_changed_line_cannot_replace_baseline(self):
        rows = wide('N270')
        self.write(rows)
        baseline,_ = self.invoke('N270')
        rows[0][224],rows[1][224] = '11.00','22.00'
        self.write(rows)
        blocked,_ = self.invoke('N270',expected=2)
        self.assertEqual(blocked['outcome'],'BLOCKED')
        current = json.loads((self.out/'latest.json').read_text('utf8'))
        self.assertEqual(current['run_id'],baseline['run_id'])


if __name__=='__main__':
    unittest.main()
