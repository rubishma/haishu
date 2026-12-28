from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as E
import csv,sys,hashlib,json
o=Path(sys.argv[1])
ns='{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
def check(f,msg):
 if not f:raise ValueError(msg)
with ZipFile(o/'04_模拟对账底稿.xlsx') as z:
 for i in (1,2):
  sh=E.fromstring(z.read('xl/worksheets/sheet%d.xml'%i))
  check(not any(c.get('t')=='e' for c in sh.iter(ns+'c')),'formula errors')
  if i==1:
   cells={c.get('r'):c for c in sh.iter(ns+'c')}
   with (o/'复现/基准/期望.csv').open(encoding='utf-8-sig') as f:
    vals=list(csv.DictReader(f))
   logs=(o/'复现/Excel回读.txt').read_text(encoding='utf8').splitlines()
   for i,row in enumerate(vals):
    for j,col in enumerate('DEFGHIJ'):
     k=col+str(i+8);c=cells[k]
     want=row['raw due delta confirmed applied outstanding net'.split()[j]]
     if want:
      check(float(logs[i].split(',')[j])==float(want),k+' excel')
      check(float(c.findtext(ns+'v'))==float(want),k+' cache')
      if col!='H' or i in (4,5,6):check(c.find(ns+'f') is not None,k+' no formula')
print('PASS Excel, cached results and native readback')
with ZipFile(o/'02_产品需求.docx') as z:
 rels=E.fromstring(z.read('word/_rels/document.xml.rels'))
 urls=[k.get('Target') for k in rels if k.get('Type').endswith('/hyperlink')]
 check(len(urls)==4 and all(v.startswith('https://') for v in urls),'URLs')
 print('PASS DOCX links',len(urls))
for f in o.rglob('*'):
 if f.is_file() and f.suffix in ('.docx','.xlsx'):
  with ZipFile(f) as z:
   for p in z.namelist():
    if p.endswith('.xml'): check(b'Users\\' not in z.read(p),'path')
check((o/'04_模拟对账底稿.xlsx').read_bytes()==(o/'复现/基准/底稿只读副本.xlsx').read_bytes(),'baseline')
print('PASS matching baseline')