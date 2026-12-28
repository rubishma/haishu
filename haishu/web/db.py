"""Local Postgres bootstrap and restricted application connection."""
import os
import json
import hashlib
import secrets
from pathlib import Path
import psycopg
from psycopg import sql
from psycopg.rows import dict_row

ROOT=Path(__file__).resolve().parents[2]
HOME=ROOT/'runs'/os.environ.get('HS_INSTANCE','phase6')
HERE=Path(__file__).parent
USERS={'clerk':'clerk','manager':'supervisor','manager2':'supervisor',
       'finance1':'finance','finance2':'finance','auditor':'auditor','other':'clerk'}

S2={'clerk2':'clerk','managerS2':'supervisor','financeS2':'finance','auditorS2':'auditor'}
USERS.update(S2)

def connect(owner=False,home=HOME):
    cfg=json.loads((home/'local.json').read_text(encoding='utf-8'))
    return psycopg.connect(host='127.0.0.1',port=cfg['port'],dbname='postgres',connect_timeout=4,
          user='hs_owner' if owner else 'hs_app',password=cfg['admin' if owner else 'app'],
          options='-c statement_timeout=15000 -c lock_timeout=5000 -c timezone=UTC',row_factory=dict_row)

def password(text,salt):
    return salt+':'+hashlib.pbkdf2_hmac('sha256',text.encode(),salt.encode(),600000).hex()

def init():
    keys=HOME/'accounts.json'
    cfg=json.loads((HOME/'local.json').read_text(encoding='utf-8'))
    with connect(True) as c:
        if not c.execute("SELECT 1 FROM pg_roles WHERE rolname='hs_app'").fetchone():
            c.execute(sql.SQL("CREATE ROLE hs_app LOGIN PASSWORD {}").format(sql.Literal(cfg['app'])))
        old=c.execute("SELECT to_regclass('public.members') AS members,to_regclass('public.schema_migrations') AS version").fetchone()
        if old['members'] and not old['version'] and os.environ.get('HS_COPY_MIGRATION')!='yes':
            raise RuntimeError('旧版数据库请先在副本迁移，禁止直接覆盖')
        c.execute((HERE/'schema.sql').read_text(encoding='utf-8'))
        c.execute((HERE/'migration4.sql').read_text(encoding='utf-8'))
        c.execute((HERE/'migration5.sql').read_text(encoding='utf-8'))
        c.execute((HERE/'migration6.sql').read_text(encoding='utf-8'))
        c.execute((HERE/'speed.sql').read_text(encoding='utf-8'))
        if not keys.exists():
            if c.execute('SELECT 1 FROM members').fetchone():
                raise RuntimeError('本地账号文件缺失，未覆盖已有身份')
            keys.write_text(json.dumps({name:secrets.token_urlsafe(12) for name in USERS}),encoding='utf-8')
        values=json.loads(keys.read_text(encoding='utf-8'))
        if not isinstance(values,dict):
            raise RuntimeError('本地账号文件格式无效，请还原本实例的原文件')
        members=c.execute('SELECT name,password_hash FROM members').fetchall()
        existing={row['name'] for row in members}
        if any(not isinstance(values.get(n),str) or not values[n] for n in existing):
            raise RuntimeError('已有账号缺少凭据，请还原本实例的 accounts.json，未改写登录说明')
        # A complete credential file may still belong to a different copy.
        # Use the same verifier as login before writing any local files.
        for row in members:
            stored=row['password_hash']
            candidate=password(values[row['name']],stored.split(':')[0])
            if not secrets.compare_digest(candidate,stored):
                raise RuntimeError('已有账号凭据不匹配，请还原本实例的 accounts.json，未改写登录说明')
        if set(USERS)-set(values):
            for name in set(USERS)-set(values):
                values[name]=secrets.token_urlsafe(12)
            staging=keys.with_suffix('.pending')
            staging.write_text(json.dumps(values),encoding='utf-8')
            staging.replace(keys)
        lines=['海枢本机模拟登录。请保管好此文件，不要上传。','']
        for name,role in USERS.items():
            if not c.execute('SELECT 1 FROM members WHERE name=%s',(name,)).fetchone():
                c.execute("INSERT INTO members VALUES (%s,%s,%s,%s,%s)",
                  (name,'T2' if name=='other' else 'T1','S2' if name in S2 else 'S1',role,password(values[name],secrets.token_hex(16))))
            lines.append(f"{'S2' if name in S2 else 'S1'}  {name}  {role}  {values[name]}")
        (HOME/'登录说明.txt').write_text('\n'.join(lines),encoding='utf-8-sig')
        print('PostgreSQL',c.info.server_version,'schema ready.')
    with connect() as c:
        print('Demo accounts:',c.execute('SELECT count(*) n FROM members').fetchone()['n'])

if __name__=='__main__':
    init()
