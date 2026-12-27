"""Offline tests of large-source evidence and export, no external services."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from haishu.web import large, large_engine
from haishu.web.staging import stage

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'outputs' / '第一阶段_v1.0_20261226' / '复现' / '单据'
DAY = '2026-12-18'


class QualityLarge(unittest.TestCase):
    def setUp(self):
        self.files = {k: (SOURCE / (k+'.csv')).read_text(encoding='utf-8-sig')
                      for k in ('orders','items','parcels','invoice','rates','controls')}

    def run_large(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, data in self.files.items():
                (Path(tmp) / (name+'.csv')).write_bytes(data.encode('utf8'))
            return large_engine.calculate(Path(tmp), DAY, 'S1')

    def test_invisible_evidence_and_charge_keys(self):
        for key,original,replacement in [('parcels','Z02','\u200b'), ('rates','C1-1/C1-2','\ufeff'),
                                         ('invoice','NOV-04','NOV-0\u200b2'), ('items','H1001','\u0300')]:
            with self.subTest(key=key):
                new = self.files[key].replace(original,replacement)
                with patch.dict(self.files,{key:new}), self.assertRaises(ValueError):
                    self.run_large()

    def test_valid_bom_and_sale_match(self):
        self.files['rates'] = self.files['rates'].replace('C1-1/C1-2','合同条款（一）')
        self.files = {k:'\ufeff'+v.replace('\n','\r\n') for k,v in self.files.items()}
        normal = stage({k+'.csv':v.encode() for k,v in self.files.items()}, DAY)
        result = self.run_large()
        self.assertFalse(normal['blocked'])
        self.assertEqual((result['summary']['raw_cents'],result['summary']['due_cents']),(2000,1400))
        self.assertEqual(result['summary'],normal['summary'])
        self.assertEqual(result['results']['findings'],
                         [f for f in normal['results']['findings'] if f['code']!='OK'])
        self.assertEqual(result['results']['fulfillment'],normal['results']['fulfillment'])

    def stream(self, second, export):
        # A header + three records can parse successfully after loss of the final part.
        data = self.files['invoice'].encode().splitlines(keepends=True)
        first, last = b''.join(data[:-1]), data[-1]
        digest = lambda b: hashlib.sha256(b).hexdigest()
        spec = dict(bytes=len(first)+len(last),parts=[digest(first),digest(last)])
        actual = [first] + ([second or last] if second is not None else [])
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = {'manifest':{'invoice.csv':spec}}
        cursor = conn.cursor.return_value.__enter__.return_value
        cursor.__iter__.return_value = [dict(part=i,raw=b,digest=digest(b)) for i,b in enumerate(actual)]
        with patch.object(large,'connect') as connect, patch.object(large,'CHUNK',len(first)):
            connect.return_value.__enter__.return_value = conn
            return b''.join(large.download(1,'invoice.csv',('S1',DAY) if export else None))

    def test_truncated_download_and_export(self):
        for export in (False, True):
            with self.subTest(export=export), self.assertRaises(HTTPException):
                self.stream(None,export)

    def test_other_file_with_internally_consistent_parts(self):
        last = self.files['invoice'].encode().splitlines(keepends=True)[-1]
        with self.assertRaises(HTTPException):
            self.stream(last.replace(b'6.00',b'5.00'),False)

    def test_complete_download_and_export(self):
        self.assertEqual(self.stream(b'',False),self.files['invoice'].encode())
        out = self.stream(b'',True).decode('utf-8-sig').splitlines()
        self.assertEqual(len(out),5)
        self.assertIn('"NOV-04","P02","BASE","USD","600"',out[-1])

    def test_manifest_preflight_before_http_body(self):
        files = {k+'.csv':dict(bytes=len(v.encode()),parts=[hashlib.sha256(v.encode()).hexdigest()])
                 for k,v in self.files.items()}
        parts = [dict(name=name,part=0,digest=value['parts'][0],size=value['bytes'])
                 for name,value in files.items()]
        user = dict(tenant='T1',shop='S1')
        conn = MagicMock()
        header = MagicMock()
        header.fetchone.return_value = dict(id=3,manifest=files)
        conn.execute.side_effect = [header,parts,header,parts[:-1]]
        self.assertEqual(large.source(conn,user,1),dict(id=3))
        with self.assertRaises(HTTPException):
            large.source(conn,user,1)
        header.fetchone.return_value = dict(id=None,manifest=None)
        conn.execute.side_effect = [header]
        with self.assertRaises(HTTPException):
            large.source(conn,user,1)
