from pathlib import Path
from html import escape
import tempfile, json, pymupdf
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph
from reportlab.lib.styles import ParagraphStyle
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
D=Path(__file__).resolve().parent
qa=json.loads((D/'paired.json').read_bytes());dark='#17344a';teal='#006959';blue='#365f8a';rust='#a34213'
plt.rcParams.update({'svg.fonttype':'none','pdf.fonttype':42,'font.family':'DejaVu Sans','text.color':dark,'font.size':10})
for name,filename in [('en','calibri.ttf'),('enb','calibrib.ttf'),('zh','msyh.ttc'),('zhb','msyhbd.ttc')]:
    pdfmetrics.registerFont(TTFont(name,'C:/Windows/Fonts/'+filename))

def proposal(lang):
    stem='Proposal'+('.zh' if lang=='zh' else '')
    parts=(D/(stem+'.md')).read_text(encoding='utf8').strip().split('\n\n')
    w,h=A4
    for pt in [11.6,11.2,10.8,10.4,10.0,9.6]:
        with tempfile.NamedTemporaryFile(dir=D,suffix='.pdf',delete=False) as f:p=Path(f.name)
        c=Canvas(str(p),pagesize=A4);c.setTitle('PVDP | Web Server Issue proposal | Internal draft');y=h-52
        c.setFont('enb',9);c.setFillColor(HexColor(teal));c.drawString(38,h-32,'PVDP    /    NAR WEB SERVER ISSUE');c.drawRightString(w-38,h-32,'PRE-SUBMISSION DRAFT      18 DEC 2026')
        c.setStrokeColor(HexColor('#9ac4bd'));c.line(38,h-40,w-38,h-40)
        for i,block in enumerate(parts):
            title=block.startswith('# ');section=block.startswith('## ')
            size=18 if title else pt+1.6 if section else 9 if i in (1,len(parts)-1,len(parts)-2) else pt
            font=lang+('b' if title or section else '')
            if section:y-=4
            style=ParagraphStyle('t',fontName=font,fontSize=size,leading=size*(1.35 if lang=='en' else 1.52),textColor=HexColor(teal if section else dark),wordWrap='CJK' if lang=='zh' else None)
            para=Paragraph(escape(block.lstrip('# ')),style);a,b=para.wrap(w-76,h);y-=b;para.drawOn(c,38,y);y-=6
        c.showPage();c.save()
        if y>20:
            with pymupdf.open(p) as pdf:
                assert len(pdf)==1 and '594' in pdf[0].get_text() and all(b[0]>0 and b[2]<w and b[3]<h for b in pdf[0].get_text('blocks'))
            p.replace(D/(stem+'.pdf'));print(lang,pt,'bottom margin',round(y));return
        p.unlink()
    raise ValueError('Page overflow')

def finish(f,name):
    for ext in ['svg','pdf','png']:
        path=D/(name+'.'+ext);tmp=path.with_suffix('.tmp');f.savefig(tmp,format=ext,dpi=200,facecolor='white');tmp.replace(path)
    plt.close(f)

def design():
    f,ax=plt.subplots(figsize=(9.5,5.45));f.subplots_adjust(left=0,right=1,bottom=0,top=1);ax.set_axis_off();ax.set_xlim(0,1);ax.set_ylim(0,1)
    def label(x,y,s,sz=11,color=dark,bold=False):ax.text(x,y,s,fontsize=sz,color=color,fontweight='bold' if bold else 'normal',va='center',linespacing=1.5)
    label(.045,.923,'How to interpret a PVDP record',19,dark,True)
    label(.045,.85,'Three questions about the same result require three different kinds of evidence.',11)
    rows=[('A','User analysis','What did my input show?','Interactive output','A result from a particular submission',blue),('B','Catalogue','What does this record count?','Versioned profile','Record units, identifiers and scope',teal),('C','Literature','What did the paper report?','Source-linked statement','Check the original publication',rust)]
    for i,(k,a,b,c,d,col) in enumerate(rows):
        y=.715-.195*i
        ax.add_patch(FancyBboxPatch((.045,y-.078),.91,.15,boxstyle='round,pad=0.005,rounding_size=.012',fc='#f2f6f8',ec='none'))
        label(.067,y,k,16,col,True);label(.125,y+.028,a,12,col,True);label(.125,y-.032,b,10);label(.52,y+.028,c,12,col,True);label(.52,y-.032,d,10)
    label(.045,.152,'Access',11,teal,True);label(.16,.152,'Browser   /   REST API   /   Local MCP connector   /   Agent skills',11)
    label(.045,.066,'Agreement between clients checks data delivery. It does not independently confirm a claim.',10)
    finish(f,'Fig1-evidence')

def paired():
    f=plt.figure(figsize=(10,5.5));f.text(.047,.91,'Answer scores and citation matches moved differently',fontsize=17,weight='bold');f.text(.047,.846,'594 paired questions   /   Archived machine-generated items and automated grades',fontsize=11)
    for j,(k,title) in enumerate([('full_credit','Full credit'),('citation_anchor','Citation anchor match')]):
        x=.052+.49*j;m=qa[k];n=qa['n'];f.text(x,.737,'AB'[j]+'   '+title,weight='bold',fontsize=13)
        ax=f.add_axes([x,.45,.39,.23]);ax.set_xlim(0,100);ax.set_ylim(-.5,1.5);ax.set_axis_off()
        for y,key,col in [(1,'earlier',blue),(0,'later',teal)]:
            v=m[key];ax.barh(y-.12,100,.24,color='#e7edef');ax.barh(y-.12,100*v/n,.24,color=col)
            ax.text(0,y+.16,key.title(),weight='bold',color=col);ax.text(100,y+.16,f'{v}/{n}  ({v/n:.2%})',ha='right')
        f.text(x,.377,f"{m['change_pp']:+.2f} pp",size=16,weight='bold',color=teal if not j else rust)
        f.text(x+.19,.38,f"P = {m['exact_two_sided_mcnemar']:.3g}",size=11)
        f.text(x,.298,f"Gained {m['gained']}    /    Lost {m['lost']}",size=11,weight='bold')
        f.text(x,.231,f"Both {m['both']}    /    Neither {m['neither']}",size=10)
    f.text(.052,.124,'Bars: 0–100%. Changes in percentage points (pp). Two-sided exact McNemar tests; unadjusted.',size=10)
    f.text(.052,.065,'Questions can share sources. A matched citation need not support the answer.',size=10)
    finish(f,'Fig2-paired')
if __name__=='__main__':
    proposal('en');proposal('zh');design();paired()
