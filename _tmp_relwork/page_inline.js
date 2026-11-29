window.VirusSearch&&VirusSearch.load();
;

'use strict';
/* ================================================================
 * /vector/ — Virus-Vector-Host 主表页（2026-10-31 四源合一改版）
 *
 * 原来的四个 tab（Vector-Host / WUR source / Merged by virus / AI literature）
 * 合并成一张主表：每行一张病毒卡（virus_vector_merged.json 由 build_vector_db.py
 * 生成，现已把 AI 文献边折叠进病毒卡的 lit 子对象）。列设计：
 *   Vectors(媒介) 与 Transmission(传播方式) 是**正交的两列 + 两个独立筛选**：
 *   传播方式是病毒-媒介对的属性，同一媒介可用不同机制传同一种病毒，合并成一列
 *   会丢掉"按机制筛"的能力（例：所有持久性增殖传播的病毒）。
 * 明细展开按来源分组：VH 三元组（含证据分级 + DOI）/ WUR 参考文献 /
 * LIT 证据原句。数据按需拉取（首屏只取 merged + ICTV 名称映射）。
 * ================================================================ */

/* 病毒名检索：ICTV/NCBI/缩写互认 + 模糊；其余文本按字面子串 */
function vsHit(q, names){
 q=(q||'').trim(); if(!q)return true;
 if(window.VirusSearch&&VirusSearch.isLoaded()){
  for(var i=0;i<names.length;i++){ if(names[i]&&VirusSearch.matches(q,names[i]))return true; }
 }
 var ql=q.toLowerCase();
 for(var j=0;j<names.length;j++){ if(String(names[j]||'').toLowerCase().indexOf(ql)>=0)return true; }
 return false;
}
var MERGED=null,NTMAP=null,mpage=1;
/* ── lazy data loading ────────────────────────────────────────────────
 * 主表只需要 merged（已含 VH+WUR+LIT 折叠）+ nmap（ICTV 名称映射）。
 * vh/wur/lit 三个独立数据集端点仍在服务端保留（/vector/data/vh|wur|lit），
 * 只是本页不再单独消费。 */
var DATA_URL={merged:'/vector/data/merged',nmap:'/vector/data/nmap'};
var _dataLoaded={merged:false,nmap:false};
var _dataPending={};
function ensureData(key){
 if(_dataLoaded[key])return Promise.resolve(key==='merged'?MERGED:NTMAP);
 if(_dataPending[key])return _dataPending[key];
 _dataPending[key]=fetch(DATA_URL[key],{credentials:'same-origin'}).then(function(r){
  if(!r.ok)throw new Error('HTTP '+r.status);
  return r.json();
 }).then(function(j){
  if(key==='merged')MERGED=j;else NTMAP=j;
  _dataLoaded[key]=true;delete _dataPending[key];return j;
 }).catch(function(e){delete _dataPending[key];throw e});
 return _dataPending[key];
}
function ensureThen(keys,ok,fail){
 return Promise.all(keys.map(ensureData)).then(function(){return ok()}).catch(function(e){
  console.error('[vector] data load failed:',e);
  if(fail)fail(e);
 });
}
function resetData(keys){keys.forEach(function(k){_dataLoaded[k]=false;delete _dataPending[k]})}
function loadingRow(id,colspan,msg){var el=document.getElementById(id);if(el)el.innerHTML='<tr><td colspan="'+colspan+'" style="text-align:center;padding:36px;color:#8a99a8">'+(msg||'Loading data…')+'</td></tr>'}
function errorRow(id,colspan,label,retry){var el=document.getElementById(id);if(el)el.innerHTML='<tr><td colspan="'+colspan+'" style="text-align:center;padding:36px;color:#b71c1c">数据加载失败（'+esc(label)+'）。<a href="javascript:void(0)" onclick="'+retry+'">重试</a></td></tr>'}
function loadSummary(){
 return fetch('/vector/data/summary',{credentials:'same-origin'}).then(function(r){
  if(!r.ok)throw new Error('HTTP '+r.status);return r.json();
 }).then(function(j){applySummary(j);return j});
}
/* summary 里 merged.total_viruses = 合并后总卡数（含 LIT-only），替换 hero 主数 */
function applySummary(s){
 var map={master:(s.merged&&s.merged.total)||null,wur:s.wur_count||null,lit:(s.lit&&s.lit.edges)||null};
 Object.keys(map).forEach(function(k){
  if(map[k]==null)return;
  var els=document.querySelectorAll('[data-sum="'+k+'"]');
  for(var i=0;i<els.length;i++)els[i].textContent=map[k].toLocaleString();
 });
}
function profName(n){return (NTMAP&&NTMAP[n])||null}
function profLinkHtml(name){
 var bin=profName(name);var disp=esc(name);
 if(bin)return '<strong><a href="/explorer/?profile='+encodeURIComponent(bin)+'" target="_blank" style="color:#1a5276" title="ICTV: '+esc(bin)+'">'+disp+'</a></strong>';
 return '<strong>'+disp+'</strong>';
}

