"""Build a one-page internal pre-submission draft and check page bounds."""
from pathlib import Path
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph
from reportlab.lib.styles import ParagraphStyle
from xml.sax.saxutils import escape
import os, tempfile, pymupdf

HERE=Path(__file__).resolve().parent
W,H=A4
for name,file in [('Cal','calibri'),('CalB','calibrib')]:
    pdfmetrics.registerFont(TTFont(name,'C:/Windows/Fonts/'+file+'.ttf'))


def render(size):
    fd,file=tempfile.mkstemp(dir=HERE,suffix='.pdf');os.close(fd)
    c=Canvas(file,pagesize=A4)
    c.setTitle('PVDB | Web Server Issue proposal - internal draft')
    margin=40; width=W-2*margin
    accent='#096859';ink='#142F42';headers='#086458'
    def tag(y,left,right):
        c.setFillColor(HexColor(accent));c.setFont('CalB',9)
        c.drawString(margin,y,left);c.drawRightString(W-margin,y,right)
    tag(H-36,'NUCLEIC ACIDS RESEARCH    /    WEB SERVER ISSUE','PRE-SUBMISSION PROPOSAL')
    c.setStrokeColor(HexColor('#AFCFC8'));c.line(margin,H-44,W-margin,H-44)
    y=H-54
    for i,p in enumerate((HERE/'Proposal.md').read_text(encoding='utf8').strip().split('\n\n')):
        font='Cal';color=ink;pt=size;lead=size*1.31;gap=7;p=escape(p.strip())
        if p.startswith('# '):
            p=p[2:];font='CalB';pt=21;lead=22;gap=6
        elif p.startswith('## '):
            y-=7;pt=size+1.5;lead=pt*1.2;p=p[3:];font='CalB';color=headers;gap=5
        elif i==1:
            color='#435C68';pt=9.3;lead=11
        elif p.startswith('https:'):
            p=' &nbsp; | &nbsp; '.join('<link href="'+u+'">'+u+'</link>' for u in p.split(' | '));pt=9.5;lead=12;color=accent
        elif p.startswith('DPVweb:'):
            p=' &nbsp; | &nbsp; '.join('<link href="https://doi.org/'+u.split(': ')[1]+'">'+u+'</link>' for u in p.split(' | '));pt=9.2;lead=11
        para=Paragraph(p,ParagraphStyle('body',fontName=font,fontSize=pt,leading=lead,textColor=HexColor(color)))
        _,h=para.wrap(width,H);y-=h;para.drawOn(c,margin,y);y-=gap
    c.line(margin,42,W-margin,42)
    tag(27,'PVDB    /    INTERNAL DRAFT    /    RELEASE REVIEW PENDING','17 DEC 2026      1 / 1')
    c.showPage();c.save()
    if y<49:
        Path(file).unlink();return False
    with pymupdf.open(file) as doc:
        assert len(doc)==1 and len(doc[0].get_links())==6
        txt=doc[0].get_text()
        assert '594' in txt and 'independent user performance' in txt.replace('\n',' ') and '10.1093/nar/gkag1094' in txt
        assert all(0<=b[0]<b[2]<=W+1 and 0<=b[1]<b[3]<=H+1 for b in doc[0].get_text('blocks'))
        print('Verified 1 page, 6 links, body',size,'pt; last baseline margin',round(y))
    os.replace(file,HERE/'PVDB-NAR-Proposal.pdf');return True

if __name__=='__main__':
    if not any(render(s/4) for s in range(47,39,-1)):raise ValueError('Shorten proposal')
