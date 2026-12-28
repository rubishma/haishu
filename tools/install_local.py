"""Offline on the same computer. Never replace an existing runtime or copy any database."""
import argparse
from pathlib import Path
import shutil
import subprocess
import hashlib

ROOT=Path(__file__).resolve().parents[1]

def install(source):
    src=source.resolve()
    if (src/'requirements-web.txt').read_bytes()!=(ROOT/'requirements-web.txt').read_bytes():
        raise RuntimeError('Dependency list differs')
    runtime=src/'work'/'phase3'
    dest=ROOT/'work'/'phase3'
    if dest.exists():
        raise RuntimeError('Runtime exists, choose a fresh copy')
    for name in ('venv/Scripts/python.exe','pgsql/package/native/bin/postgres.exe',
                 'pgsql/package/native/bin/pg_ctl.exe','pgsql/package/native/bin/initdb.exe','installed'):
        if not (runtime/name).is_file():
            raise RuntimeError('Missing local runtime '+name)
    for part in ('venv','pgsql'):
        shutil.copytree(runtime/part,dest/part)
        for p in (runtime/part).rglob('*'):
            if p.is_file() and hashlib.sha256(p.read_bytes()).digest()!=hashlib.sha256(
                    (dest/p.relative_to(runtime)).read_bytes()).digest():
                raise RuntimeError('Runtime copy mismatch')
    py=dest/'venv'/'Scripts'/'python.exe'
    subprocess.run([str(py),'-B','-m','pip','check'],check=True,cwd=ROOT)
    subprocess.run([str(py),'-B','-c','import haishu.web.app,psycopg'],cwd=ROOT,check=True)
    (dest/'installed').touch()
    print('PASS same-machine offline runtime copy')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('source',type=Path)
    install(parser.parse_args().source)
