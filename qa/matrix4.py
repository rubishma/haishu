"""End-to-end shop isolation and A15/A16 Web cases on the dedicated regression instance."""
import json,sys,time
from pathlib import Path
from http_accept import Client,target,check,passed,verify_open,check_balance
ROOT=Path(__file__).resolve().parents[1]

def run(port,password_json):
    home=Path(password_json).parent
    check(home.name.startswith('qa'),'isolated QA required')
    keys=json.loads(Path(password_json).read_text(encoding='utf8'))
    def login(name):
        return Client(int(port)).login(name,keys[name])
    c1,c2,m2,f2,a2,other=map(login,['clerk','clerk2','managerS2','financeS2','auditorS2','other'])
    sample=ROOT/'outputs'/'第一阶段_v1.0_20261226'/'复现'/'单据'
    source={p.name:p.read_text(encoding='utf-8-sig') for p in sample.glob('*.csv') if p.name!='alternative.csv'}
    def preview(c,files):
        return c.post('/api/preview',dict(as_of='2026-12-18'),files=files,form=True)
    def batch(b):
        return '/api/batches/'+str(b)
    d1=c1.get('/api/desk')
    t1=target(d1)
    b1=batch(c1.get(t1)['ticket']['batch_id'])
    check(not c2.get('/api/desk')['batches'],'S1 listed')
    c2.request('/api/preview',dict(sample='true',as_of='2026-12-18'),form=True,allowed=(403,))
    files={n:v.replace('S1,','S2,') for n,v in source.items()}
    args=dict(as_of='2026-12-18')
    t=c2.post('/api/tasks',args,files=files,form=True,key='shop-retry-001')
    check(t==c2.post('/api/tasks',args,files=files,form=True,key='shop-retry-001'),'task replay')
    c2.request('/api/tasks',dict(as_of='2026-12-19'),files=files,form=True,key='shop-retry-001',allowed=(409,))
    path='/api/tasks/'+str(t['id'])
    for _ in range(40):
        task=c2.get(path)
        if task['status']=='done':
            break
        time.sleep(.2)
    check(task['status']=='done','S2 task')
    b2=batch(task['batch_id'])
    c2.post(b2+'/publish',{})
    d2=c2.get('/api/desk')
    t2=target(d2)
    check(t1!=t2 and b1!=b2 and len(d2['batches'])==1,'shop keys not independent')
    first_tasks=c1.get('/api/monitor')['tasks']
    second_tasks=c2.get('/api/monitor')['tasks']
    check(not {x['id'] for x in first_tasks}&{x['id'] for x in second_tasks},'task list leak')
    history=batch(next(x['id'] for x in d1['batches'] if x['status']=='history'))
    for user,ticket,base,hidden in [(c1,t2,b2,path),(c2,t1,b1,'/api/tasks/'+str(first_tasks[0]['id'])),(other,t2,b2,path)]:
        for route in (ticket,base,base+'/files/invoice.csv',base+'/export',hidden):
            user.request(route,allowed=(404,))
        user.request(ticket+'/claim',dict(version=1),allowed=(404,))
        user.request('/api/ai',allowed=(404,))
    c2.request(history,allowed=(404,))
    m2.request('/api/tasks/'+str(first_tasks[0]['id'])+'/retry',{},allowed=(404,))
    for who in (c2,m2,f2,a2):
        doc=who.request(b2+'/export',raw=True)[1]
        check(b'S2' in doc and b'S1' not in doc and b'NOV-04' in doc,'export scope')
        check(who.get(t2)['ticket']['shop']=='S2','incorrect detail')
    a2.request(t2+'/claim',dict(version=1),allowed=(403,))
    a2.request(path+'/retry',{},allowed=(403,))
    for who,op,extra in ((c2,'claim',{}),(c2,'submit',dict(note='S2 evidence')),
                         (m2,'approve',dict(receipt='ACK6')),(f2,'apply',dict(credit='DEC-07')),
                         (f2,'apply',dict(credit='DEC-08'))):
        who.post(t2+'/'+op,dict(version=who.get(t2)['ticket']['version'],**extra))
    check_balance(f2.get(t2),600,0,'closed')
    verify_open(c1.get(t1))
    check(not any(e['actor'] in ('financeS2','managerS2','clerk2','auditorS2') for e in c1.get('/api/desk')['events']),'event leak')
    cookies=a2.cookies.copy()
    a2.post('/api/logout',{})
    a2.cookies=cookies
    a2.request(t2,allowed=(401,))
    passed('A12 T1/S1 400+200 vs T1/S2 600+0: same invoice, receipt and both credit IDs. T2 denied.')
    passed('A12 list/detail/write/history/task/retry/download/export isolated; AI absent 404; old cookie 401')
    clean={k:v.replace('INV11','WEB16') for k,v in source.items() if k not in ('credits.csv','receipts.csv')}
    missing=dict(clean)
    missing['invoice.csv']='\n'.join(missing['invoice.csv'].splitlines()[:-1])+'\n'
    mixed=dict(clean)
    mixed['invoice.csv']=mixed['invoice.csv'].replace('USD','EUR',1)
    both=dict(clean)
    both['invoice.csv']=both['invoice.csv'].replace('NOV-01,P01,T01,BASE,6.00','NOV-01,P01,T01,BASE,0.00')
    both['controls.csv']=both['controls.csv'].replace('20.00','14.00')
    (home/'cases.json').write_text(json.dumps(dict(S2=files,missing=missing,mixed=mixed,both=both)),encoding='utf8')
    for case in (missing,mixed):
        bad=preview(c1,case)
        check(bad['blocked'],'invalid input not blocked')
        c1.request(batch(bad['id'])+'/publish',{},allowed=(409,))
    passed('A15 missing row and mixed currency blocked from publication')
    b=preview(c1,both)
    check(not b['blocked'] and b['summary']['delta_cents']==0,'expected net zero')
    c1.post(batch(b['id'])+'/publish',{})
    items=[r for r in c1.get('/api/desk')['tickets'] if r['invoice']=='WEB16']
    check(sorted(r['code'] for r in items)==['EXCESS','SHORT'],'two findings required')
    check(sorted(r['delta_cents'] for r in b['results']['findings'] if r['delta_cents'])==[-600,600],'signed difference')
    passed('A16 net 0 retained separate -600 and +600 cent findings after publish')
    info=c1.get('/api/monitor')
    check(info['worker_alive'] and info['last_success'] and info['anomalies']==0,'heartbeat or balance invariant')
    passed('heartbeat live, publication timestamp present and zero balance anomalies')

if __name__=='__main__':
    run(*sys.argv[1:])
