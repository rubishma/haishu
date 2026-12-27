"""DB-only v6 recovery rehearsal, with a read-only source and an empty target.

venv python -B qa/scale_restore.py qasize... qarest... RESULT_DIRECTORY
"""
import hashlib
import json
import sys
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from haishu.web import backup as b
from haishu.web.db import connect
from haishu.web.large import CHUNK, NAMES

TABLES = {'imports','documents','jobs','acknowledgments','allocations','reversals',
          'audit','requests','tasks','sync_links','mock_sheet','large_uploads','large_parts'}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def readonly(c):
    c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
    c.execute("SET LOCAL statement_timeout='180s'")
    require(b.schema(c) == 6, 'Expected v6 schema')


def preflight(name, empty=False):
    home = b.home(name)
    if empty:
        require(not (home/'http.json').exists(), 'Target must be DB-only')
    with connect(True, home) as c:
        readonly(c)
        if empty:
            for table in sorted(TABLES | {'sessions','import_briefs'}):
                require(not c.execute('SELECT 1 FROM '+table+' LIMIT 1').fetchone(),
                        'Target already has data in '+table)
        return c.execute('SELECT inet_server_port() AS port').fetchone()['port']


def check_archive(path, source):
    meta = b.verify(path)
    require(meta['version'] == 6 and meta['source'] == source, 'Wrong backup')
    allowed = {t+'.copy' for t in TABLES} | {'manifest.json'}
    with zipfile.ZipFile(path) as archive:
        require(sorted(archive.namelist()) == sorted(allowed), 'Unexpected archive entries')
    report = meta['report']
    require(set(report['hashes']) == set(report['counts']) == TABLES, 'Incomplete backup table set')
    require(all(set(r)=={'name','role','tenant','shop'} for r in report['members']),
            'Unexpected identity fields in manifest')
    return meta


def check_parts(c):
    # Scan every stored part, including incomplete uploads. A second upload of
    # reordered data may point to the same batch with different raw file hashes.
    uploads = c.execute('''SELECT u.id,u.manifest,u.batch_id,
                b.payload->>'large_source' AS original,b.payload->'files' AS files
            FROM large_uploads u LEFT JOIN imports b ON b.id=u.batch_id ORDER BY u.id''').fetchall()
    index = {}
    for u in uploads:
        require(set(u['manifest']['files']) == NAMES, 'Incomplete manifest')
        index[u['id']] = u
    count = size = complete = pending = 0
    h = hashlib.sha256()
    chains = {}
    with c.cursor(name='restore_parts') as stream:
        stream.itersize = 2
        stream.execute('SELECT upload_id,name,part,digest,raw FROM large_parts ORDER BY upload_id,name,part')
        for part in stream:
            uid,name,n = part['upload_id'],part['name'],part['part']
            spec = index[uid]['manifest']['files'][name]
            raw = part['raw']
            require(0 <= n < len(spec['parts']) and len(raw)==min(CHUNK,spec['bytes']-n*CHUNK),
                    'Part index or size mismatch')
            digest = hashlib.sha256(raw).hexdigest()
            require(digest == part['digest'] == spec['parts'][n], 'Part digest mismatch')
            h.update(f'{uid}/{name}/{n}/{digest}\n'.encode())
            key = uid,name
            if key not in chains:
                chains[key] = [0,0,hashlib.sha256()]
            chain = chains[key]
            chain[0] += 1
            chain[1] += len(raw)
            chain[2].update(raw)
            count += 1
            size += len(raw)
    canonical = {}
    for uid, u in index.items():
        bid = u['batch_id']
        if bid is None:
            pending += 1
            continue
        complete += 1
        require(u['original'] is not None, 'Upload linked to non-large batch')
        for name, spec in u['manifest']['files'].items():
            chain = chains.get((uid,name))
            require(chain and chain[:2] == [len(spec['parts']),spec['bytes']], 'Incomplete linked file')
            if str(uid) == u['original']:
                info = u['files'][name[:-4]]
                digest = chain[2].hexdigest()
                require(info['sha256']==digest and info['bytes']==chain[1] and info['name']==name,
                        'Original file hash or size mismatch')
                canonical.setdefault(bid,{})[name] = digest
    require(complete and count and canonical, 'No restorable large batch')
    return dict(parts=count,bytes=size,combined_sha256=h.hexdigest(),linked_uploads=complete,
                unlinked_uploads=pending,originals=canonical)


