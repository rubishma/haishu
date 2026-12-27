"""Local logical backup for known, trusted synthetic clusters. No credentials or sessions."""
import hashlib
import json
import secrets
import sys
import time
import zipfile
from pathlib import Path
from .db import connect,ROOT

RUN=ROOT/'runs'
STORE=RUN/'backups'
CURRENT=6
EXTRA={'tasks':4,'sync_links':5,'mock_sheet':5,'large_uploads':6,'large_parts':6}

ORDER={'imports':'id','documents':'batch_id,name','jobs':'id','acknowledgments':'job_id',
       'allocations':'id','reversals':'allocation_id','audit':'id','requests':'actor,token','tasks':'id',
       'sync_links':'job_id','mock_sheet':'business_key',
       'large_uploads':'id','large_parts':'upload_id,name,part'}

def require(ok,msg):
    if not ok:
        raise ValueError(msg)

def home(name):
    require(name.isascii() and name.isalnum() and name.lower() not in ('phase3','phase4','phase5'),'Use an isolated instance')
    h=RUN/name
    require(h.resolve().parent==RUN.resolve(),'Outside this project')
    return h

def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):
            h.update(chunk)
    return h.hexdigest()

def schema(c):
    if not c.execute("SELECT to_regclass('public.schema_migrations') t").fetchone()['t']:
        return 3
    ver=c.execute('SELECT max(version) v FROM schema_migrations').fetchone()['v']
    require(ver in (4,5,CURRENT),'Unsupported version')
    return ver

def rows(c,query):
    return json.loads(json.dumps(c.execute(query).fetchall(),default=str))

def snapshot(c,version,archive=None):
    if version>=6:
        c.execute("SET LOCAL statement_timeout='180s'")
    counts,hashes={},{}
    for table,order in ORDER.items():
        if EXTRA.get(table,3)>version:
            continue
        h=hashlib.sha256()
        count=0
        with c.cursor() as cursor, cursor.copy('COPY (SELECT * FROM '+table+' ORDER BY '+order+') TO STDOUT') as stream:
            out=archive.open(table+'.copy','w') if archive else None
            try:
                for block in stream:
                    count+=1
                    h.update(block)
                    if out:
                        out.write(block)
            finally:
                if out:
                    out.close()
        counts[table]=count
        hashes[table]=h.hexdigest()
    members=rows(c,'SELECT name,tenant,shop,role FROM members ORDER BY name')
    directory=rows(c,"""SELECT tenant,shop,account,invoice,id,status,version,confirmed_cents,applied_cents,
        outstanding_cents FROM job_view WHERE batch_id IN (SELECT id FROM imports WHERE status='active') ORDER BY id""")
    balances=rows(c,"""SELECT tenant,shop,account,'USD' currency,coalesce(sum(confirmed_cents),0)::bigint confirmed,
        coalesce(sum(applied_cents),0)::bigint applied,coalesce(sum(outstanding_cents),0)::bigint outstanding
        FROM job_view GROUP BY tenant,shop,account ORDER BY tenant,shop,account""")
    require(all(x['confirmed']==x['applied']+x['outstanding'] and x['outstanding']>=0 for x in balances),
            'Invalid balance')
    docs=rows(c,"""SELECT batch_id,name,encode(sha256(raw),'hex') sha256 FROM documents ORDER BY batch_id,name""")
    last=rows(c,'SELECT id,tenant,shop,actor,action,created FROM audit ORDER BY id DESC LIMIT 1')
    return dict(counts=counts,hashes=hashes,members=members,active_jobs=directory,balances=balances,
                attachments=docs,last_event=last)

def create(name):
    source=home(name)
    STORE.mkdir(exist_ok=True)
    staging=STORE/(name+'-'+secrets.token_hex(6)+'.partial')
    with connect(True,source) as c,zipfile.ZipFile(staging,'x',zipfile.ZIP_DEFLATED) as z:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        cutoff=c.execute('SELECT transaction_timestamp() t').fetchone()['t'].isoformat()
        ver=schema(c)
        data=dict(version=ver,cutoff=cutoff,source=name,report=snapshot(c,ver,z))
        z.writestr('manifest.json',json.dumps(data,sort_keys=True))
    final=staging.with_name(staging.stem+'-'+digest(staging)+'.hsb')
    staging.rename(final)
    return final

