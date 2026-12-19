"""Render two purely aggregate figures using the frozen, de-identified tables in this directory."""
import csv, io, os, tempfile
from pathlib import Path
import matplotlib as mpl
mpl.use('Agg')
from matplotlib import pyplot as plt
from matplotlib.patches import Rectangle

HERE=Path(__file__).resolve().parent
ink='#173448';mute='#475f70';teal='#0a7973';diff='#b95b21';na='#c5d1d8';rule='#cfdce1';pale='#eff6f5';amber='#894d19';blue='#265475'
mpl.rcParams.update({'font.family':'DejaVu Sans','svg.fonttype':'none','pdf.fonttype':42,
                     'svg.hashsalt':'pvdp-publication-2026-12-18','axes.linewidth':0,'text.color':ink})


def table(n):
    with (HERE/n).open(encoding='utf-8',newline='') as f:return list(csv.DictReader(f,delimiter='\t'))


def space(height):
    fig=plt.figure(figsize=(7.12,height),dpi=100,facecolor='white')
    ax=fig.add_axes((0,0,1,1));ax.set_xlim(0,720);ax.set_ylim(height*100,0);ax.axis('off')
    def txt(x,y,s,size=8,weight='normal',color=ink,align='left'):
        return ax.text(x,y,str(s),fontsize=size,color=color,ha=align,va='center',fontweight=weight)
    def ruleat(y,x=15,x1=705):ax.plot([x,x1],[y,y],color=rule,lw=.6,zorder=-1)
    def rect(x,y,w,h,c):ax.add_patch(Rectangle((x,y),w,h,ec='none',fc=c))
    return fig,ax,txt,ruleat,rect


def export(fig,n,output):
    renderer=fig.canvas.get_renderer()
    for text in fig.axes[0].texts:
        bb=text.get_window_extent(renderer=renderer)
        if not(bb.x0>=1 and bb.y0>=1 and bb.x1<=fig.bbox.width-1 and bb.y1<=fig.bbox.height-1):
            raise ValueError('Text overflow: '+text.get_text())
    output.mkdir(exist_ok=True,parents=True)
    for ext in ('pdf','svg','png'):
        final=output/(n+'.'+ext)
        if final.exists():raise FileExistsError('Use a new output path: '+str(final))
        meta={'CreationDate':None,'ModDate':None} if ext=='pdf' else {'Date':'2026-12-18'} if ext=='svg' else {'Software':'PVDP reporting'}
        b=io.BytesIO();fig.savefig(b,format=ext,metadata=meta,dpi=360,facecolor='white')
        with tempfile.NamedTemporaryFile('wb',dir=output,delete=False) as f:f.write(b.getvalue())
        try:os.link(f.name,final)
        finally:Path(f.name).unlink(missing_ok=True)
    plt.close(fig)


