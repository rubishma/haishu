"""S1 fixture cross-check, not a general-purpose importer. Python 3.9+, SQLite >=3.37."""
from pathlib import Path
import json,hashlib,sqlite3,csv,sys
from decimal import Decimal
R=Path(__file__).resolve().parent
def ck(flag,label):
 if not flag: raise ValueError(label)
def data(name):
 with (R/(name+'.csv')).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def get(k):return data('单据/'+k)
def m(x):
 v=Decimal(x)*100
 ck(v==int(v),'precision')
 return int(v)
manifest=(R/'freeze.json').read_bytes()
ck(hashlib.sha256(manifest).hexdigest()=='d7ad20c052e9972fd14b07d77b2340e27eeea0b246a4f652f577ded80f17f52a','freeze.json')
for f,h in json.loads(manifest).items():ck(hashlib.sha256((R/f).read_bytes()).hexdigest()==h,f)
print('PASS frozen inputs:',len(json.loads(manifest)))
db=sqlite3.connect(':memory:')
db.executescript((R/'schema.sql').read_text(encoding='utf8'))
q=db.execute
def ins(t,*a):q('INSERT INTO '+t+' VALUES('+','.join('?'*len(a))+')',a)
orders,pack,items,lines,rates,ack,cr,alt,ctrl=[get(k) for k in ('orders','parcels','items','invoice','rates','receipts','credits','alternative','controls')]
o=orders[0];a=ack[0];ctl=ctrl[0]
ins('sale',*o.values())
ck(sum(int(x['units']) for x in items)==int(o['qty'])-int(o['cancelled']),'qty')
for p in pack:
 ins('parcel',p['parcel'],p['warehouse'],p['carrier'],p['service'],p['shipped_at'],p['remote'],p['proof'],None)
 ins('tracking',p['parcel'],p['track'],p['shipped_at'],None)
for t in items:ins('contents',t['shop'],t['order_id'],t['item'],t['parcel'],t['units'],t['kind'])
for r in rates:ins('rate',r['version'],r['carrier'],r['service'],r['start'],r['stop'],m(r['base']),m(r['remote']),r['clause'])
ins('batch','b','AC1','s1-fixture','live')
def addrow(x,i):
 ins('source_row','b',i,json.dumps(x))
 ins('charge',str(i),x['account'],x['invoice'],x['line'],1,x['parcel'],x['fee'],m(x['amount']),x['currency'],'b',i)
for i,x in enumerate(lines,2):addrow(x,i)
ck(q('select count(*),sum(cents) from charge').fetchone()==(int(ctl['rows']),m(ctl['sum'])),'control')
ins('finding','F','RUN1','P02','BASE','V1','fixed-v1',600,1200,'two charges')
for row in ('3','5'):ins('basis','F',row,None)
ins('ticket','K','F','demo',1,'open')
ins('acceptance','K',a['receipt'],m(a['accepted']),a['on_date'],'F1')
for c in cr:
 ck(c['ref_line']==a['line'] and c['ref_invoice']==a['invoice'] and c['account']==a['account'],'link')
 ins('credit',c['credit'],m(c['signed_amount']),c['currency'],c['effective'],c['recorded'],c['settlement'])
tests=[]
def rejects(label,fn):
 q('SAVEPOINT probe')
 try:fn()
 except sqlite3.IntegrityError:tests.append(label)
 else:raise ValueError('allowed '+label)
 finally:q('ROLLBACK TO probe');q('RELEASE probe')
