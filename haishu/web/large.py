"""Resumable six-file uploads. Parts are immutable; only checked previews join the desk."""
import csv
from datetime import date
import hashlib
import io
import re
import shutil
import tempfile
from pathlib import Path

from psycopg.types.json import Jsonb

from . import service as s
from .db import HOME, connect

CHUNK = 1024 * 1024
NAMES = {k+'.csv' for k in ('controls','orders','parcels','items','rates','invoice')}


def manifest(body):
    try:
        assert_fields = set(body)=={'as_of','files'} and date.fromisoformat(body['as_of']).isoformat()==body['as_of']
        files=body['files']
        if not assert_fields or not isinstance(files,dict) or set(files)!=NAMES:
            raise ValueError
        total=0
        for spec in files.values():
            size,parts=spec['bytes'],spec['parts']
            if (set(spec)!={'bytes','parts'} or type(size)!=int or not 0<size<=128*CHUNK
                    or not isinstance(parts,list) or len(parts)!=(size+CHUNK-1)//CHUNK
                    or not all(re.fullmatch('[0-9a-f]{64}',h) for h in parts)):
                raise ValueError
            total+=size
        if total>256*CHUNK:
            raise ValueError
    except (KeyError,TypeError,ValueError):
        s.require(False,'请核对六份模板、日期、每片摘要及容量上限',400)


def begin(c,u,body):
    from .large_engine import VERSION
    # Only pending previews with obsolete validation require a new upload.
    # A published invoice still resolves to its immutable original.
    signature=s.digest(body)
    old=c.execute('''SELECT b.status,p.version FROM large_uploads l
        JOIN imports b ON b.id=l.batch_id JOIN import_briefs p ON p.batch_id=b.id
        WHERE l.tenant=%s AND l.shop=%s AND l.actor=%s AND l.signature=%s''',
        (*s.scope(u),u['name'],signature)).fetchone()
    if old and old['status']=='preview' and old['version']!=VERSION:
        signature=s.digest([VERSION,body])
    row=c.execute("""INSERT INTO large_uploads(tenant,shop,actor,signature,manifest)
        VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id""",
        (*s.scope(u),u['name'],signature,Jsonb(body))).fetchone()
    if not row:
        row=c.execute("""SELECT id FROM large_uploads WHERE tenant=%s AND shop=%s AND actor=%s
                      AND signature=%s""",(*s.scope(u),u['name'],signature)).fetchone()
    return row


def session(c,u,uid,lock=False):
    row=c.execute("""SELECT id,manifest,batch_id FROM large_uploads
        WHERE tenant=%s AND shop=%s AND actor=%s AND id=%s"""+(' FOR UPDATE' if lock else ''),
        (*s.scope(u),u['name'],uid)).fetchone()
    s.require(row,'未找到上传记录',404)
    return row


def status(c,row):
    seen={k:[] for k in NAMES}
    for r in c.execute('SELECT name,part FROM large_parts WHERE upload_id=%s ORDER BY name,part',(row['id'],)):
        seen[r['name']].append(r['part'])
    return dict(id=row['id'],received=seen,batch_id=row['batch_id'])


