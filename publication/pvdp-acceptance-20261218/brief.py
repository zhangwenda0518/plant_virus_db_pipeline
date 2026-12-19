"""Render the dated PVDP acceptance brief. No external requests."""
from pathlib import Path
from xml.sax.saxutils import escape
import argparse,io,json,sys,hashlib
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics as pm
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph
import pymupdf as fitz

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'pvdp-readiness-20261218'))
from literature import save
from audit_digest import build

for name,filename in [('cn','msyh.ttc'),('cb','msyhbd.ttc'),('en','arial.ttf'),('eb','arialbd.ttf')]:
    pm.registerFont(TTFont(name,'C:/Windows/Fonts/'+filename))
W,H=A4
L=38;R=W-L;SPAN=R-L
navy='#142f44';teal='#006b66';orange='#a14518';slate='#435d70';gray='#496478'
light='#ebf4f2';warm='#fcf2e9';line='#d6e2e6';paper='#f4f7f9'
SITE='https://39.106.101.94'


class Brief:
    def __init__(self):
        self.buf=io.BytesIO();self.c=Canvas(self.buf,pagesize=A4,invariant=True)
        self.c.setTitle('PVDP | 生产访问、研究版本与独立评价 · 2026-12-18')
        self.c.setAuthor('PVDP | Internal review')
    def bar(self,x,y,w,h,color):
        self.c.setFillColor(HexColor(color));self.c.rect(x,H-y-h,w,h,stroke=0,fill=1)
    def label(self,x,y,text,size=10,font='cn',color=navy,align='left',limit=None):
        width=pm.stringWidth(text,font,size)
        if limit is not None and width>limit+.2:raise ValueError('Label width: '+text[:25])
        self.c.setFont(font,size);self.c.setFillColor(HexColor(color))
        draw={'left':self.c.drawString,'right':self.c.drawRightString,'center':self.c.drawCentredString}[align]
        draw(x,H-y,text)
    def body(self,y,text,x=L,width=SPAN,size=10.1,lead=16,weight='cn',color=slate,draw=True):
        style=ParagraphStyle('review',fontName=weight,fontSize=size,leading=lead,textColor=HexColor(color),wordWrap='CJK',allowOrphans=0,allowWidows=0)
        item=Paragraph(escape(text),style);_,h=item.wrap(width,790)
        if draw:item.drawOn(self.c,x,H-y-h)
        return y+h
    def top(self,n,name,title,sub):
        self.bar(L,27,25,2,teal);self.label(L,47,'PVDP',15,'eb',teal)
        self.label(L+56,46,'研究平台验收  /  '+name,9.4,'cb',gray)
        self.label(R,46,'2026.12.18     /     INTERNAL REVIEW',8.6,'eb',gray,'right')
        self.label(L,91,title,23,'cb',navy,limit=SPAN)
        y=self.body(107,sub,size=10.5,lead=17)
        self.bar(L,791,SPAN,.8,line)
        self.label(L,810,'仅供项目组核对  ·  观察日期按 UTC 记录  ·  不代表编辑部批准或正式发行',8.4,'cn',gray)
        self.label(R,810,'0'+str(n)+'   /   03',9,'eb',navy,'right')
        return y+17
    def heading(self,y,text):
        self.label(L,y+12,text,13.2,'cb');return y+23
    def table(self,y,cols,rows,sz=9.5,ld=14.5,pad=7):
        if abs(sum(cols)-SPAN)>.2:raise ValueError(sum(cols))
        for i,row in enumerate(rows):
            if len(row)!=len(cols):raise ValueError('cells')
            def face(j):return 'cb' if not i or j==0 else 'cn'
            def shade(j):
                if not i:return '#ffffff'
                if not j:return navy
                return slate
            heights=[self.body(0,v,width=w-15,size=sz,lead=ld,weight=face(j),draw=False) for j,(w,v) in enumerate(zip(cols,row))]
            height=max(heights)+pad*2
            self.bar(L,y,SPAN,height,navy if not i else paper if i%2 else '#ffffff')
            x=L
            for j,(width,text) in enumerate(zip(cols,row)):
                self.body(y+pad,text,x+7.5,width-15,size=sz,lead=ld,weight=face(j),color=shade(j));x+=width
            y+=height
        self.bar(L,y,SPAN,.7,line);return y
    def note(self,y,title,text,warning=False):
        color=orange if warning else teal
        h=self.body(0,text,width=SPAN-30,size=9.9,lead=15.4,draw=False)+40
        self.bar(L,y,SPAN,h,warm if warning else light);self.bar(L,y,2.6,h,color)
        self.label(L+15,y+19,title,10.6,'cb',color,limit=SPAN-28)
        self.body(y+25,text,L+15,SPAN-30,size=9.9,lead=15.4)
        return y+h
    def links(self,y,items):
        x=L
        for title,url in items:
            width=pm.stringWidth(title,'cb',9.7)
            self.label(x,y+12,title,9.7,'cb',teal)
            self.bar(x,y+15,width,.6,teal)
            self.c.linkURL(url,(x,H-y-18,x+width,H-y+1),relative=0,thickness=0)
            x+=width+24
        if x-24>R:raise ValueError('Link strip')
        return y+20
    def next(self,y):
        print('page',self.c.getPageNumber(),'ends at',round(y))
        if y>782:raise ValueError('Page overflow')
        self.c.showPage()
    def draw(self):
        y=self.top(1,'负责人摘要','书目示例已恢复，默认隐私尚未通过',
            '能打开页面并不证明只有任务所属者能查看结果。本次已补发缺失的书目页面及其压缩文件。线上任务服务未修改，也未重启。')
        nums=[('21 / 21','匿名页面观察',teal),('9 / 9','首访收到持久 Cookie',orange),('4','论文快照待解决项',orange)]
        for i,(num,caption,c) in enumerate(nums):
            x=L+i*(SPAN/3);self.label(x+4,y+24,num,21,'eb',c);self.label(x+4,y+45,caption,9.7,'cn',slate)
            if i:self.bar(x-11,y+5,.8,42,line)
        y+=65
        y=self.table(y,[93,94,SPAN-187],[('交付项','结论','可复核的事实'),
            ('匿名阅读','抽查通过','Chrome、Edge 和 Firefox 各打开 7 个页面，未显示管理员入口或必填登录控件。任务中心直接访问无需登录。'),
            ('默认隐私','暂缓验收','任务栏会在访客点击前设置持久 Cookie。隔离登记测试和历史列表的结果不同，详见第 2 页。'),
            ('书目示例','已修复上线','页面由 404 恢复为 200，三种传输均与本地文件相同。三款浏览器导出 200 行，内容一致。'),
            ('主例与常规结果','部分一致','5 项共同可见，3 项可用回车激活。普通结果侧使用隔离展示测试，未打开个人任务。'),
            ('研究版及存档','暂缓发行','候选快照内容未漂移，但仍有 4 项内部差异。现有 GitHub 草稿是报告组件，未确认对应研究版的 DOI。'),
            ('独立评价','待真实回收','两套试点分别为专家 0/2、用户 0/28。A1、A2 人机配对均为 0。题本通过检查不等于已经招募。')],sz=9.8,ld=15.1,pad=8)
        y=self.note(y+21,'下一项决定：确定维护窗口和运行任务保护办法',
            '先由运维负责人确认可回退版本与在途任务保护，再核验部署后的 Cookie、默认私有、结果重访及下载权限。正式发行与招募分别由软件维护者和独立协调人签收。',True)
        y=self.heading(y+23,'可直接复查的公开页面')
        y=self.links(y,[('帮助中心',SITE+'/help/#examples'),('书目核对',SITE+'/help/literature-check.html'),('公开主例',SITE+'/examples/'),('个人任务中心',SITE+'/task-center/'),('期刊要求','https://academic.oup.com/nar/pages/Submission_Webserver')])
        y=self.body(y+15,'证据索引：review-matrix.tsv 列有 15 个验收问题。132 项选定测试通过，另 4 项未运行。测试条数不等于用户样本量，也不代表科研性能。',size=9.5,lead=15)
        self.next(y)
        y=self.top(2,'线上访问与交互','为什么页面可访问，隐私仍需复验',
            '用全新浏览器分别观察公开页面，只允许本次核验所需的同站请求。未查看真实用户的历史或结果，也未向生产环境提交计算任务。')
        y=self.heading(y,'首访时由任务栏发起的请求')
        y=self.table(y,[128,85,92,SPAN-305],[('页面','独立首访','持久 Cookie','观察结果'),
            ('首页、帮助、主例','共 9 次','9 次','均来自自动请求的个人任务历史，未先点击或登录。'),
            ('独立书目核对页','3 次','0 次','未加载任务栏，未发起该历史请求。'),
            ('离线修订版','3 款浏览器','0 次','同一任务栏脚本与本地修订组合，只设置会话 Cookie。')],sz=9.6,ld=14.6)
        y=self.body(y+11,'新访客初次打开和再次访问时，历史列表均为空，响应禁止缓存。观察到持久标识不等于发现跟踪行为；下表中的公开标记也不证明真实结果已泄露。',size=9.8,lead=15)
        y=self.heading(y+18,'生产与本地：只对照登记逻辑，不读取个人记录')
        y=self.table(y,[112,85,85,SPAN-282],[('模块','生产访客','生产账号','本地修订 · 两种身份'),('Evolution','公开标记','非公开','均为非公开'),('Analyze','公开标记','公开标记','均为非公开')],sz=9.7,ld=14.7)
        y=self.body(y+10,'表中为与部署文件方法摘要一致的隔离测试。前后两版历史读取规则均允许所属者，拒绝无关上下文。15 个项目文件和 2 份共享副本完成内存合并与反向还原，不是线上切换或运行态验证。',size=9.8,lead=15)
        y=self.heading(y+19,'作者主例与普通结果：哪些相同，哪些不同')
        y=self.body(y,'共同可见：汇总表、summary.tsv、输出清单、字段帮助和缺失说明。三个浏览器均能用回车激活表格文件、清单和字段帮助的链接；检查在跳转前截获事件。主例的 5 个公开静态目标另经 HTTPS 核对，与本地内容一致。',size=9.9,lead=15.6)
        y=self.body(y+9,'差别：主例有专门解读、README 和来源链接；普通结果的通用展示有内联清单、ZIP 入口和个人任务中心。通用来源测试单元格是纯文字，不推论所有专门模块都缺链接。个人管理功能无需复制给公开示例。',size=9.9,lead=15.6)
        y=self.note(y+16,'还需一次合格的普通结果复核',
            '由团队提供可公开或专用于验收的记录，核对解读、来源、下载和返回路径。独立制表页面的四处必填邮箱均有用途说明，不能据此声称所有功能都免邮箱。')
        self.next(y)
        y=self.top(3,'版本与真实评价','固定快照审核和正式发行分开判断',
            'RC2 的 15 份冻结文件摘要、29 项汇总数值和 4 个版本字段核对一致。以下为原审核记录及本次算术复核。线上更新日期不同不是暂缓发行的理由。')
        y=self.table(y,[100,122,SPAN-222],[('待处置对象','冻结值','为什么仍需负责人确认'),
            ('Ref','8,798 / 8,798','总量相同，原核对仍有两侧各 308 次未配对。'),
            ('Full','213,195 / 213,194','净差 1，未配对为 1,982 / 1,981；重复项不另加。'),
            ('历史映射','8,787 对 8,798','候选父层与映射的来源版本需对应。'),
            ('历史审计','8,787 → 8,575','候选为 8,798 → 8,567，不能混用两个批次。')],sz=9.6,ld=14.5)
        y=self.body(y+12,'两个子集 Ref.nr 与 Ref.species_rep 在原记录中分别为 8,567 与 7,083，配对检查通过，仅限候选范围。线上另有 3 个下载路径返回 404，不属于上述 4 项。',size=9.8,lead=15)
        y=self.heading(y+19,'软件版本与归档')
        y=self.body(y,'GitHub 只有一份报告组件草稿，目标是 7 月的 main。抽查本地 HEAD 的 11 个文件，8 个不在该提交内，2 个内容不同，只有许可文件一致。未找到可直接作为整站发行的已核准提交。',size=9.9,lead=15.3)
        y=self.body(y+8,'本地保全包分别保存内部验收凭据与书目年份复核资料，不代替正式软件或 DOI。DataCite、Figshare 公开检索未能核实研究版 DOI。需由作者确认公开范围、署名、许可和对应提交，完成同版仓储后复核附件。',size=9.9,lead=15.3)
        y=self.heading(y+18,'真实评价：名额不等于邀请人数')
        y=self.table(y,[96,93,SPAN-189],[('研究线','最终回收','锁定内容'),('独立专家','每批 0 / 2','同批 150 组问题，两位专家独立评分，分歧另行裁定。'),('独立用户','每批 0 / 28','两种界面的交叉对照，按人统计，不把每题视为独立被试。'),('人机阅读','A1、A2 各 0 对','双方独立阅读，答案和出处均正确。模型需使用无评分键的新会话。')],sz=9.6,ld=14.7)
        y=self.note(y+16,'发放前须由独立协调人确认',
            '核实审查或豁免结论、既往发放、同意与退出流程及截止规则。若旧批次已发，沿用原版；确认未发才考虑新版。两版不合并，不重复邀请。')
        y=self.links(y+18,[('公开发行页','https://github.com/zhangwenda0518/plant_virus_db_pipeline/releases'),('期刊存档细则','https://academic.oup.com/nar/pages/data_deposition_and_standardization'),('期刊作者指南','https://academic.oup.com/nar/pages/author-guidelines')])
        self.next(y)
        self.c.save();return self.buf.getvalue()


def main():
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);args=p.parse_args()
    if args.out.exists():raise FileExistsError('Please retain earlier render')
    result=build();facts=json.loads((HERE/'additional-tests.json').read_bytes())
    if result!=json.loads((HERE/'decision.json').read_bytes()) or facts['selected_total']!=132:raise ValueError('Check observations first')
    data=Brief().draw()
    with fitz.open(stream=data,filetype='pdf') as doc:
        if len(doc)!=3 or [len(pg.get_links()) for pg in doc]!=[5,0,3]:raise ValueError('PDF structure')
        for pg,label in zip(doc,['默认隐私','首访时','真实评价']):
            if label not in pg.get_text() or '�' in pg.get_text():raise ValueError('Font check')
            for block in pg.get_text('blocks'):
                if min(block[:2])<0 or block[2]>W or block[3]>H:raise ValueError('Text overflow')
    save(args.out,data);print('PDF verified,',len(data),'bytes')


if __name__=='__main__':main()