rejects('repeat business key',lambda:addrow(lines[-1],7))
rejects('bad parcel FK',lambda:ins('tracking','X','T9','11',None))
def pay(i,c,n,day,undo=None):ins('allocation',i,c,'K',n,'2026-12-'+day,'F1',undo)
rejects('before known',lambda:pay('bad','DEC-07',400,'06'))
pay('a','DEC-07',400,'07')
rejects('over credit',lambda:pay('b','DEC-07',1,'08'))
ins('credit','extra',-300,'USD','2026-12-09','2026-12-09','proof')
rejects('over ticket',lambda:pay('z','extra',300,'09'))
ins('credit','nop',-200,'USD','2026-12-09','2026-12-09',None)
rejects('no proof',lambda:pay('z','nop',200,'09'))
pay('b','DEC-08',200,'18')
rejects('wrong undo',lambda:pay('w','DEC-08',-100,'19','b'))
pay('c','DEC-08',-200,'19','b')
rejects('backdated allocation',lambda:pay('z','DEC-08',200,'18'))
rejects('double undo',lambda:pay('d','DEC-08',-200,'19','b'))
rejects('delete allocation',lambda:q('DELETE FROM allocation'))
rejects('edit allocation',lambda:q('UPDATE allocation SET amount=1'))
ck(q('select remaining from balance').fetchone()[0]==200,'final balance')
ck(not q('pragma foreign_key_check').fetchall(),'FK')
print('PASS schema',sqlite3.sqlite_version,'tables',q("select count(*) from sqlite_master where type='table'").fetchone()[0],'; rejected',len(tests),', '.join(tests))
def price(day,rs):
 match=[r for r in rs if r['start']<=day<r['stop']]
 return match[0] if len(match)==1 else None
ck(price('2026-11-30',rates)['base']=='6.00' and price('2026-12-01',rates)['base']=='7.00' and price('2026-11-30',rates+rates) is None,'date boundary and overlap')
def calc(k,day):
 ps=[p.copy() for p in pack];ls=[x.copy() for x in lines];rs=rates
 if k=='NORMAL':ps[1]['remote']='0';ls=ls[:2]
 if k=='RESEND':
  p=alt[0]
  ck(p['proof']=='W3+MAP3' and p['original']==ls[-1]['parcel'] and p['fee_line']==ls[-1]['line'] and p['track']=='T03','corrected mapping')
  ps.append(p);ls[-1]['parcel']=p['parcel'];ls[-1]['track']=p['track']
 if k=='NORATE':rs=rates[1:]
 raw=sum(m(x['amount']) for x in ls);due=0
 for p in ps:
  t=price(p['shipped_at'][:10],rs)
  if not t:due=None;break
  due+=m(t['base'])+m(t['remote'])*int(p['remote'])
 delta=raw-due if due is not None else None
 paid=q('select coalesce(sum(amount),0) from allocation where day<=?',(day,)).fetchone()[0]
 agreed=m(a['accepted']) if day>=a['on_date'] else None
 left=agreed-paid if agreed else None
 state=('待补证' if due is None else ('排除' if len(ps)>2 else '正常') if delta==0 else '待核实' if not agreed else '重开' if q('select count(*) from allocation where undo is not null and day<=?',(day,)).fetchone()[0] else '结清' if left==0 else '部分抵扣' if paid else '待抵扣')
 return [raw,due,delta,agreed,paid,left,raw-paid,state]
def compare(charges,tariffs):
 actual={}
 for k,v in charges:actual[k]=actual.get(k,0)+v
 return {k:actual.get(k,0)-tariffs.get(k,0) for k in actual.keys()|tariffs.keys() if actual.get(k,0)!=tariffs.get(k,0)}
actual=[((l['parcel'],l['fee']),m(l['amount'])) for l in lines]
standard={('P01','BASE'):600,('P02','BASE'):600,('P02','REMOTE'):200}
ck(compare(actual,standard)=={('P02','BASE'):600},'fee grouping')
ck(compare([(('W61','BASE'),1200)],{('W61','BASE'):600,('W62','BASE'):600})=={('W61','BASE'):600,('W62','BASE'):-600},'opposite deltas')
print('PASS split charges, opposite deltas, boundary, overlap')
for row in data('基准/期望'):
 k=row['scenario'];day=row['as_of']
 result=calc(k,day)
 exp=[m(row[h]) if row[h] else None for h in 'raw due delta confirmed applied outstanding net'.split()]+[row['status']]
 ck(result==exp,(k,result,exp))
 print('PASS',k,day,*result)
print('All checks passed. USD cents. Synthetic only.')
