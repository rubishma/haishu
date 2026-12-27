"""Local Windows instance only. No system service, no global PATH or scheduled task."""
from pathlib import Path
import hashlib
import argparse
import json
import os
import secrets
import socket
import subprocess
import sys
import time
import urllib.request

ROOT=Path(__file__).resolve().parent
WORK=ROOT/'work'/'phase3'
BIN=WORK/'pgsql'/'package'/'native'/'bin'
FLAGS=getattr(subprocess,'CREATE_NO_WINDOW',0)
def run(*args, **kw):
    res=subprocess.run([str(a) for a in args],capture_output=True,creationflags=FLAGS,**kw)
    if res.returncode:
        print((res.stdout+res.stderr).decode('utf-8','replace')[-1800:],file=sys.stderr)
        res.check_returncode()

def install():
    vp=WORK/'venv'/'Scripts'/'python.exe'
    if not vp.is_file():
        run(sys.executable,'-m','venv',WORK/'venv')
    if not (WORK/'installed').exists():
        run(vp,'-m','pip','--disable-pip-version-check','install','--only-binary=:all:',
            '--index-url','https://pypi.org/simple','-r',ROOT/'requirements-web.txt')
        (WORK/'installed').touch()
    if not (BIN/'postgres.exe').is_file():
        run(sys.executable,ROOT/'tools'/'fetch_pg.py')
    return vp

def occupied(port):
    with socket.socket() as sock:
        return sock.connect_ex(('127.0.0.1',port))==0

def ascii_root():
    if str(ROOT).isascii():
        return ROOT
    alias=Path(os.environ['LOCALAPPDATA'])/'HaishuLocal'/hashlib.sha256(str(ROOT).encode()).hexdigest()[:12]
    if not str(alias).isascii():
        raise RuntimeError('请将项目解压到纯英文路径')
    if not alias.exists():
        alias.parent.mkdir(exist_ok=True,parents=True)
        run('powershell.exe','-NoProfile','-NonInteractive','-Command',
            "New-Item -ItemType Junction -Path $env:HS_ALIAS -Target $env:HS_PROJECT -ErrorAction Stop",
            env=dict(os.environ,HS_ALIAS=str(alias),HS_PROJECT=str(ROOT)))
    if not alias.samefile(ROOT):
        raise RuntimeError('本机路径别名冲突')
    return alias

def cluster(home, port, stop=False):
    alias=ascii_root()
    home=alias/home.relative_to(ROOT)
    native=alias/BIN.relative_to(ROOT)
    home.mkdir(parents=True,exist_ok=True)
    state=home/'pgdata'
    key=home/'local.json'
    if not key.exists():
        if stop:
            return
        if state.exists() or occupied(port):
            raise RuntimeError('数据库目录已存在或端口被占用，请检查当前实例')
        key.write_text(json.dumps(dict(admin=secrets.token_urlsafe(30),app=secrets.token_urlsafe(30),
                                       port=port)),encoding='utf-8')
    cfg=json.loads(key.read_text(encoding='utf-8'))
    if cfg['port']!=port:
        raise RuntimeError('数据库端口与已初始化设置不一致')
    if not (state/'PG_VERSION').exists():
        if stop:
            return
        pw=home/'init.secret'
        try:
            pw.write_text(cfg['admin']+'\n',encoding='ascii')
            run(native/'initdb.exe','-D',str(state),'-U','hs_owner','-E','UTF8','--locale=C',
                '--auth=scram-sha-256','--pwfile='+str(pw),cwd=home)
        finally:
            pw.unlink(missing_ok=True)
    ctl=native/'pg_ctl.exe'
    alive=subprocess.run([str(ctl),'-D',str(state),'status'],cwd=home,creationflags=FLAGS,
                         stdout=subprocess.DEVNULL).returncode==0
    if stop:
        if alive:
            run(ctl,'-D',str(state),'-w','stop','-m','fast',cwd=home)
        return
    if not alive:
        if occupied(port):
            raise RuntimeError('数据库端口被占用，已停止启动')
        with (home/'pg-start.log').open('ab') as out:
            subprocess.run([str(ctl),'-D',str(state),'-l',str(home/'postgres.log'),'-o',
                f'-h 127.0.0.1 -p {port} -c max_connections=40 -c shared_buffers=32MB','-w','start'],
                stdout=out,stderr=out,stdin=subprocess.DEVNULL,creationflags=FLAGS,cwd=home,check=True)
    return cfg

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['init','start','stop','db','stop-db'])
    parser.add_argument('--instance',default='phase3')
    parser.add_argument('--pg-port',type=int,default=55437)
    parser.add_argument('--port',type=int,default=8731)
    parser.add_argument('--open',action='store_true')
    args=parser.parse_args()
    if not args.instance.isascii() or not args.instance.isalnum():
        parser.error('Only ASCII letters and digits in instance name')
    home=ROOT/'runs'/args.instance
    if args.action in ('db','stop-db'):
        cluster(home,args.pg_port,args.action=='stop-db')
        sys.exit()
    url=f'http://127.0.0.1:{args.port}'
    info=home/'http.json'
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def running():
        if not info.exists():
            return False
        previous=json.loads(info.read_text())
        if not occupied(int(previous['url'].rsplit(':',1)[1])):
            return False
        try:
            with opener.open(previous['url']+'/health',timeout=1) as response:
                return json.load(response)==dict(instance=args.instance,launch=previous['launch'])
        except (OSError,ValueError):
            return False
    if args.action=='stop':
        if running():
            launch=json.loads(info.read_text())['launch']
            (home/f'stop-{launch}').touch()
            for _ in range(100):
                time.sleep(.15)
                if not running():
                    break
            else:
                raise RuntimeError('HTTP 未停止，请查看实例日志')
        cluster(home,args.pg_port,True)
        print('Stopped',args.instance)
        sys.exit()
    if running():
        if json.loads(info.read_text())['url']!=url:
            raise RuntimeError('实例已在其他端口运行')
    else:
        if occupied(args.port):
            raise RuntimeError('HTTP 端口被占用')
        exe=install()
        cluster(home,args.pg_port)
        env=dict(os.environ,HS_LAUNCH=secrets.token_hex(12),HS_INSTANCE=args.instance,HS_PORT=str(args.port),PYTHONUTF8='1')
        run(exe,'-B','-m','haishu.web.db',cwd=ROOT,env=env)
        if args.action=='init':
            sys.exit()
        with (home/'web.log').open('ab') as log:
            proc=subprocess.Popen([str(exe),'-B','-m','haishu.web.app'],cwd=ROOT,env=env,
                  stdin=subprocess.DEVNULL,stdout=log,stderr=log,creationflags=FLAGS)
        info.write_text(json.dumps(dict(launch=env['HS_LAUNCH'],url=url)),encoding='ascii')
        for _ in range(100):
            time.sleep(.15)
            if running():
                break
            if proc.poll() is not None:
                break
        if not running():
            raise RuntimeError('启动失败，请检查 runs 下的 web.log')
    print(url,home/'登录说明.txt')
    if args.open:
        os.startfile(str(home/'登录说明.txt'))
        os.startfile(url)
