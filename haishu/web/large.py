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
    row=c.execute("""INSERT INTO large_uploads(tenant,shop,actor,signature,manifest)
        VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id""",
        (*s.scope(u),u['name'],s.digest(body),Jsonb(body))).fetchone()
    if not row:
        row=c.execute("""SELECT id FROM large_uploads WHERE tenant=%s AND shop=%s AND actor=%s
                      AND signature=%s""",(*s.scope(u),u['name'],s.digest(body))).fetchone()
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


def parts(c,uid,name):
    with c.cursor(name='upload_source') as stream:
        stream.itersize=2
        stream.execute('SELECT part,digest,raw FROM large_parts WHERE upload_id=%s AND name=%s ORDER BY part',
                       (uid,name))
        for n,r in enumerate(stream):
            data=bytes(r['raw'])
            s.require(n==r['part'] and hashlib.sha256(data).hexdigest()==r['digest'],'原件分片损坏')
            yield data


def assemble(c,row,folder):
    files={}
    for name,spec in row['manifest']['files'].items():
        digest=hashlib.sha256()
        size=0
        with (folder/name).open('xb') as f:
            for i,data in enumerate(parts(c,row['id'],name)):
                s.require(hashlib.sha256(data).hexdigest()==spec['parts'][i],'分片校验失败')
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


def narrow(data,parcel):
    # This request owns a freshly decoded snapshot. Retain whole-file hashes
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
    return c.execute("""SELECT x.id FROM large_uploads x JOIN imports b ON x.batch_id=b.id
        WHERE x.tenant=%s AND x.shop=%s AND x.batch_id=%s AND b.payload->>'large_source'=x.id::text""",
        (*s.scope(u),bid)).fetchone()


def download(uid,name,export_date=None):
    with connect() as c:
        c.execute('SET TRANSACTION READ ONLY')
        data=parts(c,uid,name)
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
