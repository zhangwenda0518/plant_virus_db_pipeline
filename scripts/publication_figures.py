"""Generate editable vector PDFs from the release inventory (ReportLab)."""
import csv
from io import BytesIO
import json
import os
import tempfile

from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
from reportlab.pdfbase.pdfmetrics import stringWidth
from publication_check import ROOT, OUT, EDITION, atomic

folder = ROOT / "publication" / EDITION
folder.mkdir(parents=True, exist_ok=True)
m = json.loads((OUT/"manifest.json").read_text(encoding="utf8"))
with (OUT/"gallery.tsv").open(encoding="utf8") as f:
    gallery = list(csv.DictReader(f, delimiter="\t"))
states = m["evidence"]["by_status"]
ink, gray, teal, sky, amber, fog, rule = "#12314A","#465F71","#00796F","#316FA2","#B35B16","#EDF4F5","#CDDBE1"
W,H = 540,342


def txt(x,y,s,size=10,color=ink,b=False,align="left",limit=None):
    font="Helvetica-Bold" if b else "Helvetica"
    w = stringWidth(s,font,size)
    if limit is not None:
        assert w <= limit, (s,w,limit)
    c.setFont(font,size)
    c.setFillColor(HexColor(color))
    x -= w/2 if align=="center" else w if align=="right" else 0
    assert x>=0 and x+w <= W and y>=0, (x,y,s)
    c.drawString(x,y,s)


def rect(x,y,w,h,col):
    c.setFillColor(HexColor(col))
    c.rect(x,y,w,h,fill=1,stroke=0)


def line(x,y,X,Y,col=rule,width=1):
    c.setStrokeColor(HexColor(col))
    c.setLineWidth(width)
    c.line(x,y,X,Y)


def begin(index,title,sub):
    global buf,c,H
    H = 216 if index==0 else 342
    buf=BytesIO()
    c=Canvas(buf,pagesize=(W,H),invariant=True)
    c.setTitle(title)
    c.setAuthor("PVDB")
    if index:
        txt(23,313,"PVDB    /    "+str(index).zfill(2),9,teal,True)
        txt(517,313,"INVENTORY    "+EDITION,8,gray,False,"right")
        txt(23,284,title,19,ink,True)
        txt(23,263,sub,10,gray)
        line(23,248,517,248)


def save(name,foot=""):
    if foot:
        line(23,44,517,44)
        txt(23,23,foot,9,gray)
    c.showPage()
    c.save()
    with tempfile.NamedTemporaryFile(dir=folder,delete=False) as f:
        f.write(buf.getvalue())
    os.replace(f.name,folder/(name+".pdf"))


begin(1,"One catalogue, three different units","Each index answers a distinct question. Its denominator travels with the result.")
for i,(title,n,unit,question,detail,col) in enumerate([
    ("Reference",m["tables"]["Ref.nr"]["rows"],"NR records","Which file was counted?","Ordered IDs and file checksums",teal),
    ("Coverage",m["coverage"]["entries"],"index entries","What is represented?","Scope flag and presence by entry",sky),
    ("Evidence",m["evidence"]["entries"],"candidate claims","What supports the claim?","Source fields and review state",amber)]):
    y=210-58*i
    rect(23,y-17,4,43,col)
    txt(38,y+7,title,12,ink,True)
    txt(38,y-8,unit,9,gray)
    txt(216,y-2,f"{n:,}",18,col,True,"right")
    line(238,y-13,238,y+20)
    txt(255,y+7,question,11,ink,True)
    txt(255,y-9,detail,10,gray)
rect(23,55,494,21,fog)
txt(34,62,"Shared publication record    /    file inventory     +     counting unit     +     review status",10,ink,True)
save("Figure_1","The three totals are not additive. The inventory describes records, not a count of official species.")

begin(2,"Counting labels is not counting records","Distinct values within each metadata table. Labels include working names.")
for j,(unit,col) in enumerate([("Rows",ink),("TaxID values",teal),("Species labels",sky)]):
    x=166+112*j
    rect(x,225,8,8,col)
    txt(x+13,225,unit,9,gray)