def dates(out):
    rows=table('Table1-bibliography.tsv');assert len(rows)==4
    fig,ax,t,line,box=space(4.68)
    t(13,21,'A',12,'bold');t(39,21,'Bibliographic agreement across sources',11,'bold')
    for x,c,label in [(40,teal,'Match'),(150,diff,'Different'),(278,na,'Unavailable')]:
        box(x,45,11,11,c);t(x+17,50,label,8,color=mute)
    t(700,50,'Matches / comparable pairs',8,'normal',mute,'right')
    names=['DOI vs. Europe PMC','Year vs. Europe PMC','Year vs. online year','Online vs. print year']
    for i,r in enumerate(rows):
        y=86+i*42;count=int(r['sample_n']);a,b,c=[int(r[k]) for k in ['same','different','not_comparable']];assert a+b+c==count==200
        t(40,y,names[i],8.25,'bold');x=231
        for k,col in [(a,teal),(b,diff),(c,na)]:
            width=321*k/count
            if k:box(x,y-10,width,16,col)
            x+=width
        t(231,y+16,f'{a} match   /   {b} different   /   {c} unavailable',7.2,color=mute)
        t(698,y,str(a)+' / '+str(a+b),9.4,'bold',ink,'right')
    line(248)
    t(13,271,'B',12,'bold');t(39,271,'Catalogue year differs from the online year',10.6,'bold');t(700,271,'n = 16',9.4,'bold',diff,'right')
    assert int(rows[2]['different'])==16 and int(rows[2]['comparable'])==139
    with (HERE/'literature-evidence/literature-results.tsv').open(encoding='utf-8',newline='') as f:
        contrast=[r for r in csv.DictReader(f,delimiter='\t') if r['online_relation']=='different']
    matched=sum(r['print_year']==r['local_year'] for r in contrast);absent=sum(not r['print_year'] for r in contrast)
    assert matched==14 and absent==2 and matched+absent==len(contrast)==16
    for i in range(16):box(40+i*41.2,303,36,23,teal if i<matched else na)
    t(40,346,'14 match the print year',8.8,'bold',teal)
    t(697,346,'2 lack a print year',8.8,'bold',mute,'right')
    box(39,371,658,44,pale); t(52,393,'Example L094',8.2,'bold');t(195,393,'Catalogue  2023',8.2);t(375,393,'Online  2022',8.2,'bold',diff);t(562,393,'Print  2023',8.2,'bold',teal)
    t(39,439,'200 sampled PMIDs   /   Europe PMC MED and Crossref   /   18 December 2026',8,color=mute)
    export(fig,'Figure1-dates',out)


def qa(out):
    rows=table('Table2-paired.tsv');assert len(rows)==2
    fig,ax,t,line,box=space(4.2)
    t(14,22,'A',12,'bold');t(40,22,'Archived automated evaluation',11,'bold');t(699,22,'594 paired questions',8.5,'bold',mute,'right')
    t(40,54,'Metric',8,'bold',mute)
    for x,lab in ((466,'Earlier'),(574,'Later'),(696,'Change')):t(x,54,lab,8,'bold',mute,'right')
    line(68,40,697)
    for i,r in enumerate(rows):
        n=int(r['n']);earlier=int(r['earlier']);later=int(r['later']);
        assert earlier==int(r['both'])+int(r['lost']) and later==int(r['both'])+int(r['gained'])
        assert n==594 and sum(int(r[k]) for k in ('both','gained','lost','neither'))==n
        y=90+i*38;delta=float(r['change_pp'])
        t(40,y,r['archived_automated_endpoint'],8.5,'bold')
        t(466,y,f'{earlier} ({100*earlier/n:.1f}%)',8.5,align='right');t(574,y,f'{later} ({100*later/n:.1f}%)',8.5,align='right')
        t(696,y,f'{delta:+.2f} pp',8.8,'bold',teal if delta>0 else diff,'right')
    line(154)
    t(14,180,'B',12,'bold');t(40,180,'Questions that changed category',10.6,'bold');
    center=457;scale=3.08
    t(center-14,211,'Lost',8,'bold',diff,'right');t(center+14,211,'Gained',8,'bold',teal)
    for i,r in enumerate(rows):
        y=243+i*51;l=int(r['lost']);g=int(r['gained']);
        t(40,y,r['archived_automated_endpoint'],8.3,'bold')
        box(center-l*scale,y-10,l*scale,20,diff);box(center,y-10,g*scale,20,teal)
        t(center-l*scale-8,y,l,8.8,'bold',diff,'right');t(center+g*scale+8,y,g,8.8,'bold',teal)
    ax.plot([center,center],[223,314],lw=.8,color=ink)
    line(327)
    t(40,354,'The expected citation anchor did not improve with the automated score.',9,'bold',ink)
    t(40,378,'Citation matching does not establish whether the paper supports the answer.',8,color=mute)
    t(40,398,'pp = percentage points. These are machine-generated questions, not independent expert ratings.',7.6,color=mute)
    export(fig,'Figure2-QA',out)


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('output',type=Path)
    dest=p.parse_args().output
    dates(dest);qa(dest)
