(() => {
'use strict';
const $ = id => document.getElementById(id);
const db = window.PVDP_ATLAS;
if (!db) {
  let initialZh = false; try { initialZh = localStorage.getItem('pvdb_lang') === 'zh'; } catch (_) {}
  $('message').textContent = initialZh ? '图谱文件缺失，请重新构建。' : 'Atlas data missing; run build.py.';
  return;
}
const params = new URLSearchParams(location.search);
let zh = true;
try { zh = (localStorage.getItem('pvdb_lang') || (location.protocol==='file:'?'zh':'en'))==='zh'; } catch {}
const t = (cn,en) => zh ? cn : en;
const n = x => x.toLocaleString('en-US');
const esc = s => String(s ?? '').replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const norm = s => s.toLowerCase().replace(/[^a-z0-9\u4e00-\u9fff]+/g,' ').trim();
const option = (v,label) => `<option value="${esc(v)}">${esc(label)}</option>`;
const link = (url,label) => /^https?:\/\//.test(url) ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(label)} ↗</a>` : esc(label);
const country = iso => db.countries[iso]||t('地区不详','Unknown location');
const entries = Object.entries(db.taxa).map(([name,v])=>({name,v,keys:[name,...(v.zh||[]),...v.aliases,v.climate?.name||''].filter(Boolean).map(norm)}));
const climates = entries.filter(e=>e.v.climate);
const stat = db.stats;
const palette={Present:'#127968',Transient:'#db992b',Absent:'#8973ac',Mixed:'#bd5359',None:'#dfe7e6'};
const shades=['#b9e4df','#71c4bd','#339596','#126679','#123c56'];
const swatch = c => `<i class="swatch" style="background:${c}"></i>`;
const key = (c,s) => `<span class="key">${swatch(c)}${esc(s)}</span>`;
const sum = rows => rows.reduce((a,b)=>a+b[2],0);
const national = v=>v.states.filter(s=>!s[1]);
const status = rows=>{
  const kinds=[...new Set(rows.filter(s=>!s[1]).map(s=>s[2].split(',')[0]))];
  return kinds.length>1?'Mixed':kinds[0]||'None';
};
const stateLabel = s=>({Present:t('存在','Present'),Transient:t('暂时存在','Transient'),Absent:t('不存在','Absent'),Mixed:t('状态不一','Mixed'),None:t('无国家级状态','No national status')})[s];
const epLink = code=>link('https://gd.eppo.int/taxon/'+code+'/distribution',code);
const layerLabel = id=>({samples:t('GenBank 采样','GenBank'),states:t('EPPO 状态','EPPO status'),events:t('官方通报','Reports'),runs:t('SRA 信号','SRA signals')})[id];
const sourceLabel = event=>event.source==='ippc'?'IPPC':'EPPO';
const showReport = e=>`<div class="report"><small>${esc(e.date||'—')} · ${sourceLabel(e)} · ${esc(e.iso||'—')} · ${esc(e.type)}</small><br>${link(e.url,e.title)}</div>`;
let selected, v, layer='samples', year=0, focus='', rows=[], matches=[], cursor=-1;
const fields=['samples','states','events',...(db.has_runs?['runs']:[])];
const supported = (entry,mode)=>mode==='plants'?!!entry.v.plant_ids?.length: mode==='all'||(mode==='climate'?!!entry.v.climate:entry.v[mode].length>0);
function search(value,mode='all') {
  const q=norm(value);
  return entries.filter(e=>supported(e,mode)&&(!q||e.keys.some(k=>k.includes(q))))
    .sort((a,b)=>Number(b.keys.includes(q))-Number(a.keys.includes(q)) || Number(b.keys.some(k=>k.startsWith(q)))-Number(a.keys.some(k=>k.startsWith(q))));
}
function close(){ $('options').hidden=true; $('search').setAttribute('aria-expanded','false'); $('search').removeAttribute('aria-activedescendant'); }
function suggest(){
  const q=$('search').value;
  matches=search(q,$('mode').value).slice(0,60);
  cursor=matches.length?0:-1;
  $('options').innerHTML=matches.map((e,i)=>`<div role="option" id="opt${i}" data-i="${i}">${esc(e.name)}<small>${esc([e.v.climate?.name,...e.v.aliases].filter(Boolean).slice(0,3).join(' · '))}</small></div>`).join('')||`<div>${t('未匹配，请更换关键词或清除筛选','No matches. Try another name or filter.')}</div>`;
  $('options').hidden=false; $('search').setAttribute('aria-expanded','true'); highlight();
}
function highlight(){
  for(const el of $('options').children){
    const yes=Number(el.dataset.i)===cursor;
    el.classList.toggle('active',yes); el.setAttribute('aria-selected',yes);
    if(yes){$('search').setAttribute('aria-activedescendant',el.id);el.scrollIntoView({block:'nearest'});}
  }
}
function choose(e,change=true){
  if(!e)return;
  selected=e.name;v=e.v;year=0;plantId='';plantScope='all';$('rangePanel').open=false;$('countriesPanel').open=false;focus='';
  layer='samples';
  $('filter').value='';$('search').value='';$('message').textContent='';close();
  if(change){
    try{history.replaceState(null,'','?v='+encodeURIComponent(selected));}catch{}
  }
  render();
}
$('search').onfocus=suggest;$('search').oninput=suggest;
$('search').onkeydown=e=>{
  if(e.isComposing)return;
  if(e.key==='Escape')close();
  if(e.key==='Enter'&&!$('options').hidden)choose(matches[cursor]);
  if(['ArrowDown','ArrowUp'].includes(e.key)){
    e.preventDefault();if($('options').hidden)return suggest();
    cursor=Math.max(0,Math.min(matches.length-1,cursor+(e.key==='ArrowDown'?1:-1)));highlight();
  }
};
$('options').onclick=e=>choose(matches[e.target.closest('[data-i]')?.dataset.i]);
document.addEventListener('click',e=>{if(!e.target.closest('.lookup')&&e.target!==$('mode'))close();});
$('mode').onchange=()=>{ $('search').value=''; $('search').focus();suggest(); };
$('lang').onclick=()=>{zh=!zh;render();if(!$('screen').hidden)drawScreen();};
function totals(){
  const mapped = v.samples.filter(r=>r[0]);
  const stats=[[sum(v.samples),t('序列记录','accessions')],[new Set(mapped.map(r=>r[0])).size,t('采样国家/地区','sampling areas')],
    [new Set(national(v).map(r=>r[0])).size,t('EPPO 国家/地区','EPPO areas')],[v.events.length,t('官方通报','reports')]];
  if(db.has_runs)stats.push([sum(v.runs),'SRA runs']);
  $('summary').innerHTML=stats.map(([num,label])=>`<span class="metric"><b>${n(num)}</b>${label}</span>`).join('');
}
function render(){
  document.documentElement.lang=zh?'zh-CN':'en';$('lang').textContent=t('EN','中文');
  document.querySelectorAll('[data-zh]').forEach(el=>el.textContent=t(el.dataset.zh,el.dataset.en));
  $('search').placeholder=t('搜索病毒学名、别名或缩写，如 BBTV','Search by taxon, synonym or acronym, e.g. BBTV');
  $('search').setAttribute('aria-label',$('search').placeholder);
  const mode=$('mode').value||'all';
  $('mode').innerHTML=option('all',t('全部条目','All taxa')+' · '+n(stat.taxa))+(bot?option('plants',t('有寄主分布图','With plant ranges')+' · '+n(stat.taxa_with_plant_map)):'')+['states','events','climate'].map(k=>option(k,(k==='climate'?t('有适宜性摘要','With climate data'):layerLabel(k))+' · '+stat['taxa_'+k])).join('');
  $('mode').value=mode;$('mode').setAttribute('aria-label',t('筛选检索范围','Filter search results'));
  $('download').textContent=t('↓ 物种数据 JSON','↓ Taxon JSON');
  $('content').hidden=!v;
  methods();
  if(!v){$('download').disabled=true;return;}
  $('download').disabled=false;
  $('family').textContent=v.family||'PVDP';
  const title=v.climate?.name||selected;
  $('name').textContent=title;document.title=title+' · '+t('病毒分布图谱','Distribution atlas')+' · PVDP';
  $('taxon').innerHTML=(zh&&v.zh?esc(v.zh[0])+' · ':'')+(title!==selected?' <i>'+esc(selected)+'</i> · ':'')+link('https://plantvirusdb.top'+v.url,t('物种档案','Taxon profile'));
  $('toTable').textContent=t('国家与地区 ↓','Country table ↓');$('toClimate').textContent=t('气候适宜性 ↓','Climate suitability ↓');
  $('filter').placeholder=t('筛选英文国名 / ISO3','Filter name or ISO3');$('filter').setAttribute('aria-label',$('filter').placeholder);
  $('csv').textContent=t('↓ 表格 CSV','↓ Table CSV');
  totals();buildRows();displayLayer();botanicalPanel();quality();table();reports();climate();
}
function quality(){
  $('toQuality').textContent=t('地理精度与寄主 ↓','Location & host data ↓');
  const total=sum(v.samples), geo=v.precision, fields=v.host_fields, catalog=v.host_catalog;
  const bar=(label,count)=>{
    const percent=total?100*(count||0)/total:0;
    return '<div class="quality-line"><span>'+label+'</span><strong>'+n(count||0)+'</strong><small>'+percent.toFixed(1)+'%</small></div>'+
      '<div class="quality-track"><i style="width:'+percent+'%"></i></div>';
  };
  const geoItems=[['country',t('国家级','Country')],['subdivision',t('州省等行政区','Subdivision')],
    ['territory',t('属地','Territory')],['historical',t('历史地名','Historical name')],['unlocated',t('无有效地区代码','No valid area code')]];
  const origins={metadata:t('样本元数据','Metadata'),lit_edges:t('文献关联','Literature'),
    'metadata+lit_edges':t('样本元数据与文献关联','Metadata and literature')};
  const source=catalog?'<p>'+t('寄主目录名称条目','Host catalog labels')+' <b>'+n(catalog.labels)+'</b> · '+
    t('文献关联','Literature links')+' <b>'+n(catalog.literature_edges)+'</b></p><small>'+t('来自','Source: ')+esc(origins[catalog.origin]||catalog.origin)+'</small>':
    '<p>'+t('未匹配寄主目录，不能解读为无寄主。','No matching catalog entry; this does not establish absence of hosts.')+'</p>';
  $('quality').innerHTML='<div class="row"><h2>'+t('地理精度与寄主证据','Location precision and host evidence')+'</h2><small>Full Info · '+n(total)+' '+t('条去重记录 · 全部年份','accessions · all years')+'</small></div>'+
    '<div class="quality-grid"><div><h3>'+t('病毒记录的地理精度','Virus record precision')+'</h3>'+
    geoItems.map(([k,label])=>bar(label,geo[k])).join('')+
    '<p class="explain">'+t('国家和州省是区域，不是采样点。行政区中心不作为经纬度观测值。','Countries and subdivisions are areas. Their centroids are not observed sampling locations.')+'</p></div>'+
    '<div><h3>'+t('寄主字段完整度','Host metadata completeness')+'</h3>'+
    bar(t('寄主字段非空','Non-empty host field'),fields.filled)+bar(t('同时有寄主、地区和年份','Host, area and year available'),fields.located_dated)+
    '<div class="rule">'+source+'</div><p class="explain">'+t('名称可能包含属、种和品种，文献关联数不等于独立论文数。两者都不表示寄主在当地的分布或气候适宜性。','Labels may include genera, species and cultivars. Links are not distinct papers. Neither metric establishes local host distribution or suitability.')+'</p></div></div>';
}
function buildRows(){
  const map=new Map();
  const row=i=>{
    if(!map.has(i))map.set(i,{iso:i,samples:[],states:[],events:[],runs:[]});
    return map.get(i);
  };
  for(const k of fields)for(const r of v[k])row(k==='events'?r.iso:r[0])[k].push(r);
  rows=[...map.values()].sort((a,b)=>Number(!a.iso)-Number(!b.iso)||sum(b.samples)-sum(a.samples)||country(a.iso).localeCompare(country(b.iso)));
}
function series(k){return k==='events'?v.events.map(e=>[e.iso,e.year,1]):v[k];}
function value(r){
  if(layer==='states')return status(r.states);
  if(layer==='events')return r.events.filter(e=>!year||e.year===Math.max(0,year)).length;
  return sum(r[layer].filter(x=>!year||x[1]===Math.max(0,year)));
}
function shade(count){return count?shades[count<2?0:count<10?1:count<50?2:count<200?3:4]:palette.None;}
const color = x=>layer==='states'?palette[x]:shade(x);
const describe = x=>layer==='states'?stateLabel(x):x?n(x):t('无记录','No records');
function displayLayer(){
  const states=layer==='states';
  $('layers').innerHTML=fields.map(k=>`<button data-layer="${k}" aria-pressed="${layer===k}">${layerLabel(k)}</button>`).join('');
  $('years').hidden=states;
  const timeline=new Map();
  if(!states){
    for(const [,y,count] of series(layer))timeline.set(y,(timeline.get(y)||0)+count);
    const years=[...timeline.keys()].filter(Boolean).sort((a,b)=>a-b);
    const axis=layer==='events'?t('通报年','Report year'):layer==='runs'?t('监测记录年','Run year'):t('采样年','Collection year');
    $('year').innerHTML=option(0,axis+' · '+t('全部年份','All years'))+years.map(y=>option(y,y+'  ('+n(timeline.get(y))+')')).join('');
    if(timeline.has(0))$('year').insertAdjacentHTML('beforeend',option(-1,t('年份未知','Undated')+' ('+n(timeline.get(0))+')'));
    $('year').value=year;$('year').setAttribute('aria-label',axis);
    const max=Math.max(1,...years.map(y=>timeline.get(y)));
    const range=years.length?Array.from({length:years.at(-1)-years[0]+1},(_,i)=>years[0]+i):[];
    $('timeline').innerHTML=`<div class="row"><strong>${axis}</strong><small>${t('含地区不详记录 · 年份未知','All locations incl. unknown · Undated')}: ${n(timeline.get(0)||0)}</small></div>`+
      (range.length?`<div class="bars">${range.map(y=>{
        const count=timeline.get(y)||0;
        return `<button data-y="${y}" class="${year===y?'selected':''}" aria-label="${y}: ${count}" title="${y}: ${count}" ${count?'':'disabled'}><i style="height:${count?Math.max(4,100*count/max):0}%"></i></button>`;
      }).join('')}</div><div class="ends"><span>${years[0]}</span><span>${t('点击年份筛选地图，再次点击复位','Select a year to filter the map; select again to reset')}</span><span>${years.at(-1)}</span></div>`:'');
  }else $('timeline').replaceChildren();
  const byIso=new Map(rows.filter(r=>r.iso).map(r=>[r.iso,value(r)]));
  const active=[...byIso].filter(([,x])=>states?x!=='None':x>0);
  const missing=active.filter(([iso])=>db.table_only.includes(iso)).length;
  const total=states?national(v).length:sum(series(layer).filter(x=>!year||x[1]===Math.max(0,year)));
  $('legend').innerHTML=states?['Present','Transient','Absent',...(active.some(x=>x[1]==='Mixed')?['Mixed']:[]),'None'].map(s=>key(palette[s],stateLabel(s))).join(''):
    ['1','2–9','10–49','50–199','≥200'].map((s,i)=>key(shades[i],s)).join('')+key(palette.None,t('无记录','No record'));
  $('map').setAttribute('aria-label',layerLabel(layer)+' · '+active.length+' '+t('个国家或地区','countries/areas'));
  $('map').innerHTML=db.outlines.map(([iso,path])=>{
    const x=byIso.get(iso)??(states?'None':0);
    return `<path d="${esc(path)}" fill="${color(x)}" ${iso?`data-iso="${iso}" data-text="${esc(country(iso))} · ${describe(x)}"`:''}/>`;
  }).join('');
  const info=states?t('EPPO 快照未分年。州省状态不外推到全国。','Undated EPPO snapshot. Regional entries are not national status.'):
    layer==='events'?t('通报包含根除及后续更新，不等于发生。','Reports include eradication and updates, not just detections.'):
    layer==='runs'?t('测序信号不等于感染。','Sequence signals do not establish infection.'):t('按登录号计数，并非独立疫情或流行率。','Accession counts, not independent outbreaks or prevalence.');
  $('caption').textContent=`${n(total)} ${t('条记录','records')} · ${active.length} ${t('个国家/地区','countries/areas')}${missing?` (${missing} ${t('仅见表格','table only')})`:''} · ${info}`;
  detail();
}
$('layers').onclick=e=>{if(e.target.dataset.layer){layer=e.target.dataset.layer;year=0;focus='';displayLayer();}};
$('year').onchange=e=>{year=Number(e.target.value);focus='';displayLayer();};
$('timeline').onclick=e=>{const y=Number(e.target.closest('button')?.dataset.y);if(y){year=year===y?0:y;focus='';displayLayer();}};
$('map').onpointermove=e=>{
  const tip=$('tip');tip.hidden=!e.target.dataset.text;
  if(!tip.hidden){tip.textContent=e.target.dataset.text;tip.style.left=Math.max(0,Math.min(innerWidth-tip.offsetWidth-6,e.clientX+12))+'px';tip.style.top=(e.clientY+15)+'px';}
};
$('map').onpointerleave=()=>{$('tip').hidden=true;};
function detail(){
  for(const el of $('map').querySelectorAll('[data-iso]'))el.classList.toggle('chosen',el.dataset.iso===focus);
  if(!focus){
    const list=rows.filter(r=>r.iso&&(layer==='states'?value(r)!=='None':value(r)>0));
    let html=`<h3>${t('国家与地区','Countries & areas')} · ${list.length}</h3>`;
    if(layer==='states'){
      html+=['Present','Transient','Absent','Mixed'].map(s=>[s,list.filter(r=>value(r)===s).length]).filter(([,c])=>c).map(([s,c])=>`<div class="rank">${key(palette[s],stateLabel(s))}<b>${c}</b></div>`).join('');
      list.sort((a,b)=>country(a.iso).localeCompare(country(b.iso)));
    }else list.sort((a,b)=>value(b)-value(a));
    html+=`<p class="explain">${list.length?t('选择地图或国名查看来源。','Select an area for sources.'):t('此层暂无可定位记录，不代表不存在。','No mapped records here. This does not establish absence.')}</p>`;
    $('detail').innerHTML=html+list.map(r=>`<button class="rank" data-iso="${r.iso}">${swatch(color(value(r)))}<span>${esc(country(r.iso))}</span><b>${layer==='states'?r.iso:n(value(r))}</b></button>`).join('');
  }else{
    const r=rows.find(item=>item.iso===focus);
    let html=`<button data-iso="">← ${t('全部地区','All areas')}</button><h2>${esc(country(focus))}</h2>`;
    if(r){
      html+=`<p>${layerLabel(layer)} ${year===-1?t('年份未知','Undated'):year||''} · <b>${describe(value(r))}</b></p><div class="rule">${t('全部年份','All years')} · GenBank ${n(sum(r.samples))} · ${layerLabel('events')} ${r.events.length}</div>`;
      html+=r.states.map(([,reg,s,code])=>`<p>${epLink(code)} · ${esc(reg||t('国家/地区','National'))}<br>${esc(s)}</p>`).join('');
      html+=r.events.map(showReport).join('');
    }else html+=`<p>${t('当前快照没有记录。','No records in this snapshot.')}</p>`;
    $('detail').innerHTML=html;
  }
  $('detail').scrollTop=0;
}
for(const id of ['detail','map','rows'])$(id).onclick=e=>{
  const el=e.target.closest('[data-iso]');if(!el)return;
  focus=el.dataset.iso;$('countriesPanel').open=true;detail();
  if(id==='rows')$('detail').scrollIntoView({block:'center'});
};
const columns=()=>[t('国家或地区','Country / area'),'GenBank',t('采样年份','Collection years'),t('未定年','Undated'),t('EPPO 国家级状态','National EPPO status'),t('州省条目','Regional rows'),t('通报','Reports'),...(db.has_runs?['SRA']:[])];
function filtered(){
  const f=$('filter').value.trim().toLowerCase();
  return rows.filter(r=>(country(r.iso)+' '+r.iso).toLowerCase().includes(f));
}
function values(r){
  const years=r.samples.map(s=>s[1]).filter(Boolean);
  const range=years.length?[...new Set([Math.min(...years),Math.max(...years)])].join('–'):'—';
  return [sum(r.samples),range,sum(r.samples.filter(s=>!s[1])),national(r).map(s=>s[2]).join('; ')||'—',r.states.length-national(r).length,r.events.length,...(db.has_runs?[sum(r.runs)]:[])];
}
function table(){
  $('tableTitle').textContent=t('国家与地区证据 · 全部年份','Country evidence · All years');
  $('heads').innerHTML='<tr>'+columns().map(h=>`<th>${h}</th>`).join('')+'</tr>';
  $('rows').innerHTML=filtered().map(r=>{
    const label=r.iso?`<button class="country" data-iso="${r.iso}">${esc(country(r.iso))}<small>${r.iso}</small></button>`:country('');
    return `<tr><td>${label}</td>${values(r).map((x,i)=>`<td>${i===3&&x!=='—'?swatch(palette[status(r.states)])+' ':''}${esc(typeof x==='number'?n(x):x)}</td>`).join('')}</tr>`;
  }).join('')||`<tr><td colspan="8">${t('未匹配记录','No matches')}</td></tr>`;
  const extra=rows.filter(r=>r.iso&&!r.samples.length&&(national(r).length||r.events.length));
  const absent=rows.filter(r=>r.samples.length&&status(r.states)==='Absent').length;
  $('note').textContent=t('相比仅用采样记录，EPPO 和通报补充了 '+extra.length+' 个国家或地区（含缺席）。有 '+absent+' 个地区同时存在历史采样和 EPPO 缺席记录。点击国名核对原文。',
    'EPPO and notices add '+extra.length+' areas beyond sampling, including absences. '+absent+' areas have both historical sampling and EPPO absence. Select a name for sources.');
}
$('filter').oninput=table;
function reports(){
  $('reports').innerHTML=`<h2>${t('官方通报原文','Official notices')} · ${v.events.length}</h2><p class="explain">${t('仅收录已明确匹配物种的报告。通报年份不一定是发现年份。','Explicitly matched reports only. Publication and detection years can differ.')}</p>`+v.events.map(showReport).join('');
}
function climate(){
  const c=v.climate;
  const options=climates.map(e=>option(e.name,e.v.climate.name)).join('');
  let html=`<div class="row"><h2>${t('气候适宜性 · QPD 已发表汇总','Climate suitability · QPD summaries')}</h2><select id="switch" aria-label="QPD">${option('',t('切换至有摘要的物种','Switch to a covered taxon'))+options}</select></div>`;
  if(!c){
    html+=`<p>${t('此条目没有匹配的 QPD 分期统计。采样数量和国家名不用于推算适宜性。','No matching QPD series. Country names and sampling volumes are not suitability estimates.')}</p>`;
  }else{
    const data=Object.entries(c.series);
    const url='https://qpests.insect-genome.com/projection-maps/?pest_search='+encodeURIComponent(c.name);
    const flagText={zero_threshold:t('存在零阈值','zero threshold reported'),tss_range:t('部分 TSS 超出 [−1, 1]','TSS outside [−1, 1]'),variable_threshold:t('分期阈值不同','thresholds vary across periods')};
    html+=`<p>${link(url,t('QPD 原图与模型信息','QPD maps & metrics'))} · BCC-CSM2-MR / SSP2-4.5 · ${db.qpd.retrieved}</p>`;
    if(c.flags.length)html+=`<div class="flag">${c.flags.map(f=>flagText[f]).join(' · ')}. ${t('下表保留来源原值，仅供核查。像元不等于等面积单位，不能据此判断分布扩张或缩减。','Source values shown for audit. Pixels are not equal-area units. Do not infer range changes.')}</div>`;
    const colors=['#137b70','#6caac8','#a594ce'];
    html+=`<div id="legendBands" class="row">${[t('低纬','Low'),t('中纬','Mid'),t('高纬','High')].map((s,i)=>key(colors[i],s+' '+['0–30°','30–60°','60–90°'][i])).join('')}</div>`;
    const labels=[t('时期','Period'),t('适宜像元','Pixels'),t('纬度带构成','Latitude mix'),t('低 / 中 / 高纬像元','Low / mid / high'),t('中心纬度','Centroid latitude'),t('阈值','Threshold'),'Test AUC','TSS'];
    html+=`<div class="scroller"><table><thead><tr>${labels.map(l=>`<th>${l}</th>`).join('')}</tr></thead><tbody>`;
    for(const [period,s] of data){
      const bands=[s.low,s.mid,s.high];
      const stack=bands.map((x,i)=>`<i style="background:${colors[i]};width:${s.pixels?100*x/s.pixels:0}%"></i>`).join('');
      html+=`<tr><td>${period==='Historical'?t('历史基线','Historical'):esc(period)}</td><td><b>${n(s.pixels)}</b></td><td><div class="stack">${stack}</div></td><td>${bands.map(n).join(' / ')}</td><td>${s.centroid_lat==null?'—':s.centroid_lat.toFixed(2)+'°'}</td><td>${s.threshold}</td><td>${s.test_auc??'—'}</td><td>${s.tss??'—'}</td></tr>`;
    }
    html+='</tbody></table></div>';
    html+=`<p class="explain">${t('仅转录外部模型摘要，不是本库拟合的结果，也不是未来发生预测。时间段使用 QPD 原始标签，中心纬度以北为正。','External model summaries only, not a local fit or a forecast of occurrence. Original period labels; positive latitude is north.')}</p>`;
  }
  html+='<details class="rule"><summary>'+t('QPD 如何建模？与本库有什么区别？','What did QPD model?')+'</summary><p>'+
    t('QPD 官方手册第 7、26 页说明分布点取自 GBIF，适宜性由 MaxEnt 估算。这些说明未提及用国家中心点代替采样位置，也未说明寄主分布入模。','QPD’s manual (pp. 7, 26) identifies GBIF occurrence points and MaxEnt climate suitability. These pages do not document centroid imputation or host distributions as predictors.')+
    '</p><p>'+t('本库展示 QPD 的分期汇总，未将 Full Info 或寄主记录用于拟合新模型。','This atlas displays published summaries, not a model fitted on Full Info or host records.')+' '+link('https://qpests.insect-genome.com/static/documents/quarantine_pest_base_help_page.pdf#page=26',t('QPD 官方手册','QPD manual'))+'</p></details>';
  $('climate').innerHTML=html;
  $('switch').onchange=e=>{if(e.target.value){choose(entries.find(x=>x.name===e.target.value));$('climate').scrollIntoView();}};
}
function methods(){
  const a=stat;
  $('methods').innerHTML=`<h2>${t('来源与统计口径','Sources & definitions')}</h2>
  <p>${t('目录','Directory')} ${db.directory_date} · ${n(a.taxa_geographic)} / ${n(a.taxa)} ${t('个条目有国家级证据（含缺席）','taxa with country-level evidence including absence')} · ${a.jurisdictions} ${t('个国家或地区','countries or areas')}</p>
  <p>${t('Full Info 按登录号去重，按采样时间和 ISO3 汇总，不用发布日期填补。无经纬度时不生成点位。','Full Info: distinct accessions grouped by collection year and ISO3. Release dates and country centroids are never substituted.')} ${n(a.samples_input)} → ${n(a.samples)} ${t('条匹配记录，含未定年及地区不详。','matched records including undated and unlocated data.')}</p>
  <p>EPPO Global Database · ${t('当前本地快照，不详不等于缺席。官方通报来自 EPPO Reporting Service 和 IPPC，排除法规、截获及未匹配记录。快照：','Local snapshot. Unknown is not absent. EPPO Reporting Service and IPPC reports exclude regulation, interception and unmatched names. Snapshot: ')}${db.reports_date}. ${db.has_runs?t('SRA 按物种和 Run 去重。','SRA deduplicated by taxon and run.'):t('未载入可按物种定位的 SRA Run 明细。','No species-resolved SRA run file loaded.')}</p>
  <p>${link('https://doi.org/10.1093/nar/gkag1112','QPD · Nucleic Acids Research')} · ${link(db.qpd.url,t('原始分期摘要','Source dashboard'))} · ${a.taxa_climate} ${t('个植物病毒条目','plant virus taxa')} · ${a.qpd_periods} ${t('组分期统计','period summaries')}</p>`;
}
function download(data,type,ext,stem=selected+'-distribution'){
  const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([data],{type}));
  a.download=stem.replace(/[^\w.-]+/g,'_')+'.'+ext;a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),2000);
}
$('download').onclick=()=>download(JSON.stringify({taxon:selected,directory:db.directory_date,reports:db.reports_date,
  qpd:db.qpd,columns:{samples:['iso3','collection_year','accessions'],states:['iso3','region','status','eppo_code'],runs:['iso3','run_year','runs']},
  missing:'Blank ISO3 or year 0 = unknown. Counts are not prevalence.',has_runs:db.has_runs,...v},null,2),'application/json','json');
