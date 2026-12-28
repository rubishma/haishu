import {Workbook,SpreadsheetFile,FileBlob} from '@oai/artifact-tool';
import fs from 'node:fs/promises';import assert from 'node:assert/strict';
const out=process.argv[2],file=out+'/04_模拟对账底稿.xlsx',w=Workbook.create({defaultFont:'Helvetica Neue'}),s=w.worksheets.add('逐笔复算'),d=w.worksheets.add('原始凭据');
const rng=(t,k)=>t.getRange(k),put=(t,k,x)=>rng(t,k).values=[[x]],usd='"$"#,##0.00;[Red]("$"#,##0.00);"$"0.00';
function head(t,k){let f=rng(t,k).format;f.fill='#15515C';f.font={name:'Helvetica Neue',size:10,color:'#FFFFFF',bold:true};f.horizontalAlignment='center';f.rowHeight=23}
function block(t,k,n,x){let f=rng(t,k).format;f.fill='#DCECEB';f.font.bold=true;put(t,'B'+n,x);put(t,'A'+n,'x');rng(t,'A'+n).format.font.color='#BECFCA'}
function setup(t,title,widths,last){
 t.showGridLines=false;let r=rng(t,'A1:'+last);r.format.font={size:10,name:'Helvetica Neue',color:'#203E4A'};r.format.rowHeight=22;r.format.verticalAlignment='center';
 widths.forEach((v,i)=>t.getCell(0,i).format.columnWidth=v);
 put(t,'B2',title);put(t,'B3',t.name);rng(t,'B2').format.font.bold=true;rng(t,'B2').format.font.size=14;rng(t,'B2').format.rowHeight=29;
 rng(t,'B2:'+last[0]+'2').format.borders={bottom:{color:'#9DBDB9',style:'thin'}};
 for(let n of [1,4])rng(t,'A'+n).format.rowHeight=8;
}
setup(s,'海枢运费复核底稿',[2,26,16,14,14,14,14,14,15,15],'J22');
setup(d,'H1001 模拟凭据',[2,27,19,18,18,18,28],'G23');
put(d,'B5','模拟订单 H1001，S1 店，W1 仓。金额为美元。每次演练请保留原始副本。')
block(d,'B6:G6',6,'11 月账单 INV11')
rng(d,'B7:G11').values=[['原始行','包裹','费项','金额 USD','追踪号','核对依据'],['NOV-01','P01','基础费',6,'T01','出库 2 件'],['NOV-02','P02','基础费',6,'T02','出库 1 件'],['NOV-03','P02','偏远费',2,'T02','Z02 证明'],['NOV-04','P02','基础费',6,'T02','补发分支改映射至 P03']];head(d,'B7:G7')
block(d,'B13:G13',13,'价卡、回执和抵扣')
rng(d,'B14:G21').values=[['凭据','核实日或起始日','单位','金额 USD','关联','口径'],['V1 基础费','2026-11-01','包',6,'C1-1','11 月出库'],['V1 偏远费','2026-11-01','包',2,'C1-2','每个偏远包一次'],['ACK6','2026-11-29','笔',6,'NOV-04','认可并确认'],['DEC-07','2026-12-07','笔',-4,'SET4','12 月 6 日生效'],['DEC-08','2026-12-18','笔',-2,'SET2','12 月 17 日生效'],['普通包数量',null,'包',null,'P01 + P02','按出库包数计费'],['额外补发包',null,'包',null,'W3 + MAP3','仅限补发分支']];head(d,'B14:G14');
put(d,'B20','原始出库包数');put(d,'D20',2);put(d,'D21',1);
for(let i=15;i<=19;i++){let date=rng(d,'C'+i).values[0][0];put(d,'C'+i,Date.parse(date)/86400000+25569)}
rng(d,'C15:C19').setNumberFormat('yyyy-mm-dd')
for(let k of ['E8:E11','E15:E19','D20:D21']){let r=rng(d,k);r.format.fill='#FFF1CD';r.format.font.color='#17479B';r.format.horizontalAlignment='right';if(k[0]=='E')r.setNumberFormat(usd)}
put(d,'B23','依据为随包单据中的 invoice、rates、receipts、credits、alternative 及模拟合同。')
put(s,'B5','H1001 的 9 个独立截面。金额为美元。空缺用文字表示，已抵扣按核实日列示。')
block(s,'B6:J6',6,'模拟结果')
rng(s,'B7:J7').values=[['情形','截至日期','账单原额','合同应计','账面差额','确认多收','已抵扣','待抵扣','净收费']];head(s,'B7:J7')
let rows=['正常拆包','疑似多收','已确认','贷项尚未核实','部分抵扣','全额抵扣','冲回并重开','补发改判','缺少价卡'],dates=['11-25','11-25','11-30','12-06','12-07','12-18','12-19','11-26','11-25']
const f=(k,x)=>rng(s,k).formulas=[['='+x.replaceAll('@',"'原始凭据'!")]]
for(let j=0;j<9;j++){
 let n=j+8;put(s,'B'+n,rows[j]);put(s,'C'+n,Date.parse('2026-'+dates[j])/86400000+25569)
 let z=n==8?'9':'11',ar='@$E$8:$E$'+z;
 if(n===8||n===9)f('D'+n,'IF(AND(COUNT('+ar+')='+(n===8?2:4)+',MIN('+ar+')>=0),SUM('+ar+'),"查账单")');else f('D'+n,'D$9')
 if(n==8)f('E8','IF(AND(COUNT(@$E$15,@$D$20)=2,@$D$20>0,@$E$15>=0),@$D$20*@$E$15,"查价卡")')
 else if(n===9)f('E9','IF(AND(COUNT(E8,@$E$16)=2,@$E$16>=0),E8+@$E$16,"查价卡")')
 else if(n===15)f('E15','IF(AND(COUNT(E9,@$D$21)=2,@$D$21>0),E9+@$D$21*@$E$15,"查补发")')
 else if(n===16)put(s,'E16','缺价卡');else f('E'+n,'E$9')
 f('F'+n,'IF(COUNT(D'+n+':E'+n+')=2,ROUND(D'+n+'-E'+n+',2),"待补证")')
 if(j>=2&&j<=6){if(n==10)f('G10','IF(AND(COUNT(@$E$17,F10)=2,@$E$17>0,@$E$17<=F10),@$E$17,"查回执")');else f('G'+n,'G$10')
 f('I'+n,'IF(AND(COUNT(G'+n+':H'+n+')=2,G'+n+'>=H'+n+'),ROUND(G'+n+'-H'+n+',2),"复查")')
 }else{put(s,'G'+n,j==0||j==7?'不适用':'未确认');put(s,'I'+n,'不适用')}
 if(n===12)f('H12','IF(AND(COUNT(@$E$18)=1,@$E$18<0),-@$E$18,"查贷项")')
 else if(n===13)f('H13','IF(AND(COUNT(H12,@$E$19)=2,@$E$19<0),H12-@$E$19,"查贷项")')
 else if(n===14)f('H14','IF(COUNT(H13)=1,H13+@$E$19,"查冲回")');else put(s,'H'+n,0)
 f('J'+n,'IF(COUNT(D'+n+',H'+n+')=2,ROUND(D'+n+'-H'+n+',2),"复查")')
}
rng(s,'C8:C16').setNumberFormat('yyyy-mm-dd');rng(s,'D8:J16').setNumberFormat(usd);rng(s,'C8:J16').format.horizontalAlignment='right'
rng(s,'B12:J12').format.fill='#E3F2ED';rng(s,'B12:J12').format.font.bold=true;
block(s,'B18:J18',18,'复核说明')
;['正常拆包仅保留 NOV-01、02 并将两包设为普通区。原账单中 P02 属偏远区。','补发改判要求 W3 和 MAP3 同时成立。补发与缺价卡均从未确认的账单单独推演。','冲回情形撤销第二笔贷项。各行代表不同时间或条件，禁止纵向合计。','日期与分支固定。更改原始凭据页金额可复算，若出现复查提示，请先核实单据。'].forEach((x,i)=>put(s,'B'+(19+i),x))
w.recalculate()
await(await SpreadsheetFile.exportXlsx(w)).save(file);
const copy=await SpreadsheetFile.importXlsx(await FileBlob.load(file))
console.log((await copy.inspect({kind:'table',range:'逐笔复算!D12:J12',include:'values,formulas',tableMaxCols:8,maxChars:450})).ndjson)
console.log((await copy.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!',options:{useRegex:true,maxResults:4}})).ndjson)
for(let [sheetName,range] of [['逐笔复算','A1:J22'],['原始凭据','A1:G23']]){let blob=await copy.render({sheetName,range,scale:1,format:'png'});await fs.writeFile(sheetName+'.png',new Uint8Array(await blob.arrayBuffer()))}
assert.equal(copy.worksheets.getItemAt(0).getRange('I12').values[0][0],2)
