(()=>{
let records;
const sum=m=>Object.values(m).reduce((n,x)=>n+x,0);
function node(parent,tag,text,cls){
 const el=document.createElement(tag);el.textContent=text||'';if(cls)el.className=cls;parent.append(el);return el;
}
function world(body,paths,counts,L){
 node(body,'h3',L('Historical collection records · Full Info','历史采集记录 · Full Info'));
 const controls=node(body,'div','','vh-row'),info=node(controls,'span',L('Hover or select a country','悬停或选择国家和地区'));
 const tools=node(controls,'div');const ns='http://www.w3.org/2000/svg';
 const svg=document.createElementNS(ns,'svg');svg.classList.add('vh-world');body.append(svg);
 let scale=1,cx=500,cy=195,drag=null,chosen='';
 function view(){const w=1000/scale,h=375/scale;cx=Math.min(1000-w/2,Math.max(w/2,cx));cy=Math.min(383-h/2,Math.max(8+h/2,cy));svg.setAttribute('viewBox',[cx-w/2,cy-h/2,w,h].join(' '))}
 function zoom(f){scale=Math.min(8,Math.max(1,scale*f));view()}
 for(const [s,f] of [['−',.67],['+',1.5],[L('Reset','复位'),0]]){const b=node(tools,'button',s);b.type='button';b.onclick=()=>zoom(f)}
 view();svg.onpointerdown=e=>{drag=[e.clientX,e.clientY,cx,cy];svg.setPointerCapture(e.pointerId)};
 svg.onpointermove=e=>{if(!drag)return;const f=1000/svg.clientWidth/scale;cx=drag[2]+(drag[0]-e.clientX)*f;cy=drag[3]+(drag[1]-e.clientY)*f;view()};
 svg.onpointerup=e=>{if(drag&&Math.hypot(e.clientX-drag[0],e.clientY-drag[1])<5){const p=document.elementFromPoint(e.clientX,e.clientY);if(p?.dataset?.place)select(p.dataset.place)}drag=null};svg.onlostpointercapture=()=>drag=null;
 const palette=['#dfe7e6','#bbdfce','#78bfa8','#368f7d','#165549'];
 const mapped=new Set();function describe(country){info.textContent=country+' · '+(counts.get(country)||L('No records','无记录'))}
 function select(country){chosen=country;describe(country);for(const el of svg.children)el.classList.toggle('chosen',el.dataset.place===country)}
 for(const [country,path] of paths){
  const el=document.createElementNS(ns,'path'),n=counts.get(country)||0;
  el.setAttribute('d',path);el.setAttribute('fill',palette[n>=100?4:n>=10?3:n>=2?2:n?1:0]);svg.append(el);
  if(!country)continue;mapped.add(country);el.dataset.place=country;el.onpointerenter=()=>describe(country);
  if(n){el.setAttribute('tabindex','0');el.setAttribute('aria-label',country+' '+n);el.onfocus=()=>select(country);el.onkeydown=e=>{if(e.key==='Enter')select(country)}}
 }
 svg.onpointerleave=()=>{if(chosen)describe(chosen)};
 const legend=node(body,'div','','vh-legend');[L('No records / no geometry match','无记录或边界未匹配'),'1','2–9','10–99','≥100'].forEach((s,i)=>{const item=node(legend,'span');node(item,'i').style.background=palette[i];item.append(s)});
 const omitted=[...counts].filter(([c])=>!mapped.has(c)).reduce((n,r)=>n+r[1],0);
 node(body,'p',L('Accession counts, not prevalence. Unmapped or unknown: ','按登录号计数，不代表流行率。未定位或无对应边界：')+omitted);
}
function hostPanel(panel,counts,tax,L){
 const toggle=node(panel,'select');toggle.setAttribute('aria-label','WCVP');
 toggle.add(new Option(L('Accepted names','接受名'),'accepted'));toggle.add(new Option(L('Unresolved','未归并'),'other'));toggle.add(new Option(L('All original labels','全部原始标签'),'raw'));
 const list=node(panel,'div','','vh-list');const merged=new Map();
 for(const [key,n] of counts){if(!Object.hasOwn(tax,key))continue;const [id,name,family]=tax[key];const row=merged.get(id)||{name,family,n:0,keys:[],id};row.n+=n;row.keys.push(key);merged.set(id,row)}
 function refresh(){list.replaceChildren();const rows=toggle.value==='accepted'?[...merged.values()]:[...counts].filter(([k])=>toggle.value==='raw'||!Object.hasOwn(tax,k)).map(([name,n])=>({name,n}));
 if(!rows.length)node(list,'p',L('No matching records','无匹配记录'));
 for(const r of rows.sort((a,b)=>b.n-a.n)){const line=node(list,'div','','vh-row');const label=node(line,'div');node(label,'i',r.name);node(line,'b',String(r.n));if(r.id){node(label,'small',r.family+' · WCVP '+r.id);const detail=node(label,'details');node(detail,'summary',L('Original labels','原始标签'));node(detail,'span',r.keys.join(' · '))}}
 }
 toggle.onchange=refresh;refresh();return merged.size;
}
window.profileHistory=async (b,L)=>{
 const root=document.getElementById('vh');root.textContent=L('Loading…','加载中…');
 let rows,sra,snapshot;
 try{
  records=records||fetch('/data/virus_pages/history/records.json?v=222932').then(r=>{if(!r.ok)throw Error();return r.json()});
  snapshot=await records;sra=snapshot.sra;rows=snapshot.profiles[b.slug];
 }catch(e){records=null;root.textContent=L('Historical data unavailable.','历史数据加载失败，请刷新。');return}
 if(!root.isConnected)return;
 if(!rows){root.textContent=L('No matching profile','未匹配到历史资料');return}
 root.replaceChildren();
 const taxon=snapshot.classification?.[b.slug];
 if(taxon)node(root,'p',L('ICTV crosswalk: ','ICTV 分类对应表：')+taxon.filter(Boolean).join(' · '));
 if(b.slug==='partitiviridae')node(root,'strong',L('Family-level records, not a single species.','科级汇总记录，不代表单一物种。'));
 const link=snapshot.links?.[b.slug];
 for(const [slug,label,n] of snapshot.moves?.[b.slug]||[]){
  const p=node(root,'p',L('Reclassified accessions (not counted here): ','旧版登录号在新版已改列，不计入本档案：'));
  const item=node(p,slug?'a':'span',label+' · '+n);
  if(slug)item.href='?v='+encodeURIComponent(slug)+'#history';
 }
 if(link){
  const p=node(root,'p',L('Related name · counts kept separate: ','关联名称 · 分开统计，不重复计数：'));
  node(p,'a',link[1]).href='?v='+encodeURIComponent(link[0])+'#history';
 }
 const archive=snapshot.archive?.[b.slug]||[];
 if(archive.length){
  const block=node(root,'details');block.open=!Object.keys(rows).length;
  const names=new Map(),other=[];
  for(const host of archive){
   const entry=snapshot.tax[host];
   if(Array.isArray(entry))names.set(entry[0],entry);else other.push(host);
  }
  node(block,'summary',L('Profile hosts · undated, excluded from annual counts','档案寄主 · 无年份，不计入年度统计')+' · WCVP '+names.size+' / '+archive.length);
  for(const [id,name,family] of names.values())node(block,'p',name+' · '+family+' · WCVP '+id);
  if(other.length)node(block,'p',L('Unresolved: ','未唯一匹配：')+other.join(' · '));
  node(block,'small','WCVP · Kew · '+snapshot.edition+' · CC BY 3.0');
 }
 if(!Object.keys(rows).length){
  if(b.counts?.eppo)node(root,'p',L('EPPO information is available in this profile; it is not a dated detection.','本档案另有 EPPO 资料，不计作有年份的检出记录。'));
  node(root,'p',L('No matched Full Info, official notices or SRA signals in this snapshot. This is not a negative result.','本次快照未匹配到 Full Info、官方通报或 SRA 信号，不代表检测阴性。'));
  return;
 }
 const years=Object.keys(rows).filter(y=>y!=='0').sort((a,b)=>a-b);
 const controls=node(root,'div','','vh-row');node(controls,'strong',b.ictv||b.name);
 const pick=node(controls,'select');pick.setAttribute('aria-label',L('Year','年份'));
 pick.add(new Option(L('All years','全部年份'),'all'));
 years.slice().reverse().forEach(y=>pick.add(new Option(y,y)));
 if(rows[0])pick.add(new Option(L('Undated','年份未知'),'0'));
 const url=new URL(location.href),initial=url.searchParams.get('year');
 if(initial&&Object.hasOwn(rows,initial))pick.value=initial;
 const body=node(root,'div');
 function draw(){
  body.replaceChildren();const selected=pick.value;
  const totals=[new Map(),new Map(),new Map(),new Map()];
  for(const [y,groups] of Object.entries(rows))if(selected==='all'||y===selected)groups.forEach((m,k)=>{
   for(const [name,n] of Object.entries(m))totals[k].set(name,(totals[k].get(name)||0)+n);
  });
  const count=k=>Array.from(totals[k].values()).reduce((a,b)=>a+b,0);
  const stats=node(body,'div','','vh-grid');
  const unknown=totals[0].get('?')||0;
  [L('Accessions','序列记录'),L('Countries / regions','国家和地区'),L('Official notices','官方通报'),L('WCVP species','WCVP 接受种'),L('SRA runs','SRA 运行数')].forEach((s,i)=>{
   const box=node(stats,'div',s);node(box,'b',String([count(0),totals[0].size-Number(unknown>0),count(1),0,sra?count(3):'—'][i]));
  });
  node(body,'h3',L('Annual records · select a bar','年度记录 · 点击柱形筛选'));
  node(body,'p',L('Green: collection year · amber: notice year · blue: SRA run year. Shared count axis; undated records excluded.','绿色：采集年序列数 · 橙色：通报年条数 · 蓝色：SRA 运行年。共用计数轴，未知年份不画入趋势。'));
  if(years.length){
   const chart=node(body,'div','','vh-chart');const peak=Math.max(1,...years.flatMap(y=>[0,1,3].map(k=>sum(rows[y][k]))));
   for(let y=+years[0];y<=+years.at(-1);y++){
    const col=node(chart,'button');col.type='button';col.disabled=!rows[y];col.setAttribute('aria-pressed',String(y)===selected);
    const vals=rows[y]?[0,1,3].map(k=>sum(rows[y][k])):[0,0,0];
    col.title=y+' · '+L('Accessions','序列')+' '+vals[0]+' · '+L('Notices','通报')+' '+vals[1]+' · SRA '+vals[2];col.setAttribute('aria-label',col.title);
    vals.forEach(n=>node(col,'i').style.height=(n?Math.max(3,72*n/peak):0)+'px');node(col,'small',String(y));
    col.onclick=()=>{pick.value=String(y);pick.onchange()};
   }
   const active=chart.querySelector('[aria-pressed=true]');chart.scrollLeft=active?active.offsetLeft-chart.clientWidth/2:chart.scrollWidth;
  }else node(body,'p',L('No dated records','无可用年份'));
  if(count(0))world(body,snapshot.paths||[],totals[0],L);
  else node(body,'p',L('No collection records for this selection.','当前范围无采集记录，未绘制分布图。'));
  const panels=node(body,'div','','vh-panels');
  [L('Recorded origins','历史分布 · 采集地'),L('Official notices by source','监测通报 · 来源'),L('Reported hosts','寄主谱 · WCVP')].forEach((title,k)=>{
   const panel=node(panels,'div');node(panel,'h3',title);if(k===2){stats.children[3].querySelector('b').textContent=hostPanel(panel,totals[2],snapshot.tax||{},L);return}const list=node(panel,'div','','vh-list');
   const entries=Array.from(totals[k]).sort((a,b)=>b[1]-a[1]);
   if(!entries.length)node(list,'p',L('No matching records','所选范围无记录'));
   entries.forEach(([key,n])=>{const line=node(list,'div','','vh-row');node(line,'span',key==='?'?L('Unknown','未知'):key);node(line,'b',String(n))});
  });
  node(body,'p',sra?L('SRA STAT · plant runs, spots ≥ 10, distinct runs per virus. Not confirmed infections or a positivity rate. Snapshot: ','SRA STAT · 植物侧 spots ≥ 10，按病毒去重运行号。检出信号不代表确诊或阳性率。快照：')+(snapshot.source?.build||'—'):L('SRA table unavailable','未接入 SRA'));
  node(body,'p',L('Map: Full Info only. Official notices include eradications. Host labels without a unique species match are kept separately. ','地图仅展示 Full Info 采集记录。官方通报含根除报告。未唯一匹配到物种的标签单列，不强行归并。'));
  const cite=node(body,'a','WCVP · Royal Botanic Gardens, Kew · '+(snapshot.edition||''));cite.href='https://doi.org/10.34885/egs6-cp24';
  node(body,'a',' · CC BY 3.0').href='https://creativecommons.org/licenses/by/3.0/';
 }
 pick.onchange=()=>{const u=new URL(location.href);if(pick.value==='all')u.searchParams.delete('year');else u.searchParams.set('year',pick.value);history.replaceState(history.state,'',u);draw()};draw();
};
})();
