"""CLI diagnostics without touching an existing instance. Use a fresh archived source copy."""
import json
from pathlib import Path
import socket
import subprocess
import sys

from http_accept import check

ROOT=Path(__file__).resolve().parents[1]
HOME=ROOT/'runs'/'qaopsprobe'


def cli(label,phrase,web=8888,pg=48488):
    cmd=[sys.executable,'-B','local_web.py','start','--instance','qaopsprobe',
         '--port',str(web),'--pg-port',str(pg)]
    r=subprocess.run(cmd,capture_output=True,timeout=30,cwd=ROOT)
    detail=r.stderr.decode('utf8','replace').splitlines()[-1]
    print(json.dumps(dict(case=label,rc=r.returncode,detail=detail),ensure_ascii=False))
    check(r.returncode!=0 and phrase in detail and not (HOME/'pgdata').exists(),'unexpected bootstrap')


if __name__=='__main__':
    check(not HOME.exists() and not (ROOT/'work/phase3').exists(),'fresh source only')
    cli('no_runtime','缺少本机运行环境')
    cli('zero','端口',pg=0)
    cli('equal','端口',pg=8888)
    with socket.socket() as s:
        s.bind(('127.0.0.1',8888))
        s.listen()
        cli('occupied','HTTP 端口被占用')
    HOME.mkdir(parents=True,exist_ok=False)
    f=HOME/'local.json'
    f.write_bytes(b'{"port":')
    cli('invalid_json','配置文件格式错误')
    check(f.read_bytes()==b'{"port":','overwritten')
    print('PASS no PG created, bad config retained')
