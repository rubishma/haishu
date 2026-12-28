"""Fetch a pinned Windows x64 PostgreSQL distribution into the ignored work directory."""
import base64
import hashlib
import shutil
import tarfile
from pathlib import Path
from urllib.request import urlopen

BASE = Path(__file__).resolve().parents[1]
ROOT = BASE/'work'/'phase3'
URL = 'https://registry.npmjs.org/@embedded-postgres/windows-x64/-/windows-x64-17.12.0-beta.19.tgz'
INTEGRITY = 'BAbR0nRsyJZs/4wO7b5fyF3HsrhTevEo74zUr5nmFS+zX1s7MbrIOVSos0fGQoLNmpP1Ljj+Jik0B3JDz6xx9w=='

def install():
    ROOT.mkdir(parents=True,exist_ok=True)
    src = ROOT/'postgres.tgz'
    if not src.exists() or hashlib.sha512(src.read_bytes()).digest()!=base64.b64decode(INTEGRITY):
        with urlopen(URL,timeout=100) as response, src.open('wb') as f:
            shutil.copyfileobj(response,f)
    if hashlib.sha512(src.read_bytes()).digest()!=base64.b64decode(INTEGRITY):
        raise RuntimeError('PostgreSQL archive checksum failed')
    target = (ROOT/'pgsql').resolve()
    with tarfile.open(src,'r:gz') as tar:
        for entry in tar:
            if not entry.isfile():
                continue
            dest=(target/entry.name).resolve()
            if target not in dest.parents:
                raise ValueError('unsafe tar member')
            dest.parent.mkdir(parents=True,exist_ok=True)
            with dest.open('wb') as f:
                shutil.copyfileobj(tar.extractfile(entry),f)
    print(next(target.rglob('postgres.exe')))
if __name__=='__main__':
    install()