for i,(key,title) in enumerate([("Ref","Parent"),("Ref.nr","NR"),("Ref.species_rep","Representative")]):
    y=197-i*54
    txt(23,y-15,title,10,ink,True)
    for j,(field,col) in enumerate([("rows",ink),("taxids",teal),("species_labels",sky)]):
        n=m["tables"][key][field]
        w=340*n/9000
        rect(126,y-14*j,340,9,fog)
        rect(126,y-14*j,w,9,col)
        txt(515,y-14*j+1,f"{n:,}",9,ink,True,"right")
save("Figure_2","Bars start at zero and share a 9,000-unit scale. Counts refer to TSV files, not matched FASTA files.")

begin(3,"A source link is not a review decision","Candidate evidence records by stored status. Each record appears once.")
for i,(k,name,col) in enumerate([("extracted","Extracted",sky),("needs_review","Needs review",amber),("pending","Pending",gray),("applied","Applied",teal),("reconciled","Reconciled",teal)]):
    y=214-i*30
    n=states[k]
    txt(23,y,name,10,ink,True)
    rect(123,y-1,290,11,fog)
    rect(123,y-1,290*n/450,11,col)
    txt(452,y,str(n),10,ink,True,"right")
    txt(517,y,f"{100*n/sum(states.values()):.1f}%",10,gray,False,"right")
txt(23,62,f"{m['evidence']['source_field_present']:,} of {sum(states.values()):,} records contain a URL, DOI or PMID field.",11,teal,True)
save("Figure_3","Field presence does not establish source validity. Applied and reconciled are workflow states, not accuracy estimates.")

begin(4,"What the image metadata actually records","Licence field contents by source. Equal-width bars show shares within each source.")
for i,(k,col) in enumerate([("Empty",gray),("No reuse licence found",amber),("Other text",teal)]):
    x=[23,125,305][i]
    rect(x,226,8,8,col)
    txt(x+13,226,k,9,ink)
txt(517,226,"Records",9,gray,True,"right")
for i,r in enumerate(gallery):
    y=205-i*14
    n=int(r["records"])
    if i==10:line(23,y+11,517,y+11)
    txt(23,y,r["source"],9,ink,i==10)
    x=125
    for k,col in [("blank_license",gray),("no_reuse_licence_found",amber),("other_license_text_not_verified",teal)]:
        width=325*int(r[k])/n
        if width:rect(x,y, width,7,col)
        x+=width
    txt(517,y,f"{n:,}",9,ink,i==10,"right")
save("Figure_4","Other text includes mixed terms. Neither a DOI nor a non-empty licence field proves permission to redistribute.")

begin(0,"PVDB | From catalogue records to citable evidence","")
txt(22,183,"PVDB",20,teal,True)
txt(92,183,"Plant Virus Database Platform",19,ink,True)
line(22,169,518,169)
for i,(label,sub,col) in enumerate([("Count","Identify the unit",sky),("Trace","Inspect the source",teal),("Report","Cite the edition",ink)]):
    x=94+176*i
    if i<2:
        line(x+42,123,x+131,123,rule,2)
        line(x+124,128,x+131,123,teal,1.6)
        line(x+124,118,x+131,123,teal,1.6)
    c.setStrokeColor(HexColor(col))
    c.setLineWidth(1.6)
    if i==0:
        for j,w in enumerate([35,24,29]):
            rect(x-17,133-j*12,w,6,col)
    elif i==1:
        for a,b in [(-17,0),(15,-12),(15,13)]:c.circle(x+a,123+b,5,stroke=1,fill=0)
        for v in [-12,13]:line(x-12,123,x+10,123+v,col,1.5)
    else:
        c.rect(x-14,104,28,37,stroke=1,fill=0)
        for j,w in enumerate([17,17,11]):rect(x-8,130-8*j,w,2,col)
    txt(x,78,label,16,col,True,"center")
    txt(x,58,sub,12,gray,False,"center")
rect(0,0,W,38,ink)
txt(270,14,"Records, taxonomic labels and evidence claims are different units.",12,"#FFFFFF",True,"center")
save("Graphical_abstract")
print("Generated five vector PDFs in",folder)
