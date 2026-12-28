"""Local Windows instance only. No system service, no global PATH or scheduled task."""
from pathlib import Path
import hashlib
import argparse
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import time
import urllib.error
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
    if not vp.is_file() or not all((BIN/n).is_file() for n in ('postgres.exe','pg_ctl.exe','initdb.exe')) or not (WORK/'installed').is_file():
        raise RuntimeError('缺少本机运行环境。请按第六阶段手册使用 tools/install_local.py 从已验证的本地副本安装。')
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

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['init','start','stop','db','stop-db'])
    parser.add_argument('--instance',default='phase6')
    parser.add_argument('--pg-port',type=int,default=55550)
    parser.add_argument('--port',type=int,default=8850)
    parser.add_argument('--open',action='store_true')
    args=parser.parse_args()
    if not args.instance.isascii() or not args.instance.isalnum():
        parser.error('Only ASCII letters and digits in instance name')
    if args.instance.lower() in ('phase3','phase4','phase5'):
        parser.error('Use the original release to manage the original demo')
    if not (1<=args.port<=65535 and 1<=args.pg_port<=65535) or args.port==args.pg_port:
        parser.error('两个端口须在 1–65535 范围内且不能相同')
    home=ROOT/'runs'/args.instance
    cfgfile=home/'local.json'
    if cfgfile.exists():
        cfg=json.loads(cfgfile.read_text(encoding='utf8'))
        if not isinstance(cfg,dict) or cfg.get('port')!=args.pg_port:
            raise RuntimeError('数据库端口与本实例 local.json 不一致，未执行操作')
        if args.action not in ('stop','stop-db') and not all(
                isinstance(cfg.get(k),str) and cfg[k] for k in ('admin','app')):
            raise RuntimeError('本实例 local.json 不完整，请还原同一实例的原文件')
    if args.action in ('db','stop-db'):
        cluster(home,args.pg_port,args.action=='stop-db')
        sys.exit()
    url=f'http://127.0.0.1:{args.port}'
    info=home/'http.json'
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def running(strict=False):
        if not info.exists():
            return False
        previous=json.loads(info.read_text())
        if not isinstance(previous,dict) or not re.fullmatch(
                'http://127[.]0[.]0[.]1:[0-9]{1,5}',str(previous.get('url',''))) or not re.fullmatch(
                '[a-f0-9]{24}',str(previous.get('launch',''))):
            raise RuntimeError('http.json 元数据异常，请核查本实例，未发送停止信号')
        recorded=int(previous['url'].rsplit(':',1)[1])
        if not 1<=recorded<=65535:
            raise RuntimeError('http.json 端口无效')
        if not occupied(recorded):
            return False
        if previous['url']!=url:
            raise RuntimeError('HTTP 端口与正在运行的实例不一致，未执行操作')
        try:
            with opener.open(url+'/health',timeout=2) as response:
                if json.load(response)==dict(instance=args.instance,launch=previous['launch']):
                    return True
        except (OSError,ValueError):
            pass
        if strict:
            raise RuntimeError('无法确认 HTTP 实例身份，未停止数据库。请检查端口和 web.log 后重试')
        return False
    if args.action=='stop':
        if not info.exists() and occupied(args.port):
            raise RuntimeError('缺少 HTTP 身份信息且端口正被占用，未执行停止')
        if running(strict=True):
            launch=json.loads(info.read_text())['launch']
            (home/f'stop-{launch}').touch()
            for _ in range(100):
                time.sleep(.15)
                if not occupied(args.port) and not running():
                    break
            else:
                raise RuntimeError('HTTP 未停止，请查看实例日志')
        cluster(home,args.pg_port,True)
        print('Stopped',args.instance)
        sys.exit()
    already=running(strict=True)
    if not already:
        if occupied(args.port):
            raise RuntimeError('HTTP 端口被占用')
        exe=install()
        db_was_up=occupied(args.pg_port) if (home/'local.json').exists() else False
        cluster(home,args.pg_port)
        env=dict(os.environ,HS_LAUNCH=secrets.token_hex(12),HS_INSTANCE=args.instance,HS_PORT=str(args.port),PYTHONUTF8='1')
        try:
            run(exe,'-B','-m','haishu.web.db',cwd=ROOT,env=env)
        except (OSError,subprocess.CalledProcessError):
            if not db_was_up:
                cluster(home,args.pg_port,True)
            raise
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
    # /health proves process identity only. Never announce a usable desk
    # while the DB or task heartbeat is unavailable.
    try:
        for attempt in range(25):
            try:
                with opener.open(url+'/ready',timeout=5) as res:
                    if json.load(res).get('ready') is True:
                        break
            except urllib.error.HTTPError as exc:
                if exc.code!=503 or already:
                    raise RuntimeError('服务未就绪，请运行 tools/ops4.py '+args.instance+' 检查数据库与任务进程') from None
            except (OSError,ValueError):
                if already:
                    raise RuntimeError('就绪检查未响应，请核对实例日志') from None
            time.sleep(.25)
        else:
            raise RuntimeError('任务进程或数据库未就绪，请查看 worker.log 并运行 tools/ops4.py '+args.instance)
    except RuntimeError:
        # A failed probe must not leave a freshly launched instance behind,
        # or tear down one started by another invocation.
        if not already:
            (home/('stop-'+env['HS_LAUNCH'])).touch()
            proc.wait(timeout=20)
            if not db_was_up:
                cluster(home,args.pg_port,True)
        raise
    print(url,home/'登录说明.txt')
    if args.open:
        os.startfile(str(home/'登录说明.txt'))
        os.startfile(url)


if __name__=='__main__':
    try:
        main()
    except (ValueError,KeyError) as exc:
        sys.exit('配置文件格式错误，请核对实例的 local.json、http.json 和账号文件。'+type(exc).__name__)
    except (RuntimeError,OSError,subprocess.CalledProcessError) as exc:
        sys.exit('海枢操作失败。'+str(exc))