def inspect(name, restored=False):
    with connect(True, b.home(name)) as c:
        readonly(c)
        if restored:
            require(not c.execute('SELECT 1 FROM sessions LIMIT 1').fetchone(), 'Sessions restored')
        # Recompute from source JSON without calling the projection function under test.
        mismatch = c.execute("""SELECT 1 FROM imports i FULL JOIN import_briefs b ON b.batch_id=i.id
            WHERE b.batch_id IS NULL OR i.id IS NULL OR
                (b.summary,b.issues,b.blocked,b.version,b.revision,b.large)
                IS DISTINCT FROM (i.payload->'summary',i.payload->'issues',i.payload->'blocked',
                    i.payload->>'version',i.payload->'revision',coalesce((i.payload->>'large')::boolean,false))
            LIMIT 1""").fetchone()
        require(not mismatch, 'Derived import_briefs mismatch')
        briefs = c.execute('SELECT count(*) AS n FROM import_briefs').fetchone()['n']
        parts = check_parts(c)
        batches = []
        for r in c.execute("""SELECT i.id,i.status,b.summary,i.payload->'counts' AS counts,
                i.payload->'tickets' AS tickets FROM imports i JOIN import_briefs b ON b.batch_id=i.id
                WHERE b.large ORDER BY i.id""").fetchall():
            bid = r['id']
            require(bid in parts['originals'], 'Missing original source link')
            s = r['summary']
            require(s['raw_cents']-s['due_cents']==s['delta_cents']==s['excess_cents']-s['short_cents']
                    and s['applied_cents']==0 and s['net_cents']==s['raw_cents'], 'Invalid large balances')
            specs = {t['key']:t for t in r['tickets']}
            require(len(specs)==len(r['tickets']), 'Duplicate finding')
            jobs = c.execute('SELECT identity_key,spec FROM jobs WHERE batch_id=%s',(bid,)).fetchall()
            expected = specs if r['status']=='active' else {}
            require({j['identity_key']:j['spec'] for j in jobs}==expected, 'Published job mismatch')
            batches.append(dict(batch=bid,status=r['status'],summary=s,counts=r['counts'],jobs=len(jobs)))
        require(any(r['status']=='active' for r in batches), 'No published large batch')
        return dict(briefs=briefs,uploads=parts,batches=batches)


def main(source, target, directory):
    require(source.startswith('qasize') and target.startswith('qarest'), 'Isolated QA instances only')
    require(b.home(source).resolve()!=b.home(target).resolve(), 'Same instance directory')
    require(set(b.ORDER)==TABLES, 'Unexpected backup layout')
    output = Path(directory)/'scale-restore.json'
    output.parent.mkdir(exist_ok=True,parents=True)
    require(not output.exists(), 'Choose a fresh result directory')
    src_port = preflight(source)
    dst_port = preflight(target, empty=True)
    require(src_port!=dst_port, 'Source and target share a listener')
    start = time.monotonic()
    before = inspect(source)
    t = time.monotonic()
    path = b.create(source)
    create_ms = round((time.monotonic()-t)*1000)
    print('created',path.name,flush=True)
    meta = check_archive(path,source)
    require(b.compare(source,path)['ok'], 'Source differs from archive before restore')
    report = b.restore(path,target)
    require(report['ok'] and b.compare(target,path)['ok'], 'Restored snapshot differs')
    after = inspect(target,restored=True)
    require(before==after, 'Part, brief or business mismatch')
    require(after['briefs']==report['counts']['imports'] and
            after['uploads']['parts']==report['counts']['large_parts'], 'Cache or part count mismatch')
    require(b.compare(source,path)['ok'], 'Source changed during restore')
    result = dict(ok=True,source=source,target=target,source_port=src_port,target_port=dst_port,
                  archive=path.name,sha256=b.digest(path),archive_bytes=path.stat().st_size,
                  cutoff=meta['cutoff'],create_ms=create_ms,restore_ms=report['elapsed_ms'],
                  total_ms=round((time.monotonic()-start)*1000),counts=report['counts'],
                  hashes=report['hashes'],balances=report['balances'],last_event=report['last_event'],
                  differences=report['differences'],active_jobs=len(report['active_jobs']),
                  no_sessions=True,source_unchanged=True,**after)
    with output.open('x',encoding='utf-8') as out:
        json.dump(result,out,indent=2,ensure_ascii=False)
    print('verified',output.name,'parts',after['uploads']['parts'],'briefs',after['briefs'],
          'active jobs',result['active_jobs'],'restore ms',report['elapsed_ms'])


if __name__ == '__main__':
    main(*sys.argv[1:])
