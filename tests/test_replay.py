"""Fixed reference data stays outside the application. All changes use disposable copies."""
import csv
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
REF = ROOT / 'outputs' / '第一阶段_v1.0_20261226' / '复现'


def read(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def write(path, rows):
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


class Replay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.src = self.base / '模拟 单据'
        shutil.copytree(REF / '单据', self.src)
        self.out = self.base / 'runs'

    def run_cli(self, day='2026-11-25', *args, rc=0):
        p = subprocess.run([sys.executable, '-X', 'utf8', '-B', '-m', 'haishu', 'reconcile',
                            '--source', self.src, '--as-of', day, '--out', self.out, *args],
                           cwd=ROOT, capture_output=True, encoding='utf-8', timeout=30)
        self.assertEqual(p.returncode, rc, p.stdout+p.stderr)
        meta = json.loads(p.stdout.splitlines()[-1])
        self.run_dir = Path(meta['run_dir'])
        return json.loads((self.run_dir/'batch.json').read_text(encoding='utf-8'))

    def test_frozen_amounts(self):
        for file, digest in json.loads((REF/'freeze.json').read_text(encoding='utf-8')).items():
            self.assertEqual(hashlib.sha256((REF/file).read_bytes()).hexdigest(), digest)
        for r in read(REF/'基准/期望.csv'):
            with self.subTest(case=r['scenario']):
                self.out = self.base / r['scenario']
                self.src = self.base / ('data-'+r['scenario'])
                shutil.copytree(REF/'单据', self.src)
                args = []
                if r['scenario'] == 'NORMAL':
                    parcels = read(self.src/'parcels.csv')
                    parcels[1].update(remote='0', proof='Z01')
                    write(self.src/'parcels.csv', parcels)
                    write(self.src/'invoice.csv', read(self.src/'invoice.csv')[:2])
                    ctrl = read(self.src/'controls.csv')
                    ctrl[0].update(rows='2', sum='12.00')
                    write(self.src/'controls.csv', ctrl)
                elif r['scenario'] == 'RESEND':
                    args = ['--correction', self.src/'alternative.csv']
                elif r['scenario'] == 'NORATE':
                    write(self.src/'rates.csv', read(self.src/'rates.csv')[1:])
                elif r['scenario'] == 'REVERSE':
                    write(self.src/'reversals.csv', [dict(reversal='U2', credit='DEC-08',
                          effective=r['as_of'], recorded=r['as_of'], proof='CANCEL2')])
                s = self.run_cli(r['as_of'], *args)['summary']
                for name in 'raw due delta confirmed applied outstanding net'.split():
                    self.assertEqual(s[name+'_cents'], int(r[name])*100 if r[name] else None, name)
                self.assertEqual(s['status'], r['status'])

    def test_revision_and_recovery(self):
        self.run_cli()
        prior = self.run_dir
        old = (prior/'findings.csv').read_bytes()
        lines = read(self.src/'invoice.csv')
        lines[-1]['amount'] = '8.00'
        write(self.src/'invoice.csv', lines)
        ctrl = read(self.src/'controls.csv')
        ctrl[0]['sum'] = '22.00'
        write(self.src/'controls.csv', ctrl)
        self.run_cli(rc=2)
        self.assertIn('REVISION_PENDING', {r['code'] for r in read(self.run_dir/'rejected.csv')})
        self.assertEqual(old,(prior/'findings.csv').read_bytes())
        self.assertEqual(json.loads((self.out/'latest.json').read_text())['run_id'],prior.name)
        shutil.copyfile(REF/'单据/invoice.csv', self.src/'invoice.csv')
        shutil.copyfile(REF/'单据/controls.csv', self.src/'controls.csv')
        self.assertTrue(self.run_cli()['replay'])

    def test_old_tracking_number_and_quantity(self):
        pack = read(self.src/'parcels.csv')
        pack[1]['track'] = 'TNEW'
        write(self.src/'parcels.csv', pack)
        ans = self.run_cli()
        self.assertIsNone(ans['summary']['delta_cents'])
        write(self.src/'tracking.csv',[dict(parcel='P02',track='T02',
              valid_from='2026-11-01',valid_to='2026-11-19')])
        self.assertEqual(self.run_cli()['summary']['delta_cents'],600)
        items = read(self.src/'items.csv')
        items[1]['units']='2'
        write(self.src/'items.csv',items)
        self.run_cli(rc=2)
        self.assertIn('OVER_SHIPPED',{r['code'] for r in read(self.run_dir/'rejected.csv')})

    def test_late_data_conflict(self):
        self.run_cli('2026-12-07')
        b = self.run_cli('2026-12-07','--correction',self.src/'alternative.csv')
        self.assertNotIn(b['summary']['status'],['已结清','结清','排除','正常'])
        self.assertTrue(read(self.run_dir/'rejected.csv'))

    def test_no_reference_dependency(self):
        (self.src/'alternative.csv').unlink()
        self.assertEqual(self.run_cli()['summary']['raw_cents'],2000)
        (self.src/'rates.csv').unlink()
        self.assertIsNone(self.run_cli()['summary']['due_cents'])
        (self.src/'controls.csv').unlink()
        self.run_cli(rc=2)
        self.assertTrue(read(self.run_dir/'rejected.csv'))

    def test_future_credit_cannot_change_month_end(self):
        rows = read(self.src/'credits.csv')
        rows[0]['currency']='EUR'
        write(self.src/'credits.csv',rows)
        self.assertEqual(self.run_cli('2026-11-30')['summary']['outstanding_cents'],600)
        self.run_cli('2026-12-07',rc=2)

    def test_new_package_evidence_dates(self):
        a=read(self.src/'alternative.csv')
        a[0].update(known_on='2026-11-26')
        write(self.src/'alternative.csv',a)
        args=['--correction',self.src/'alternative.csv']
        self.assertEqual(self.run_cli('2026-11-25',*args)['summary']['due_cents'],1400)
        self.assertEqual(self.run_cli('2026-11-26',*args)['summary']['due_cents'],2000)
        a[0].update(fee_line='NOV-03')
        write(self.src/'alternative.csv',a)
        b=self.run_cli('2026-11-26',*args)
        self.assertEqual(b['summary']['corrected'],0)
        self.assertEqual(b['outcome'],'REVIEW')

    def test_missing_tracking_and_ambiguous_reassignment(self):
        lines=read(self.src/'invoice.csv')
        lines[0].update(parcel='')
        write(self.src/'invoice.csv',lines)
        self.assertEqual(self.run_cli()['summary']['due_cents'],1400)
        self.assertEqual(read(self.run_dir/'charges.csv')[0]['method'],'TRACK')
        write(self.src/'tracking.csv',[dict(parcel='P02',track='T01',
              valid_from='2026-11-01',valid_to='2026-11-19')])
        b=self.run_cli()
        self.assertIsNone(b['summary']['due_cents'])
        self.assertEqual(b['summary']['unresolved_cents'],600)
        self.assertIn('AMBIGUOUS',{i['code'] for i in read(self.run_dir/'rejected.csv')})

    def test_two_items_in_one_box(self):
        orders=read(self.src/'orders.csv')
        orders[0]['qty']='2'
        orders.append(dict(orders[0],item='L02',sku='CABLE',qty='1'))
        items=read(self.src/'items.csv')
        items[0]['units']='1'
        items.append(dict(items[0],item='L02'))
        write(self.src/'items.csv',items)
        write(self.src/'orders.csv',orders)
        self.assertEqual(self.run_cli()['summary']['due_cents'],1400)
        self.assertEqual([r['shipped'] for r in read(self.run_dir/'fulfillment.csv')],['2','1'])

    def test_unpriced_area_blocks_confirmation_on_same_box(self):
        p=read(self.src/'parcels.csv')
        p[1]['proof']=''
        write(self.src/'parcels.csv',p)
        b=self.run_cli('2026-12-07')
        self.assertIsNone(b['summary']['due_cents'])
        self.assertIsNone(b['summary']['confirmed_cents'])
        self.assertEqual(b['summary']['applied_cents'],0)

    def test_conflicting_mapping_with_same_tracking(self):
        a=read(self.src/'alternative.csv')
        a[0].update(track='T02')
        write(self.src/'alternative.csv',a)
        b=self.run_cli('2026-11-26','--correction',self.src/'alternative.csv')
        self.assertEqual(b['summary']['corrected'],0)
        self.assertEqual(b['outcome'],'REVIEW')

    def test_no_formula_or_html_execution(self):
        p=read(self.src/'invoice.csv')
        p[0]['line']='=12+34'
        p[1]['line']='<b>unexpected</b>'
        write(self.src/'invoice.csv',p)
        self.run_cli()
        self.assertIn("'=12+34",{r['line'] for r in read(self.run_dir/'charges.csv')})
        self.assertNotIn('<b>unexpected</b>',(self.run_dir/'report.html').read_text(encoding='utf-8'))

    def test_statement_cutoff_and_control(self):
        self.run_cli('2026-11-24',rc=2)
        ctrl=read(self.src/'controls.csv')
        ctrl[0]['coverage']='PARTIAL'
        write(self.src/'controls.csv',ctrl)
        self.run_cli(rc=2)
        self.assertFalse((self.out/'latest.json').exists())

    def test_correction_cannot_add_charge_after_invoice(self):
        a=read(self.src/'alternative.csv')
        a[0].update(shipped_at='2026-11-26T15:00:00-08:00')
        write(self.src/'alternative.csv',a)
        b=self.run_cli('2026-11-26','--correction',self.src/'alternative.csv')
        self.assertEqual(b['summary']['corrected'],0)
        self.assertEqual(b['outcome'],'REVIEW')
