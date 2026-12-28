"""Offline bootstrap and shutdown probes. Run python -X utf8 -B -m unittest qa.ops_boot -v.

Only synthetic files under a new work subdirectory are used. No PostgreSQL,
application server, socket, installed runtime, account or demo is accessed.
"""
import ast
from contextlib import ExitStack, redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
INSTANCE = 'qaops01'
HTTP, PG = 49801, 49802
LAUNCH = '0123456789abcdef01234567'
BIN = Path('pgsql/package/native/bin')
EXES = ('postgres.exe','pg_ctl.exe','initdb.exe')


def load_copy(path):
    """Load the copied module, postponing only its original __main__ branch."""
    tree = ast.parse(path.read_text(encoding='utf-8-sig'), filename=str(path))
    branch = tree.body.pop()
    if not isinstance(branch, ast.If) or '__main__' not in ast.dump(branch.test):
        raise AssertionError('Review changed entry point')
    ns = dict(__name__='__main__', __file__=str(path))
    exec(compile(tree,str(path),'exec'),ns)
    main = compile(ast.Module(body=[branch],type_ignores=[]),str(path),'exec')
    return ns, main


def runtime(base, omit=None):
    folder = base/'work/phase3'
    for file in [Path('venv/Scripts/python.exe'),Path('installed'),*(BIN/name for name in EXES)]:
        if file.name != omit:
            (folder/file).parent.mkdir(parents=True,exist_ok=True)
            (folder/file).touch()
    return folder