def verify(path):
    path=Path(path).resolve()
    require(path.parent==STORE.resolve() and path.suffix=='.hsb' and digest(path)==path.stem.split('-')[-1],
            'Invalid backup path or checksum')
    with zipfile.ZipFile(path) as z:
        data=json.loads(z.read('manifest.json'))
        require(data['version'] in (3,4,5,CURRENT) and z.testzip() is None,'Invalid archive')
    return data

def check(c,manifest):
    ver=manifest['version']
    target=schema(c)
    require(ver<=target,'Cannot downgrade newer records')
    actual=snapshot(c,ver)
    expected=manifest['report']
    if ver==3 and target>=4:
        # New synthetic store accounts are provisioned by v4, never imported from the archive.
        actual['members']=[x for x in actual['members'] if x['shop']=='S1']
    different=[k for k in expected if actual.get(k)!=expected[k]]
    return dict(ok=not different,differences=different,cutoff=manifest['cutoff'],**actual)

def compare(name,path):
    meta=verify(path)
    with connect(True,home(name)) as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        return check(c,meta)

def replay_money(c):
    # Re-enter the original approval and financial triggers without exposing temporary states.
    c.execute('CREATE TEMP TABLE saved AS SELECT id,status FROM jobs')
    c.execute("UPDATE jobs SET status='submitted' WHERE id IN (SELECT job_id FROM stage_acknowledgments)")
    c.execute('INSERT INTO acknowledgments SELECT * FROM stage_acknowledgments')
    c.execute("UPDATE jobs SET status='approved' WHERE id IN (SELECT job_id FROM acknowledgments)")
    for r in c.execute('SELECT id FROM stage_allocations ORDER BY id').fetchall():
        c.execute('INSERT INTO allocations OVERRIDING SYSTEM VALUE SELECT * FROM stage_allocations WHERE id=%s',(r['id'],))
        c.execute('INSERT INTO reversals SELECT * FROM stage_reversals WHERE allocation_id=%s',(r['id'],))
    c.execute('UPDATE jobs j SET status=s.status FROM saved s WHERE s.id=j.id')

def restore(path,target):
    start=time.monotonic()
    meta=verify(path)
    h=home(target)
    require(target.lower()!=meta['source'].lower() and not (h/'http.json').exists(),'Only a fresh init target')
    with connect(True,h) as c,zipfile.ZipFile(path) as archive:
        c.execute('SET TRANSACTION ISOLATION LEVEL SERIALIZABLE')
        ver=schema(c)
        if ver>=6:
            c.execute("SET LOCAL statement_timeout='180s'")
        require(meta['version']<=ver,'Unsupported target version')
        tables=[t for t in ORDER if EXTRA.get(t,3)<=ver]
        c.execute('LOCK TABLE '+','.join(tables+['sessions'])+' IN ACCESS EXCLUSIVE MODE')
        for t in tables+['sessions']:
            require(not c.execute('SELECT 1 FROM '+t+' LIMIT 1').fetchone(),'Target not empty')
        for t in tables:
            if EXTRA.get(t,3)>meta['version']:
                continue
            stage=t in ('acknowledgments','allocations','reversals')
            dest='stage_'+t if stage else t
            if stage:
                c.execute('CREATE TEMP TABLE '+dest+' AS SELECT * FROM '+t+' WITH NO DATA')
            with archive.open(t+'.copy') as stream,c.cursor() as cursor,cursor.copy('COPY '+dest+' FROM STDIN') as out:
                for block in iter(lambda:stream.read(65536),b''):
                    out.write(block)
        replay_money(c)
        for t in tables:
            if ORDER[t]=='id':
                val=c.execute('SELECT coalesce(max(id),0)+1 n FROM '+t).fetchone()['n']
                c.execute('ALTER TABLE '+t+' ALTER COLUMN id RESTART WITH '+str(val))
        report=check(c,meta)
        require(report['ok'],'Restore mismatch '+str(report['differences']))
    report['elapsed_ms']=round((time.monotonic()-start)*1000)
    return report

if __name__=='__main__':
    op,*args=sys.argv[1:]
    if op=='create':
        print(create(*args))
    else:
        result={'restore':restore,'compare':compare}[op](*args)
        print(json.dumps(result,ensure_ascii=False))
        sys.exit(0 if result['ok'] else 1)