function esc(t){return String(t||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')}
function pager(cur,pages,fn){
 if(pages<=1)return pages===1?'<span class="pinfo">共 1  pages</span>':'';
 var b=[];
 function mk(p,lab,act,dis){return '<button class="'+(act?'active':'')+'"'+(dis?' disabled':'')+' onclick="'+fn+'('+p+')">'+lab+'</button>'}
 b.push(mk(1,'«',false,cur<=1));
 b.push(mk(Math.max(1,cur-1),'‹',false,cur<=1));
 var set={};set[1]=1;set[pages]=1;for(var i=cur-2;i<=cur+2;i++){if(i>=1&&i<=pages)set[i]=1}
 var arr=Object.keys(set).map(Number).sort(function(a,b){return a-b}),prev=0;
 arr.forEach(function(p){if(p-prev>1)b.push('<span class="pinfo">…</span>');b.push(mk(p,p,p===cur,false));prev=p});
 b.push(mk(Math.min(pages,cur+1),'›',false,cur>=pages));
 b.push(mk(pages,'»',false,cur>=pages));
 b.push('<span class="pinfo">'+cur+' / '+pages+'</span>');
 return b.join('');
}

/* ── 证据分级（与旧 VH 表同一套枚举）────────────────────────────── */
var EV_ORDER=['verified_fulltext','verified_abstract','weak','database_only','legacy_unverified'];
var EV_LABEL={verified_fulltext:'复核·全文',verified_abstract:'复核·摘要',weak:'弱证据',database_only:'仅数据库',legacy_unverified:'未复核'};
var EV_TITLE={
 verified_fulltext:'复核时读到论文正文，证据句与这条记录对得上',
 verified_abstract:'只有摘要层面的支持，正文未取到',
 weak:'复核未通过或取文失败，保留但降级',
 database_only:'来自数据库/综述条目，没有单独一条文献证据句',
 legacy_unverified:'早期批次的行，未做逐条复核'
};
function evBadges(list){
 var out='',seen={};
 (list||[]).forEach(function(s){
  s=(s||'').trim()||'legacy_unverified';
  if(seen[s])return;seen[s]=1;
  out+='<span class="ev ev-'+esc(s)+'" title="'+esc(EV_TITLE[s]||s)+'">'+esc(EV_LABEL[s]||s)+'</span> ';
 });
 return out;
}
function renderEvLegend(d){
 var c={};
 (d||[]).forEach(function(v){(v.relationships||[]).forEach(function(r){(r.evidence_statuses||[]).forEach(function(s){s=(s||'').trim()||'legacy_unverified';c[s]=(c[s]||0)+1})})});
 var parts=EV_ORDER.filter(function(s){return c[s]}).map(function(s){
   return '<span class="ev ev-'+s+'" title="'+esc(EV_TITLE[s]||s)+'">'+esc(EV_LABEL[s]||s)+'</span> '+c[s];
 });
 document.getElementById('ev-legend').innerHTML='<b>证据分级：</b>'+parts.join(' &middot; ')+
  ' &nbsp;—&nbsp; VH 三元组的复核等级；未复核不等于无效，只表示还没逐条追到正文。';
}

/* ── 单元格渲染小件 ─────────────────────────────────────────── */
/* 列表单元格：取前 n 个徽章，剩余折叠成 +n（title 放全量清单） */
function tagList(arr,cls,n){
 arr=arr||[];if(!arr.length)return '<span style="color:#bbb">—</span>';
 var show=arr.slice(0,n||3);
 var h=show.map(function(x){return '<span class="'+cls+'" title="'+esc(x)+'">'+esc(x)+'</span>'}).join('');
 if(arr.length>(n||3)){
  h+=' <span class="vtag vt-source" title="'+esc(arr.join(' | '))+'">+'+(arr.length-(n||3))+'</span>';
 }
 return h;
}
function srcBadges(r){
 var h='';
 (r.sources||[]).forEach(function(s){
  var cnt = s==='VH' ? (r.relationships||[]).length
          : s==='WUR' ? ((r.wur&&(r.wur.ref_count||((r.wur.refs||[]).length)))||0)
          : s==='LIT' ? ((r.lit&&r.lit.n_edges)||0)
          : 0;
  var t = s==='VH' ? 'curated 三元组 '+(r.relationships||[]).length+' 条'
        : s==='WUR' ? 'WUR 病毒级条目，参考文献 '+((r.wur&&r.wur.ref_count)||0)+' 篇'
        : s==='LIT' ? 'AI 文献边 '+(r.lit&&r.lit.n_edges||0)+' 条，'+(r.lit&&r.lit.n_papers||0)+' 篇论文'
        : s;
  var cls = s==='VH' ? 'vt-vhonly' : s==='WUR' ? 'vt-wuronly' : 'vt-litonly';
  h+='<span class="vtag '+cls+'" title="'+esc(t)+'">'+esc(s)+(cnt?'·'+cnt:'')+'</span>';
 });
 if(r.wur&&r.wur.match_confidence)h+='<span class="vtag vt-conf-'+(r.wur.match_confidence==='low'?'low':'high')+'" title="WUR→VH 病毒名匹配置信度">'+esc(r.wur.match_confidence)+'</span>';
 if(r.conflict_flags&&r.conflict_flags.length)h+='<span class="vtag vt-conflict" title="'+esc(JSON.stringify(r.conflict_details||{}))+'">&#9888;</span>';
 return h||'<span style="color:#bbb">—</span>';
}
function toggleDetail(i){
 var d=document.getElementById('d'+i),t=document.getElementById('t'+i);
 if(d.style.display==='none'||!d.style.display){d.style.display='table-row';t.textContent='Hide'}
 else{d.style.display='none';t.textContent='Detail'}
}

/* ── 来源质量分层：表格按此排序并插入分组标题行 ──────────────
 * 字母序会让 2,003 张 LIT-only 噪音卡（自由文本名、Family/Genus 空）
 * 和 curated 卡混在一起，看起来毫无条理。分层后 curated 排最前，
 * LIT-only 沉底并降级显示，每层一条标题行交代这一层是什么。 */
function srcTier(r){
 var s=r.sources||[],vh=s.indexOf('VH')>=0,wu=s.indexOf('WUR')>=0,li=s.indexOf('LIT')>=0;
 if(vh&&wu&&li)return 0;
 if(vh&&wu)return 1;
 if(vh&&li)return 2;
 if(vh)return 3;
 if(wu&&li)return 4;
 if(wu)return 5;
 return 6;
}
var TIER_LABEL=[
 'VH+WUR+LIT — 三源交叉验证',
 'VH+WUR — 双源 curated',
 'VH+LIT — curated + 文献挖掘',
 'VH — curated 三元组',
 'WUR+LIT — 文献抓取 + AI 挖掘',
 'WUR — 文献抓取条目',
 'LIT only — AI 文献挖掘（未经 curated 复核）'
];
/* 传播方式/媒介筛选值直接匹配 categories/orders/routes（无转换需要）*/
var _mTimer=null;
function onMasterInput(){clearTimeout(_mTimer);_mTimer=setTimeout(function(){mpage=1;renderMaster()},140)}
function masterFilter(){
 var d=MERGED||[],q=(document.getElementById('q').value||'').trim();
 var fam=document.getElementById('fam').value;
 var sf=document.getElementById('srcf').value;
 var vf=document.getElementById('vecf').value;
 var tf=document.getElementById('tmodef').value;
 var ef=document.getElementById('evf').value;
 if(fam)d=d.filter(function(r){return r.family===fam});
 if(sf==='curated')d=d.filter(function(r){return (r.sources||[]).indexOf('VH')>=0||(r.sources||[]).indexOf('WUR')>=0});
 else if(sf==='vh')d=d.filter(function(r){return (r.sources||[]).indexOf('VH')>=0});
 else if(sf==='wur')d=d.filter(function(r){return (r.sources||[]).indexOf('WUR')>=0});
 else if(sf==='lit')d=d.filter(function(r){return (r.sources||[]).indexOf('LIT')>=0});
 else if(sf==='vhonly')d=d.filter(function(r){return (r.sources||[]).join('')==='VH'});
 else if(sf==='wuronly')d=d.filter(function(r){return (r.sources||[]).join('')==='WUR'});
 else if(sf==='litonly')d=d.filter(function(r){return (r.sources||[]).join('')==='LIT'});
 if(vf)d=d.filter(function(r){return (r.vector_categories||[]).indexOf(vf)>=0||(r.vector_orders||[]).indexOf(vf)>=0});
 if(tf)d=d.filter(function(r){return (r.transmission_categories||[]).indexOf(tf)>=0||(r.transmission_routes||[]).indexOf(tf)>=0});
 if(ef)d=d.filter(function(r){return (r.relationships||[]).some(function(rel){return (rel.evidence_statuses||[]).indexOf(ef)>=0})});
 if(q){
  var ql=q.toLowerCase();
  d=d.filter(function(r){
   var hay=(r.canonical_name||'')+' '+(r.ictv_name||'')+' '+(r.family||'')+' '+(r.genus||'')+' '+(r.vectors||[]).join(' ')+' '+(r.hosts||[]).join(' ');
   if(r.wur){hay+=' '+(r.wur.vector_label||'')+' '+(r.wur.transmission_notes||'');}
   (r.wur&&r.wur.refs||[]).forEach(function(rf){hay+=' '+(rf.title||'')+' '+(rf.means||'')});
   (r.lit&&r.lit.edges||[]).forEach(function(e){hay+=' '+(e.target||'')+' '+(e.evidence||'')});
   return hay.toLowerCase().indexOf(ql)>=0||vsHit(q,[r.canonical_name,r.ictv_name,(r.matched_names||[]).join(' ')]);
  });
 }
 /* 分层排序：质量层优先，层内按病毒名字母序 */
 d=d.slice().sort(function(a,b){
  var t=srcTier(a)-srcTier(b);
  if(t)return t;
  return a.canonical_name.toLowerCase()<b.canonical_name.toLowerCase()?-1:1;
 });
 return d;
}
function renderMaster(){
 if(!MERGED){ensureMaster();return}
 var d=masterFilter();
 /* 每层计数（分组标题行用） */
 var tierCnt={};d.forEach(function(r){var t=srcTier(r);tierCnt[t]=(tierCnt[t]||0)+1});
 var ps=parseInt(document.getElementById('ps').value)||50;
 var pages=Math.ceil(d.length/ps);if(mpage>pages)mpage=Math.max(1,pages);
 var start=(mpage-1)*ps,chunk=d.slice(start,start+ps);
 /* 统计行（跟随筛选）：一次遍历算完 */
 var fTriplets=0,fLit=0;
 d.forEach(function(r){fTriplets+=(r.relationships||[]).length;fLit+=(r.lit&&r.lit.n_edges||0)});
 var h='',lastTier=-1;
 chunk.forEach(function(r,i){
  var idx=start+i;
  var tier=srcTier(r);
  /* 层切换时插分组标题行（翻页后每页开头也补一条，标明当前层） */
  if(tier!==lastTier){
   h+='<tr class="group-row"><td colspan="9">'+TIER_LABEL[tier]
    +'<span class="gcount">'+(tierCnt[tier]||0).toLocaleString()+' viruses</span></td></tr>';
   lastTier=tier;
  }
  var isLitOnly=tier===6;
  /* Vectors 媒介列：curated 种名优先；无 curated 时退 WUR 粗标签；
     副行展示 WUR 类别（仅当主行是 curated 种名，避免同一标签显示两遍）*/
  var vecMain;
  if(r.vectors&&r.vectors.length)vecMain=tagList(r.vectors,'vtag vt-vector',3);
  else if(r.wur&&r.wur.vector_label)vecMain='<span class="vtag vt-vcat" title="WUR 粗媒介标签（无 curated 种级媒介）">'+esc(r.wur.vector_label)+'</span>';
  else vecMain='<span style="color:#bbb">—</span>';
  var vecSub=(r.vectors&&r.vectors.length&&r.vector_categories&&r.vector_categories.length)
    ?'<br>'+tagList(r.vector_categories,'vtag vt-vcat',2):'';
  /* Transmission 传播方式列：VH 机制一行、WUR 途径一行，分开互不混排 */
  var tParts=[];
  if(r.transmission_categories&&r.transmission_categories.length)tParts.push(tagList(r.transmission_categories,'vtag vt-trans',2));
  if(r.transmission_routes&&r.transmission_routes.length)tParts.push(tagList(r.transmission_routes,'vtag vt-route',2));
  var tCell=tParts.length?tParts.join('<br>'):'<span style="color:#bbb">—</span>';
  h+='<tr'+(isLitOnly?' class="row-lit"':'')+'>'
   +'<td style="color:#999;font-size:11px">'+(start+i+1)+'</td>'
   +'<td style="min-width:200px">'+(isLitOnly?'<span class="vname-plain">'+esc(r.canonical_name)+'</span>':profLinkHtml(r.canonical_name))
    +(r.ictv_name&&r.ictv_name!==r.canonical_name?'<br><span style="color:#999;font-size:10px" title="ICTV 学名">'+esc(r.ictv_name)+'</span>':'')+'</td>'
   +'<td>'+(r.family?'<span class="badge b-v" title="Virus Family">'+esc(r.family)+'</span>':'<span style="color:#bbb">—</span>')+'</td>'
   +'<td>'+(r.genus?esc(r.genus):'<span style="color:#bbb">—</span>')+'</td>'
   +'<td style="max-width:230px">'+vecMain+vecSub+'</td>'
   +'<td style="max-width:230px">'+tagList(r.hosts,'vtag vt-host',3)+'</td>'
   +'<td style="max-width:240px">'+tCell+'</td>'
   +'<td class="src-cell">'+srcBadges(r)+'</td>'
   +'<td><span class="toggle-link" id="t'+idx+'" onclick="toggleDetail('+idx+')">Detail</span></td>'
  +'</tr>';
  h+='<tr class="detail-row" id="d'+idx+'" style="display:none"><td colspan="9">'+detailHtml(r)+'</td></tr>';
 });
 document.getElementById('m-tbody').innerHTML=h||'<tr><td colspan=9 style="text-align:center;padding:40px;color:#999">No results</td></tr>';
 document.getElementById('m-pager').innerHTML=pager(mpage,pages,'goPage');
 var nLit=(MERGED||[]).filter(function(r){return srcTier(r)===6}).length;
 document.getElementById('m-count').innerHTML='<b>'+d.length.toLocaleString()+'</b> viruses'
  +(d.length!==(MERGED||[]).length?' (filtered from '+(MERGED||[]).length.toLocaleString()+')':'')
  +' &nbsp;·&nbsp; VH triplets '+fTriplets.toLocaleString()
  +' &nbsp;·&nbsp; LIT edges '+fLit.toLocaleString()
  +(nLit?' &nbsp;·&nbsp; LIT-only 沉底在最后一组（'+nLit.toLocaleString()+'，可用 Source 筛选 "Curated only" 隐藏）':'');
 renderEvLegend(MERGED);
 clearTimeout(_mChartTimer);_mChartTimer=setTimeout(function(){renderMasterCharts(d)},120);
}
function goPage(p){mpage=p;renderMaster();window.scrollTo(0,0)}

/* ── Detail 展开：按来源分块 ───────────────────────────────── */
function detailHtml(r){
 var h='';
 if(r.relationships&&r.relationships.length){
  h+='<div class="vdetail-block"><h4>VH · curated triplets ('+r.relationships.length+')</h4>';
  var show=r.relationships.slice(0,30);
  show.forEach(function(x){
   h+='&#128027; <b>'+esc(x.vector||'?')+'</b>'+(x.vector_order?' <span style="color:#999">('+esc(x.vector_order)+')</span>':'')
    +' &rarr; &#127807; '+esc(x.host||'?')
    +(x.transmission_mode?' <span class="vtag vt-trans">'+esc(x.transmission_mode)+'</span>':'')
    +' '+evBadges(x.evidence_statuses);
   var dois=(x.doi_insect_all||[]).concat(x.doi_transmission_all||[]);
   dois=dois.filter(function(v,i){return v&&dois.indexOf(v)===i});
   if(dois.length)h+=' <a class="doi-link" href="https://doi.org/'+encodeURIComponent(dois[0])+'" target="_blank">'+esc(dois[0])+'</a>'+(dois.length>1?' <span style="color:#999">+'+(dois.length-1)+'</span>':'');
   h+='<br>';
  });
  if(r.relationships.length>30)h+='<span style="color:#888">… remaining '+(r.relationships.length-30)+' triplets</span>';
  h+='</div>';
 }
 if(r.wur){
  h+='<div class="vdetail-block"><h4>WUR · literature scrape'+((r.wur.ref_count)?' ('+r.wur.ref_count+' refs)':'')+'</h4>';
  if(r.wur.vector_label)h+='<b>Vector category:</b> '+esc(r.wur.vector_label)+' &nbsp; ';
  if(r.transmission_routes&&r.transmission_routes.length)h+='<b>Routes:</b> '+r.transmission_routes.map(function(x){return '<span class="vtag vt-route">'+esc(x)+'</span>'}).join(' ')+' &nbsp; ';
  if(r.wur.transmission_notes)h+='<b>Notes:</b> '+esc(r.wur.transmission_notes)+'<br>';
  (r.wur.refs||[]).slice(0,8).forEach(function(rf){
   var t=rf.title||'';
   h+='<div class="qline">'+(rf.doi?'<a class="doi-link" href="'+esc(rf.doi)+'" target="_blank">'+esc(t)+'</a>':esc(t));
   if(rf.means)h+=' <span class="vtag vt-trans">'+esc(rf.means)+'</span>';
   if(rf.citation)h+=' <span class="src">'+esc(rf.citation)+'</span>';
   h+='</div>';
  });
  if((r.wur.refs||[]).length>8)h+='<span style="color:#888">… remaining '+(r.wur.refs.length-8)+' refs</span>';
  h+='</div>';
 }
 if(r.lit&&r.lit.edges&&r.lit.edges.length){
  h+='<div class="vdetail-block"><h4>LIT · AI literature edges ('+r.lit.n_edges+' edges · '+r.lit.n_papers+' papers)</h4>';
  var le=r.lit.edges.slice(0,40);
  le.forEach(function(e){
   var isVec=e.relation==='transmitted_by';
   h+='<div class="qline">'+(isVec?'&#128027;':'&#127807;')+' <b style="color:'+(isVec?'#c62828':'#2e7d32')+'">'+esc(e.target||'')+'</b>'
    +' <span style="color:#999;font-size:10px">'+esc(e.relation)+'</span>';
   if(e.evidence)h+='<div class="q">&ldquo;'+esc(e.evidence)+'&rdquo;</div>';
   var src=e.doi?'<a class="doi-link" href="https://doi.org/'+encodeURIComponent(e.doi)+'" target="_blank">'+esc(e.doi)+'</a>'
        :e.pmid?'<a class="doi-link" href="https://pubmed.ncbi.nlm.nih.gov/'+encodeURIComponent(e.pmid)+'/" target="_blank">PMID '+esc(e.pmid)+'</a>':'';
   if(src)h+='<div class="src">'+src+(e.year?' · '+esc(e.year):'')+(e.n_papers>1?' · '+e.n_papers+' papers':'')+'</div>';
   h+='</div>';
  });
  if(r.lit.edges.length>40)h+='<span style="color:#888">… remaining '+(r.lit.edges.length-40)+' edges（全量见 /vector/data/lit）</span>';
  h+='</div>';
 }
 if(!h)h='<span style="color:#999">该病毒卡没有可展开的来源明细（只有基础分类信息）。</span>';
 return h;
}

/* ── 图表（联动当前筛选）──────────────────────────────────── */
var _mChartTimer=null,_mChartsDrawn=false;
var PCFG={responsive:true,displayModeBar:false};
function toggleCharts(id){var g=document.getElementById('charts-'+id);var show=g.style.display==='none';g.style.display=show?'grid':'none';var b=document.querySelector('.chart-toggle[data-chart="'+id+'"]');if(b)b.innerHTML=b.innerHTML.replace(show?'▸':'▾',show?'▾':'▸');if(show)resizeMasterCharts();}
function resizeMasterCharts(){['ch-m-source','ch-m-vcat','ch-m-tmode','ch-m-heat'].forEach(function(id){var el=document.getElementById(id);if(el&&el.data)Plotly.Plots.resize(el)});}
function countBy(arr,keyFn){var o={};arr.forEach(function(r){var k=keyFn(r);if(k)o[k]=(o[k]||0)+1});return o}
function countMulti(arr,listFn){var o={};arr.forEach(function(r){(listFn(r)||[]).forEach(function(k){if(k)o[k]=(o[k]||0)+1})});return o}
function topN(o,n){return Object.keys(o).sort(function(a,b){return o[b]-o[a]}).slice(0,n)}
function barH(div,obj,title,color,n){
 var keys=topN(obj,n||20).reverse();
 Plotly.react(div,[{type:'bar',orientation:'h',y:keys,x:keys.map(function(k){return obj[k]}),marker:{color:color||'#2e86c1'},text:keys.map(function(k){return obj[k]}),textposition:'auto',textfont:{size:10}}],{margin:{l:8,r:14,t:30,b:24},title:{text:title,font:{size:12},x:0},yaxis:{automargin:true,tickfont:{size:10}},xaxis:{tickfont:{size:9}},font:{size:11}},PCFG);
}
function donut(div,obj,title){
 var keys=Object.keys(obj);
 Plotly.react(div,[{type:'pie',hole:.5,labels:keys,values:keys.map(function(k){return obj[k]}),textinfo:'label+value',textfont:{size:10},marker:{colors:['#00695c','#6a1b9a','#c62828','#1565c0','#e65100','#4527a0','#0277bd']}}],{margin:{l:8,r:8,t:30,b:8},title:{text:title,font:{size:12},x:0},showlegend:false,font:{size:10}},PCFG);
}
function srcBucket(r){
 var s=r.sources||[],vh=s.indexOf('VH')>=0,wu=s.indexOf('WUR')>=0,li=s.indexOf('LIT')>=0;
 return [vh?'VH':null,wu?'WUR':null,li?'LIT':null].filter(Boolean).join('+');
}
function renderMasterCharts(d){
 if(!d||!d.length)d=masterFilter();
 /* ① 来源组合占比 */
 var buckets={};d.forEach(function(r){var k=srcBucket(r)||'—';buckets[k]=(buckets[k]||0)+1});
 donut('ch-m-source',buckets,'Source组合（'+d.length+' viruses）');
 /* ② 媒介类别（WUR vector_categories + VH vector_orders）*/
 barH('ch-m-vcat',countMulti(d,function(r){return (r.vector_categories||[]).concat(r.vector_orders||[])}),'Vectors 媒介类别（WUR类别 + VH目, 多值）','#0277bd',15);
 /* ③ 传播方式（VH 机制 + WUR 途径）*/
 barH('ch-m-tmode',countMulti(d,function(r){return (r.transmission_categories||[]).concat(r.transmission_routes||[])}),'Transmission 传播方式（VH机制 + WUR途径, 多值）','#2e7d32',15);
 /* ④ 媒介类别 × 传播方式热力 */
 var cats={},modes={},cell={};
 d.forEach(function(r){
  var vc=(r.vector_categories||[]).concat(r.vector_orders||[]).slice(0,3);
  var tc=(r.transmission_categories||[]).concat(r.transmission_routes||[]);
  vc.forEach(function(c){cats[c]=(cats[c]||0)+1});
  vc.forEach(function(c){tc.forEach(function(m){modes[m]=1;cell[c+'\u0001'+m]=(cell[c+'\u0001'+m]||0)+1})});
 });
 var X=topN(cats,12),Y=Object.keys(modes);
 var z=Y.map(function(m){return X.map(function(c){return cell[c+'\u0001'+m]||0})});
 Plotly.react('ch-m-heat',[{type:'heatmap',x:X,y:Y,z:z,colorscale:'Blues',hoverongaps:false,showscale:true}],{margin:{l:10,r:10,t:26,b:90},title:{text:'媒介 × 传播方式（virus 卡数）',font:{size:12},x:0},xaxis:{automargin:true,tickangle:-40,tickfont:{size:9}},yaxis:{automargin:true,tickfont:{size:9}}},PCFG);
}

/* ── 分面选项填充 ─────────────────────────────────────────── */
function populateFacets(){
 var fams={},vcats={},vorders={},tcats={},routes={},evs={};
 (MERGED||[]).forEach(function(v){
  if(v.family)fams[v.family]=(fams[v.family]||0)+1;
  (v.vector_categories||[]).forEach(function(x){vcats[x]=(vcats[x]||0)+1});
  (v.vector_orders||[]).forEach(function(x){vorders[x]=(vorders[x]||0)+1});
  (v.transmission_categories||[]).forEach(function(x){tcats[x]=(tcats[x]||0)+1});
  (v.transmission_routes||[]).forEach(function(x){routes[x]=(routes[x]||0)+1});
  (v.relationships||[]).forEach(function(rel){(rel.evidence_statuses||[]).forEach(function(s){s=(s||'').trim()||'legacy_unverified';evs[s]=(evs[s]||0)+1})});
 });
 function fill(id,obj){
  var sel=document.getElementById(id);
  Object.keys(obj).sort(function(a,b){return obj[b]-obj[a]}).forEach(function(k){
   var o=document.createElement('option');
   o.value=k;o.textContent=k+' ('+obj[k]+')';
   sel.appendChild(o);
  });
 }
 fill('fam',fams);
 /* 媒介(vecf)与传播方式(tmodef)各自独立下拉；optgroup 区分口径来源 */
 function fillGrouped(id,groups){
  var sel=document.getElementById(id);
  Object.keys(groups).forEach(function(g){
   var obj=groups[g];
   if(!Object.keys(obj).length)return;
   var og=document.createElement('optgroup');og.label=g;
   Object.keys(obj).sort(function(a,b){return obj[b]-obj[a]}).forEach(function(k){
    var o=document.createElement('option');o.value=k;o.textContent=k+' ('+obj[k]+')';og.appendChild(o);
   });
   sel.appendChild(og);
  });
 }
 fillGrouped('vecf',{'WUR VectorCategory':vcats,'VH VectorOrder':vorders});
 fillGrouped('tmodef',{'VH Mechanism':tcats,'WUR Route':routes});
 var evsel=document.getElementById('evf');
 EV_ORDER.filter(function(s){return evs[s]}).forEach(function(s){
  var o=document.createElement('option');o.value=s;o.textContent=(EV_LABEL[s]||s)+' ('+evs[s]+')';evsel.appendChild(o);
 });
}
function ensureMaster(){
 if(_dataLoaded.merged&&_dataLoaded.nmap){drawMaster();return}
 loadingRow('m-tbody',9);
 ensureThen(['merged','nmap'],function(){drawMaster()},function(){errorRow('m-tbody',9,'merged','retryMaster()')});
}
function drawMaster(){
 if(!_facetsDone){populateFacets();_facetsDone=true}
 renderMaster();
}
var _facetsDone=false;
function retryMaster(){resetData(['merged','nmap']);ensureMaster()}

/* ── boot ─────────────────────────────────────────────────── */
(function init(){
 // 深链 ?q=&virus=&host=：预填主表检索框（/relations/#vector 外壳经 iframe 透传）
 try{
  var _qs=new URLSearchParams(location.search);
  var _pre=[_qs.get('q'),_qs.get('virus'),_qs.get('host')].filter(Boolean).map(function(s){return s.trim();}).filter(Boolean);
  if(_pre.length)document.getElementById('q').value=_pre.join(' ');
 }catch(e){}
 loadSummary().catch(function(e){console.warn('[vector] summary load failed:',e)});
 ensureMaster();
 var _rz=null;
 window.addEventListener('resize',function(){clearTimeout(_rz);_rz=setTimeout(function(){
  if(document.getElementById('charts-m').style.display!=='none')resizeMasterCharts();
 },200)});
})();
 
;
PVDB_i18n.init({navSelector:'nav'});
;

/* 2026-10-13: 本页已并入 /relations/#vector（外壳内嵌时不受影响）。
   直接在顶层窗口打开时自动并入；?full=1 保留本页独立全屏视图。 */
(function(){try{if(window.top===window.self&&!/[?&]full=1/.test(location.search))location.replace('/relations/#vector');}catch(e){}})();

if(window.VirusSearch){VirusSearch.load().then(function(){
  try{ if((document.getElementById('q')||{}).value)renderMaster(); }catch(e){}
});}
