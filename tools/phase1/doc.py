from docx import Document
from docx.shared import Pt, Inches,RGBColor
from docx.oxml import OxmlElement as E
from docx.oxml.ns import qn
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from pathlib import Path
import sys,re
d=Document()
sec=d.sections[0];sec.page_width=Inches(8.5);sec.page_height=Inches(11);sec.left_margin=sec.right_margin=sec.top_margin=sec.bottom_margin=Inches(1)
for style,size in [('Normal',12),('Heading 1',15),('Title',18)]:
 st=d.styles[style];st.font.name='Times New Roman';st.font.size=Pt(size);st.font.color.rgb=RGBColor.from_string('10191D')
 f=st.element.get_or_add_rPr().rFonts;f.set(qn('w:eastAsia'),'微软雅黑')
 for x in list(f.attrib):
  if 'theme' in x.lower():del f.attrib[x]
 st.paragraph_format.space_before=Pt(10 if style=='Heading 1' else 0);st.paragraph_format.space_after=Pt(6);st.paragraph_format.line_spacing=1.12
 for el in st.element.xpath('./w:pPr/w:pBdr'):el.getparent().remove(el)
 if style!='Normal':st.font.bold=True
p=sec.footer.paragraphs[0];p.alignment=1;field=E('w:fldSimple');field.set(qn('w:instr'),'PAGE');p._p.append(field)
urls=iter(['https://developer-docs.amazon/sp-api/docs/report-type-values-order','https://developer-docs.amazon/sp-api/docs/confirm-the-shipment-status','https://www.ups.com/us/en/business-solutions/ups-billing','https://www.fedex.com/content/dam/fedex-com/billing/help/FedEx_Billing_Online_User_Guide_en_us.pdf#page=85'])
for i,page in enumerate(Path('prd.txt').read_text(encoding='utf8').split('\n@\n')):
 title,*body=page.splitlines();p=d.add_paragraph(title,'Title');p.paragraph_format.page_break_before=bool(i)
 table=None
 for line in body:
  if line.startswith('|'):
   head=table is None
   if head:
    table=d.add_table(0,3);table.autofit=False
    for col,width in zip(table.columns,[1.35,2.72,2.43]):col.width=Inches(width)
   row=table.add_row();pr=row._tr.get_or_add_trPr();pr.append(E('w:cantSplit'))
   if head:pr.append(E('w:tblHeader'))
   for cell,txt in zip(row.cells,line[1:].split('|')):
    p=cell.paragraphs[0];r=p.add_run(txt);r.bold=head;r.font.size=Pt(10.5);p.paragraph_format.space_before=Pt(4);p.paragraph_format.space_after=Pt(4)
    fill=E('w:shd');fill.set(qn('w:fill'),'184857' if head else ('EDF4F4' if len(table.rows)%2==0 else 'F7F9FA'));cell._tc.get_or_add_tcPr().append(fill)
    if head:r.font.color.rgb=RGBColor.from_string('FFFFFF')
   continue
  table=None
  if line.startswith('# '):d.add_heading(line[2:],1);continue
  p=d.add_paragraph()
  for part in re.split(r'(\[.*?\])',line):
   if part.startswith('['):
    h=E('w:hyperlink');h.set(qn('r:id'),p.part.relate_to(next(urls),RT.HYPERLINK,is_external=True))
    r=p.add_run(part[1:-1]);r.underline=True;r.font.color.rgb=RGBColor.from_string('00645E');h.append(r._r);p._p.append(h)
   else:p.add_run(part)
d.core_properties.author='海枢项目组（模拟项目）';d.core_properties.title='海枢履约与运费核查产品需求'
d.save(Path(sys.argv[1])/'02_产品需求.docx')