def add(c,row,name,n,raw,digest):
    spec=row['manifest']['files'].get(name)
    s.require(spec and 0<=n<len(spec['parts']),'分片位置无效',400)
    size=min(CHUNK,spec['bytes']-n*CHUNK)
    s.require(len(raw)==size and digest==spec['parts'][n],'分片大小或摘要不符',422)
    if not row['batch_id']:
        c.execute("""INSERT INTO large_parts VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                  (row['id'],name,n,digest,raw))
    return dict(name=name,part=n,digest=digest)


def _check_part(spec, index, size, digest):
    s.require(0 <= index < len(spec['parts']) and spec['parts'][index]==digest
              and size==min(CHUNK,spec['bytes']-index*CHUNK),'原件分片与清单不符')


def parts(c,uid,name,spec):
    count=0
    with c.cursor(name='upload_source') as stream:
        stream.itersize=2
        stream.execute('SELECT part,digest,raw FROM large_parts WHERE upload_id=%s AND name=%s ORDER BY part',
                       (uid,name))
        for n,r in enumerate(stream):
            data=bytes(r['raw'])
            s.require(n==r['part'] and hashlib.sha256(data).hexdigest()==r['digest'],'原件分片损坏')
            _check_part(spec,n,len(data),r['digest'])
            count+=1
            yield data
    s.require(count==len(spec['parts']),'分片不全，请核查原件')


def assemble(c,row,folder):
    files={}
    for name,spec in row['manifest']['files'].items():
        digest=hashlib.sha256()
        size=0
        with (folder/name).open('xb') as f:
            for data in parts(c,row['id'],name,spec):
                f.write(data)
                digest.update(data)
                size+=len(data)
        s.require(size==spec['bytes'],'分片不全，请续传')
        files[name[:-4]]=dict(name=name,bytes=size,sha256=digest.hexdigest())
    return files


def finish(c,u,row):
    if row['batch_id']:
        return dict(id=row['batch_id'])
    s.require(c.execute('SELECT pg_try_advisory_xact_lock(60061227) ok').fetchone()['ok'],
              '另一大单正在核算，请稍后继续')
    s.require(shutil.disk_usage(HOME).free>4*1024**3,'本机剩余空间不足 4 GiB',503)
    from .large_engine import calculate
    with tempfile.TemporaryDirectory(prefix='stage-',dir=HOME) as tmp:
        files=assemble(c,row,Path(tmp))
        try:
            data=calculate(Path(tmp),row['manifest']['as_of'],u['shop'])
        except ValueError as e:
            s.require(False,str(e)[:200] or '大单校验未通过',422)
    for key,info in files.items():
        info['rows']=data['counts'][key]
    data.update(large=True,large_source=row['id'],files=files)
    # Previews and their source link commit together. The old publish task is
    # still the only way of creating visible jobs.
    who=c.execute('SELECT tenant,shop,role FROM members WHERE name=%s',(u['name'],)).fetchone()
    s.require(who and s.scope(who)==s.scope(u) and who['role'] in ('clerk','supervisor'),'授权变更',403)
    result=s.preview(c,u,{},data)
    s.require(not data.get('revision'),'同一账户账单已有生效版本，分片渠道不支持改账')
    c.execute('UPDATE large_uploads SET batch_id=%s WHERE id=%s',(result['id'],row['id']))
    return result


def insert_jobs(c,u,bid,acct,inv):
    c.execute("""WITH made AS (
        INSERT INTO jobs(tenant,shop,account,invoice,batch_id,identity_key,spec)
        SELECT tenant,shop,account,invoice,id,t->>'key',t
        FROM imports CROSS JOIN LATERAL jsonb_array_elements(payload->'tickets') AS x(t)
        WHERE tenant=%s AND shop=%s AND id=%s AND account=%s AND invoice=%s
        RETURNING id,tenant,shop,batch_id,spec)
        INSERT INTO audit(tenant,shop,actor,action,detail,batch_id,ticket_id,snapshot)
        SELECT tenant,shop,%s,'create',spec->>'reason',batch_id,id,spec FROM made""",
        (*s.scope(u),bid,acct,inv,u['name']))


def ticket_batch(c,u,bid,job):
    s.require(job['batch_id']==bid,'工单不属于此批次',404)
    meta=c.execute("""SELECT i.id,i.tenant,i.shop,i.account,i.invoice,i.as_of,
        i.fingerprint,i.status,i.creator,i.created,i.parent_id,p.large
        FROM imports i JOIN import_briefs p ON p.batch_id=i.id
        WHERE i.tenant=%s AND i.shop=%s AND i.id=%s""",(*s.scope(u),bid)).fetchone()
    s.require(meta,'未找到该批次',404)
    if not meta.pop('large'):
        return s.batch(c,u,bid)
    # Only immutable input is projected. Authorization and ticket status
    # come from this request's transaction, including after restore.
    row=c.execute('''SELECT h.data header,e.data evidence FROM imports i
        JOIN ticket_evidence h ON h.batch_id=i.id AND h.parcel=''
        JOIN ticket_evidence e ON e.batch_id=i.id AND e.parcel=%s
        WHERE i.tenant=%s AND i.shop=%s AND i.id=%s''',
        (job['parcel'],*s.scope(u),bid)).fetchone()
    s.require(row and job['parcel'],'缺少包裹证据，请核对原件',409)
    data,part=row['header'],row['evidence']
    s.require(any(t['key']==job['key'] for t in part.get('tickets',[])) and
              data['fingerprint']==meta['fingerprint'],'证据与工单不匹配',409)
    for name in ('orders','items','parcels','invoice'):
        data['tables'][name]=part.get(name,[])
    for name in ('charges','findings','fulfillment'):
        data['results'][name]=part.get(name,[])
    data.update(evidence_parcel=job['parcel'],tickets=part['tickets'])
    meta['payload']=data
    return meta


def narrow(data,parcel):
    # This request owns its table and result containers. Retain whole-file hashes
    # and the control total, limiting visible rows to the requested parcel.
    tables=data['tables']
    result=data['results']
    for name in ('items','parcels','invoice'):
        tables[name]=[r for r in tables[name] if r['parcel']==parcel]
    for name in ('charges','findings'):
        result[name]=[r for r in result[name] if r['parcel']==parcel]
    orders={(r['order_id'],r['item']) for r in tables['items']}
    for bucket,name in [(tables,'orders'),(result,'fulfillment')]:
        bucket[name]=[r for r in bucket[name] if (r['order_id'],r['item']) in orders]
    data['tickets']=[t for t in data['tickets'] if t['parcel']==parcel]
    data['evidence_parcel']=parcel


def source(c,u,bid):
    # Check the complete manifest before starting the HTTP response. A missing
    # large upload must never fall back to exporting only sparse exception rows.
    row=c.execute("""SELECT x.id,x.manifest->'files' AS manifest
        FROM imports b LEFT JOIN large_uploads x ON x.batch_id=b.id
            AND x.tenant=b.tenant AND x.shop=b.shop AND b.payload->>'large_source'=x.id::text
        WHERE b.tenant=%s AND b.shop=%s AND b.id=%s AND b.payload->>'large'='true'""",
        (*s.scope(u),bid)).fetchone()
    if not row:
        return None
    s.require(row['id'] is not None and row['manifest'] and set(row['manifest'])==NAMES,
              '大单原件关联或清单不完整')
    seen={k:0 for k in NAMES}
    for part in c.execute("""SELECT name,part,digest,octet_length(raw) AS size
            FROM large_parts WHERE upload_id=%s ORDER BY name,part""",(row['id'],)):
        name=part['name']
        s.require(name in seen and part['part']==seen[name],'大单原件分片不连续')
        _check_part(row['manifest'][name],part['part'],part['size'],part['digest'])
        seen[name]+=1
    s.require(all(seen[k]==len(v['parts']) for k,v in row['manifest'].items()),'大单原件分片不全')
    return dict(id=row['id'])


def download(uid,name,export_date=None):
    with connect() as c:
        c.execute('SET TRANSACTION READ ONLY')
        row=c.execute("SELECT manifest->'files' AS manifest FROM large_uploads WHERE id=%s",
                      (uid,)).fetchone()
        s.require(row and name in row['manifest'],'未找到原件清单')
        data=parts(c,uid,name,row['manifest'][name])
        if export_date is None:
            yield from data
            return
        # No multiline fields are accepted by the large engine.
        def lines():
            tail=b''
            for chunk in data:
                split=(tail+chunk).split(b'\n')
                tail=split.pop()
                for line in split:
                    yield line.decode('utf-8-sig')
            if tail:
                yield tail.decode('utf-8-sig')
        buf=io.StringIO()
        writer=csv.writer(buf,quoting=csv.QUOTE_ALL)
        writer.writerow(['shop','invoice','line','parcel','fee','currency','amount_cents','as_of'])
        yield b'\xef\xbb\xbf'
        from ..ingest import cents
        shop,day=export_date
        def cell(v):
            return "'"+v if v.lstrip().startswith(('=','+','-','@')) else v
        for row in csv.DictReader(lines()):
            writer.writerow([cell(shop),*(cell(row[k].strip()) for k in ('invoice','line','parcel','fee')),
                             'USD',cents(row['amount'].strip()),day])
            if buf.tell()>=65536:
                yield buf.getvalue().encode()
                buf.seek(0)
                buf.truncate()
        yield buf.getvalue().encode()
