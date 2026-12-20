(()=>{
'use strict';
let dispose;
function mount(root,slug){
if(dispose)dispose();
const events=new AbortController();
const $=id=>root.querySelector('#'+id),L=(en,zh)=>window.PVDB_i18n?.lang()==='zh'?zh:en;
const fmt=n=>n.toLocaleString('en-US'),sum=o=>Object.values(o).reduce((a,b)=>a+b,0);
function el(tag,parent,text){const e=document.createElement(tag);if(text!=null)e.textContent=text;parent.append(e);return e}
const colors=['#167568','#b76c18','#306fab'],palette=['#d7e2e8','#b1dfcf','#72c1a9','#27947f','#12584d'];
const q=$('query'),options=$('options'),pick=$('year'),series=$('series');
let db,index,current,rows,years,selection,timer,results=[],cursor=0,zoom=1,cx=500,cy=195.5,drag,shapes=[],mapped=new Set(),labels,unit;
const normalize=s=>String(s||'').toLowerCase().trim().replace(/[\s_-]+/g,' ');
function close(){options.hidden=true;q.setAttribute('aria-expanded','false');q.removeAttribute('aria-activedescendant')}
function highlight(i){if(!results.length)return;cursor=(i+results.length)%results.length;Array.from(options.children).forEach((e,j)=>e.setAttribute('aria-selected',j===cursor));q.setAttribute('aria-activedescendant','opt'+cursor);options.children[cursor].scrollIntoView({block:'nearest'})}
function search(){const text=normalize(q.value);results=index.filter(x=>x.keys.some(k=>k.includes(text))).sort((a,b)=>Number(b.keys.includes(text))-Number(a.keys.includes(text))).slice(0,25);options.replaceChildren();options.hidden=false;q.setAttribute('aria-expanded','true');
 results.forEach((x,i)=>{const o=el('div',options,x.n);o.id='opt'+i;o.setAttribute('role','option');el('small',o,[x.i,x.z,x.f].filter(Boolean).join(' · '));o.onclick=()=>openScope(x)});
 if(!results.length)el('div',options,L('No matches','未找到匹配档案'));highlight(0)}
if(q){
q.oninput=q.onfocus=search;options.onmousedown=e=>e.preventDefault();q.onblur=close;q.onkeydown=e=>{if(e.isComposing)return;if(e.key==='Escape')close();if(['ArrowDown','ArrowUp','Enter'].includes(e.key)){e.preventDefault();if(options.hidden)search();if(e.key==='Enter'){if(results.length)openScope(results[cursor])}else highlight(cursor+(e.key==='ArrowDown'?1:-1))}};
}
function language(){
 labels=[L('Full Info · accessions','Full Info · 序列记录'),L('Official notices','官方通报'),L('SRA STAT · runs','SRA STAT · 运行数')];unit=[L('Collection year','采集年份'),L('Publication / report year','发布或报告年份'),L('Run year','运行年份')];
 if(q){
 $('title').textContent=L('Distribution','地理分布');$('subtitle').textContent=L('Historical records and annual trends','历史记录与年度变化')+' · '+fmt(index.length)+L(' profiles',' 个档案');
 q.placeholder=L('Search name, ICTV taxon or acronym','搜索病毒名称、ICTV 分类名或缩写');q.setAttribute('aria-label',q.placeholder);
 }
 $('mapTitle').textContent=L('Collection records · Full Info','历史采集记录 · Full Info');$('trendTitle').textContent=L('Annual counts','年度记录');$('qualityTitle').textContent=L('Full Info · metadata completeness','Full Info · 元数据完整度');$('methodTitle').textContent=L('How to read the evidence','证据来源与统计口径');
 for(const [id,en,zh] of [['year','Year','年份'],['speed','Playback speed','播放速度'],['series','Trend source','趋势来源'],['minus','Zoom out','缩小'],['plus','Zoom in','放大'],['home','Reset map','复位']])$(id).setAttribute('aria-label',L(en,zh));
 const old=series.value;series.replaceChildren();labels.forEach((s,i)=>series.add(new Option(s,i)));series.value=old||'0';

 $('methods').replaceChildren();for(const text of [L('Full Info: unique accessions by collection year. Only these records are mapped.','Full Info：按登录号去重，使用采集年份。地图只展示这一来源。'),L('Official notices: counted by publication or report year; includes eradication reports.','官方通报：按发布或报告年份统计，包含根除通报。'),L('SRA STAT: distinct plant runs with ≥10 spots per virus. Signals are not confirmed infections.','SRA STAT：按病毒去重植物侧运行号，spots ≥ 10。检出信号不等于确诊。'),L('These sources use different units. Do not add them or interpret them as prevalence.','三类数据的计数单位不同，不相加，也不代表流行率。')])el('p',$('methods'),text);
}
const ns='http://www.w3.org/2000/svg';function sv(parent,tag,attrs,text){const n=document.createElementNS(ns,tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);if(text!=null)n.textContent=text;parent.append(n);return n}
const canvas=sv($('map'),'svg',{viewBox:'0 8 1000 375',role:'img','aria-label':'Full Info'}),tip=el('output',$('map'));tip.hidden=true;
function view(){let w=1000/zoom,h=375/zoom;cx=Math.min(1000-w/2,Math.max(w/2,cx));cy=Math.min(383-h/2,Math.max(8+h/2,cy));canvas.setAttribute('viewBox',[cx-w/2,cy-h/2,w,h].join(' '))}
$('plus').onclick=()=>{zoom=Math.min(8,zoom*1.5);view()};$('minus').onclick=()=>{zoom=Math.max(1,zoom/1.5);view()};$('home').onclick=()=>{zoom=1;view()};
canvas.onpointerdown=e=>{drag=[cx,cy,e.clientX,e.clientY,e.target.dataset.region];canvas.setPointerCapture(e.pointerId)};canvas.onlostpointercapture=()=>drag=null;
canvas.onpointermove=e=>{if(!drag)return;const f=1000/canvas.clientWidth/zoom;cx=drag[0]+(drag[2]-e.clientX)*f;cy=drag[1]+(drag[3]-e.clientY)*f;view()};canvas.onpointerleave=()=>tip.hidden=true;
canvas.onpointerup=e=>{
 if(drag?.[4]&&Math.hypot(e.clientX-drag[2],e.clientY-drag[3])<5)focusRegion(drag[4]);
};
function geography(){for(const [name,d] of db.paths){const path=sv(canvas,'path',{d,stroke:'white','stroke-width':.5});shapes.push([name,path]);if(!name)continue;mapped.add(name);path.dataset.region=name;
 path.onkeydown=e=>{if(['Enter',' '].includes(e.key)){e.preventDefault();focusRegion(name)}};
 path.onpointerenter=path.onfocus=()=>{tip.hidden=false;tip.textContent=name+' · '+(selection.geo.get(name)||L('No matching records','未匹配记录'))}}}
function measure(entries){let geo=new Map(),notices=Object.create(null),counts=[0,0,0],dated=0,both=0,hosts=0;
 for(const [y,v] of entries){const n=sum(v[0]);counts[0]+=n;counts[1]+=sum(v[1]);for(const [id,x] of Object.entries(v[1]))notices[id]=(notices[id]||0)+x;counts[2]+=sum(v[3]);hosts+=sum(v[2]);if(y!=='0'){dated+=n;both+=n-(v[0]['?']||0)}for(const [k,x] of Object.entries(v[0]))geo.set(k,(geo.get(k)||0)+x)}
 const located=counts[0]-(geo.get('?')||0),drawn=[...geo].reduce((n,[k,x])=>n+(mapped.has(k)?x:0),0);return {geo,notices,counts,dated,both,hosts,located,drawn}}
const overview={s:'all',i:'All virus profiles'};
let aggregate;
function combined(){
 if(aggregate)return aggregate;
 const grouped=Object.create(null);
 for(const {s} of index){
  for(const [year,groups] of Object.entries(db.profiles[s]||{})){
   const target=grouped[year]??=Array.from({length:4},()=>Object.create(null));
   groups.forEach((group,i)=>{
    for(const [name,n] of Object.entries(group))target[i][name]=(target[i][name]||0)+n;
   });
  }
 }
 aggregate=grouped;return aggregate;
}
dispose=()=>{stop();events.abort()};
document.addEventListener('geo:pause',stop,events);
function openScope(x){choose(x,pick.value)}
let country='',catalogRows=new Map(),ranked=[],headings=[];
const variants=new Map(Object.entries({
 BOL:'Bolivia, Plurinational State of',COG:'Congo',COD:'Congo, The Democratic Republic of the',IRN:'Iran, Islamic Republic of',
 PRK:"Korea, Democratic People's Republic of",KOR:'Korea, Republic of',LAO:"Lao People's Democratic Republic",
 FSM:'Micronesia, Federated States of',MDA:'Moldova, Republic of',PSE:'Palestine, State of',RUS:'Russian Federation',
 STP:'Sao Tome and Principe',SYR:'Syrian Arab Republic',TWN:'Taiwan, Province of China',TZA:'Tanzania, United Republic of',
 TUR:'Türkiye',VEN:'Venezuela, Bolivarian Republic of',VNM:'Viet Nam'
}));
function focusRegion(name){
 stop();country=name;series.value='0';trend();paint();
 $('map-view').scrollIntoView({block:'start'});
}
$('region').onchange=e=>focusRegion(e.target.value);
$('filterRegion').oninput=renderRanks;
function renderRanks(){
 const term=normalize($('filterRegion').value),body=$('rankBody');
 body.replaceChildren();
 ranked.forEach(([key,label,n,v,r],i)=>{
  if(term&&!normalize([key,label,catalogRows.get(key)?.iso3].join(' ')).includes(term))return;
  const row=el('tr',body);el('td',row,i+1);
  const btn=el('button',el('td',row),label);
  btn.setAttribute('aria-pressed',key===country);
  btn.onclick=()=>focusRegion(key);
  for(const value of [n,v,r])el('td',row,value==null?'—':fmt(value));
 });
 if(!body.children.length)el('td',el('tr',body),L('No matches','无匹配结果')).colSpan=5;
}
function rankings(){
 const geo=selection.geo,keys=new Set(geo.keys());keys.delete('?');
 if(current===overview&&pick.value==='all')for(const k of catalogRows.keys())keys.add(k);
 if(country)keys.add(country);
 const label=k=>catalogRows.get(k)?.label||k;
 ranked=Array.from(keys,k=>[k,label(k),geo.get(k)??(Object.values(combined()).some(v=>v[0][k])?0:null),catalogRows.get(k)?.value,catalogRows.get(k)?.value3])
  .sort((a,b)=>b[2]-a[2]||a[1].localeCompare(b[1]));
 const select=$('region');
 select.replaceChildren(new Option(L('All countries / regions','全部国家与地区'),''));
 for(const k of [...keys].sort((a,b)=>label(a).localeCompare(label(b))))select.add(new Option(label(k),k));
 select.value=country;select.setAttribute('aria-label',L('Country or region','国家或地区'));
 $('localCount').textContent=country?fmt(geo.get(country)||0)+L(' records',' 条采集记录'):'';
 $('rankTitle').textContent=L('Country & region ranking','国家与地区排名');
 $('filterRegion').placeholder=L('Filter by name or code','按名称或代码过滤');
 $('filterRegion').setAttribute('aria-label',$('filterRegion').placeholder);
 $('rankNote').textContent=L('Records follow the virus and year filters. Viruses and regulated links are all-time database totals.','采集记录随病毒和年份变化。病毒数与检疫关联为全库历年数据。')+(!catalogRows.size?L(' Country totals unavailable.',' 国家汇总暂不可用。'):'');
 headings=['#',L('Country / region','国家或地区'),L('Records','采集记录'),L('Viruses · all','病毒数 · 全库'),L('Regulated links · all','检疫关联 · 全库')];
 $('rankHead').replaceChildren();headings.forEach(s=>el('th',$('rankHead'),s));
 renderRanks();
}
$('csv').onclick=()=>{
 const csvCell=s=>{s=String(s==null?'':s);if(/^[\s]*[=+\-@]/.test(s))s="'"+s;return '"'+s.replaceAll('"','""')+'"';};
 const lines=[headings,...Array.from($('rankBody').rows).filter(r=>r.cells.length===5).map(r=>Array.from(r.cells,(v,i)=>i>1?v.textContent.replaceAll(',',''):v.textContent))];
 download(new Blob([lines.map(row=>row.map(csvCell).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'}),current.s+'-'+pick.value+'.csv');
};
if(!slug)$('allProfiles').onclick=()=>openScope(overview);
function bins(){return current===overview?['1–99','100–999','1,000–9,999','≥10,000']:['1','2–9','10–99','≥100']}
function shade(n){if(current===overview)return palette[n>=10000?4:n>=1000?3:n>=100?2:n?1:0];return palette[n>=100?4:n>=10?3:n>=2?2:n?1:0]}
function quality(){const all=measure(Object.entries(rows)),total=all.counts[0];$('quality').replaceChildren();
 for(const [label,key] of [[L('Collection year','采集年可用'),'dated'],[L('Country or region','国家或地区可用'),'located'],[L('Both year and location','年份与地理信息均可用'),'both'],[L('Host label','有效寄主标签'),'hosts']]){const line=el('div',$('quality'));line.className='line';el('span',line,label);el('b',line,total?fmt(all[key])+' / '+fmt(total)+' · '+(100*all[key]/total).toFixed(1)+'%':'—');const meter=el('meter',$('quality'));meter.max=total||1;meter.value=all[key];meter.setAttribute('aria-label',label)}
 $('qualityNote').textContent=L('All years, including undated accessions. Missing year: ','全部年份，含未知年份。缺少采集年：')+fmt(total-all.dated)+L(' · Missing country: ',' · 缺少国家或地区：')+fmt(total-all.located)}
function trend(){const local=country&&series.value==='0';const count=v=>local?(v[0][country]||0):sum(v[k]);const k=[0,1,3][+series.value],chart=$('trend');chart.replaceChildren();const max=Math.max(1,...years.map(y=>count(rows[y])));chart.style.setProperty('--ink',colors[+series.value]);
 if(years.length)for(let y=+years[0];y<=+years.at(-1);y++){const n=rows[y]?count(rows[y]):0,btn=el('button',chart,n?fmt(n):'–');btn.dataset.year=y;btn.disabled=!rows[y];btn.onclick=()=>{stop();pick.value=y;paint()};el('i',btn).style.height=(n?94*n/max:0)+'px';btn.append(String(y));btn.title=y+' · '+labels[+series.value]+' · '+n}
 $('trendTitle').textContent=L('Annual counts','年度记录')+' · '+(local?(catalogRows.get(country)?.label||country):L('Global','全球'));$('trendNote').textContent=unit[+series.value]+L(' · Select a year to update the map. Playback skips years without any dated evidence.',' · 点击年份更新地图。播放跳过三类来源均无记录的年份，不含未知年份。');chart.scrollLeft=chart.scrollWidth}
function stop(){clearInterval(timer);timer=null;$('play').textContent=L('▶ Play','▶ 播放')}
function paint(){const y=pick.value;selection=measure(Object.entries(rows).filter(([key])=>y==='all'||key===y));tip.hidden=true;
 const url=new URL(location.href);url.searchParams.delete('q');if(current===overview)url.searchParams.delete('v');else url.searchParams.set('v',current.s);if(y==='all')url.searchParams.delete('year');else url.searchParams.set('year',y);if(country)url.searchParams.set('country',country);else url.searchParams.delete('country');history.replaceState(null,'',url);
 if(!slug)$('profile').href='/viruspage/?v='+encodeURIComponent(current.s)+(y==='all'?'':'&year='+y)+'#history';
 $('sources').replaceChildren();
 labels.forEach((s,i)=>{const box=el('div',$('sources'),s);box.style.setProperty('--ink',colors[i]);el('b',box,!selection.counts[i]?'—':fmt(selection.counts[i]));el('small',box,unit[i]+' · '+pick.selectedOptions[0].text)});
 for(const [name,path] of shapes){const n=selection.geo.get(name);path.setAttribute('fill',shade(n));path.classList.toggle('selected',!!country&&name===country);if(n){path.setAttribute('tabindex','0');path.setAttribute('aria-label',name+' '+n)}else{path.removeAttribute('tabindex');path.removeAttribute('aria-label')}}
 $('caption').textContent=(selection.counts[0]?L('Mapped / total accessions: ','上图 / 全部登录号：')+fmt(selection.drawn)+' / '+fmt(selection.counts[0])+L(' · Unknown or unmatched: ',' · 未定位或未匹配：')+fmt(selection.counts[0]-selection.drawn):L('No matching Full Info records for this selection.','当前范围没有匹配的 Full Info 记录。'))+L(' · A dash indicates no matching records, not absence.',' · 破折号表示没有匹配记录，不代表不存在。');
 rankings();
 const sources=Object.entries(selection.notices);
 if(sources.length)$('caption').append(L(' · Notice sources: ',' · 通报来源：')+sources.map(([id,n])=>id.toUpperCase()+' '+n).join(' / '));
 for(const id of ['svg','png'])$(id).disabled=!selection.drawn;
 for(const btn of $('trend').children){const on=btn.dataset.year===y;btn.setAttribute('aria-pressed',on);if(on){const cr=$('trend').getBoundingClientRect(),br=btn.getBoundingClientRect();if(br.right>cr.right||br.left<cr.left)$('trend').scrollLeft+=br.left-cr.left-cr.width/2}}
}
function advance(){const i=years.indexOf(pick.value);pick.value=years[(i+1)%years.length];paint();if(pick.value===years.at(-1))stop()}
$('play').onclick=()=>{if(timer)return stop();$('play').textContent=L('Ⅱ Pause','Ⅱ 暂停');timer=setInterval(advance,+$('speed').value);advance()};$('speed').onchange=()=>{if(timer){clearInterval(timer);timer=setInterval(advance,+$('speed').value)}};
pick.onchange=()=>{stop();paint()};series.onchange=()=>{trend();paint()};document.addEventListener('visibilitychange',()=>{if(document.hidden)stop()},events);
function choose(x,y='all'){
 stop();if(q){close();q.value='';q.blur()}
 current=x;rows=x===overview?combined():db.profiles[x.s]||{};years=Object.keys(rows).filter(y=>y!=='0').sort((a,b)=>a-b);$('status').hidden=true;$('content').hidden=false;
 if(!slug)$('species').textContent=(x.s==='partitiviridae'?L('Partitiviridae · family','Partitiviridae · 科级汇总'):x.n+(x.n!==x.i?' · '+x.i:''));
 if(!slug)$('profile').textContent=L('View virus profile →','查看病毒全档 →');
 $('legend').replaceChildren();[L('No record / unmatched','无记录或未匹配'),...bins()].forEach((s,i)=>{const item=el('span',$('legend'));el('i',item).style.background=palette[i];item.append(s)});
 const global=x===overview;
 if(!slug){
 $('profile').hidden=global;$('allProfiles').hidden=global;
 $('allProfiles').textContent=L('← All viruses','← 返回全部病毒');
 }
 labels[0]=L('Full Info · matched accessions','Full Info · 已匹配登录号');
 labels[2]=global?L('SRA STAT · virus–run pairs','SRA STAT · 病毒与运行关联'):L('SRA STAT · runs','SRA STAT · 运行数');
 if(global)$('species').textContent=L('All viruses · Database overview','全部病毒 · 全库概览');
 if(!slug)$('scopeNote').textContent=global?L('All profiles combined. The same SRA run may match multiple viruses.','汇总全部档案。同一 SRA 运行可能关联多个病毒。'):L('Selected profile only','仅统计当前档案');
 const source=series.value;series.replaceChildren();labels.forEach((s,i)=>series.add(new Option(s,i)));series.value=source||'0';
 pick.replaceChildren(new Option(L('All years','全部年份'),'all'));years.forEach(y=>pick.add(new Option(y,y)));if(rows[0])pick.add(new Option(L('Undated','未知年份'),'0'));pick.value=Object.hasOwn(rows,y)?y:'all';$('play').disabled=years.length<2;
 $('home').click();quality();trend();paint();
}
function figure(){const year=pick.value==='all'?'All years':pick.value==='0'?'Undated':pick.value;
 const svg=document.createElementNS(ns,'svg');svg.setAttribute('viewBox','0 0 1080 595');svg.setAttribute('width','1080');svg.setAttribute('height','595');svg.setAttribute('font-family','Arial, sans-serif');
 const text=(x,y,s,size,weight=400)=>sv(svg,'text',{x,y,'font-size':size,fill:'#192f40','font-weight':weight},s);
 sv(svg,'rect',{width:1080,height:595,fill:'white'});const title=text(40,39,current.s==='partitiviridae'?'Partitiviridae (family)':current.i,24,700);if(current.i.length>65){title.setAttribute('textLength','980');title.setAttribute('lengthAdjust','spacingAndGlyphs')}
 text(40,67,'Historical collection records | '+year+' | Full Info accessions by country or region',16);
 sv(svg,'rect',{x:40,y:85,width:1000,height:375,fill:'#edf5fa'});const group=sv(svg,'g',{transform:'translate(40 77)'});
 for(const [name,d] of db.paths)sv(group,'path',{d,fill:shade(selection.geo.get(name)),stroke:'#fff','stroke-width':.5});
 ['No record / unmatched',...bins()].forEach((label,i)=>{const x=[40,312,438,570,728][i];sv(svg,'rect',{x,y:478,width:23,height:15,fill:palette[i]});text(x+33,492,label,15)});
 text(40,529,'Mapped: '+fmt(selection.drawn)+' of '+fmt(selection.counts[0])+' accessions. Unknown or unmatched locations: '+fmt(selection.counts[0]-selection.drawn)+'.',15);
 text(40,554,'Counts reflect sampling and reporting, not prevalence. No record does not imply absence.',14);
 text(40,577,'Source: PVDP | Full Info | pvdp.cn/full/geography.html | Exported '+new Date().toISOString().slice(0,10),13);
 return new Blob([new XMLSerializer().serializeToString(svg)],{type:'image/svg+xml;charset=utf-8'})}
function download(blob,name){const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),10000)}
$('svg').onclick=()=>{stop();download(figure(),current.s+'-'+pick.value+'.svg')};
$('png').onclick=async()=>{stop();const url=URL.createObjectURL(figure()),img=new Image(),name=current.s+'-'+pick.value+'.png';try{img.src=url;await img.decode();const c=document.createElement('canvas');c.width=4320;c.height=2380;c.getContext('2d').drawImage(img,0,0,c.width,c.height);c.toBlob(blob=>download(blob,name))}finally{URL.revokeObjectURL(url)}};
async function get(name){const r=await fetch('/data/virus_pages/'+name+'.json');if(!r.ok)throw Error(r.status);return r.json()}
(async()=>{try{const [catalog,records]=await Promise.all([get('index'),get('history/records')]);
 if(!root.isConnected)return;
 db=records;index=catalog.entities.map(x=>({...x,keys:[x.s,x.n,x.i,x.z,...(x.a||[])].map(normalize)}));language();geography();const params=new URLSearchParams(location.search),raw=slug||params.get('v')||params.get('q')||'',v=normalize(raw);let x=(!v||v==='all')?overview:index.find(e=>e.s===raw)||index.find(e=>normalize(e.i)===v);
 if(slug&&!x)throw Error('Profile missing from distribution index');
 if(!x&&v){const hits=index.filter(e=>e.keys.includes(v));if(hits.length===1)x=hits[0];else{$('status').textContent=L('Select a matching profile in the search box.','请从搜索结果中选择档案。');q.value=v;q.focus();search();return}}
 country=params.get('country')||'';
 choose(x,params.get('year'));
 if(['#countries','#map-view','#annual','#coverage'].includes(location.hash))$(location.hash.slice(1)).scrollIntoView();
 fetch('/data/explore/explore_dim_country.json').then(r=>r.json()).then(data=>{
  if(!root.isConnected)return;
  for(const row of data.dimensions.country.rows)catalogRows.set(variants.get(row.iso3)||row.label,row);
  trend();paint();
 }).catch(console.warn);
 }catch(err){$('status').hidden=false;$('status').textContent=L('Unable to load the distribution data. Please reload.','分布数据加载失败，请刷新重试。');console.error(err)}})();
if(!slug)document.addEventListener('pvdb:langchange',()=>{if(current){language();choose(current,pick.value)}},events);
}
if(window.VIRUSPAGE_MODULE==='distribution')window.mountDistribution=mount;
else mount(document.getElementById('dist'));
})();
