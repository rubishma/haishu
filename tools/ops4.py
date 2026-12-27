"""Read-only combined health check. Emits aggregate counts only, exits 2 on attention."""
from pathlib import Path
import sys,json,urllib.request
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from haishu.web import backup,db,tasks

def state(name):
    h=backup.home(name)
    result={'instance':name,'http':False,'database':False,'worker':False,'shops':[]}
    try:
        i=json.loads((h/'http.json').read_text())
        port=int(i['url'].split(':')[-1])
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open('http://127.0.0.1:'+str(port)+'/health',timeout=2) as response:
            result['http']=json.load(response)==dict(instance=name,launch=i['launch'])
    except (ValueError,KeyError,OSError):
        pass
    with db.connect(False,h) as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        result['database']=True
        shops=c.execute('SELECT DISTINCT tenant,shop FROM members ORDER BY tenant,shop').fetchall()
        for user in shops:
            r=tasks.monitor(c,user)
            due=c.execute("""SELECT count(*) n FROM tasks WHERE tenant=%s AND shop=%s AND
                status='failed' AND http_code=503""",(user['tenant'],user['shop'])).fetchone()['n']
            r.pop('tasks')
            result['worker']=r.pop('worker_alive')
            result['shops'].append(dict(**user,**r,manual_retries=due))
    result['ok']=result['http'] and result['worker'] and not any(
        x['anomalies'] or x['oldest_seconds']>60 or x['manual_retries'] for x in result['shops'])
    return result

if __name__=='__main__':
    try:
        answer=state(sys.argv[1] if len(sys.argv)>1 else 'phase6')
    except (db.psycopg.Error,OSError,ValueError,KeyError) as err:
        answer=dict(ok=False,error=type(err).__name__)
    print(json.dumps(answer,default=str))
    sys.exit(0 if answer['ok'] else 2)
