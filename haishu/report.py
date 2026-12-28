"""Self-contained, read-only review sheet. No JavaScript or external requests."""
from html import escape
import json

LABELS = {'BASE':'基础费', 'REMOTE':'偏远费', 'EXCESS':'疑似多收', 'SHORT':'少收待查',
          'OK':'相符', 'DISPATCHED':'已出库', 'DISPATCH_LATE':'逾期出库', 'CANCELLED':'已取消',
          'VERIFY_WAREHOUSE':'待查仓单', 'PARTIAL':'未发齐', 'NO_DEADLINE':'缺截止时间',
          'PARCEL':'包裹号', 'CORRECTED':'补发更正', 'TRACK':'追踪号', 'AMBIGUOUS':'多重匹配',
          'RATE_OVERLAP':'价卡重叠', 'RATE_MISSING':'缺价卡', 'ZONE_MISSING':'缺区域依据',
          'UNMATCHED':'无法匹配','CLAUSE_MISSING':'缺条款','UNSUPPORTED_FEE':'未支持费用'}


def e(v):
    return escape(str(v)) if v is not None and v!='' else '—'


def money(v):
    if v is None:
        return '待核实'
    return ('−' if v<0 else '')+f'${abs(v)//100:,}.{abs(v)%100:02}'


def table(title, rows, columns):
    if not rows:
        return ''
    head = ''.join('<th>'+label+'</th>' for k,label in columns)
    def cell(k,v):
        if k=='lines':
            return e('、'.join(json.loads(v)))
        if k in ('fee','method','code','status'):
            return e(LABELS.get(v,v))
        return money(v) if k.endswith('_cents') else e(v)
    content = ''.join('<tr>'+''.join('<td data-label="'+label+'">'+cell(k,r.get(k))+'</td>' for k,label in columns)
                      +'</tr>' for r in rows[:100])
    tail = '仅显示前 100 行，完整结果见同目录 CSV。' if len(rows)>100 else ''
    return f'<h2>{title} <small>{len(rows)} 行</small></h2><section><table><thead><tr>{head}</tr></thead><tbody>{content}</tbody></table></section>{tail}'


def render(meta, results):
    s = meta['summary']
    status = e(s.get('status','批次已阻断'))
    note = '仅列出退回原因，未替换上次成功结果。'
    cards = ''
    if s:
        note = ('同一账单重传，新增收费 0 行。' if meta['replay'] else '首次登记本账单。')
        note += ' 本页按所选日期重新核算，金额单位为美元。'
        if meta['historical']:
            note += ' 当前查看历史时点。'
        if meta['issue_count']:
            note += ' 仍有待复核记录，缺失值不能按零处理。'
        pairs = [('账单原额','raw'),('合同应计','due'),('累计净收费','net'),('待抵扣','outstanding'),
                 ('疑似多收合计','excess'),('少收待查合计','short'),('确认多收','confirmed'),('已抵扣','applied')]
        for name,key in pairs:
            v = s[key+'_cents']
            label = '未确认' if key in ('confirmed','outstanding') and v is None else money(v)
            if key in ('excess','short') and s['due_cents'] is None:
                label = '待核实'
            cards += f'<div><small>{name}</small><b>{label}</b></div>'
        cards = '<article>'+cards+'</article>'
    details = table('异常与缺证',results['rejected'],[('file','文件'),('row','行'),('code','原因码'),('detail','处理依据')])
    if s:
        details += table('逐包复算',results['findings'],[('parcel','包裹'),('fee','费项'),('rate','价卡'),('ship_day','出库日'),('lines','账单行'),('actual_cents','实收'),('due_cents','应计'),('delta_cents','差额'),('code','判断')])
        details += table('抵扣明细',results['balances'],[('line','收费行'),('receipt','回执'),('credits','贷项与撤销'),('confirmed_cents','认可'),('applied_cents','已抵扣'),('outstanding_cents','余额'),('status','状态')])
        details += table('出库分配',results['fulfillment'],[('order_id','订单'),('item','订单行'),('required','应发'),('shipped','已出库'),('remaining','余量'),('status','出库核对')])
        details += table('收费依据',results['charges'],[('line','原行号'),('row','文件行'),('source_parcel','原包裹'),('parcel','计费包裹'),('track','追踪号'),('fee','费项'),('amount_cents','金额'),('proof','更正依据'),('method','匹配')])
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>海枢核查单　{meta['as_of']}</title><style>
*{{box-sizing:border-box}}body{{background:#f1f5f4;color:#183847;font:15px/1.65 'Microsoft YaHei',sans-serif;margin:0 auto;padding:28px 4%;max-width:1260px}}header{{background:#133d49;color:white;padding:24px 28px;border-radius:14px}}header strong{{font-size:23px}}header span{{background:#badfcf;color:#134844;display:inline-block;border-radius:5px;padding:3px 10px;margin-left:14px}}p{{margin:6px 0}}article{{display:grid;grid-template-columns:repeat(4,1fr);gap:1px;background:#dce8e6;margin-top:18px;border-radius:10px;overflow:hidden}}article div{{padding:15px 20px;background:white}}b{{font:600 23px/1.5 'Segoe UI',sans-serif;display:block}}small,footer{{font-size:13px;color:#536974;font-weight:400}}h2{{font-size:18px;margin:21px 0 8px}}section{{overflow:auto;border-radius:9px}}table{{border-collapse:collapse;width:100%;background:white;white-space:nowrap;text-align:left;font-size:14px}}td,th{{padding:11px;border-bottom:1px solid #e5efee}}th{{background:#deece9}}footer{{overflow-wrap:anywhere;margin-top:22px}}@media(max-width:700px){{article{{grid-template-columns:repeat(2,1fr)}}article div{{padding:12px}}header{{padding:16px}} table,tbody{{display:block}}thead{{display:none}}tr{{display:grid;grid-template-columns:1fr 1fr;gap:7px;padding:13px;border-bottom:3px solid #deece9}}td{{padding:0;border:0;white-space:normal;overflow-wrap:anywhere}}td:before{{content:attr(data-label);display:block;color:#587280;font-size:12px}}td:last-child:nth-child(odd){{grid-column:1/3}}}}
</style><header><strong>海枢　运费核查单</strong><span>{status}</span><p>截至 {meta['as_of']}　 /　{note}</p></header>{cards}{details}
<footer>疑似多收与少收待查分别列示。出库记录不证明承运商已揽收。<br>只读计算结果　/　规则 {meta['rule_version']}　/　{meta['run_id']}</footer></html>"""