$('csv').onclick=()=>{
  const lines=[['Taxon','ISO3',...columns()],...filtered().map(r=>[selected,r.iso,country(r.iso),...values(r)])];
  const quote=x=>'"'+String(x).replace(/^[=+@-]/,"'$&").replaceAll('"','""')+'"';
  download('\ufeff'+lines.map(line=>line.map(quote).join(',')).join('\r\n'),'text/csv;charset=utf-8','csv');
};
// Independent evidence layers: country-year samples and undated botanical checklist regions.
const bot=db.botany, fit=bot?.fit;
let plantId='', screenId='', inputs=fit?.reference.slice(), plantScope='all';
const habitatName=s=>zh?({'temperate':'温带','seasonally dry tropical':'季节性干旱热带','subtropical':'亚热带',
  'wet tropical':'湿润热带','desert or dry shrubland':'荒漠或干旱灌丛','subalpine or subarctic':'亚高山或亚北极',
  'montane tropical':'热带山地','subtropical or tropical':'亚热带或热带','unknown':'未标注'})[s]||s:s;
const plantColors={native:'#24794d',introduced:'#d59239',empty:'#e2e9e5'};
const rangeName=k=>k==='native'?t('原生','Native'):k==='introduced'?t('引入','Introduced'):t('无记录','No record');
const plantSort=(a,b)=>bot.plants[a].name.localeCompare(bot.plants[b].name);
function botanicalPanel(){
  $('historyUnit').textContent=t('国家 / 地区','Countries / areas');
  $('areaSummary').textContent=t('地区明细与通报来源','Area details & report sources');
  const ids=v.plant_ids||[];
  if(!ids.includes(plantId))plantId=(selected==='Babuvirus musae'&&ids.find(id=>bot.plants[id].name==='Musa acuminata'))||ids[0]||'';
  $('plantLabel').textContent=t('关联植物','Linked plants')+' · '+ids.length;
  $('plant').innerHTML=ids.length?ids.map(id=>option(id,bot.plants[id].name)).join(''):option('',t('未匹配到种级记录','No matched plant species'));
  $('plant').disabled=!ids.length;$('plant').value=plantId;
  $('plant').onchange=e=>{plantId=e.target.value;plantScope='all';paintPlant();};
  paintPlant();
  if(!bot){$('habitats').hidden=true;return;}
  const stats=bot.stats;
  const bio=Object.entries(bot.biomes).sort((a,b)=>b[1]-a[1]);
  $('habitats').innerHTML=`<div class="row"><h2>${t('植物目录 · 生境构成','Plant catalog · habitat composition')}</h2><small>${n(stats.plants)} ${t('个接受种 · 全库统计，不随病毒切换','accepted species · all plants, independent of virus selection')}</small></div>
    <div class="bio-grid">${bio.map(([label,count])=>`<div><div class="quality-line"><span>${esc(habitatName(label))}</span><b>${n(count)}</b><small>${(100*count/stats.plants).toFixed(1)}%</small></div><div class="quality-track"><i style="width:${count*100/stats.plants}%"></i></div></div>`).join('')}</div>
    <p class="explain">${t('按 WCVP 接受名去重。生境描述源于已发表资料，不表示某地的适宜性。排除已灭绝、存疑和状态未定记录。','Distinct accepted names. Habitat descriptions come from published sources, not suitability predictions. Extinct, doubtful or unresolved records excluded.')} ${link(bot.sources.doi,'Kew WCVP')} · ${bot.sources.edition} · ${link(bot.sources.license,'CC BY 3.0')} · ${link('https://github.com/tdwg/wgsrpd','TDWG WGSRPD')}</p>`;
}
function paintPlant(){
  const p=bot?.plants[plantId];
  const map=$('plantMap');
  $('rangePanel').hidden=!p;map.toggleAttribute('hidden',!p);
  if(!p){
    map.replaceChildren();$('plantLegend').replaceChildren();$('plantFacts').replaceChildren();
    $('plantCaption').textContent=t('没有可用于本图的种级匹配。属名、栽培品种或有歧义的名称不会自动分配给某个物种。','No species-level match. Genera, cultivars and ambiguous labels are not assigned to a species.');
    $('rangeList').replaceChildren();return;
  }
  const ranges=new Map();
  for(const k of ['native','introduced'])for(const code of p[k])ranges.set(code,k);
  $('plantLegend').innerHTML=['all','native','introduced'].map(k=>`<button data-scope="${k}" aria-pressed="${k===plantScope}">${k==='all'?t('全部','All'):swatch(plantColors[k])+' '+rangeName(k)+' '+p[k].length}</button>`).join('');
  map.setAttribute('aria-label',p.name+' · WCVP');
  map.innerHTML=Object.entries(bot.regions).map(([code,[label,path]])=>{
    const k=ranges.get(code)||'empty', visible=plantScope==='all'||k===plantScope;
    return `<path fill-rule="evenodd" data-code="${esc(code)}" data-text="${esc(label)} · ${rangeName(k)}" d="${esc(path)}" fill="${visible?plantColors[k]:plantColors.empty}"/>`;
  }).join('');
  $('plantCaption').textContent=t('植物区系分区，不是国家或种植面积。灰色表示未显示记录，年份筛选不作用于本图。','Botanical regions, not countries or crop area. Grey means no displayed record. The year filter does not apply.');
  const plantLink=p.ipni?link('https://powo.science.kew.org/taxon/urn:lsid:ipni.org:names:'+encodeURIComponent(p.ipni),p.name):esc(p.name);
  $('plantFacts').innerHTML=`<h3><i>${plantLink}</i></h3><div>${esc(p.family)} · ${esc(habitatName(p.biome||'unknown'))}${p.form?' · '+esc(p.form):''}</div><small>${t('已发表生境描述，不代表寄主感染或当地病毒状态。','Reported plant habitat, not evidence of infection or local virus status.')}</small>`;
  const displayed=[...ranges].filter(([,k])=>plantScope==='all'||k===plantScope).sort((a,b)=>bot.regions[a[0]][0].localeCompare(bot.regions[b[0]][0]));
  $('rangeSummary').textContent=t('植物分区清单','Botanical checklist')+' · '+displayed.length;
  $('rangeList').innerHTML=displayed.map(([code,k])=>`<div id="reg-${code}">${swatch(plantColors[k])} ${esc(bot.regions[code][0])} <small>${code} · ${rangeName(k)}</small></div>`).join('')||t('无对应记录','No records');
}
$('plantLegend').onclick=e=>{const button=e.target.closest('[data-scope]');if(button){plantScope=button.dataset.scope;paintPlant();}};
$('plantMap').onpointermove=$('map').onpointermove;
$('plantMap').onpointerleave=$('map').onpointerleave;
$('plantMap').onclick=e=>{
  const el=$('reg-'+e.target.dataset.code);if(!el)return;
  $('rangePanel').open=true;$('rangeList').querySelector('.chosen')?.classList.remove('chosen');
  el.classList.add('chosen');el.scrollIntoView({block:'nearest'});
};
function showView(isPlant){
  $('atlasView').hidden=isPlant;$('screen').hidden=!isPlant;
  $('historyTab').setAttribute('aria-pressed',!isPlant);$('fitTab').setAttribute('aria-pressed',isPlant);
  if(isPlant){close();drawScreen();}
  else if(v)document.title=$('name').textContent+' · PVDP';
}
$('historyTab').onclick=()=>showView(false);$('fitTab').onclick=()=>showView(true);
const factorNames=()=>[t('平均温度 (°C)','Mean temperature (°C)'),t('年降水量 (mm)','Annual precipitation (mm)'),t('土壤 pH','Soil pH')];
function drawScreen(){
  document.title=t('植物适生性评估','Plant suitability')+' · PVDP';
  if(!fit){$('screen').textContent=t('未载入植物环境参数表。','Plant trait data unavailable.');return;}
  const ids=Object.keys(fit.traits).sort(plantSort);
  if(!screenId)screenId=ids.find(id=>bot.plants[id].name==='Daucus carota')||ids[0];
  $('screen').innerHTML=`<section class="panel space"><div class="row"><h2>${t('植物生长条件评估','Plant growing conditions')}</h2><small>${ids.length} ${t('个植物种 · EcoCrop 专家参数','plant species · EcoCrop expert ranges')}</small></div>
    <p>${t('选一种植物，查看它与一组环境条件的匹配度。橙点表示输入值，超出图示范围时停在边缘。初始值为示例条件，不代表某个地点。','Select a plant and enter growing conditions. Orange markers show inputs, clipped to the chart edges. Defaults are examples, not measured sites.')}</p>
    <div class="fit-layout"><div class="fit-controls"><label>${t('植物学名','Scientific name')}<select id="fitPlant">${ids.map(id=>option(id,bot.plants[id].name)).join('')}</select></label>
    ${factorNames().map((label,i)=>`<label>${label}<input id="input${i}" type="number" min="${[-90,0,0][i]}" max="${[70,30000,14][i]}" step="any" value="${inputs[i]}" required></label>`).join('')}
    <button id="saveFit">${t('下载本次评估 JSON','Download assessment JSON')}</button><button id="resetFit">${t('恢复示例条件','Reset example')}</button></div>
    <div id="fitOutput" aria-live="polite"></div></div></section>
    <section class="panel space"><h2>${t('读懂这个分数','How to read the score')}</h2>
    <p>${t('每个因子按四个边界线性评分：低于下限或高于上限计 0，最适区间计 1，过渡区间在 0 与 1 之间。取三项中的最低值作为限制因子分数。','Each factor scores 1 in its optimum interval and 0 at or beyond its outer limits, with linear transitions. The minimum across factors sets the score.')}</p>
    <p>${t('这是非空间的植物环境匹配指标，不是生存概率、产量或地理适生区。没有考虑季节、霜冻、灌溉或品种差异，未做田间验证。计算不使用病毒记录。','Non-spatial plant screening, not survival probability, yield or a map. It omits seasonality, frost, irrigation and cultivar effects. Not field validated. No virus data are used.')}</p>
    <p class="explain">${link('https://cran.r-project.org/package=Recocrop','Recocrop 0.4-2')} · ${link(fit.source,'FAO EcoCrop parameters')} · Hijmans & Manners · GPL ≥3. ${t('使用专家参数自算三个因子，不是完整 Recocrop 时序模型。未匹配或缺少合格参数的植物不评分。','Three-factor calculation using expert ranges, not the Recocrop time-series model. Unmatched plants are not scored.')}</p></section>`;
  $('fitPlant').value=screenId;
  $('fitPlant').onchange=e=>{screenId=e.target.value;updateFit();};
  for(let i=0;i<3;i++)$('input'+i).oninput=updateFit;
  $('saveFit').onclick=exportPlantFit;
  $('resetFit').onclick=()=>{inputs=fit.reference.slice();drawScreen();};updateFit();
}
function exportPlantFit(){
  const item=fit.traits[screenId];
  const report={plant:bot.plants[screenId].name,wcvp_id:screenId,ecocrop_code:item.code,source:fit.source,
    method:'Plant-only non-spatial, minimum of three linear trapezoid scores. Not a probability.',
    inputs:{mean_temp_C:inputs[0],annual_rain_mm:inputs[1],soil_pH:inputs[2]},
    factor_order:['mean_temp_C','annual_rain_mm','soil_pH'],factors:fitValues(item),range_limits:item.limits};
  report.score=Math.min(...report.factors);
  download(JSON.stringify(report,null,2),'application/json','json',report.plant+'-plant-score');
}
function fitValues(data){
  return data.limits.map(([a,b,c,d],i)=>Math.max(0,Math.min(1,(inputs[i]-a)/(b-a),(d-inputs[i])/(d-c))));
}
function plantCurve(bounds,x){
  const [a,b,c,d]=bounds;
  const left=a-(d-a)*0.12, right=d+(d-a)*0.12;
  const sx=value=>4+292*Math.min(1,Math.max(0,(value-left)/(right-left)));
  const y=42-36*Math.max(0,Math.min(1,(x-a)/(b-a),(d-x)/(d-c)));
  return `<svg class="response" viewBox="0 0 300 48" aria-hidden="true"><path fill="#cbe9de" stroke="#167566" stroke-width="1.5" d="M4 42 H${sx(a)} L${sx(b)} 6 H${sx(c)} L${sx(d)} 42 H296"/><path d="M${sx(x)} 5 V42" stroke="#984a1a" stroke-width="1.5" stroke-dasharray="2 2"/><circle cx="${sx(x)}" cy="${y}" r="4" fill="#ad4f1d" stroke="white" stroke-width="1.2"/></svg>`;
}
function updateFit(){
  const data=fit.traits[screenId], fields=[0,1,2].map(i=>$('input'+i));
  $('saveFit').disabled=fields.some(el=>!el.validity.valid);
  if($('saveFit').disabled){
    $('fitOutput').textContent=t('请填入有效数值：温度 −90 至 70，降水量 0 至 30,000，pH 0 至 14。','Enter valid values: −90 to 70 °C, 0 to 30,000 mm, pH 0 to 14.');return;
  }
  inputs=fields.map(el=>el.valueAsNumber);
  const scores=fitValues(data);
  const min=Math.min(...scores);
  $('fitOutput').innerHTML=`<h2><i>${esc(bot.plants[screenId].name)}</i></h2><div class="score"><b>${min.toFixed(2)}</b> / 1 · ${t('限制因子分数','Limiting score')}</div>`+
    scores.map((s,i)=>{
      const [a,b,c,d]=data.limits[i];
      return `<div class="factor"><div class="quality-line"><span>${factorNames()[i]}</span><strong>${s.toFixed(2)}</strong></div>${plantCurve(data.limits[i],inputs[i])}<small>${t('范围','Range')} ${a}–${d} · ${t('最适','Optimum')} ${b}–${c}</small></div>`;
    }).join('')+`<p class="explain">EcoCrop #${esc(data.code)} · ${esc(data.label)}</p>`;
}
const q=params.get('v')||'Babuvirus musae';
const exact=entries.find(e=>e.name===q);
const hits=exact?[exact]:entries.filter(e=>e.keys.includes(norm(q)));
if(hits.length===1)choose(hits[0],false);
else{
  render();$('search').value=q;$('message').textContent=t('未唯一匹配，请从搜索框中选择物种。','No unique match. Select a taxon from search.');
}
})();

if(location.hash==='#plant-fit')document.getElementById('fitTab').click();