class Bootstrap(unittest.TestCase):
    def setUp(self):
        work = ROOT/'work'
        work.mkdir(exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=work,prefix='ops-isolated-')
        self.addCleanup(temporary.cleanup)
        self.app = Path(temporary.name)/'app'
        self.home = self.app/'runs'/INSTANCE
        self.home.mkdir(parents=True)
        self.marker = self.home/('stop-'+LAUNCH)
        for name in ('local_web.py','tools/install_local.py','haishu/web/db.py','requirements-web.txt'):
            path = self.app/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes((ROOT/name).read_bytes())
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.run = stack.enter_context(patch('subprocess.run'))
        self.run.return_value = subprocess.CompletedProcess([],0,b'',b'')
        stack.enter_context(patch('subprocess.Popen',side_effect=AssertionError('No real processes')))
        stack.enter_context(patch('time.sleep'))
        sock = stack.enter_context(patch('socket.socket'))
        self.connect = sock.return_value.__enter__.return_value.connect_ex
        self.connect.return_value = 10061
        self.opener = stack.enter_context(patch('urllib.request.build_opener')).return_value
        self.opener.open.side_effect = AssertionError('Unexpected health check')
        stack.enter_context(redirect_stdout(io.StringIO()))
        stack.enter_context(redirect_stderr(io.StringIO()))

    def web(self, action, port=HTTP, pg=PG):
        path = self.app/'local_web.py'
        ns,main = load_copy(path)
        # Avoid project aliases and junctions. The real cluster(), URL,
        # argument processing and signal paths use this copied project.
        ns['ascii_root'] = lambda: self.app
        argv = [str(path),action,'--instance',INSTANCE,'--port',str(port),'--pg-port',str(pg)]
        with patch.object(sys,'argv',argv):
            try:
                exec(main,ns)
            except SystemExit as exc:
                return exc.code in (0,None)
            except (RuntimeError,ValueError):
                return False
        return True

    def fake_live(self, health):
        runtime(self.app)
        (self.home/'pgdata').mkdir()
        (self.home/'pgdata/PG_VERSION').write_text('17')
        (self.home/'local.json').write_text(json.dumps(dict(port=PG,admin='fake',app='fake')))
        url = f'http://127.0.0.1:{HTTP}'
        (self.home/'http.json').write_text(json.dumps(dict(url=url,launch=LAUNCH)))

        def connect(address):
            self.assertEqual(address[0],'127.0.0.1')
            return 0 if address[1]==PG or (address[1]==HTTP and not self.marker.exists()) else 10061

        def answer(path, **kwargs):
            self.assertEqual(path,url+'/health')
            if health=='timeout':
                raise TimeoutError('simulated busy HTTP')
            out = dict(instance=INSTANCE,launch=LAUNCH if health=='match' else 'f'*24)
            return io.BytesIO(json.dumps(out).encode())

        self.connect.side_effect = connect
        self.opener.open.side_effect = answer

    def stops(self):
        return sum('stop' in args[0][0] for args in self.run.call_args_list)

    def test_matched_shutdown(self):
        self.fake_live('match')
        self.assertTrue(self.web('stop'))
        self.assertTrue(self.marker.exists())
        self.assertEqual(self.stops(),1)

    def safe_refusal(self, **kw):
        ok = self.web('stop',**kw)
        self.assertEqual((ok,self.marker.exists(),self.stops()),(False,False,0),
                         'Expected failure before HTTP signal or PostgreSQL shutdown')

    def test_wrong_http_port_does_not_signal(self):
        self.fake_live('match')
        self.safe_refusal(port=HTTP+5)

    def test_wrong_pg_port_does_not_signal(self):
        self.fake_live('match')
        self.safe_refusal(pg=PG+5)

    def test_unconfirmed_http_does_not_stop_database(self):
        self.fake_live('timeout')
        self.safe_refusal()

    def test_different_launch_does_not_stop_database(self):
        self.fake_live('other')
        self.safe_refusal()

    def test_invalid_first_pg_port_rejected_before_bootstrap(self):
        runtime(self.app)
        ok = self.web('init',pg=0)
        self.assertEqual((ok,(self.home/'local.json').exists(),self.run.call_count),(False,False,0))

    def test_missing_runtime_rejected_before_first_boot(self):
        for missing in ('initdb.exe','pg_ctl.exe'):
            with self.subTest(missing=missing):
                runtime(self.app)
                (self.app/'work/phase3'/BIN/missing).unlink()
                ns,_ = load_copy(self.app/'local_web.py')
                with self.assertRaises((RuntimeError,ValueError)):
                    ns['install']()

    def test_offline_install_requires_both_pg_utilities(self):
        for missing in ('initdb.exe','pg_ctl.exe'):
            with self.subTest(missing=missing):
                fresh = self.app/('fresh-'+missing)
                src = self.app/('source-'+missing)
                runtime(src,missing)
                (fresh/'tools').mkdir(parents=True)
                for dest in (fresh,src):
                    (dest/'requirements-web.txt').write_bytes((self.app/'requirements-web.txt').read_bytes())
                script = fresh/'tools/install_local.py'
                script.write_bytes((self.app/'tools/install_local.py').read_bytes())
                ns,_ = load_copy(script)
                with self.assertRaises((RuntimeError,ValueError)):
                    ns['install'](src)
                self.assertFalse((fresh/'work/phase3').exists(),'incomplete install prevents retry')

    def test_missing_existing_account_is_not_silently_reissued(self):
        # A valid members table already contains clerk. Recreating the JSON
        # entry without updating that member would generate a false login guide.
        driver = MagicMock()
        with patch.dict(sys.modules,{'psycopg':driver,'psycopg.rows':driver.rows}):
            ns,_ = load_copy(self.app/'haishu/web/db.py')
        ns['HOME'] = self.home
        for name in ('schema.sql','migration4.sql','migration5.sql','migration6.sql','speed.sql'):
            (ns['HERE']/name).touch()
        (self.home/'local.json').write_text(json.dumps(dict(port=PG,admin='fake',app='fake')))
        values = {user:'fixture-only' for user in ns['USERS'] if user!='clerk'}
        keys = self.home/'accounts.json'
        keys.write_text(json.dumps(values),encoding='utf-8')
        before = keys.read_bytes()
        connection = MagicMock()
        ns['connect'] = MagicMock(return_value=connection)
        query = connection.__enter__.return_value.execute
        query.return_value.fetchone.return_value = dict(members=True,version=True,n=len(ns['USERS']))
        query.return_value.fetchall.return_value = [dict(name=k) for k in ns['USERS']]
        with self.assertRaises((RuntimeError,ValueError)):
            ns['init']()
        self.assertEqual(keys.read_bytes(),before)
        self.assertFalse((self.home/'登录说明.txt').exists())


if __name__=='__main__':
    unittest.main()
