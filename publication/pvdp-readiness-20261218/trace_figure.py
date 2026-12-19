"""Draw the publication trace as editable vector text using only the archived aggregate.

Run with --output followed by a new directory. Requires Python 3.10+ and Matplotlib.
"""
from datetime import date
from pathlib import Path
from collections import Counter
import argparse, io, json
import matplotlib as mpl
mpl.use('Agg')
from matplotlib import pyplot as plt
from matplotlib.patches import Circle, Rectangle
from matplotlib.path import Path as Vec
from matplotlib.patches import PathPatch
from example_trace import check
from literature import save

HERE=Path(__file__).resolve().parent
INK='#14334A';MUTED='#405D6B';TEAL='#006E68';ORANGE='#9B4517';RULE='#BFCFD4';PALE='#EAF5F2'
ROWS=(32,39,31); GAP=4; MM=180


def configure():
    mpl.rcParams.update({'font.family':'DejaVu Sans','font.size':8,'svg.fonttype':'none',
                         'svg.hashsalt':'pvdp-evidence-illustration-1','pdf.fonttype':42,
                         'axes.linewidth':0,'savefig.bbox':None,'text.color':INK,'figure.dpi':180})


def draw(ax,letter,record,stamp=True):
    ax.set_xlim(0,180);ax.set_ylim(ROWS['abc'.index(letter)],0);ax.axis('off')
    def txt(x,y,string,size=8,em=False,color=INK,ha='left'):
        return ax.text(x,y,string,fontsize=size,weight='bold' if em else 'normal',va='center',ha=ha,color=color)
    def stroke(x1,y1,x2,y2,c=RULE,lw=.6):
        ax.plot([x1,x2],[y1,y2],color=c,lw=lw,solid_capstyle='butt',zorder=-1)
    def rect(x,y,width,height,c):
        ax.add_patch(Rectangle((x,y),width,height,facecolor=c,edgecolor='none',zorder=-2))
    def head(s):
        if stamp:txt(1.8,3.2,letter,10,True,'#0d222c')
        txt(9,3.2,s,9.7,True)
    if letter=='a':
        head('Which statement is about the submitted record?')
        for x,s in [(9,'Evidence in a report'),(64,'What it describes'),(121,'What to check')]:txt(x,9,s,7.6,True,MUTED)
        stroke(9,12,179,12)
        for j,(kind,subject,limit) in enumerate([
             ('Calculation','The submitted record','Input and software version'),
             ('Database annotation','A catalogue entry','Collection, name and date'),
             ('Published observation','What the source reports','Context of the original claim')]):
            y=15.5+j*6.4
            if j%2==1:rect(8,y-3.1,171,6.2,'#F1F6F7')
            txt(9,y,kind,8.1,True,TEAL if j==0 else INK);txt(64,y,subject,7.85);txt(121,y,limit,7.85)
        stroke(9,31.45,179,31.45)
    elif letter=='b':
        head('Can each source link be counted as independent evidence?')
        cells=record['trace']['symbols'];unique=list(dict.fromkeys(cells));freq=Counter(cells)
        if len(cells)!=7 or len(unique)!=6:raise ValueError('Prepare a new layout for this example.')
        txt(9,10,'Link fields',7.8,True);txt(9,15,'in file order',7.2,False,MUTED)
        txt(9,27,'Distinct URLs',7.8,True);txt(9,32,'exact text',7.2,False,MUTED)
        loc=[40+i*10.7 for i in range(len(cells))]
        average={item:sum(x for x,v in zip(loc,cells) if v==item)/freq[item] for item in unique}
        for i,(x,v) in enumerate(zip(loc,cells)):
            repeated=freq[v]>1
            col=ORANGE if repeated else TEAL
            ax.add_patch(Circle((x,12.3),3.5,facecolor='white',edgecolor=col,lw=.88))
            txt(x,12.3,str(i+1),7.5,True,col,'center')
            target=average[v]
            shape=Vec([(x,15.8),(x,20.2),(target,20.2),(target,25.2)],
                      [Vec.MOVETO,Vec.CURVE4,Vec.CURVE4,Vec.CURVE4])
            ax.add_patch(PathPatch(shape,fc='none',ec=col,lw=.95 if repeated else .78))
        for v,x in average.items():
            col=ORANGE if freq[v]>1 else TEAL
            rect(x-3.65,25.2,7.3,7.3,col);txt(x,28.85,v,7.7,True,'white','center')
        stroke(112,8.9,112,33)
        txt(118,11.75,str(len(cells))+' fields, '+str(len(unique))+' distinct URLs',8.4,True)
        repeated=next(v for v,k in freq.items() if k==2)
        pos=[i+1 for i,v in enumerate(cells) if v==repeated]
        txt(118,18.2,f'Fields {pos[0]} and {pos[1]} share URL {repeated}.',7.7,True,ORANGE)
        txt(118,24.4,'Different URLs can still refer',7.9)
        txt(118,29.45,'to the same document.',7.9)
        stroke(9,38.3,179,38.3)
    elif letter=='c':
        head('Which edition was used for the saved example?')
        data=date.fromisoformat(record['data_version']);build=date.fromisoformat(record['generated_at'][:10])
        for x,k,v in [(9,'Data edition',data.strftime('%d %b %Y').lstrip('0')),
                      (64,'Fixed build stamp (UTC)',build.strftime('%d %b %Y').lstrip('0')),
                      (121,'Software version',record['engine_version'])]:
            txt(x,10,k,7.6,True,MUTED);txt(x,16.2,v,9.8,True,TEAL)
        rect(8,21.2,171,9.1,PALE)
        k=record['matches_by_sha256'];n=record['common_outputs'];m=record['manifests'][0]['declared']
        txt(10,25.8,f'{k} of {n} output files',7.95,True,TEAL)
        txt(50,25.8,f'Both lists give the same SHA-256 values. Only the {m}-file list includes the input.',7.7)


def render(record,output):
    configure();height=sum(ROWS)+2*GAP
    fig=plt.figure(figsize=(MM/25.4,height/25.4),facecolor='white')
    start=0
    for letter,size in zip('abc',ROWS):
        ax=fig.add_axes([0,1-(start+size)/height,1,size/height]);draw(ax,letter,record)
        start+=size+GAP
    fig.canvas.draw();renderer=fig.canvas.get_renderer();boxes=[]
    for ax in fig.axes:
        for label in ax.texts:
            box=label.get_window_extent(renderer=renderer)
            if not ax.bbox.contains(box.x0,box.y0) or not ax.bbox.contains(box.x1,box.y1):
                raise ValueError('Overflow: '+label.get_text())
            for prior,previous in boxes:
                if box.overlaps(prior):raise ValueError('Collision: '+label.get_text()+' and '+previous)
            boxes.append((box,label.get_text()))
    for ext in ('svg','pdf','png'):
        meta={'CreationDate':None,'ModDate':None} if ext=='pdf' else {'Date':'2026-12-18'} if ext=='svg' else {'Software':'PVDP reporting'}
        b=io.BytesIO();fig.savefig(b,format=ext,metadata=meta,dpi=360,facecolor='white')
        save(output/('PVDP-example-trace.'+ext),b.getvalue())
    plt.close(fig)
    return len(boxes)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    row=check(json.loads((HERE/'example-trace.json').read_bytes()))
    print('Checked',render(row,args.output),'non-overlapping text boxes')

