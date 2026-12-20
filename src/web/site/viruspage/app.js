(function(){
'use strict';
var BASE = '/data/virus_pages/';
var MODULE = String(window.VIRUSPAGE_MODULE || document.documentElement.getAttribute('data-module') || 'overview').toLowerCase();
var INDEX=null, ALIASES=null, META=null, CURRENT=null, LANDING=null;
var LITFIG_SLUGS={'tobamovirus-fructirugosum':1,'emaravirus-tritici':1,'begomovirus-cucurbitae':1,'crinivirus-tomatichlorosis':1,'emaravirus-cajani':1,'potyvirus-glycitessellati':1};
var searchTimer=null, searchActive=-1;

/* 2026-12-06: 双语内容按当前语言只显示一种（与 i18n.js 同步） */
function L(en,zh){
  var l='zh';
  try{ if(window.PVDB_i18n&&typeof window.PVDB_i18n.lang==='function') l=window.PVDB_i18n.lang(); }catch(e){}
  return (l==='zh'&&zh)?zh:en;
}
function biSplit(s){
  s=String(s==null?'':s);
  var m=s.match(/^([\s\S]*?\.)\s+([一-鿿][\s\S]*)$/);
  if(m) return {en:m[1].trim(),zh:m[2].trim()};
  var i=s.search(/[一-鿿]/);
  if(i>0) return {en:s.slice(0,i).trim(),zh:s.slice(i).trim()};
  return {en:s,zh:s};
}
/* "叶 leaf" / "黄化 yellowing" / "脉带" → single-language label */
function biPick(s){
  s=String(s==null?'':s).trim();
  if(!s || !/[一-鿿]/.test(s)) return s;
  var i=-1;
  for(var k=0;k<s.length;k++){ if(/[A-Za-z]/.test(s[k])){ i=k; break; } }
  if(i>0){
    var zh=s.slice(0,i).replace(/[\s(（\/·、-]+$/,'').trim();
    var en=s.slice(i).trim();
    if(zh&&en) return L(en,zh);
  }
  var map={'脉带':'vein banding','番茄':'tomato','黄瓜':'cucumber','辣椒':'pepper','烟草':'tobacco','棉花':'cotton'};
  return L(map[s]||s,s);
}

function esc(s){
  return String(s==null?'':s).replace(/[&<>"']/g,function(c){
    return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];
  });
}
function norm(s){
  return String(s==null?'':s).normalize('NFKC').toLowerCase()
    .replace(/[\u2013\u2014\u2212]/g,'-').replace(/\s+/g,' ').trim();
}
function searchNorm(s){
  // 卷叶 and 曲叶 are used interchangeably for begomovirus leaf-curl names.
  // Compare the normalised form but never rewrite displayed text.
  return norm(s).replace(/\u5377\u53f6/g,'\u66f2\u53f6');
}
function slugify(s){
  return norm(s).replace(/[^a-z0-9]+/g,'-').replace(/^-+|-+$/g,'') || 'virus';
}
function safeUrl(u){
  u=String(u==null?'':u).trim();
  if(/^https?:\/\//i.test(u) || u.charAt(0)==='/' || /^[?#]/.test(u)) return u;
  return '';
}
function link(url, text, cls, title){
  var u=safeUrl(url);
  var t=text==null?esc(u):text;
  if(!u) return t;
  var ext=/^https?:\/\//i.test(u);
  return '<a href="'+esc(u)+'"'+(ext?' target="_blank" rel="noopener"':'')+(cls?' class="'+esc(cls)+'"':'')+(title?' title="'+esc(title)+'"':'')+'>'+t+'</a>';
}
function fmt(n){
  n=Number(n||0);
  if(!isFinite(n)) return '0';
  return n.toLocaleString('en-US');
}
function dash(v){ return (v===0||v===''||v==null)?'—':esc(v); }
function clip(s,n){
  s=String(s==null?'':s);
  return s.length>n ? s.slice(0,n-1)+'…' : s;
}
function prose(s){
  var t=String(s==null?'':s).replace(/\r\n?/g,'\n');
  // Scrape artifacts: hard-wrapped lines and blank lines inside sentences.
  // Join within blocks; across blank lines only start a new paragraph when
  // the previous fragment ends a sentence and the next starts with a capital.
  var blocks=t.split(/\n{2,}/);
  var paras=[],buf='';
  blocks.forEach(function(bk){
    bk=bk.replace(/\n/g,' ').replace(/[ \t]{2,}/g,' ').trim();
    if(!bk) return;
    if(buf && /[.!?:;\"”)]$/.test(buf) && /^[A-Z]/.test(bk)){
      paras.push(buf);buf=bk;
    }else{
      buf=buf?buf+' '+bk:bk;
    }
  });
  if(buf) paras.push(buf);
  return esc(paras.join('\n\n')).replace(/\*([^*\n]{1,90})\*/g,'<i>$1</i>');
}
function chip(text,cls){
  if(text==null||text==='') return '';
  return '<span class="chip '+(cls||'')+'">'+esc(text)+'</span>';
}
function chipList(items,cls,max){
  items=items||[];
  var out=items.slice(0,max||items.length).map(function(x){return chip(x,cls);}).join('');
  if(max && items.length>max) out+=chip('+'+(items.length-max),'ghost');
  return '<div class="chips">'+out+'</div>';
}
var TABLE_DATA={};
function tableCaption(id,opts){
  if(opts&&opts.caption) return String(opts.caption);
  return String(id).replace(/[-_]table$/i,'').replace(/[-_]+/g,' ');
}
function table(id, cols, rows, opts){
  opts=opts||{};
  if(!rows||!rows.length) return '';
  var cells=rows.map(function(r,i){
    return cols.map(function(c){
      var v;
      try{ v=c.fmt?c.fmt(r,c,i):r[c.k]; }catch(e){ v=''; }
      return v;
    });
  });
  /* Drop columns that are empty for every row (common in sparse records). */
  var keep=cols.map(function(c,j){
    return cells.some(function(row){var v=row[j];return !(v==null||v===''||v==='—');});
  });
  if(keep.length&&!keep.some(Boolean)) keep[0]=true;
  cols=cols.filter(function(c,j){return keep[j];});
  cells=cells.map(function(row){return row.filter(function(v,j){return keep[j];});});
  TABLE_DATA[id]={cols:cols,rows:rows,opts:opts};
  var head=cols.map(function(c){
    return '<th scope="col"'+(c.w?' style="width:'+esc(c.w)+'"':'')+'>'+esc(L(c.en||c.zh||'', c.zh||c.en||''))+'</th>';
  }).join('');
  var body=cells.map(function(vals){
    return '<tr>'+vals.map(function(v,j){
      var c=cols[j];
      var empty=(v==null||v===''||v==='—');
      return '<td class="'+(c.cls||'')+(empty?' td-empty':'')+'"'+(c.en?' data-label="'+esc(c.en)+'"':'')+'><div class="tdv">'+(empty?'<span class="muted">—</span>':v)+'</div></td>';
    }).join('')+'</tr>';
  }).join('');
  var fit=rows.length<=20, idSafe=esc(id);
  var box='<div id="'+idSafe+'" class="table-wrap'+(fit?' table-fit':'')+'" tabindex="0" role="region" aria-label="'+esc(L('Scrollable table: ','可滚动表格：')+tableCaption(id,opts))+'"'+((opts.max&&!fit)?' style="max-height:'+opts.max+'px"':'')+
    '><table><caption class="sr-only">'+esc(tableCaption(id,opts))+'</caption><thead><tr>'+head+'</tr></thead><tbody>'+body+'</tbody></table></div>';
  var tools='';
  if(opts.filter!==false){
    tools+='<div class="tbl-tools"><input type="search" placeholder="'+esc(L('Filter rows…','筛选行…'))+'" '+
      'oninput="filterTable(\''+esc(id)+'\',this.value)" aria-label="'+esc(L('Filter rows: ','筛选行：')+tableCaption(id,opts))+'"></div>';
  }
  if(opts.export) tools+=exportBar(opts.export,id);
  return tools+box;
}
function filterTable(id,q){
  var box=document.getElementById(id);
  if(!box) return;
  var n=String(q||'').toLowerCase().trim();
  var rows=box.querySelectorAll('tbody tr');
  var shown=0;
  for(var i=0;i<rows.length;i++){
    var on=!n||rows[i].textContent.toLowerCase().indexOf(n)>=0;
    rows[i].style.display=on?'':'none';
    if(on) shown++;
  }
  announce(shown+' of '+rows.length+' rows shown in '+id);
}

/* ── table exports (CSV/TSV/copy) ────────────────────────────────────── */
var EXPORT_COLS={
  'host-table':[
    {label:'Host',k:'host'},{label:'Family',k:'family'},{label:'Order',k:'order'},
    {label:'Crop category',k:'category'},{label:'Records',k:'records'},
    {label:'Source',get:function(r){return (r.sources||[]).join('; ');}}
  ],
  'host-genus-table':[
    {label:'Host genus',k:'genus'},{label:'Records',k:'records'},
    {label:'Host species',get:function(r){return (r.species||[]).map(function(s){return s.name;}).join('; ');}}
  ],
  'compound-table':[
    {label:'Name',k:'name'},{label:'Preferred name',k:'pref_name'},{label:'Formula',k:'formula'},
    {label:'Molecular weight',k:'mw'},{label:'SMILES',k:'smiles'},
    {label:'PubChem CID',k:'pubchem_cid'},{label:'ChEMBL ID',k:'chembl_id'},
    {label:'Evidence',get:function(r){var e=(r.evidence||[])[0]||{};return e.evidence||'';}},
    {label:'Evidence DOI',get:function(r){var e=(r.evidence||[])[0]||{};return e.doi||'';}}
  ],
  'resist-claim-table':[
    {label:'Host Latin',k:'host_latin'},{label:'Host common',k:'host_common'},
    {label:'Claim type',k:'claim_type'},{label:'Evidence status',k:'evidence_status'},
    {label:'Sentence',k:'sentence'},{label:'DOI',k:'doi'},{label:'PMID',k:'pmid'}
  ],
  'var-table':[
    {label:'Position',k:'p'},{label:'Reference',k:'r'},{label:'A',k:'a'},{label:'T',k:'t'},
    {label:'G',k:'g'},{label:'C',k:'c'},{label:'Polymorphism rate',k:'rate'}
  ],
  'cds-table':[
    {label:'Accession',k:'accession'},{label:'Segment',k:'segment'},{label:'Product',k:'product'},
    {label:'Start',k:'start'},{label:'End',k:'end'},{label:'Strand',k:'strand'},
    {label:'Protein ID',k:'protein_id'},
    {label:'NT length',get:function(r){return r.nt?r.nt.length:'';}},
    {label:'PEP length',get:function(r){return r.aa?r.aa.length:'';}}
  ],
  'seq-table':[
    {label:'Accession',k:'accession'},{label:'Length',k:'length'},{label:'Segment',k:'segment'},
    {label:'Completeness',k:'completeness'},{label:'Reference',get:function(r){return r.reference_sequence?1:0;}},
    {label:'Host',k:'host'},{label:'Country',k:'country'},{label:'Year',k:'year'},
    {label:'Title',k:'title'},{label:'Status',k:'status'}
  ],
  'primer-full-table':[
    {label:'ID',k:'id'},{label:'Type',k:'type'},{label:'Segment',k:'segment'},
    {label:'Forward',k:'forward'},{label:'Reverse',k:'reverse'},{label:'Probe',k:'probe'},
    {label:'Forward Tm',k:'fwd_tm'},{label:'Reverse Tm',k:'rev_tm'},{label:'Probe Tm',k:'probe_tm'},
    {label:'Product bp',k:'product'},{label:'Degeneracy',k:'degeneracy'},{label:'Penalty',k:'penalty'}
  ],
  'lamp-table':[
    {label:'Rank',k:'rank'},{label:'Score',k:'score'},{label:'Accession',k:'accession'},
    {label:'Product bp',k:'product_bp'},{label:'Coverage mean',k:'cov_mean'},{label:'Coverage min',k:'cov_min'},
    {label:'Cross %',k:'max_cross_pct'},{label:'F3',k:'f3'},{label:'B3',k:'b3'},{label:'FIP',k:'fip'},
    {label:'BIP',k:'bip'},{label:'LF',k:'lf'},{label:'LB',k:'lb'},
    {label:'F3 Tm',k:'f3_tm'},{label:'B3 Tm',k:'b3_tm'},{label:'FIP Tm',k:'fip_tm'},{label:'BIP Tm',k:'bip_tm'}
  ]
};
function exportBar(btns,tableId){
  if(!btns||!btns.length) return '';
  return '<div class="export-bar">'+btns.map(function(b){
    if(!b) return '';
    var kind=b.kind||'csv';
    var tid=b.table||tableId||'';
    if(kind==='copyall'){
      return '<button type="button" class="btn export-btn" data-export="copyall" data-table="'+esc(tid)+'">'+esc(b.label||'Copy all sequences')+'</button>';
    }
    return '<button type="button" class="btn export-btn" data-export="'+esc(kind)+'" data-table="'+esc(tid)+'" data-filename="'+esc(b.filename||pvdbFileName(tid,kind==='tsv'?'tsv':'csv'))+'">'+esc(b.label||(kind==='tsv'?'Download TSV':'Download CSV'))+'</button>';
  }).join('')+'</div>';
}
function tableRowsFor(id){
  if(PAGED[id]) return PAGED[id].rows||[];
  if(TABLE_DATA[id]) return TABLE_DATA[id].rows||[];
  return [];
}
function exportCell(v,sep){
  v=String(v==null?'':v).replace(/\s+/g,' ').trim();
  if(/^[=+\-@]/.test(v)) v="'"+v;
  if(v.indexOf('"')>=0||v.indexOf(sep)>=0||v.indexOf('\n')>=0){
    v='"'+v.replace(/"/g,'""')+'"';
  }
  return v;
}
function downloadTableDelimited(id,filename,cols,sep,mime){
  if(!cols){
    announce('No export columns defined for '+id);
    return false;
  }
  var rows=tableRowsFor(id);
  if(!rows.length){
    announce('No rows to export for '+id);
    return false;
  }
  var lines=[cols.map(function(c){return exportCell(c.label||c.en||c.k,sep);}).join(sep)];
  rows.forEach(function(r){
    lines.push(cols.map(function(c){
      var v=c.get?c.get(r):r[c.k];
      if(Array.isArray(v)) v=v.join('; ');
      return exportCell(stripTags(v),sep);
    }).join(sep));
  });
  downloadText('\ufeff'+lines.join('\r\n')+'\r\n',filename,mime);
  announce('Downloaded '+filename+' ('+rows.length+' rows)');
  return true;
}
function downloadTableCSV(id,filename,cols){
  return downloadTableDelimited(id,filename||pvdbFileName(id,'csv'),cols||EXPORT_COLS[id],',','text/csv;charset=utf-8');
}
function downloadTableTSV(id,filename,cols){
  return downloadTableDelimited(id,filename||pvdbFileName(id,'tsv'),cols||EXPORT_COLS[id],'\t','text/tab-separated-values;charset=utf-8');
}
function copyAllSequences(id){
  var rows=tableRowsFor(id),out=[];
  rows.forEach(function(r){
    var label=r.id||r.accession||r.rank||'row';
    ['forward','reverse','probe','f3','b3','fip','bip','lf','lb'].forEach(function(f){
      if(r[f]) out.push('>'+label+'_'+f+'\n'+r[f]);
    });
  });
  if(!out.length){announce('No sequences to copy for '+id);return;}
  copyText(out.join('\n')+'\n',function(ok){
    announce(ok?'Copied '+out.length+' sequences from '+id:'Copy failed for '+id);
  });
}
function chartDownload(id,format){
  var el=document.getElementById(id);
  if(!el||!window.Plotly||!window.Plotly.downloadImage) return;
  var base=pvdbSlugFile()+'_'+id;
  try{
    window.Plotly.downloadImage(el,{format:format,filename:base,width:1200,height:Math.max(520,Math.round(el.getBoundingClientRect().height)||520)});
    announce('Exporting '+String(format).toUpperCase()+' '+base);
  }catch(e){announce('Figure export failed');}
}
document.addEventListener('click',function(e){
  var t=e.target;
  var exp=t.closest?t.closest('[data-export]'):null;
  if(exp){
    e.preventDefault();
    var kind=exp.getAttribute('data-export');
    var id=exp.getAttribute('data-table');
    var fn=exp.getAttribute('data-filename');
    if(kind==='csv') downloadTableCSV(id,fn);
    else if(kind==='tsv') downloadTableTSV(id,fn);
    else if(kind==='copyall') copyAllSequences(id);
    return;
  }
  var cp=t.closest?t.closest('[data-copy-table]'):null;
  if(cp){
    e.preventDefault();
    var tid=cp.getAttribute('data-copy-table');
    var ri=Number(cp.getAttribute('data-copy-row'));
    var field=cp.getAttribute('data-copy-field');
    var st=PAGED[tid]||TABLE_DATA[tid];
    var row=st&&st.rows?st.rows[ri]:null;
    var seq=row?row[field]:'';
    if(seq){
      copyText(seq,function(ok){announce(ok?'Copied '+field+' sequence for '+(row.id||('row '+(ri+1))):'Copy failed');});
    }
    return;
  }
  var ce=t.closest?t.closest('[data-chart-export]'):null;
  if(ce){
    e.preventDefault();
    chartDownload(ce.getAttribute('data-chart-id'),ce.getAttribute('data-chart-export'));
  }
});
document.addEventListener('click',function(e){
  var cp=e.target.closest?e.target.closest('[data-copy-target]'):null;
  if(cp){
    e.preventDefault();
    var target=document.getElementById(cp.getAttribute('data-copy-target'));
    var status=document.getElementById('cite-status');
    if(target){
      copyText(target.textContent,function(ok){
        if(status) status.textContent=ok?L('Copied ✓','已复制'):L('Copy failed','复制失败');
        announce(ok?'Citation copied':'Citation copy failed');
      });
    }
    return;
  }
  var all=e.target.closest?e.target.closest('[data-copy-all]'):null;
  if(all){
    e.preventDefault();
    var modal=all.closest('.pv-modal');
    var pres=modal?modal.querySelectorAll('pre') : [];
    var chunks=[];
    for(var i=0;i<pres.length;i++) chunks.push(pres[i].textContent);
    var statusEl=document.getElementById('cite-status');
    copyText(chunks.join('\n\n'),function(ok){
      if(statusEl) statusEl.textContent=ok?L('All formats copied ✓','已复制全部'):L('Copy failed','复制失败');
      announce(ok?'All citation formats copied':'Citation copy failed');
    });
  }
});
function kv(enK,zhK,enV,zhV){
  return '<div class="kv"><div class="k">'+L(enK,zhK)+'</div><div class="v">'+L(enV,zhV)+'</div></div>';
}
function sec(id,en,zh,body,count,note){
  if(!body) return null;
  return {
    id:id,en:en,zh:zh,
    html:'<section class="sec" id="'+id+'">'+
      '<div class="sec-h"><div><h2 data-sec-en="'+esc(en)+'" data-sec-zh="'+esc(zh)+'">'+esc(L(en,zh))+'</h2></div>'+
      '<div class="right">'+((count&&count!=='0'&&count!==0)?'<span class="count-pill">'+esc(count)+'</span>':'')+'</div></div>'+
      body+(note?'<p class="note">'+note+'</p>':'')+'</section>'
  };
}
function applySecLang(l){
  var els=document.querySelectorAll('h2[data-sec-en]');
  for(var i=0;i<els.length;i++){
    var t=(l==='zh')?els[i].getAttribute('data-sec-zh'):els[i].getAttribute('data-sec-en');
    if(t) els[i].textContent=t;
  }
}
document.addEventListener('pvdb:langchange',function(e){
  var l=e.detail&&e.detail.lang;
  applySecLang(l);
  /* 重新渲染当前视图，让脚本生成的单语文案同步切换 */
  try{
    if(CURRENT){ renderBundle(CURRENT); }
    else{
      var land=document.getElementById('landing');
      if(land&&!land.hidden&&(LANDING||INDEX)){
        var q=document.getElementById('landing-q');
        var typed=q?q.value:'';
        showLanding();
        document.getElementById('landing-q').value=typed;
      }
    }
  }catch(err){}
});
function kvRows(pairs){
  return '<div class="kvgrid">'+pairs.filter(function(p){return p && p[1]!==undefined && p[1]!==null && p[1]!=='';}).map(function(p){
    return '<div class="kv"><div class="k">'+esc(L(p[0].split(' / ')[0],p[0].split(' / ')[1]||p[0]))+'</div><div class="v">'+(p[2]?p[1]:esc(p[1]))+'</div></div>';
  }).join('')+'</div>';
}
function mini(label,value){
  return '<div class="mini"><b>'+esc(value)+'</b><span>'+esc(label)+'</span></div>';
}
function truncNote(shown,total){
  shown=Number(shown)||0; total=Number(total)||0;
  if(!total||shown>=total) return '';
  return '<p class="note">Showing '+fmt(shown)+' of '+fmt(total)+' records; open the source module for the full list.</p>';
}
function fetchJSON(url){
  return fetch(url,{cache:'no-cache'}).then(function(r){
    if(!r.ok) throw new Error(url+' → HTTP '+r.status);
    return r.json();
  });
}
/* Start the profile JSON before index.json/alias resolution finishes. */
var PREFETCH={};
function prefetchProfile(slug){
  if(!slug) return Promise.resolve(null);
  if(PREFETCH[slug]) return PREFETCH[slug];
  PREFETCH[slug]=fetchJSON(BASE+encodeURIComponent(slug)+'.json').catch(function(){return null;});
  return PREFETCH[slug];
}
/* Lite index first (array rows, no counts) for fast profile resolution and
   suggestions; the full index arrives later for Related Viruses + landing. */
var INDEX_FULL=false, FULL_INDEX_PROMISE=null;
function adaptLiteIndex(doc){
  if(!doc||!doc.entities||!doc.entities.length) return null;
  var f=doc.fields||['s','n','i','z','f','a'], rows=doc.entities;
  var entities=rows.map(function(row){
    var e={};
    if(Object.prototype.toString.call(row)==='[object Array]'){
      for(var i=0;i<f.length;i++) e[f[i]]=row[i];
    } else {
      e=row;
    }
    if(!e.i) e.i=e.n||'';
    if(!e.z) e.z='';
    if(!e.a) e.a=[];
    return e;
  });
  return {schema:doc.schema,generated:doc.generated,count:doc.count||entities.length,entities:entities};
}
function loadFullIndex(){
  if(FULL_INDEX_PROMISE) return FULL_INDEX_PROMISE;
  FULL_INDEX_PROMISE=fetchJSON(BASE+'index.json').then(function(idx){
    INDEX=idx; INDEX_FULL=true;
    refreshRelated();
    return idx;
  }).catch(function(err){
    FULL_INDEX_PROMISE=null;
    var el=document.getElementById('related-body');
    if(el){ el.classList.remove('omics-loading'); el.innerHTML='<p class="note">Related viruses could not be loaded.</p>'; }
    throw err;
  });
  return FULL_INDEX_PROMISE;
}
var LITE_INDEX_PROMISE=null;
function loadLiteIndex(){
  if(!LITE_INDEX_PROMISE) LITE_INDEX_PROMISE=fetchJSON(BASE+'index_lite.json').then(adaptLiteIndex).catch(function(){return null;});
  return LITE_INDEX_PROMISE;
}
function loadSearchIndex(){
  return loadLiteIndex().then(function(lite){
    if(lite) INDEX=lite;
    return lite;
  });
}
function debounce(fn,ms){
  return function(){var a=arguments,self=this;clearTimeout(searchTimer);searchTimer=setTimeout(function(){fn.apply(self,a);},ms);};
}

/* ── shared UI utilities (a11y, exports, dates) ──────────────────────── */
function ensureLive(){
  var el=document.getElementById('pvdb-status');
  if(!el){
    el=document.createElement('div');
    el.id='pvdb-status';el.className='sr-only';
    el.setAttribute('role','status');el.setAttribute('aria-live','polite');el.setAttribute('aria-atomic','true');
    document.body.appendChild(el);
  }
  return el;
}
function announce(msg){
  var el=ensureLive();
  el.textContent='';
  setTimeout(function(){el.textContent=String(msg||'');},30);
}
function copyText(text,done){
  function finish(ok){ if(done) done(!!ok); }
  function fallback(){
    var ta=document.createElement('textarea');
    ta.value=String(text==null?'':text);
    ta.style.position='fixed';ta.style.opacity='0';ta.style.pointerEvents='none';
    document.body.appendChild(ta);ta.select();
    var ok=false;
    try{ok=document.execCommand('copy');}catch(e){}
    document.body.removeChild(ta);finish(ok);
  }
  if(navigator.clipboard&&navigator.clipboard.writeText){
    navigator.clipboard.writeText(String(text==null?'':text)).then(function(){finish(true);},fallback);
  }else fallback();
}
function downloadText(text,filename,mime){
  var blob=new Blob([text],{type:mime||'text/plain;charset=utf-8'});
  var a=document.createElement('a');
  a.href=URL.createObjectURL(blob);
  a.download=filename;
  document.body.appendChild(a);a.click();
  setTimeout(function(){URL.revokeObjectURL(a.href);a.remove();},600);
}
function isoToday(){
  var d=new Date();
  function p(n){return (n<10?'0':'')+n;}
  return d.getFullYear()+'-'+p(d.getMonth()+1)+'-'+p(d.getDate());
}
function buildDateISO(){
  var raw=(META&&META.generated)||(CURRENT&&CURRENT.provenance&&CURRENT.provenance.built)||'';
  var s=String(raw||'').slice(0,10);
  return /^\d{4}-\d{2}-\d{2}$/.test(s)?s:'';
}
function accessDateLong(){
  try{return new Date().toLocaleDateString(undefined,{year:'numeric',month:'long',day:'numeric'});}
  catch(e){return isoToday();}
}
function pvdbSlugFile(){
  var s=(CURRENT&&CURRENT.slug)||'virus';
  return String(s).replace(/[^A-Za-z0-9._-]+/g,'_');
}
function pvdbFileName(section,ext){
  return pvdbSlugFile()+'_'+String(section||'export').replace(/[^A-Za-z0-9._-]+/g,'_')+'.'+ext;
}
function stripTags(html){
  html=String(html==null?'':html);
  if(html.indexOf('<')<0) return html;
  var d=document.createElement('div');
  d.innerHTML=html.replace(/<br\s*\/?>/gi,' ');
  return d.textContent||d.innerText||'';
}

/* ── search / routing ────────────────────────────────────────────────── */
function entityRichness(e){
  if(e&&typeof e.r==="number") return e.r;
  var c=(e&&e.c)||{};
  return Object.keys(c).reduce(function(a,k){return a+(Number(c[k])||0);},0);
}
function byRichness(a,b){ return entityRichness(b)-entityRichness(a); }
function exactEntities(q){
  if(!q||!INDEX) return [];
  var n=searchNorm(q), s=slugify(q);
  var e=INDEX.entities, out=[], seen={};
  function add(x){ if(x&&!seen[x.s]){seen[x.s]=1;out.push(x);} }
  for(var i=0;i<e.length;i++) if(e[i].s===q||e[i].s===s) add(e[i]);
  for(var j=0;j<e.length;j++){
    var x=e[j];
    if(searchNorm(x.n)===n||searchNorm(x.i)===n||(x.z&&searchNorm(x.z)===n)) add(x);
    else if(x.a&&x.a.some(function(a){return searchNorm(a)===n;})) add(x);
  }
  return out;
}
function exactEntity(q){
  var hits=exactEntities(q);
  return hits.length===1?hits[0]:null;
}
function fuzzyEntities(q,limit){
  if(!q||!INDEX) return [];
  var n=searchNorm(q);
  var out=INDEX.entities.filter(function(e){
    return searchNorm(e.n).indexOf(n)>=0||searchNorm(e.i).indexOf(n)>=0||
      (e.z&&searchNorm(e.z).indexOf(n)>=0)||
      (e.a&&e.a.some(function(a){return searchNorm(a).indexOf(n)>=0;}));
  });
  out.sort(function(a,b){
    var an=searchNorm(a.n),bn=searchNorm(b.n);
    var aa=a.a&&a.a.some(function(x){return searchNorm(x)===n;})?0:1;
    var ba=b.a&&b.a.some(function(x){return searchNorm(x)===n;})?0:1;
    var ap=an.indexOf(n)===0?0:1,bp=bn.indexOf(n)===0?0:1;
    return aa-ba || ap-bp || an.length-bn.length;
  });
  return out.slice(0,limit||20);
}
function levenshtein(a,b){
  a=String(a==null?'':a);b=String(b==null?'':b);
  var m=a.length,n=b.length;
  if(!m) return n;
  if(!n) return m;
  var prev=[],cur=[],i,j;
  for(j=0;j<=n;j++) prev[j]=j;
  for(i=1;i<=m;i++){
    cur[0]=i;
    for(j=1;j<=n;j++){
      cur[j]=Math.min(prev[j]+1,cur[j-1]+1,prev[j-1]+(a.charAt(i-1)===b.charAt(j-1)?0:1));
    }
    var t=prev;prev=cur;cur=t;
  }
  return prev[n];
}
function suggestEntities(q,limit){
  if(!q||!INDEX) return [];
  var base=searchNorm(q);
  if(base.length<2) return [];
  var out=[];
  INDEX.entities.forEach(function(e){
    var best=99;
    [e.n,e.i].concat(e.a||[]).forEach(function(t){
      var v=searchNorm(t);
      if(!v) return;
      if(v.indexOf(base)===0||base.indexOf(v)===0){ best=0; return; }
      var d=levenshtein(base,v);
      if(d<best) best=d;
    });
    var zh=searchNorm(e.z||'');
    if(zh&&(zh.indexOf(base)===0||base.indexOf(zh)===0)) best=0;
    if(best<=2) out.push({e:e,d:best});
  });
  out.sort(function(x,y){return x.d-y.d||byRichness(x.e,y.e);});
  return out.slice(0,limit||5).map(function(x){return x.e;});
}
function resolveQuery(q){
  if(!INDEX) return Promise.resolve(null);
  var hits=exactEntities(q);
  if(hits.length===1) return Promise.resolve(hits[0]);
  if(hits.length>1) return Promise.resolve(null);
  return fetchJSON(BASE+'aliases.json').then(function(doc){
    ALIASES=doc;
    var al=doc.aliases||{};
    var slug=al[searchNorm(q)]||al[norm(q)];
    if(!slug) return null;
    var list=INDEX.entities.filter(function(e){return e.s===slug;});
    return list.length===1?list[0]:null;
  }).catch(function(){return null;});
}
function openSlug(slug){
  location.assign(location.pathname+'?v='+encodeURIComponent(slug));
}
function currentQuery(){
  var p=new URLSearchParams(location.search);
  var q=p.get('v')||p.get('q')||p.get('name')||p.get('virus')||'';
  if(!q){
    var m=location.pathname.match(/^\/virus\/(.+?)\/?$/);
    if(m) q=decodeURIComponent(m[1]);
  }
  return q.trim();
}

/* ── search UI ───────────────────────────────────────────────────────── */
function bindSearch(input){
  if(!input) return;
  input.setAttribute('role','combobox');
  input.setAttribute('aria-autocomplete','list');
  input.setAttribute('aria-expanded','false');
  input.setAttribute('aria-controls','search-results');
  var wrap=input.closest('.hero-search')||input.parentNode;
  if(wrap&&!document.getElementById('search-status')){
    var st=document.createElement('div');
    st.id='search-status';st.className='sr-only';
    st.setAttribute('role','status');st.setAttribute('aria-live','polite');st.setAttribute('aria-atomic','true');
    wrap.appendChild(st);
  }
  input.addEventListener('input',debounce(function(){
    var q=input.value.trim();
    if(q.length<2){ hideResults(); return; }
    if(!INDEX){
      showResults([],q);
      /* Wait for whichever index is already loading (full on Overview, lite
         elsewhere) instead of starting a second, redundant download. */
      var ready=FULL_INDEX_PROMISE||loadSearchIndex().then(function(lite){
        return lite?null:loadFullIndex();
      });
      ready.then(function(){
        if(document.activeElement===input&&input.value.trim()===q) showResults(fuzzyEntities(q,9),q);
      }).catch(function(){});
      return;
    }
    showResults(fuzzyEntities(q,9),q);
  },120));
  input.addEventListener('keydown',function(e){
    var box=document.getElementById('search-results');
    var items=box?box.querySelectorAll('.sr-item'):[];
    if(e.key==='ArrowDown'){ e.preventDefault(); searchActive=Math.min(items.length-1,searchActive+1); paintActive(items); }
    else if(e.key==='ArrowUp'){ e.preventDefault(); searchActive=Math.max(0,searchActive-1); paintActive(items); }
    else if(e.key==='Enter'){
      e.preventDefault();
      if(searchActive>=0&&items[searchActive]){ items[searchActive].click(); return; }
      var q=input.value.trim();
      if(!q) return;
      var hits=exactEntities(q);
      if(hits.length===1){ openSlug(hits[0].s); return; }
      if(hits.length>1){ location.assign('?q='+encodeURIComponent(q)); return; }
      resolveQuery(q).then(function(hit){
        if(hit) openSlug(hit.s);
        else { showResults(fuzzyEntities(q,12),q); }
      });
    } else if(e.key==='Escape'){ hideResults(); input.blur(); }
  });
}
function searchAnnounce(msg){
  var el=document.getElementById('search-status');
  if(el){el.textContent='';setTimeout(function(){el.textContent=msg;},30);}
}
function paintActive(items){
  for(var i=0;i<items.length;i++){
    var on=i===searchActive;
    items[i].classList.toggle('active',on);
    items[i].setAttribute('aria-selected',on?'true':'false');
  }
  var input=document.getElementById('q');
  if(input){
    if(searchActive>=0&&items[searchActive]) input.setAttribute('aria-activedescendant',items[searchActive].id);
    else input.removeAttribute('aria-activedescendant');
  }
  if(items[searchActive]) items[searchActive].scrollIntoView({block:'nearest'});
}
function showResults(list,q){
  var box=document.getElementById('search-results');
  if(!box) return;
  if(!INDEX){
    box.innerHTML='<div class="sr-empty">Loading virus index… 正在加载病毒索引…</div>';
    box.hidden=false;
    return;
  }
  var input=document.getElementById('q');
  searchActive=-1;
  box.setAttribute('role','listbox');
  box.setAttribute('aria-label','Virus search suggestions');
  if(!list||!list.length){
    box.innerHTML='<div class="sr-empty">No match for “'+esc(q)+'”. Try a scientific name, acronym or Chinese name.<br>没有匹配，试试学名、缩写或中文名。</div>';
    box.hidden=false;
    if(input){input.setAttribute('aria-expanded','true');input.removeAttribute('aria-activedescendant');}
    searchAnnounce('No matching virus for '+q);
    return;
  }
  box.innerHTML=list.map(function(e,i){
    var counts=e.c||{};
    var bits=[];
    if(counts.diseases) bits.push(counts.diseases+' diseases');
    if(counts.hosts) bits.push(counts.hosts+' hosts');
    if(counts.photos) bits.push(counts.photos+' photos');
    if(counts.regulations) bits.push(counts.regulations+' reg.');
    return '<button type="button" class="sr-item" role="option" aria-selected="false" id="sr-opt-'+i+'" data-slug="'+esc(e.s)+'">'+
      '<b>'+esc(e.n)+'</b><small>'+esc(e.i)+(e.f?' · '+esc(e.f):'')+(e.z?' · '+esc(e.z):'')+
      (bits.length?' · '+esc(bits.join(' · ')):'')+'</small></button>';
  }).join('');
  box.hidden=false;
  if(input){input.setAttribute('aria-expanded','true');input.removeAttribute('aria-activedescendant');}
  Array.prototype.forEach.call(box.querySelectorAll('.sr-item'),function(btn){
    btn.addEventListener('click',function(){ hideResults(); openSlug(btn.getAttribute('data-slug')); });
  });
  searchAnnounce(list.length+' suggestion'+(list.length===1?'':'s')+' for '+q);
}
function hideResults(){
  var box=document.getElementById('search-results');
  if(box){ box.hidden=true; box.innerHTML=''; }
  var input=document.getElementById('q');
  if(input){input.setAttribute('aria-expanded','false');input.removeAttribute('aria-activedescendant');}
  searchActive=-1;
}
document.addEventListener('click',function(e){
  if(!e.target.closest('.hero-search')) hideResults();
});

/* ── renderers ───────────────────────────────────────────────────────── */
function renderHero(b){
  document.getElementById('v-name').textContent=b.name||b.ictv;
  var zhEl=document.getElementById('v-zh');
  var _zhNow=false; try{ _zhNow=!!(window.PVDB_i18n && PVDB_i18n.lang && PVDB_i18n.lang()==='zh'); }catch(e){}
  zhEl.textContent=_zhNow?(b.zh||''):'';
  zhEl.hidden=!_zhNow;
  zhEl.setAttribute('lang','zh-Hans');
  var t=b.taxonomy||{};
  var sub=[b.ictv,t.family,t.genus,t.order].filter(Boolean).join(' · ');
  document.getElementById('v-sub').textContent=sub;
  var aliases=(b.acronyms||[]).concat(b.synonyms||[]).filter(Boolean);
  var seen={}, uniq=[];
  aliases.forEach(function(a){var k=norm(a);if(!seen[k]){seen[k]=1;uniq.push(a);}});
  document.getElementById('v-alias').innerHTML=uniq.length
    ? '<b>'+esc(L('Also known as:','别名：'))+'</b>'+esc(uniq.slice(0,14).join(' · '))
    : '';
  var m=MODULE_BY_KEY[MODULE]||MODULES[0];
  var eb=document.querySelector('.hero .eyebrow');
  if(eb){
    eb.setAttribute('data-i18n','Virus profile · '+m.en+'|病毒档案 · '+m.zh);
    eb.textContent=L('Virus profile · '+m.en,'病毒档案 · '+m.zh);
  }
  document.querySelector('title').removeAttribute('data-i18n');
  document.title=(b.name||b.ictv)+' · '+L(m.en,m.zh)+' · PVDP';
  applySEO(b);
}

/* ── modals (cite / glossary) ────────────────────────────────────────── */
var MODAL_RETURN=null;
function ensureModal(id,titleHtml){
  var m=document.getElementById(id);
  if(m) return m;
  m=document.createElement('div');
  m.id=id;m.className='pv-modal';m.hidden=true;
  m.setAttribute('role','dialog');m.setAttribute('aria-modal','true');m.setAttribute('aria-labelledby',id+'-title');
  m.innerHTML='<div class="pv-modal-backdrop" data-modal-close="1"></div>'+
    '<div class="pv-modal-card">'+
      '<div class="pv-modal-h"><h2 id="'+id+'-title">'+titleHtml+'</h2>'+
      '<button type="button" class="pv-modal-x" data-modal-close="1" aria-label="Close dialog">×</button></div>'+
      '<div class="pv-modal-body"></div>'+
    '</div>';
  document.body.appendChild(m);
  m.addEventListener('click',function(e){
    if(e.target.closest&&e.target.closest('[data-modal-close]')) closeModal(m);
  });
  m.addEventListener('keydown',function(e){
    if(e.key!=='Tab') return;
    var f=Array.prototype.slice.call(m.querySelectorAll('button,[href],input,select,textarea,[tabindex]:not([tabindex="-1"])'))
      .filter(function(x){return x.offsetParent!==null;});
    if(!f.length) return;
    var first=f[0],last=f[f.length-1];
    if(e.shiftKey&&document.activeElement===first){e.preventDefault();last.focus();}
    else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus();}
  });
  return m;
}
function openModal(m){
  MODAL_RETURN=document.activeElement;
  m.hidden=false;
  document.body.classList.add('pv-modal-open');
  var f=m.querySelector('.pv-modal-x');
  if(f) f.focus();
}
function closeModal(m){
  m.hidden=true;
  document.body.classList.remove('pv-modal-open');
  if(MODAL_RETURN&&MODAL_RETURN.focus){try{MODAL_RETURN.focus();}catch(e){}}
}
document.addEventListener('keydown',function(e){
  if(e.key!=='Escape') return;
  var m=document.querySelector('.pv-modal:not([hidden])');
  if(m) closeModal(m);
});

function citationFormats(b){
  var m=MODULE_BY_KEY[MODULE]||MODULES[0];
  var url=location.origin+location.pathname+'?v='+encodeURIComponent(b.slug);
  var bd=buildDateISO(),by=bd.slice(0,4)||'n.d.';
  var access=accessDateLong(),accessISO=isoToday();
  var title=(b.name||b.ictv||'')+' ('+(b.ictv||'')+')';
  var mod=L(m.en+' module', m.zh+'模块');
  var publisher='Plant Virus Database Platform (PVDP)';
  var key='pvdp_'+String(b.slug||'virus').replace(/[^A-Za-z0-9]+/g,'_')+'_'+String(MODULE).replace(/[^A-Za-z0-9]+/g,'_');
  var apa=publisher+'. ('+by+'). '+title+'. '+mod+'. '+publisher+'. Retrieved '+access+', from '+url+'.';
  var gbt=publisher+'. '+title+': '+mod+'[EB/OL]. '+(bd?'('+bd+')':'')+'['+accessISO+']. '+url+'.';
  var bib='@misc{'+key+',\n'+
    '  author       = {{'+publisher+'}},\n'+
    '  title        = {'+title+' — '+mod+'},\n'+
    (bd?'  year         = {'+by+'},\n':'')+
    '  howpublished = {\\url{'+url+'}},\n'+
    '  note         = {'+(bd?'Data build '+bd+'; ':'')+'accessed '+accessISO+'; publisher '+publisher+'}\n'+
    '}';
  var ris='TY  - ELEC\n'+
    'TI  - '+title+' — '+mod+'\n'+
    'AU  - '+publisher+'\n'+
    (bd?'PY  - '+by+'\nDA  - '+bd+'\n':'')+
    'PB  - '+publisher+'\n'+
    'UR  - '+url+'\n'+
    'N1  - Accessed '+accessISO+'\n'+
    'ER  -';
  return {url:url,build:bd,access:accessISO,moduleName:mod,apa:apa,gbt:gbt,bib:bib,ris:ris};
}
function openCiteModal(){
  var b=CURRENT;
  if(!b) return;
  var f=citationFormats(b);
  var m=ensureModal('cite-modal',L('Cite this page','引用本页'));
  var body=m.querySelector('.pv-modal-body');
  function block(id,label,text){
    return '<div class="cite-block"><div class="cite-block-h"><b>'+esc(label)+'</b>'+
      '<button type="button" class="btn" data-copy-target="'+id+'" aria-label="Copy '+esc(label)+' citation">Copy</button></div>'+
      '<pre id="'+id+'" tabindex="0">'+esc(text)+'</pre></div>';
  }
  body.innerHTML='<p class="note">'+L('Citation formats for this page. The site language toggle changes the interface language; data values (names, accessions, dates) are not translated.','本页引用格式。站点语言开关只改变界面语言，数据值（名称、登录号、日期）不翻译。')+'</p>'+
    '<div class="cite-toolbar"><button type="button" class="btn primary" data-copy-all="1">'+L('Copy all','复制全部')+'</button>'+
      '<span id="cite-status" class="small muted" role="status" aria-live="polite"></span></div>'+
    block('cite-apa','APA 7',f.apa)+
    block('cite-gbt','GB/T 7714-2015',f.gbt)+
    block('cite-bibtex','BibTeX',f.bib)+
    block('cite-ris','RIS',f.ris)+
    '<p class="small muted">Entity: <b>'+esc(b.name||b.ictv)+'</b> · ICTV: '+esc(b.ictv||'—')+' · Module: '+esc(f.moduleName)+
      ' · Build: '+esc(f.build||L('Not recorded','暂无记录'))+' · Accessed: '+esc(f.access)+' · Publisher: Plant Virus Database Platform (PVDP).</p>'+
    '<p class="small muted">Method &amp; provenance: <a href="/viruspage/methods.html#cite">methods.html#cite ↗</a></p>';
  openModal(m);
}
var GLOSSARY_TERMS=[
  ['Entity','实体','One virus record in the local index; the unit of this page. 本页的病毒实体单位。'],
  ['ICTV','ICTV 名称','ICTV species name (e.g. Cucumovirus CMV) in the current taxonomy release. 当前 ICTV 分类发布中的物种名。'],
  ['Accession','登录号','NCBI GenBank nucleotide or protein identifier for a sequence record. GenBank 核苷酸/蛋白序列编号。'],
  ['Isolate','分离物','A sampled virus population from a host and location; GenBank rows may be isolate-level. 来自特定宿主和地点的样本，GenBank 行可能是分离物级。'],
  ['Segment','节段','One RNA/DNA molecule of a multipartite genome. 多分体基因组的单个核酸分子。'],
  ['Satellite','卫星','A subviral RNA/DNA that depends on a helper virus. 依赖辅助病毒的亚病毒核酸。'],
  ['Viroid','类病毒','A small circular non-coding RNA pathogen without a capsid. 无衣壳的小型环状非编码 RNA 病原。'],
  ['RNAfold / MFE','RNAfold / 最小自由能','ViennaRNA secondary-structure prediction; MFE is the minimum free energy in kcal/mol. ViennaRNA 二级结构预测；MFE 为最小自由能。'],
  ['BPfold','BPfold','Base-pair folding statistics over 5′/3′ terminal windows for long segments. 长节段 5′/3′ 末端窗口的配对统计。'],
  ['pLDDT','pLDDT','Per-residue confidence (0–100) of a predicted protein structure model. 蛋白结构模型的逐残基置信度。'],
  ['Pairwise alignment','两两比对','Global alignment of two sequences; not a multiple sequence alignment. 两条序列的全局比对，不是多序列比对。'],
  ['Polymorphism rate','多态率','1 − max allele frequency at a site; reference-dependent and not a mutation rate. 位点 1−最大等位频率，依赖参考序列，不是突变率。'],
  ['In-silico design','计算机设计','Computational primer/LAMP design, not wet-lab validated. 计算设计的引物/LAMP，未经湿实验验证。'],
  ['LAMP F3/B3/FIP/BIP/LF/LB','LAMP 六引物','The six LAMP primers: F3, B3, FIP, BIP, loop forward (LF) and loop backward (LB). LAMP 的六条引物。'],
  ['TILED','叠瓦引物','Overlapping primer schemes for whole-genome sequencing. 用于全基因组测序的叠瓦式引物方案。'],
  ['Degeneracy','简并度','Number of distinct sequences represented by degenerate bases in a primer. 引物简并碱基代表的序列数。'],
  ['Coverage dimension','覆盖维度','A data layer (sequence, host, vector, primer, structure, …) with at least one local record. 有本地记录的数据层。'],
  ['Record vs species','记录与物种','A database row is one observation; the species is the taxonomic concept above it. 数据行是一次观测，物种是更高层的分类概念。']
];
function openGlossModal(){
  var m=ensureModal('gloss-modal',L('Glossary','术语表'));
  var body=m.querySelector('.pv-modal-body');
  body.innerHTML='<p class="note">'+L('Term definitions for this page.','本页术语说明。')+'</p>'+
    '<dl class="gloss-list">'+GLOSSARY_TERMS.map(function(g){
      var p=biSplit(g[2]);
      return '<div class="gloss-item"><dt>'+esc(L(g[0],g[1]))+'</dt><dd>'+esc(L(p.en,p.zh))+'</dd></div>';
    }).join('')+'</dl>'+
    '<p class="small muted">'+L('Methods &amp; provenance:','方法与来源：')+' <a href="/viruspage/methods.html">methods.html ↗</a></p>';
  openModal(m);
}

/* ── SEO: canonical, description, Open Graph, JSON-LD ────────────────── */
function upsertMeta(attr,name,content){
  var sel='meta['+attr+'="'+String(name).replace(/"/g,'\\"')+'"]';
  var el=document.head.querySelector(sel);
  if(!el){el=document.createElement('meta');el.setAttribute(attr,name);document.head.appendChild(el);}
  el.setAttribute('content',content);
}
function applySEO(b){
  var m=MODULE_BY_KEY[MODULE]||MODULES[0];
  var url=location.origin+location.pathname+'?v='+encodeURIComponent(b.slug);
  var can=document.head.querySelector('link[rel="canonical"]');
  if(!can){can=document.createElement('link');can.setAttribute('rel','canonical');document.head.appendChild(can);}
  // 2026-11-29: canonical 指向静态实体页 /virus/<slug>/（可索引、可引用），
  // 应用视图不再作为规范 URL（此前 canonical 带 ?v= 参数，评审视为不可索引）。
  can.setAttribute('href',location.origin+'/virus/'+encodeURIComponent(b.slug)+'/');
  var c=b.counts||{},g=b.genome||{};
  var bits=[b.ictv,b.zh,m.en+' · '+m.zh+' module'];
  if(g.n_full) bits.push(fmt(g.n_full)+' GenBank records');
  if(g.n_complete) bits.push(fmt(g.n_complete)+' complete segment records');
  if(c.hosts) bits.push(fmt(c.hosts)+' hosts');
  if(c.diseases) bits.push(fmt(c.diseases)+' diseases');
  if(c.photos) bits.push(fmt(c.photos)+' photos');
  if(c.primers||c.lamp) bits.push(fmt((c.primers||0)+(c.lamp||0))+' primers/LAMP sets');
  if(c.regulations) bits.push(fmt(c.regulations)+' regulatory rows');
  var desc=(b.name||b.ictv||'Virus profile')+' — '+bits.filter(Boolean).join(' · ')+'.';
  upsertMeta('name','description',desc);
  upsertMeta('property','og:title',document.title||((b.name||b.ictv)+' · '+m.en));
  upsertMeta('property','og:description',desc);
  upsertMeta('property','og:url',location.origin+'/virus/'+encodeURIComponent(b.slug)+'/');
  upsertMeta('property','og:type','article');
  upsertMeta('name','twitter:card','summary');
  var links=b.links||{};
  var ld={'@context':'https://schema.org','@type':'Taxon',
    name:b.name||b.ictv,
    alternateName:[b.ictv,b.zh].filter(Boolean),
    sameAs:[links.ncbi_taxonomy,links.eppo,links.dpv].filter(Boolean),
    url:url};
  var s=document.getElementById('pvdb-taxon-jsonld');
  if(!s){s=document.createElement('script');s.type='application/ld+json';s.id='pvdb-taxon-jsonld';document.head.appendChild(s);}
  s.textContent=JSON.stringify(ld).replace(/</g,'\\u003c');
}

/* ── related viruses (same genus / family) ───────────────────────────── */
/* Count chips are keyed in English in the index; label them in the UI language. */
var COUNT_LABELS={hosts:['hosts','宿主'],diseases:['diseases','病害'],photos:['photos','照片'],
  regulations:['regulations','监管'],outbreaks:['outbreaks','疫情'],primers:['primers','引物']};
function countChip(k,n){
  var lab=COUNT_LABELS[k]||[k,k];
  return '<span class="chip">'+esc(L(lab[0],lab[1]))+' '+fmt(n)+'</span>';
}
function relatedCard(e){
  var c=e.c||{},bits=[];
  ['hosts','diseases','photos','regulations'].forEach(function(k){
    if(c[k]) bits.push(countChip(k,c[k]));
  });
  return '<a class="rel-card" href="?v='+encodeURIComponent(e.s)+'">'+
    '<b>'+esc(L(e.n||e.z||'', e.z||e.n||''))+'</b>'+
    '<small>'+esc(L(e.i||'', e.n||''))+'</small>'+
    '<div class="chips"><span class="chip ghost">total '+fmt(entityRichness(e))+'</span>'+bits.join('')+'</div></a>';
}
function relatedBody(b){
  if(!INDEX||!INDEX.entities||!b) return null;
  var t=b.taxonomy||{};
  var genus=String(t.genus||'').toLowerCase(),family=String(t.family||'').toLowerCase();
  if(!genus&&!family) return null;
  var peers=INDEX.entities.filter(function(e){return e.s!==b.slug;});
  function pick(key,val){
    if(!val) return [];
    return peers.filter(function(e){return String(e[key]||'').toLowerCase()===val;})
      .sort(byRichness).slice(0,10);
  }
  var g=pick('g',genus),seen={};
  g.forEach(function(e){seen[e.s]=1;});
  var f=pick('f',family).filter(function(e){return !seen[e.s];});
  if(!g.length&&!f.length) return null;
  var total=g.length+f.length;
  var html='<p class="note">'+L('Same-genus and same-family entities in the local index, ranked by record richness (sum of counts). Links open the Overview module.','同属/同科实体按记录丰富度排序，点击进入总览模块。')+'</p>';
  if(g.length){
    html+='<div class="rel-group"><div class="small muted" style="margin-bottom:5px">'+L('Same genus','同属')+' · <b>'+esc(t.genus)+'</b></div>'+
      '<div class="rel-grid">'+g.map(relatedCard).join('')+'</div></div>';
  }
  if(f.length){
    html+='<div class="rel-group" style="margin-top:12px"><div class="small muted" style="margin-bottom:5px">'+L('Same family','同科')+' · <b>'+esc(t.family)+'</b></div>'+
      '<div class="rel-grid">'+f.map(relatedCard).join('')+'</div></div>';
  }
  return {html:html,total:total};
}
/* Per-virus related list (same genus / family), written by
   40.virus_profiles/build_related.py next to the profile bundles. The Overview
   page then needs ~2 KB instead of the 1.2 MB index for this section. */
var RELATED_DOC=null, RELATED_PROMISE=null, RELATED_SLUG="";
function loadRelated(slug){
  if(!slug) return Promise.resolve(null);
  if(RELATED_PROMISE && RELATED_SLUG===slug) return RELATED_PROMISE;
  RELATED_SLUG=slug;
  RELATED_PROMISE=fetchJSON(BASE+"related/"+encodeURIComponent(slug)+".json").then(function(doc){
    RELATED_DOC=doc;
    paintRelated();
    return doc;
  }).catch(function(){
    RELATED_PROMISE=null;
    /* Rolling deploy: no per-virus file yet — fall back to the full index. */
    return loadFullIndex().catch(function(){});
  });
  return RELATED_PROMISE;
}
function relatedCount(total){
  var secEl=document.getElementById('related');
  var right=secEl&&secEl.querySelector('.sec-h .right');
  if(right){
    var pill=right.querySelector('.count-pill');
    if(!pill){ pill=document.createElement('span'); pill.className='count-pill'; right.appendChild(pill); }
    pill.textContent=fmt(total);
  }
  var navItem=document.querySelector('#subnav a[href="#related"]');
  if(navItem){
    var n=navItem.querySelector('.n');
    if(!n){ n=document.createElement('span'); n.className='n'; navItem.appendChild(n); }
    n.textContent=fmt(total);
  }
}
function paintRelated(){
  if(!RELATED_DOC) return;
  var el=document.getElementById('related-body');
  if(!el) return;
  el.classList.remove('omics-loading');
  var g=RELATED_DOC.genus_peers||[], f=RELATED_DOC.family_peers||[];
  if(!g.length&&!f.length){
    el.innerHTML='<p class="note">'+L('No same-genus or same-family entities in the local index.','本地索引中没有同属或同科实体。')+'</p>';
    return;
  }
  var html='<p class="note">'+L('Same-genus and same-family entities in the local index, ranked by record richness (sum of counts). Links open the Overview module.','同属/同科实体按记录丰富度排序，点击进入总览模块。')+'</p>';
  if(g.length){
    html+='<div class="rel-group"><div class="small muted" style="margin-bottom:5px">'+L('Same genus','同属')+' · <b>'+esc(RELATED_DOC.genus)+'</b></div>'+
      '<div class="rel-grid">'+g.map(relatedCard).join('')+'</div></div>';
  }
  if(f.length){
    html+='<div class="rel-group" style="margin-top:12px"><div class="small muted" style="margin-bottom:5px">'+L('Same family','同科')+' · <b>'+esc(RELATED_DOC.family)+'</b></div>'+
      '<div class="rel-grid">'+f.map(relatedCard).join('')+'</div></div>';
  }
  el.innerHTML=html;
  relatedCount(g.length+f.length);
}
function relatedSection(b){
  if(!b) return null;
  var t=b.taxonomy||{};
  if(!String(t.genus||'')&&!String(t.family||'')) return null;
  if(!INDEX_FULL){
    var s=sec('related','Related Viruses','近缘病毒','<div id="related-body" class="omics-loading"><span class="spin"></span>'+L('Loading related viruses…','正在加载近缘病毒…')+'</div>');
    loadRelated(b.slug);
    return s;
  }
  var r=relatedBody(b);
  if(!r) return null;
  return sec('related','Related Viruses','近缘病毒',r.html,fmt(r.total));
}
function refreshRelated(){
  if(!INDEX_FULL||!CURRENT) return;
  var el=document.getElementById('related-body');
  if(!el) return;
  var r=relatedBody(CURRENT);
  el.classList.remove('omics-loading');
  if(!r){ el.innerHTML='<p class="note">No same-genus or same-family entities in the local index.</p>'; return; }
  el.innerHTML=r.html;
  relatedCount(r.total);
}
function renderPrintHead(b){
  var app=document.getElementById('app');
  if(!app) return;
  var ph=document.getElementById('print-head');
  if(!ph){
    ph=document.createElement('div');ph.id='print-head';ph.className='print-head';
    app.insertBefore(ph,app.firstChild);
  }
  var m=MODULE_BY_KEY[MODULE]||MODULES[0];
  ph.innerHTML='<b>'+esc(b.name||b.ictv)+'</b> · '+esc(L(m.en+' · '+m.en+' module', m.zh+'模块'))+
    ' · '+esc(location.origin+location.pathname+'?v='+encodeURIComponent(b.slug))+
    ' · build '+esc(buildDateISO()||L('Not recorded','暂无记录'));
}
function renderKPIs(b){
  var c=b.counts||{},g=b.genome||{};
  var defs=[
    ['diseases','Diseases','病害','dossier','diseases'],
    ['hosts','Hosts','宿主','dossier','hosts'],
    ['vectors','Vectors','媒介','dossier','vectors'],
    ['symptoms','Symptoms','症状','dossier','symptoms'],
    ['photos','Photos','图片','dossier','photos'],
    ['regulations','Regulations','国家规定','regulation','regulations'],
    ['outbreaks','Reports','检疫事件','regulation','outbreaks'],
    ['control_strategies','Control','防治','control','control'],
    ['primers','Primers','引物','control','primers'],
    ['dpv','DPV','DPV','overview','dpv'],
    ['eppo','EPPO','EPPO','overview','eppo']
  ];
  var extra=[['genbank','GenBank','序列记录','sequence','sequences',g.n_full||0]];
  var out=[];
  defs.concat(extra).forEach(function(d){
    var val=d[5]!=null?d[5]:(c[d[0]] || (d[0]==='control_strategies'?c.control_records:0) ||
      (d[0]==='primers'?(c.lamp||c.detection_records||0):0));
    if(!val) return;
    var href=moduleHref(d[3],b.slug)+'#'+d[4];
    out.push('<a class="kpi" href="'+esc(href)+'"><b>'+fmt(val)+'</b><span>'+esc(L(d[1],d[2]))+'</span></a>');
  });
  var el=document.getElementById('kpis');
  if(!el) return;
  el.classList.remove('cov');
  el.innerHTML=out.join('');
}
function metaBuildHtml(){
  if(!META) return '';
  var un=META.unmatched||{};
  var keys=Object.keys(un);
  var rowsHtml=keys.map(function(k){
    return '<tr><td>'+esc(k)+'</td><td class="num">'+fmt(un[k])+'</td></tr>';
  }).join('');
  return '<details class="acc" style="margin-top:10px"><summary>'+L('Data build & match rates','构建与匹配率')+'</summary>'+
    '<div style="padding:4px 11px 10px">'+
      '<div class="small muted">Build date · 构建日期: <b>'+esc(String(META.generated||'—'))+'</b> · Entities · 实体: <b>'+fmt(META.entities)+'</b></div>'+
      (rowsHtml?'<div class="table-wrap" style="max-height:260px;margin-top:6px" tabindex="0" role="region" aria-label="Data build and entity-resolution match rates"><table><caption class="sr-only">Data build and entity-resolution match rates</caption><thead><tr><th scope="col">Layer</th><th scope="col">Unmatched rows skipped</th></tr></thead><tbody>'+rowsHtml+'</tbody></table></div>':'')+
      '<p class="note">Unmatched source rows are skipped during entity resolution; full pipeline disclosure in <a href="/viruspage/methods.html">Methods &amp; provenance</a>.</p>'+
    '</div></details>';
}
function isViroid(b){
  if(!b) return false;
  var t=((b.name||'')+' '+(b.ictv||'')).toLowerCase();
  var fam=String((b.taxonomy||{}).family||'').toLowerCase();
  return t.indexOf('viroid')>=0 || /viroidae$/.test(fam);
}
function dimCount(d,b){
  var g=(b&&b.genome)||{}, c=(b&&b.counts)||{};
  var map={
    sequence:g.n_full||0,
    complete:g.n_complete||0,
    host:c.hosts||0,
    vector:c.vectors||0,
    primer:c.primers||0,
    structure:(g.structures!=null?g.structures:(c.structures||0)),
    symptom:c.symptoms||0,
    photo:c.photos||0,
    reg:c.regulations||0,
    literature:c.papers||((b&&b.literature&&b.literature.papers)||0),
    geo:g.n_countries||0,
    meta:g.n_hosts_metadata||g.n_full||0,
    dpv:(b&&b.dpv?1:(c.dpv||0)),
    eppo:(b&&b.eppo?1:(c.eppo||0))
  };
  return map[d]||0;
}
function paperCount(b){
  b=b||{};
  return (b.literature&&b.literature.papers)||(b.genome&&b.genome.papers)||(b.counts&&b.counts.papers)||0;
}
function hostSourceLabel(v){
  var k=String(v||'').toLowerCase();
  if(k==='ictv') return 'ICTV VMR MSL41 Host source';
  if(k==='ncbi') return 'NCBI / GenBank metadata (not yet in ICTV VMR)';
  if(k==='other') return 'curated / literature / unknown';
  return '';
}
function renderBasic(b){
  var t=b.taxonomy||{},g=b.genome||{},ids=b.ids||{};
  var viroid=isViroid(b);
  var topo=(g.topology&&String(g.topology).toLowerCase()!=='unknown')?g.topology:'';
  var pairs=[
    ['Scientific name / 学名','<b>'+esc(b.ictv)+'</b>',true],
    ['Common name / 通用名',b.name],
    ['Chinese name / 中文名',L('',b.zh)],
    ['Acronyms / 缩写',(b.acronyms||[]).join(' · ')],
    ['Family / 科',t.family],
    ['Genus / 属',t.genus],
    ['Order / 目',t.order],
    ['Realm / 域',t.realm],
    ['Kingdom / 界',t.kingdom],
    ['Phylum / 门',t.phylum],
    ['Class / 纲',t.class],
    ['Genome / 基因组',(g.type&&String(g.type).toLowerCase()!=='unknown')?g.type:''],
    ['Topology / 拓扑',viroid?'<span title="recorded genome.topology: '+esc(topo||'—')+'">circular (viroid)</span>':topo,viroid],
    ['Length / 长度',(g.length?fmt(g.length)+' nt':''),viroid],
    ['EPPO code',ids.eppo],
    ['NCBI TaxID',ids.ncbi_taxid],
    ['DPV no.',ids.dpv],
    ['RefSeq / 参考序列',g.n_refseq?fmt(g.n_refseq):''],
    ['GenBank records / 序列记录',g.n_full?fmt(g.n_full):''],
    ['Complete segment records / 完整节段记录',g.n_complete?fmt(g.n_complete):''],
    ['Countries / 国家',g.n_countries?fmt(g.n_countries):''],
    ['Hosts / 宿主',b.counts&&b.counts.hosts?fmt(b.counts.hosts):''],
    ['Host source / 宿主来源',g.host_source?hostSourceLabel(g.host_source):''],
    ['Records / 年份',(g.year_min||g.year_max)?((g.year_min||'?')+'–'+(g.year_max||'?')):''],
    ['Synonyms / 异名',(b.synonyms||[]).slice(0,10).join('; ')]
  ];
  var tax=[t.realm,t.kingdom,t.phylum,t.class,t.order,t.family,t.genus,t.species].filter(Boolean);
  var dims=b.dims||[];
  var dimNames={sequence:['Sequence','序列'],complete:['Complete segment','完整节段'],host:['Host','宿主'],vector:['Vector','媒介'],
    primer:['Primer','引物'],structure:['Structure','结构'],symptom:['Symptom','症状'],photo:['Photo','图片'],dpv:['DPV','DPV'],
    literature:['Literature','文献'],geo:['Geography','地理'],meta:['Metadata','元数据']};
  return kvRows(pairs)+
    (tax.length?'<div style="margin-top:12px"><div class="small muted" style="margin-bottom:5px">'+esc(L('Taxonomy path','分类路径'))+'</div>'+chipList(tax,'')+'</div>':'')+
    '<div class="mini-cards">'+
      mini(L('GenBank records','序列记录'),fmt(g.n_full))+
      mini(L('Complete segments','完整节段'),fmt(g.n_complete))+
      mini('RefSeq',fmt(g.n_refseq))+
      mini(L('Hosts','宿主'),fmt(b.counts&&b.counts.hosts))+
      mini(L('Countries','国家'),fmt(g.n_countries))+
      mini(L('Papers','文献'),fmt(paperCount(b)))+
    '</div>'+
    (dims.length?'<div style="margin-top:4px"><div class="small muted" style="margin-bottom:5px">'+esc(L('Coverage dimensions','覆盖维度'))+'</div>'+
      '<div class="chips">'+dims.map(function(d){var n=dimCount(d,b);var dn=dimNames[d]; var dl=dn?L(dn[0],dn[1]):d; return chip(dl+' · '+fmt(n),n?'green':'ghost');}).join('')+'</div></div>':'')+
    (b.countries_top&&b.countries_top.length?'<div style="margin-top:8px"><div class="small muted" style="margin-bottom:5px">'+esc(L('Top countries in GenBank metadata','GenBank 记录最多的国家'))+'</div>'+
      '<div class="chips">'+b.countries_top.map(function(x){return chip((x.iso3||'')+' · '+fmt(x.count));}).join('')+'</div></div>':'')+
    '<p><a href="'+esc(moduleHref('distribution',b.slug))+'">'+esc(L('Collection map, official notices and SRA counts','采集地图、官方通报与 SRA 运行数'))+' →</a></p>'+
    (viroid?'<p class="note">'+esc(L('Viroid record: canonical virions are circular; the length shown is the local canonical reference length and can be checked against Reference Sequences.','类病毒记录：衣壳为环状；此处显示本地规范参考长度，可在 Reference Sequences 中核对。'))+'</p>':'')+
    metaBuildHtml();
}

function renderDiseases(d){
  var rows=d.rows||[];
  var supported=rows.filter(function(r){return r.evidence&&(r.evidence.status==='supported'||r.evidence.status==='curated');}).length;
  var pvd=rows.filter(function(r){return r.pvdcdb&&r.pvdcdb.symptoms&&r.pvdcdb.symptoms.length;}).length;
  var pp=rows.filter(function(r){return r.plantpad&&r.plantpad.modules&&r.plantpad.modules.length;}).length;
  var head='<div class="statline">'+
    '<span class="stat"><b>'+fmt(rows.length)+'</b>'+esc(L('diseases','病害'))+'</span>'+
    '<span class="stat"><b>'+fmt(supported)+'</b>'+esc(L('supported','有证据'))+'</span>'+
    '<span class="stat"><b>'+fmt(pvd)+'</b>PVDCDB symptom classes</span>'+
    '<span class="stat"><b>'+fmt(pp)+'</b>PlantPAD modules</span></div>';
  var cols=[
    {en:'Disease',zh:'病害',w:'18%',fmt:function(r){
      return link(r.url,esc(r.name))+'<div class="small muted">'+esc(r.id)+'</div>';
    }},
    {en:'Status',zh:'证据',w:'7%',fmt:function(r){
      var ev=r.evidence||{};var st=ev.status||r.confidence||'';
      var cls=st==='supported'||st==='curated'?'green':(st==='candidate'?'amber':'ghost');
      return chip(st,cls);
    }},
    {en:'Causal virus',zh:'病原',w:'10%',fmt:function(r){return r.virus_name?esc(r.virus_name):'—';}},
    {en:'Source',zh:'来源',w:'7%',fmt:function(r){
      var ev=r.evidence||{},out=[];
      if(ev.source)out.push(chip(ev.source));
      if(ev.name_match)out.push(chip(ev.name_match,'ghost'));
      return out.join(' ')||'—';
    }},
    {en:'Evidence sentence',zh:'证据句',w:'38%',fmt:function(r,c,i){
      var ev=r.evidence||{},out=[];
      var prev=rows[i-1]&&rows[i-1].evidence||{};
      if(ev.sentence){
        if(i>0&&prev.sentence===ev.sentence){
          out.push('<span class="muted" title="'+esc(ev.sentence)+'">'+L('same source as above','同上')+'</span>');
        }else{
          out.push('<span title="'+esc(ev.sentence)+'">'+esc(clip(ev.sentence,180))+'</span>');
        }
      }
      if(ev.doi)out.push(link('https://doi.org/'+ev.doi,'DOI ↗'));
      if(ev.pmid)out.push(link('https://pubmed.ncbi.nlm.nih.gov/'+ev.pmid,'PMID ↗'));
      return out.join('<br>')||'—';
    }},
    {en:'Symptoms (PVDCDB)',zh:'症状类',w:'12%',fmt:function(r){
      var pv=r.pvdcdb||{};
      if(!pv.symptoms||!pv.symptoms.length)return '—';
      return pv.symptoms.slice(0,5).map(function(x){return chip(biPick(x));}).join(' ')+
        (pv.symptoms.length>5?chip('+'+(pv.symptoms.length-5),'ghost'):'')+
        (pv.url?'<div class="small">'+link(pv.url,'PVDCDB ↗')+'</div>':'');
    }},
    {en:'PlantPAD',zh:'PlantPAD',w:'8%',fmt:function(r){
      var pad=r.plantpad||{};var out=[];
      if(pad.crop)out.push(chip(pad.crop));
      if(pad.modules&&pad.modules.length)out.push(chip(pad.modules.length+' modules','ghost'));
      if(pad.url)out.push(link(pad.url,'Open ↗'));
      return out.join(' ')||'—';
    }}
  ];
  return head+table('disease-table',cols,rows,{max:560})+
    truncNote(rows.length,d.total)+
    '<p class="note">Evidence status is assigned by the disease-link audit. <b>supported</b> = a validated layer exists; <b>candidate</b> = co-occurrence only; <b>curated</b> = curated disease name link. The evidence sentence is the matched source sentence; identical sentences across EPPO synonyms are expected.</p>';
}
function renderHosts(h){
  if(!h) return '';
  var cats=(h.categories||[]).map(function(x){return chip(x[0]+' · '+x[1]);}).join('');
  var head='<div class="statline">'+
    '<span class="stat"><b>'+fmt(h.total)+'</b>'+esc(L('plant hosts','宿主'))+'</span>'+
    '<span class="stat"><b>'+fmt(h.cultivated)+'</b>'+esc(L('cultivated','栽培'))+'</span>'+
    '<span class="stat"><b>'+fmt(h.total-h.cultivated)+'</b>'+esc(L('wild / other','野生或其他'))+'</span></div>'+
    (cats?'<div class="chips" style="margin-bottom:8px">'+cats+'</div>':'');
  var hostGenus=hostGenusRows(h.rows||[]);
  var genus=hostGenus.genera;
  var top=genus.slice(0,30);
  var nHost=(h.rows||[]).length;
  var hostCap=(h.total&&nHost<h.total)?L('Host species · showing '+fmt(nHost)+' of '+fmt(h.total),'宿主种 · 显示 '+fmt(nHost)+' / 共 '+fmt(h.total)):L('All host species ('+fmt(nHost)+')','全部宿主种（'+fmt(nHost)+'）');
  var genusCols=[
    {en:'Host genus',zh:'宿主属',fmt:function(r){return '<b>'+esc(r.genus)+'</b>';}},
    {en:'Records',zh:'记录数',cls:'num',fmt:function(r){return fmt(r.records);}},
    {en:'Host species',zh:'宿主种',cls:'hg-species',fmt:function(r){
      return r.species.slice().sort(function(a,b){return b.records-a.records;}).map(function(s){
        return esc(s.name)+(s.records>1?'<span class="muted"> ('+fmt(s.records)+')</span>':'');
      }).join(' · ');
    }}
  ];
  var srcLabel={g:'GenBank',b:'GenBank + curated',x:'Curated host range'};
  var cols=[
    {en:'Host',zh:'宿主',fmt:function(r){return link('/relations/?q='+encodeURIComponent(r.host),esc(r.host));}},
    {en:'Family',zh:'科',k:'family'},
    {en:'Order',zh:'目',k:'order'},
    {en:'Crop category',zh:'作物类别',k:'category'},
    {en:'Records',zh:'记录数',cls:'num',fmt:function(r){return fmt(r.records);}},
    {en:'Source',zh:'来源',fmt:function(r){return (r.sources||[]).map(function(s){return chip(srcLabel[s]||s);}).join(' ');}}
  ];
  var domNote=genus.length?(' Linear scale: '+genus[0].genus+' dominates.'):'';
  return head+
    chartPanel('chart-host-genus','Host genus distribution · 宿主属分布','Top 6 genera + Other; labels show exact counts.'+domNote+' The table below lists all host species.','wide')+
    table('host-genus-table',genusCols,top,{max:420})+
    '<details class="acc" style="margin-top:10px"><summary>'+hostCap+'</summary>'+
      '<div style="padding:4px 11px 10px">'+table('host-table',cols,h.rows||[],{max:520,caption:'Host species',export:[{kind:'csv',filename:pvdbFileName('hosts','csv'),label:'Download CSV'}]})+'</div></details>'+
    truncNote(nHost,h.total)+
    '<p class="note">Host range is a <b>record layer</b> (GenBank host metadata + curated host-range table), not a transmission-route confirmation. Genus counts aggregate the host species rows; hover the chart for exact record counts.'+
      (hostGenus.familyRecords?' '+fmt(hostGenus.familyRecords)+' family-level records are excluded from the genus distribution.':'')+'</p>';
}
function renderTransmission(v){
  if(!v) return '';
  var trips=v.triplets||[];
  var head='<div class="statline">'+
    '<span class="stat"><b>'+fmt(trips.length)+'</b>'+esc(L('vector-host links','传播三元组'))+'</span>'+
    (v.modes&&v.modes.length?'<span class="stat"><b>'+fmt(v.modes.length)+'</b>'+esc(L('modes','传播模式'))+'</span>':'')+
    (v.routes&&v.routes.length?'<span class="stat"><b>'+fmt(v.routes.length)+'</b>'+esc(L('routes','途径'))+'</span>':'')+
    '</div>';
  if(v.modes&&v.modes.length) head+='<div class="small muted" style="margin:6px 0 3px">Transmission modes / 传播方式</div><div class="chips" style="margin-bottom:7px">'+v.modes.map(function(m){return chip(m,'green');}).join('')+'</div>';
  if(v.routes&&v.routes.length) head+='<div class="small muted" style="margin:6px 0 3px">Routes / 传播途径</div><div class="chips" style="margin-bottom:7px">'+v.routes.map(function(m){return chip(m,'amber');}).join('')+'</div>';
  var tcols=[
    {en:'Vector',zh:'媒介',fmt:function(r){return link('/relations/?q='+encodeURIComponent(r.vector||''),esc(r.vector||'—'));}},
    {en:'Host',zh:'宿主',fmt:function(r){return r.host?link('/relations/?q='+encodeURIComponent(r.host),esc(r.host)):'—';}},
    {en:'Mode',zh:'传播方式',fmt:function(r){return r.mode?chip(r.mode,'green'):'—';}},
    {en:'Category',zh:'持久性',fmt:function(r){return r.category?chip(r.category,'amber'):'—';}},
    {en:'Evidence',zh:'证据',fmt:function(r){return r.status?chip(r.status,'ghost'):'—';}},
    {en:'DOI',zh:'文献',fmt:function(r){return r.doi?link(r.doi.indexOf('http')===0?r.doi:'https://doi.org/'+r.doi,'DOI ↗'):'—';}}
  ];
  var quotes=(v.quotes||[]).filter(function(q){return String(q.quote||'').trim();}).map(function(q){
    return '<blockquote>'+esc(q.quote)+(q.source?'<div class="small muted" style="margin-top:3px">'+esc(q.source)+(q.status?' · '+esc(q.status):'')+'</div>':'')+'</blockquote>';
  }).join('');
  return head+
    (trips.length?table('triplet-table',tcols,trips,{max:520}):'<p class="omics-note">No vector–host triplets in this build.</p>')+
    (quotes?'<h3 style="font-size:14px;color:var(--navy);margin:16px 0 6px">Evidence quotes · 证据原文</h3>'+quotes:'')+
    '<p class="note">Transmission rows come from the <a href="/relations/">Virus–Vector–Host Relations</a> layer. <b>legacy_unverified</b> rows are literature-derived and not re-validated in this build; absence of a row is not evidence of non-transmission.</p>';
}
function renderVectors(v){
  if(!v) return '';
  var head='<div class="statline">'+
    '<span class="stat"><b>'+fmt(v.total)+'</b>'+esc(L('vectors','媒介'))+'</span>'+
    (v.modes&&v.modes.length?'<span class="stat"><b>'+fmt(v.modes.length)+'</b>'+esc(L('transmission modes','传播模式'))+'</span>':'')+
    '</div>';
  var cols=[
    {en:'Vector',zh:'媒介',fmt:function(r){return link('/relations/?q='+encodeURIComponent(r.vector),esc(r.vector));}},
    {en:'Order',zh:'目',k:'order'},
    {en:'Family',zh:'科',k:'family'},
    {en:'Transmission mode',zh:'传播方式',fmt:function(r){return (r.modes||[]).map(function(x){return chip(x,'green');}).join(' ');}},
    {en:'Persistence',zh:'持久性',fmt:function(r){return (r.categories||[]).map(function(x){return chip(x,'amber');}).join(' ');}},
    {en:'Associated hosts',zh:'关联宿主',fmt:function(r){var hs=r.hosts||[];return hs.slice(0,3).map(function(x){return chip(biPick(x));}).join(' ')+(hs.length>3?chip('+'+(hs.length-3),'ghost'):'');}},
    {en:'Evidence',zh:'证据',fmt:function(r){var out=[];if(r.relationships)out.push(fmt(r.relationships)+' rows');if(r.statuses&&r.statuses.length)out.push(chip(r.statuses.join(', '),'ghost'));if((!r.modes||!r.modes.length)&&(!r.categories||!r.categories.length))out.push(chip('association only','amber'));if(r.dois&&r.dois.length)out.push(link(r.dois[0],'DOI ↗'));return out.join(' ');}}
  ];
  var notes='';
  var excluded=v.vectors_excluded_nonvector||v.excluded_nonvector||0;
  if(excluded) notes+='<p class="note">'+fmt(excluded)+' '+esc(L('non-vector/host records excluded.','已排除非媒介/宿主记录。'))+'</p>';
  if(isViroid(CURRENT)&&!(Number(v.total)||0)) notes+='<p class="note">'+esc(L('Viroids are not arthropod-transmitted; vector layer suppressed.','类病毒不经节肢动物传播，媒介层不适用。'))+'</p>';
  return head+table('vector-table',cols,v.rows||[],{max:480})+notes+
    '<p class="note">Source: <a href="/relations/">Virus–Vector–Host Relations</a>. Vector records are evidence of an association, not proof that the species is the principal field vector.</p>';
}
function renderSymptoms(s){
  if(!s) return '';
  var parts=(s.parts||[]).map(function(x){return chip(biPick(x[0])+' · '+x[1],'green');}).join('');
  var terms=(s.terms||[]).map(function(x){return chip(biPick(x[0])+' · '+x[1]);}).join('');
  var head='<div class="statline">'+
    '<span class="stat"><b>'+fmt(s.total)+'</b>'+esc(L('symptom records','症状记录'))+'</span>'+
    '<span class="stat"><b>'+fmt((s.parts||[]).length)+'</b>'+esc(L('plant parts','部位'))+'</span>'+
    '<span class="stat"><b>'+fmt((s.terms||[]).length)+'</b>'+esc(L('symptom terms','症状词'))+'</span></div>'+
    (parts?'<div class="small muted" style="margin:6px 0 3px">'+esc(L('Plant parts','部位'))+'</div><div class="chips" style="margin-bottom:7px">'+parts+'</div>':'')+
    (terms?'<div class="small muted" style="margin:6px 0 3px">'+esc(L('Symptom terms','症状'))+'</div><div class="chips" style="margin-bottom:7px">'+terms+'</div>':'');
  var cols=[
    {en:'Host',zh:'宿主',fmt:function(r){var t=biPick(r.host||r.host_cn||'—');return r.host?link('/relations/?q='+encodeURIComponent(r.host),esc(r.host)):esc(t);}},
    {en:'Family',zh:'科',k:'family'},
    {en:'Part(s)',zh:'部位',fmt:function(r){return (r.parts||[]).map(function(x){return chip(biPick(x),'green');}).join(' ');}},
    {en:'Symptoms',zh:'症状',fmt:function(r){return (r.symptoms||[]).map(function(x){return chip(biPick(x));}).join(' ');}},
    {en:'Evidence',zh:'证据',fmt:function(r){return r.grade?chip(r.grade,GRADE_CLS(r.grade)):'—';}},
    {en:'Source',zh:'来源',fmt:function(r){
      var out=[];if(r.source)out.push(chip(r.source));
      var refs=r.refs||[];
      if(refs.length&&refs[0].u)out.push(link(refs[0].u,'source ↗'));
      if(refs.length>1)out.push(chip('+' +(refs.length-1),'ghost'));
      return out.join(' ');
    }}
  ];
  return head+table('symptom-table',cols,s.rows||[],{max:520})+
    truncNote((s.rows||[]).length,s.total)+
    '<p class="note">'+esc(L('Symptoms can come from more than one host and more than one source. legacy records are older curated entries; verified records passed the source audit. Terms are normalized from source records.','症状可来自多个宿主与多个来源；legacy 为早期人工条目，verified 为通过来源审计的条目；术语按原始记录归一。'))+'</p>';
}
function GRADE_CLS(g){
  g=String(g||'').toLowerCase();
  if(g.indexOf('verified')>=0) return 'green';
  if(g.indexOf('support')>=0||g.indexOf('curat')>=0||g.indexOf('high')>=0) return 'green';
  if(g.indexOf('legacy')>=0) return 'ghost';
  if(g.indexOf('review')>=0||g.indexOf('reject')>=0) return 'amber';
  return '';
}
function photoUrl(u){
  u=String(u==null?'':u).trim();
  // Legacy rows may store data/<dir>/<file> without a leading slash.
  if(/^data\//i.test(u)) u='/'+u;
  u=safeUrl(u);
  if(!u) return '';
  return u.replace('/photos/data/','/data/');
}
function cleanCaption(s){
  return String(s==null?'':s).replace(/\*([^*]+)\*/g,'$1').replace(/\*/g,'').trim();
}
function photoThumbParts(u){
  var s=photoUrl(u);
  if(!s||!/^\/data\//i.test(s)) return {stem:'',ext:''};
  var path=s.split('?')[0].split('#')[0];
  var base=path.split('/').pop()||'';
  var m=base.match(/^(.*)\.([A-Za-z0-9]{1,10})$/);
  var ext=m?String(m[2]).toLowerCase():'';
  var stem=(m?m[1]:base).replace(/[^A-Za-z0-9._-]+/g,'_');
  return {stem:stem,ext:ext};
}
/* Thumbnails are a build artefact (/data/thumbs + manifest.json). Probe once so
   pages without the artefact use the original images instead of 404 storms. */
var PHOTO_THUMBS=null;
function probePhotoThumbs(){
  if(PHOTO_THUMBS!==null) return;
  PHOTO_THUMBS=false;
  try{
    fetch('/data/thumbs/manifest.json',{method:'HEAD',cache:'no-store'}).then(function(r){PHOTO_THUMBS=!!r.ok;}).catch(function(){});
  }catch(e){}
}
function photoThumbUrl(stem,suffix){
  return '/data/thumbs/'+encodeURIComponent(stem)+suffix+'.webp';
}
function pvdbPhotoError(img){
  if(!img) return;
  img.onerror=null;
  var ext=img.getAttribute('data-thumb-ext')||'';
  var orig=img.getAttribute('data-original')||'';
  var stage=img.getAttribute('data-thumb-stage')||'plain';
  var pic=img.parentNode;
  var source=(pic&&pic.tagName==='PICTURE')?pic.querySelector('source'):null;
  if(ext&&stage!=='ext'){
    // A <picture><source> keeps winning the selection; point it at the
    // extension-suffixed thumbs before retrying the img.
    if(source&&source.getAttribute('data-ext-srcset')) source.setAttribute('srcset',source.getAttribute('data-ext-srcset'));
    img.setAttribute('data-thumb-stage','ext');
    img.src=ext;
    img.onerror=function(){pvdbPhotoError(img);};
    return;
  }
  if(source) source.remove();
  if(orig&&img.getAttribute('src')!==orig){
    img.setAttribute('data-thumb-stage','original');
    img.src=orig;
    img.onerror=function(){this.onerror=null;};
  }
}
window.pvdbPhotoError=pvdbPhotoError;
function photoImgHtml(r,cap,i){
  var full=photoUrl(r.full)||photoUrl(r.thumb);
  if(!full) return '<span class="muted small">no image</span>';
  var display=photoUrl(r.thumb)||full;
  var parts=photoThumbParts(r.full||r.thumb);
  var eager=i<6;
  var loading=eager?'eager':'lazy';
  if(!parts.stem||!PHOTO_THUMBS){
    return '<img src="'+esc(display)+'" alt="'+esc(cap||r.id||'photo')+'" width="320" height="240" decoding="async" loading="'+loading+'"'+
      ' data-original="'+esc(full)+'" onerror="this.onerror=null;if(this.dataset.original&&this.getAttribute(\'src\')!==this.dataset.original)this.src=this.dataset.original">';
  }
  var plain320=photoThumbUrl(parts.stem,'_320');
  var plain640=photoThumbUrl(parts.stem,'_640');
  var ext320=parts.ext?photoThumbUrl(parts.stem,'_'+parts.ext+'_320'):'';
  var ext640=parts.ext?photoThumbUrl(parts.stem,'_'+parts.ext+'_640'):'';
  var srcset=plain320+' 320w, '+plain640+' 640w';
  var img='<img src="'+esc(plain320)+'" alt="'+esc(cap||r.id||'photo')+'" width="320" height="240" decoding="async" loading="'+loading+'"'+
    ' data-original="'+esc(full)+'" data-thumb-ext="'+esc(ext320)+'" data-thumb-stage="plain"'+
    ' onerror="pvdbPhotoError(this)">';
  return '<picture><source type="image/webp" srcset="'+esc(srcset)+'" sizes="(max-width:640px) 45vw, 220px" data-ext-srcset="'+
    esc(ext320&&ext640?(ext320+' 320w, '+ext640+' 640w'):'')+'">'+img+'</picture>';
}
document.addEventListener('error',function(e){
  var t=e.target;
  if(t&&t.tagName==='IMG'&&t.dataset.original&&!t.hasAttribute('data-thumb-stage')&&t.getAttribute('src')!==t.dataset.original){
    t.src=t.dataset.original;
  }
},true);
function renderPhotos(p){
  if(!p) return '';
  var sources=(p.sources||[]).map(function(x){return x[0];}).filter(Boolean);
  var missingLicense=(p.rows||[]).some(function(r){return !String(r.license||'').trim();});
  var buttons='<button class="on" onclick="filterPhotos(\'all\',this)">All '+fmt(p.total)+'</button>'+
    sources.map(function(s){return '<button onclick="filterPhotos(\''+esc(s).replace(/'/g,'&#39;')+'\',this)">'+esc(s)+'</button>';}).join('');
  var cards=(p.rows||[]).map(function(r,i){
    var full=photoUrl(r.full)||photoUrl(r.thumb);
    var cap=cleanCaption(r.caption);
    var tags=(r.hosts||[]).slice(0,2).map(function(x){return chip(biPick(x));})
      .concat((r.parts||[]).slice(0,2).map(function(x){return chip(x,'green');})).join(' ');
    return '<div class="photo" data-source="'+esc(r.source)+'">'+
      '<a class="imgbox" href="'+esc(full||'#')+'" target="_blank" rel="noopener">'+
        photoImgHtml(r,cap,i)+
      '</a>'+
      '<div class="cap">'+(cap?'<div>'+esc(cap)+'</div>':'')+
        '<div class="tags">'+tags+'</div>'+
        '<div class="src">'+esc(r.source||'')+(r.id?' · '+esc(r.id):'')+
          (r.page?' · '+link(r.page,'source ↗'):'')+'</div>'+
      '</div></div>';
  }).join('');
  return '<div class="photo-tools">'+buttons+'</div><div class="photo-grid" id="photo-grid">'+cards+'</div>'+
    truncNote((p.rows||[]).length,p.total)+
    '<p class="note">All photos keep their source page. EPPO/DPV plates are reproduced with attribution; book and paper figures are DOI- or page-linked.'+
      (missingLicense?' License varies by source; check the source page. 许可条款因来源而异，请查看来源页。':'')+
      ' <a href="/photos/?q='+encodeURIComponent((CURRENT&&CURRENT.name)||'')+'">Open the photo gallery ↗</a></p>';
}
function filterPhotos(source,btn){
  var grid=document.getElementById('photo-grid');
  if(!grid) return;
  var btns=btn.parentNode.querySelectorAll('button');
  for(var i=0;i<btns.length;i++) btns[i].classList.remove('on');
  btn.classList.add('on');
  var cards=grid.querySelectorAll('.photo');
  var shown=0;
  for(var j=0;j<cards.length;j++){
    var on=source==='all'||cards[j].getAttribute('data-source')===source;
    cards[j].style.display=on?'':'none';
    if(on) shown++;
  }
  announce(shown+' photos shown');
}
function renderRegulations(r){
  if(!r) return '';
  var groups=(r.groups||[]).map(function(x){return chip(x[0]+' · '+x[1],x[0]==='quarantine'?'red':(x[0]==='rnqp'?'amber':''));}).join('');
  var head='<div class="statline">'+
    '<span class="stat"><b>'+fmt(r.total)+'</b>'+esc(L('status rows','状态行'))+'</span>'+
    '<span class="stat"><b>'+fmt((r.rows||[]).reduce(function(a,x){return a+(x.iso3?1:0);},0))+'</b>'+esc(L('rows with ISO3','含 ISO3 代码的记录'))+'</span>'+
    '<span class="stat"><b>'+fmt((r.mentions||[]).length)+'</b>'+esc(L('national-document mentions','法规文件提及'))+'</span></div>'+
    (groups?'<div class="chips" style="margin-bottom:8px">'+groups+'</div>':'');
  var cols=[
    {en:'Country / jurisdiction',zh:'国家/辖区',fmt:function(x){
      var name=x.jurisdiction||x.jurisdiction_id||'—';
      return (x.iso3?link('/country/?iso3='+encodeURIComponent(x.iso3),esc(name)):esc(name))+
        (x.jurisdiction_id?'<div class="small muted">'+esc(x.jurisdiction_id)+'</div>':'');
    }},
    {en:'Authority',zh:'主管机构',k:'authority'},
    {en:'Status',zh:'状态',fmt:function(x){return chip(x.status_raw||'—',x.status_group==='quarantine'?'red':(x.status_group==='rnqp'?'amber':''));}},
    {en:'Group',zh:'分组',k:'status_group',cls:'nowrap'},
    {en:'Year',zh:'年份',k:'year',cls:'nowrap'},
    {en:'Section',zh:'条款',fmt:function(x){return x.section?'<span title="'+esc(x.section)+'">'+esc(clip(x.section,90))+'</span>':'—';}},
    {en:'Plant material',zh:'植物材料',fmt:function(x){return x.plant_material?esc(clip(x.plant_material,80)):'—';}},
    {en:'Source',zh:'来源',fmt:function(x){
      var out=[];if(x.source_url)out.push(link(x.source_url,'regulation ↗'));if(x.match_status)out.push(chip(x.match_status,'ghost'));return out.join(' ');
    }}
  ];
  var mcols=[
    {en:'Country',zh:'国家',k:'country'},
    {en:'Matched text',zh:'命中文本',k:'matched_text'},
    {en:'Evidence',zh:'原文片段',fmt:function(x){return x.evidence?'<span title="'+esc(x.evidence)+'">'+esc(clip(x.evidence,120))+'</span>':'—';}},
    {en:'Document',zh:'文档',fmt:function(x){return x.source_url?link(x.source_url,esc(clip(x.source_file||'document',60))):esc(clip(x.source_file||'—',60));}}
  ];
  return head+table('reg-table',cols,r.rows||[],{max:520,caption:L('Country regulations','各国监管信息')})+
    ((r.mentions&&r.mentions.length)?'<h3 style="font-size:14px;color:var(--navy);margin:16px 0 6px">'+esc(L('National regulation documents','各国法规文件中的提及'))+'</h3>'+
      table('mention-table',mcols,r.mentions,{max:420}):'')+
    truncNote((r.rows||[]).length,r.total)+
    '<p class="note">Official status rows come from the curated regulatory registry (QPests entry-level lists plus official supplements). The document-mention table is name-based evidence from mirrored national regulation files, <b>not</b> a validated legal status. Read the original document before relying on a row.</p>';
}
function renderOutbreaks(o){
  if(!o) return '';
  var sources=(o.sources||[]).map(function(x){return chip(x[0]+' · '+x[1]);}).join('');
  var head='<div class="statline"><span class="stat"><b>'+fmt(o.total)+'</b>'+esc(L('reports','报道'))+'</span>'+
    '<span class="stat"><b>'+fmt((o.rows||[]).filter(function(x){return x.match==='explicit';}).length)+'</b>'+esc(L('explicit taxon match','明确匹配'))+'</span>'+
    '<span class="stat"><b>'+fmt((o.rows||[]).filter(function(x){return x.match==='text';}).length)+'</b>'+esc(L('text mentions','文本提及'))+'</span></div>'+
    (sources?'<div class="chips" style="margin-bottom:8px">'+sources+'</div>':'');
  var cols=[
    {en:'Date',zh:'日期',k:'date',cls:'nowrap'},
    {en:'Country',zh:'国家',fmt:function(x){return x.iso3?link('/country/?iso3='+encodeURIComponent(x.iso3),esc(x.country||x.iso3)):dash(x.country);}},
    {en:'Source',zh:'来源',fmt:function(x){return chip(x.source||'—');}},
    {en:'Type',zh:'类型',k:'type'},
    {en:'Title',zh:'标题',fmt:function(x){return x.url?link(x.url,esc(x.title||x.id)):esc(x.title||x.id);}},
    {en:'Summary',zh:'摘要',fmt:function(x){return x.summary?'<span title="'+esc(x.summary)+'">'+esc(clip(x.summary,180))+'</span>':'—';}},
    {en:'Match',zh:'匹配',fmt:function(x){return chip(x.match==='explicit'?'explicit':'text mention',x.match==='explicit'?'green':'ghost');}}
  ];
  return head+table('outbreak-table',cols,o.rows||[],{max:520})+
    truncNote((o.rows||[]).length,o.total)+
    '<p class="note">Sources: WTO ePing SPS/TBT notifications, EPPO Reporting Service / alerts, IPPC, NAPPO and EFSA. <b>explicit</b> means the record names this virus taxon; <b>text mention</b> means the virus name occurs in the title/summary and the event may be about a different pest. Always open the source link.</p>';
}
function renderControl(c,b){
  if(!c) return '';
  function confLabel(c){
    var m={eppo_quote:['EPPO text','EPPO 原文'],eppo_status:['EPPO status','EPPO 状态'],dpv_text:['DPV text','DPV 原文'],
      vector_db:['Vector DB','媒介库'],rule:['Rule','规则'],design_only:['Design layer','设计层'],design:['Design layer','设计层']};
    return (m[c]?L(m[c][0],m[c][1]):c);
  }
  var strategies=(c.strategies||[]).map(function(s){
    var sname=L(s.name_en||s.name_zh||'', s.name_zh||s.name_en||'');
    var sdesc=L(s.desc_en||s.desc_zh||'', s.desc_zh||s.desc_en||'');
    return '<div class="strat"><div class="sh"><span class="sid">'+esc(s.id)+'</span><b>'+esc(sname)+'</b>'+
      (s.confidence?chip(confLabel(s.confidence),s.confidence==='eppo_quote'?'green':''):'')+'</div>'+
      (sdesc?'<p>'+esc(sdesc)+'</p>':'')+
      (s.quote?'<blockquote>'+esc(s.quote)+(s.source?'<div class="small muted" style="margin-top:3px">'+esc(s.source)+'</div>':'')+'</blockquote>':'')+
      '<div class="meta"><b>'+esc(L('Control-linked records','策略关联记录'))+':</b> '+
        (s.mode?'mode: '+esc(s.mode)+' · ':'')+
        'vectors '+fmt((s.counts||{}).vectors)+' · hosts '+fmt((s.counts||{}).hosts)+
        ' · photos '+fmt((s.counts||{}).photos)+' · triplets '+fmt((s.counts||{}).triplets)+
        (s.eppo_code?' · EPPO '+esc(s.eppo_code):'')+'</div></div>';
  }).join('');
  var cols=[
    {en:'Category',zh:'类别',fmt:function(x){return chip(L(x.category_label_en||x.category_label_zh||x.category||'', x.category_label_zh||x.category_label_en||x.category||''));}},
    {en:'Method',zh:'方法',k:'method_label'},
    {en:'Action',zh:'措施',fmt:function(x){return x.action?'<span title="'+esc(x.action)+'">'+esc(clip(x.action,220))+'</span>':'—';}},
    {en:'Evidence',zh:'证据',fmt:function(x){var out=[];if(x.confidence)out.push(chip(x.confidence,x.confidence.indexOf('design')>=0?'amber':''));if(x.evidence_class)out.push(chip(x.evidence_class,'ghost'));return out.join(' ');}},
    {en:'Source',zh:'来源',fmt:function(x){var out=[];if(x.reference)out.push(esc(clip(x.reference,70)));if(x.url)out.push(link(x.url,'link ↗'));return out.join(' · ');}}
  ];
  return '<p class="note control-scope-note">'+
    '<b>'+esc(L('Count scope:','计数口径：'))+'</b> '+
    esc(L('Top KPIs are whole-profile totals. Counts inside each strategy card are control-linked subsets for that strategy, not whole-profile totals.','顶部 KPI 为全档案总数；每条策略卡内的计数是该策略关联记录的子集，不是全档案总数。'))+
    '</p>'+
    ((c.strategies&&c.strategies.length)?'<h3 style="font-size:14px;color:var(--navy);margin:0 0 8px">'+esc(L('Strategy-first control','策略优先的防控'))+'</h3>'+strategies:'')+
    ((c.records&&c.records.length)?'<h3 style="font-size:14px;color:var(--navy);margin:16px 0 6px">'+esc(L('Control / quarantine measures','防控与检疫措施'))+'</h3>'+table('control-table',cols,c.records,{max:480}):'')+
    truncNote((c.records||[]).length,c.total||(b&&b.counts&&b.counts.control_records))+
    '<p class="note">Records labelled <b>design_only</b> or <b>rule</b> are inferred, not field-validated. Quotes are the EPPO datasheet / DPV sentence that supports the row. This is not drug or antiviral treatment advice.</p>';
}
function sectionsExternalOnly(secs,flag){
  if(flag===true) return true;
  if(!secs||!secs.length) return false;
  return secs.every(function(x){return !String((x&&x.text)||'').trim();});
}
function sectionOutline(secs){
  return '<ul class="acc-outline">'+secs.map(function(x){
    return '<li>'+esc(x.title||'Untitled section')+
      (x.full_text_chars?'<span class="small muted"> · '+fmt(x.full_text_chars)+' chars at source</span>':'')+'</li>';
  }).join('')+'</ul>';
}
function renderDPV(d){
  if(!d) return '';
  var pairs=[
    ['DPV no.',d.no],['Date / 日期',d.date],['Authors / 作者',d.authors],
    ['Family / 科',d.family],['Genus / 属',d.genus],['Species / 种',d.species],
    ['Acronym / 缩写',d.acronym],['Source / 来源',d.url?link(d.url,'DPVweb ↗'):'',true]
  ];
  var secs=d.sections||[];
  if(sectionsExternalOnly(secs,d.external_only)){
    return kvRows(pairs)+sectionOutline(secs)+
      '<p class="note">'+esc(L('Section bodies are not redistributed; read the full record at','分节正文不再转载，请到'))+' '+link(d.url,'DPVweb ↗')+'. '+esc(L('Cite the original DPV author, number and URL.','请引用原始 DPV 作者、编号与 URL。'))+'</p>';
  }
  var ex=secs.filter(function(x){return x.excerpted;}).length;
  var accs=secs.map(function(x,i){
    return '<details class="acc"'+(i===0?' open':'')+'><summary>'+esc(x.title)+(x.excerpted?'<span class="muted small"> \u00b7 excerpt \u00b7 full '+fmt(x.full_text_chars||0)+' chars at source</span>':'')+'</summary><div class="prose">'+prose(x.text)+'</div></details>';
  }).join('');
  return kvRows(pairs)+'<div class="acc-tools"><button class="btn" onclick="toggleAcc(this,true)">Expand all / 展开</button><button class="btn" onclick="toggleAcc(this,false)">Collapse all / 收起</button></div>'+accs+
    '<p class="note">Section bodies are \u2264600-character excerpts for copyright reasons ('+fmt(ex)+' of '+fmt(secs.length)+' sections excerpted); only titles and short quotations are shown \u2014 read the full description at '+link(d.url,'DPVweb \u2197')+'. Cite the original DPV author, number and URL.</p>';
}
function renderEPPO(e){
  if(!e) return '';
  var pairs=[
    ['EPPO code',e.code],['Preferred name / 首选名',e.name],
    ['Taxonomic position / 分类位置',e.taxonomic_position],
    ['Other names / 其他名称',(e.other_names||[]).join('; ')],
    ['References / 参考文献',e.references_count?fmt(e.references_count):''],
    ['Source / 来源',e.url?link(e.url,'EPPO Global Database ↗'):'',true]
  ];
  var secs=e.sections||[];
  if(sectionsExternalOnly(secs,e.external_only)){
    return kvRows(pairs)+sectionOutline(secs)+
      '<p class="note">'+esc(L('Section bodies are not redistributed; read the full record at','分节正文不再转载，请到'))+' '+link(e.url,'EPPO Global Database ↗')+'. '+esc(L('The EPPO record is the regulatory/taxonomic datasheet, not a local prevalence estimate.','EPPO 记录是法规/分类数据表，不是本地流行率估计。'))+'</p>';
  }
  var ex=secs.filter(function(x){return x.excerpted;}).length;
  var accs=secs.map(function(x,i){
    return '<details class="acc"'+(i===0?' open':'')+'><summary>'+esc(x.title)+(x.excerpted?'<span class="muted small"> \u00b7 excerpt \u00b7 full '+fmt(x.full_text_chars||0)+' chars at source</span>':'')+'</summary><div class="prose">'+prose(x.text)+'</div></details>';
  }).join('');
  return kvRows(pairs)+'<div class="acc-tools"><button class="btn" onclick="toggleAcc(this,true)">Expand all / 展开</button><button class="btn" onclick="toggleAcc(this,false)">Collapse all / 收起</button></div>'+accs+
    '<p class="note">Section bodies are \u2264600-character excerpts for copyright reasons ('+fmt(ex)+' of '+fmt(secs.length)+' sections excerpted); read the full datasheet at '+link(e.url,'EPPO Global Database \u2197')+'. Cite EPPO. The EPPO record is the regulatory/taxonomic datasheet, not a local prevalence estimate.</p>';
}
function toggleAcc(btn,open){
  var sec=btn.closest('.sec');
  if(!sec) return;
  var ds=sec.querySelectorAll('details.acc');
  for(var i=0;i<ds.length;i++) ds[i].open=open;
}
function renderLitFigs(rows,b){
  var el=document.getElementById('litfigs-content');
  if(!el) return;
  var items=(rows||[]).filter(function(x){return x.slug===b.slug;});
  if(!items.length){el.innerHTML='<p class="omics-note">No literature figure is indexed for this virus.</p>';return;}
  el.innerHTML='<div class="litfig-grid">'+items.map(function(x){
    var head='<div class="litfig-h"><b>'+esc(x.figure_label||'Figure')+'</b></div>';
    var cap='<div class="litfig-cap">'+esc(x.caption||'')+'</div>';
    var meta='<div class="litfig-meta">'+esc(x.authors||'')+(x.panels?' · panels '+esc(x.panels):'')+' · '+esc(x.license||'')+'</div>';
    var links='<div class="litfig-links"><a href="'+esc(x.figure_url||x.doi_url)+'" target="_blank" rel="noopener">Open figure / article ↗</a>'+(x.doi_url?' · <a href="'+esc(x.doi_url)+'" target="_blank" rel="noopener">DOI ↗</a>':'')+(x.license_url?' · <a href="'+esc(x.license_url)+'" target="_blank" rel="noopener">License ↗</a>':'')+'</div>';
    if(x.reuse==='image'&&x.image_file){
      return '<figure class="litfig-card"><img loading="lazy" src="/data/lit_figures/'+encodeURIComponent(x.image_file)+'" alt="'+esc((x.virus||'')+' — '+(x.figure_label||''))+'">'+head+cap+meta+links+'<div class="litfig-note">'+esc(x.note||'')+'</div></figure>';
    }
    return '<div class="litfig-card litfig-link">'+head+'<div class="litfig-noimg">Image not redistributed<br><span>'+esc(x.license||'')+'</span></div>'+cap+meta+links+'<div class="litfig-note">'+esc(x.note||'')+'</div></div>';
  }).join('')+'</div>';
}
function renderLiterature(l){
  if(!l) return '';
  var m=l.litmin||{};
  var cn=l.cnki||{};
  var cards='<div class="mini-cards">'+
    mini('Papers 文献',fmt(l.papers))+
    mini('Europe PMC',fmt(l.epmc))+
    (cn.count?mini('CNKI 中文',fmt(cn.count)):'')+
    mini('Lit. mentions 提及',fmt(m.mentions))+
    mini('Supported 有证据',fmt(m.supported))+
    mini('Vector 媒介',fmt(m.vector))+
    mini('Host 宿主',fmt(m.host))+
    mini('Impact 影响',fmt(m.impact))+
    mini('Resistance 抗性',fmt(m.resistance))+
    '</div>';
  var links=[];
  if(l.top_doi) links.push(link('https://doi.org/'+l.top_doi,'Top DOI ↗'));
  if(l.top_pmid) links.push(link('https://pubmed.ncbi.nlm.nih.gov/'+l.top_pmid,'Top PMID ↗'));
  if(cn.top_doi) links.push(link('https://doi.org/'+cn.top_doi,'CNKI DOI ↗'));
  if(cn.top_url) links.push(link(cn.top_url,'CNKI ↗'));
  if(CURRENT&&CURRENT.links&&CURRENT.links.literature) links.push(link(CURRENT.links.literature,'Literature tracker ↗'));
  return cards+(links.length?'<div class="chips">'+links.join('')+'</div>':'')+
    '<p class="note">Counts merge the local literature index with Europe PMC and CNKI links. They indicate how much evidence exists, not that every paper is about this exact taxon; open the tracker for titles and claims.</p>';
}

/* ── AI Summary (knowledge RAG, on demand) ───────────────────────────── */
var AI_LAST=null;
/* ── AI Summary (pre-generated static cache + on-demand fallback) ─────── */
var AI_CACHE_BASE='/data/virus_ai_summaries/';
/* ── Historical revision view: active guide (?rev=<full|short sha>) ───── */
function aiGuideRevParam(){
  try{return new URLSearchParams(location.search).get('rev')||'';}catch(err){return '';}
}
function aiGuideMatchRevision(revs,rev){
  if(!revs||!revs.length) return null;
  var want=String(rev||'').trim().toLowerCase();
  if(!want) return null;
  var i,r,sha,short;
  for(i=0;i<revs.length;i++){
    r=revs[i]||{};
    sha=String(r.sha||'').toLowerCase();
    short=String(r.short||'').toLowerCase();
    if((sha&&sha===want)||(short&&short===want)) return r;
  }
  /* prefixes shorter than the stored short sha are common in links */
  if(want.length>=4){
    for(i=0;i<revs.length;i++){
      sha=String((revs[i]||{}).sha||'').toLowerCase();
      if(sha&&sha.indexOf(want)===0) return revs[i];
    }
  }
  return null;
}
/* Deep-merge an overlay snapshot (revision.snapshot) into a guide object.
   Mirrors scripts/build_virus_ai_guide.py:apply_overlay so an old revision
   renders exactly like the merged page did at that commit. */
function applyGuideOverlay(d,ov,meta){
  if(!d||!ov) return d;
  var md,sections=ov.sections||{};
  var byId={};
  (d.sections||[]).forEach(function(s){ if(s&&s.id) byId[s.id]=s; });
  Object.keys(sections).forEach(function(id){
    md=sections[id];
    if(byId[id]&&typeof md==='string'){
      byId[id].markdown=md;
      byId[id].has_ai=false;
    }
  });
  var facts=ov.key_facts||[];
  if(facts.length){
    var list=d.key_facts||[],pos={};
    list.forEach(function(f,idx){ if(f&&f.label) pos[f.label]=idx; });
    facts.forEach(function(f){
      if(!f||!f.label||f.value==null) return;
      var item={label:f.label,value:String(f.value)};
      if(pos[f.label]!=null) list[pos[f.label]]=item;
      else { pos[f.label]=list.length; list.push(item); }
    });
    d.key_facts=list;
  }
  (ov.gaps||[]).forEach(function(g){
    if(typeof g!=='string') return;
    d.gaps=d.gaps||[];
    if(d.gaps.indexOf(g)<0) d.gaps.push(g);
  });
  d.status='community';
  d.community={
    editor:ov.editor||'',
    updated_at:ov.updated_at||'',
    summary:ov.summary||'',
    sources:ov.sources||[],
    base_version:ov.base_version||'',
    reviewed_by:ov.reviewed_by||[],
    reviewed:!!(ov.reviewed_by&&ov.reviewed_by.length),
    file:'content/overlays/'+(d.slug||'')+'.'+(d.lang||'')+'.json'
  };
  if(meta) d.history=meta;
  return d;
}
function aiDbCounts(b){
  b=b||{};
  var c=b.counts||{},g=b.genome||{};
  var out={
    sequences:g.n_full||c.sequences,
    complete_segments:g.n_complete,
    hosts:c.hosts,
    countries:g.n_countries||c.countries,
    vectors:c.vectors,
    papers:paperCount(b),
    diseases:c.diseases,
    photos:c.photos,
    primers:c.primers,
    lamp:c.lamp
  };
  return out;
}
function aiNumberQc(d,b){
  var db=aiDbCounts(b), issues=[];
  var text=(d.sections||[]).map(function(s){return s.markdown||'';}).join('\n');
  function check(re,expected,label){
    if(expected==null) return;
    re.lastIndex=0;
    var m;
    while((m=re.exec(text))){
      var prefix=text.slice(Math.max(0,m.index-120),m.index).toLowerCase();
      var context=text.slice(Math.max(0,m.index-120),m.index+m[0].length+80).toLowerCase();
      if(/(more than|at least|over|nearly|about|approximately|~|>)\s*$/.test(prefix)) continue;
      if(/(germplasm|samples|genotypes|cultivars|virome|plant material|种质|份材料|样本)/.test(context)) continue;
      if(/(different criteria|side by side|whereas|口径不同|并列)/.test(context)) continue;
      if(label==='accessions'&&!/(platform sequence database|database contains|genbank|平台序列库|本地序列库)/.test(context)) continue;
      if(label==='countries'&&!/(platform sequence database|平台序列库)/.test(context)) continue;
      var got=Number(String(m[1]).replace(/,/g,''));
      if(got!==Number(expected)) issues.push(label+' '+got+' != '+expected);
    }
  }
  check(/(\d[\d,]*)\s+accessions\b/gi,db.sequences,'accessions');
  check(/(\d{1,3})\s+countries\b/gi,db.countries,'countries');
  issues=issues.filter(function(x,i){return issues.indexOf(x)===i;});
  return {db_counts:db,number_qc:issues.length?'mismatch':'ok',number_qc_issues:issues};
}
function normalizeAIGuide(d,b){
  if(!d) return d;
  var qc=aiNumberQc(d,b);
  d.db_counts=qc.db_counts;
  d.number_qc=qc.number_qc;
  d.number_qc_issues=qc.number_qc_issues;
  d.modules=(d.modules||[]).map(function(m){
    var n=(m.id==='overview')?1:moduleCount(m.id,b);
    m.count=n;
    m.available=n>0;
    return m;
  });
  return d;
}
function renderAIGuideHtml(d){
  var en=d.lang==='en';
  var facts=(d.key_facts||[]).map(function(x){
    return '<div class="guide-fact"><span>'+esc(x.label)+'</span><b>'+esc(x.value||'—')+'</b></div>';
  }).join('');
  var modules=(d.modules||[]).map(function(m){
    return '<a class="guide-module'+(m.available?'':' off')+'" href="'+esc(m.href)+'">'+
      '<b>'+esc(L(m.label,m.zh||''))+'</b>'+
      '<i>'+fmt(m.count||0)+'</i></a>';
  }).join('');
  var sections=(d.sections||[]).filter(function(s){return s.markdown;}).map(function(s){
    var links=(s.links||[]).map(function(l){
      return '<a href="'+esc(l.href)+'">'+esc(l.label)+' ↗</a>';
    }).join('');
    return '<div class="guide-section"><h3>'+esc(s.title)+'</h3>'+
      mdRender(s.markdown)+
      (links?'<div class="guide-links">'+links+'</div>':'')+'</div>';
  }).join('');
  var dbc=d.db_counts||{};
  var dbDefs=[
    ['sequences',en?'sequences':'序列'],['complete_segments',en?'complete segments':'完整节段'],
    ['hosts',en?'hosts':'宿主'],['countries',en?'countries':'国家'],['vectors',en?'vectors':'媒介'],
    ['papers',en?'papers':'文献'],['diseases',en?'diseases':'病害'],['photos',en?'photos':'图片'],
    ['primers',en?'primers':'引物'],['lamp',en?'LAMP sets':'LAMP 组']
  ];
  var canonical=Object.keys(dbc).length?'<div class="guide-canonical">'+
    '<b>'+esc(en?'Authoritative counts':'权威计数')+'</b>'+
    dbDefs.filter(function(x){return dbc[x[0]]!=null;}).map(function(x){
      return '<span><em>'+esc(x[1])+'</em>'+fmt(dbc[x[0]])+'</span>';
    }).join('')+'</div>':'';
  var qcWarn=d.number_qc==='mismatch'?'<div class="ai-qc-warn" role="alert">'+
    '<b>'+esc(en?'AI narrative contains legacy counts':'AI 正文包含旧计数')+'</b> '+
    '<span>'+esc(en?'The authoritative counts above are the values used by the module tabs. The narrative is collapsed until reviewed.':'以上方权威计数为准；正文已折叠，待复核后再展开。')+'</span>'+
    ((d.number_qc_issues||[]).length?'<div class="small">'+esc(d.number_qc_issues.join(' · '))+'</div>':'')+
    '</div>':'';
  if(d.number_qc==='mismatch'&&sections){
    sections='<details class="guide-qc-details"><summary>'+esc(en?'Show AI narrative flagged by numeric QC':'展开经数字质控标记的 AI 正文')+'</summary>'+sections+'</details>';
  }
  var gaps=(d.gaps||[]).length?'<div class="guide-gaps"><b>'+esc(en?'Data gaps':'数据缺口 / gaps')+'：</b>'+
    d.gaps.map(esc).join(' · ')+'</div>':'';
  var status;
  if(d.status==='community'){
    var reviewed=d.community&&d.community.reviewed;
    status=en?(reviewed?'Community revision (reviewed)':'Community revision (pending review)'):
      (reviewed?'社区修订（已审核）':'社区修订（待审核）');
  }
  else if(d.status==='cached') status=en?(d.ai&&d.ai.translated_from?'Translated AI guide':'Pre-generated AI summary'):'预生成 AI 综述';
  else status=en?'Data template (no AI summary)':'数据模板（未生成 AI 综述）';
  var community='';
  if(d.community){
    var cs=(d.community.sources||[]).map(function(s){
      var url=s.url||(s.doi?'https://doi.org/'+s.doi:'')||(s.pmid?'https://pubmed.ncbi.nlm.nih.gov/'+s.pmid+'/':'');
      return url?'<a href="'+esc(url)+'" target="_blank" rel="noopener">'+esc(s.title||url)+'</a>':esc(s.title||'');
    }).filter(Boolean).join(' · ');
    community='<div class="guide-community"><b>'+esc(en?'Community revision':'社区修订')+'</b> '+
      esc(d.community.editor||'')+(d.community.updated_at?' · '+esc(String(d.community.updated_at).slice(0,10)):'')+
      (d.community.summary?' · '+esc(d.community.summary):'')+
      (cs?'<div class="guide-links">'+cs+'</div>':'')+
      '<div class="guide-links"><a href="/history/?page='+encodeURIComponent(d.slug)+'" data-history-link="1">'+esc(en?'Version history':'查看历史版本')+' ↗</a></div></div>';
  }
  var quality=d.ai&&d.ai.quality?d.ai.quality:null;
  var audit=quality?aiAuditLabel(quality):L('not audited','未审计');
  var modelTxt=(d.ai&&d.ai.model&&d.ai.model!=='unknown')?d.ai.model:L('legacy cache; model not recorded','旧缓存；未记录模型');
  var title=en?'AI full-page guide':'AI 全页导读';
  var sub=en?'Organised around Overview / Sequence / Dossier / Regulation / Control; module and section links open the source views.':
    '按 Overview / Sequence / Dossier / Regulation / Control 五个模块组织；点击模块或小节链接进入原始数据。';
  var note=en?'The AI guide is grounded in database facts and the pre-generated summary; citation numbers [n] map to the AI Summary sources below. It does not replace tables, sequences, regulations or photos — use the module pages for source data.':
    'AI 导读基于库内事实与预生成综述；引用编号 [n] 对应下方 AI Summary 来源。导读不替代原始表格、序列、法规或图片，请以模块页为准。';
  var gh='https://github.com/zhangwenda0518/pvdp';
  var slug=d.slug||'';
  var issue=gh+'/issues/new?title='+encodeURIComponent('[Content] '+slug)+
    '&body='+encodeURIComponent('页面 / Page: '+slug+'\n\n修改小节 / Section:\n\n建议内容 / Suggested text:\n\n依据 / Sources (DOI/PMID/URL/DPV/EPPO):\n');
  var hist=d.history||null;
  var histBanner='';
  var actions;
  if(hist){
    var hshort=esc(hist.short||String(hist.sha||'').slice(0,8)||'——');
    var hdate=esc(String(hist.date||'—').slice(0,10));
    var hauthor=esc(hist.author||'');
    var currentHref='/viruspage/?v='+encodeURIComponent(slug);
    histBanner='<div class="guide-history" role="note">'+
      '<b>'+esc(en?'Historical version':'历史版本')+' '+hshort+'</b>'+
      ' · <span>'+hdate+'</span>'+
      (hauthor?' · <span>'+hauthor+'</span>':'')+
      (hist.message?' · <span class="guide-history-msg">'+esc(hist.message)+'</span>':'')+
      '<div class="guide-links">'+
        '<a href="'+currentHref+'">'+esc(en?'Back to current version':'返回当前版本')+'</a>'+
        '<a href="/history/?page='+encodeURIComponent(slug)+'" data-history-link="1">'+esc(en?'Version history':'历史版本')+' ↗</a>'+
        (hist.sha&&hist.sha!=='worktree'?'<a href="'+gh+'/commit/'+encodeURIComponent(hist.sha)+'" target="_blank" rel="noopener">Git commit ↗</a>':'')+
      '</div></div>';
    actions='<div class="guide-links guide-actions">'+
      '<a href="'+currentHref+'">'+esc(en?'Back to current version':'返回当前版本')+'</a>'+
      '<a href="/history/?page='+encodeURIComponent(slug)+'" data-history-link="1">'+esc(en?'Version history':'历史版本')+' ↗</a>'+
      '</div>';
  }else{
    actions='<div class="guide-links guide-actions">'+
      '<a href="/history/?page='+encodeURIComponent(slug)+'" data-history-link="1">'+esc(en?'Version history':'历史版本')+' ↗</a>'+
      '<a href="'+issue+'" target="_blank" rel="noopener">'+esc(en?'Suggest edit':'建议修改')+' ↗</a>'+
      '<a href="'+gh+'/blob/main/content/overlays/README.md" target="_blank" rel="noopener">'+esc(en?'How to edit / PR':'如何修订 / PR')+' ↗</a>'+
      '</div>';
  }
  return histBanner+'<div class="guide-head"><div><b>'+esc(title)+'</b> <span class="guide-badge">'+esc(status)+'</span>'+
    (audit?' <span class="guide-badge">'+esc(en?'citation audit: ':'引文审计：')+esc(audit)+'</span>':'')+
    ' <span class="guide-badge">'+esc(en?'model: ':'模型：')+esc(modelTxt)+'</span></div>'+
    '<div class="guide-sub">'+esc(sub)+'</div>'+actions+'</div>'+
    '<div class="guide-facts">'+facts+'</div>'+
    '<div class="guide-modules">'+modules+'</div>'+
    canonical+qcWarn+community+sections+gaps+
    '<p class="note">'+esc(note)+'</p>';
}
var HISTORY_ROUTE_OK=null;
function historyFallback(root,d){
  if(!root||!d||!d.slug) return;
  function rewrite(){
    var lang=d.lang||'en';
    var gh='https://github.com/zhangwenda0518/pvdp/commits/main/docs/data/virus_ai_guides/'+
      encodeURIComponent(d.slug+'.'+lang+'.json');
    Array.prototype.forEach.call(root.querySelectorAll('[data-history-link]'),function(a){
      a.href=gh;a.target='_blank';a.rel='noopener';
      a.title='Custom history page unavailable; open generated-guide history on GitHub';
    });
  }
  if(HISTORY_ROUTE_OK===false){rewrite();return;}
  if(HISTORY_ROUTE_OK===true) return;
  fetch('/history/',{method:'HEAD',cache:'no-store'}).then(function(r){
    HISTORY_ROUTE_OK=r.ok;
    if(!r.ok) rewrite();
  }).catch(function(){HISTORY_ROUTE_OK=false;rewrite();});
}
function loadAIGuide(b){
  var el=document.getElementById('ai-guide');
  if(!el||!b||!b.slug) return;
  function openDetail(){
    var det=document.getElementById('ai-detail');
    if(det) det.open=true;
  }
  var sel=document.getElementById('ai-lang');
  var lang=(sel&&sel.value)||((window.PVDB_i18n&&typeof window.PVDB_i18n.lang==='function')?window.PVDB_i18n.lang():'zh');
  var langs=(lang==='zh')?['zh']:[lang,'zh'];
  var rev=aiGuideRevParam();
  el.innerHTML='';
  function showGuide(d){
    d=normalizeAIGuide(d,b);
    el.innerHTML=renderAIGuideHtml(d);
    historyFallback(el,d);
    var det=document.getElementById('ai-detail');
    if(det) det.open=false;
    Array.prototype.forEach.call(el.querySelectorAll('.cite a'),function(a){
      a.addEventListener('click',openDetail);
    });
  }
  function loadWithRev(d,guideLang){
    if(!rev){ showGuide(d); return; }
    fetch('/data/content_history/'+encodeURIComponent(b.slug)+'.'+guideLang+'.json',{cache:'no-store'})
      .then(function(r){
        if(r.status===404) return null;
        if(!r.ok) throw new Error('HTTP '+r.status);
        return r.json();
      })
      .then(function(h){
        var one=h?aiGuideMatchRevision(h.revisions,rev):null;
        if(one){
          applyGuideOverlay(d,one.snapshot||{},{
            sha:one.sha||'',short:one.short||'',author:one.author||'',
            date:one.date||'',message:one.message||''
          });
        }else{
          try{console.info('[ai-guide] revision not found: '+rev);}catch(err){}
        }
        showGuide(d);
      })
      .catch(function(){
        try{console.info('[ai-guide] history fetch failed; showing current version');}catch(err){}
        showGuide(d);
      });
  }
  function attempt(i){
    if(i>=langs.length) return;
    var guideLang=langs[i];
    fetch('/data/virus_ai_guides/'+encodeURIComponent(b.slug)+'.'+guideLang+'.json',{cache:'no-store'})
      .then(function(r){
        if(r.status===404) return null;
        if(!r.ok) throw new Error('HTTP '+r.status);
        return r.json();
      })
      .then(function(d){
        if(!d){ attempt(i+1); return; }
        loadWithRev(d,guideLang);
      })
      .catch(function(){ attempt(i+1); });
  }
  attempt(0);
}
/* ── Overview: /taxa/ species AI Summary (shared guide bundle + visuals) ──
   The overview reuses the exact AI Summary data that /taxa/ renders:
   /data/virus_ai_guides/<slug>.<lang>.json, the species top hosts/countries,
   the geographic map, genome map, symptom photos, 3D viewer and [n]/[E#]
   citation list. Old DPV/EPPO/Literature detail sections are replaced by
   compact link cards in renderRecordLinks below. */
var OV_AI_SEQ=0;
var OV_AI_GUIDES={};
var OV_AI_TAXA={};
var OV_AI_COUNTRY_NAMES=null;
var OV_AI_COUNTRY_PROMISE=null;
var OV_AI_WORLD=null;
var OV_AI_WORLD_PROMISE=null;

function ovAiLang(){
  var lang='zh';
  try{ if(window.PVDB_i18n&&typeof window.PVDB_i18n.lang==='function') lang=window.PVDB_i18n.lang(); }catch(e){}
  return lang==='en'?'en':'zh';
}
function ovAiNorm(s){
  return String(s==null?'':s).toLowerCase()
    .replace(/\([^)]*\)/g,' ')
    .normalize('NFKD').replace(/[\u0300-\u036f]/g,'')
    .replace(/[^a-z0-9]+/g,' ').trim();
}
function ovAiCountryName(iso){
  iso=String(iso==null?'':iso).toUpperCase();
  if(!iso) return '';
  var names=OV_AI_COUNTRY_NAMES||{};
  return names[iso]||iso;
}
function ovAiLoadCountryNames(){
  if(OV_AI_COUNTRY_NAMES) return Promise.resolve(OV_AI_COUNTRY_NAMES);
  if(OV_AI_COUNTRY_PROMISE) return OV_AI_COUNTRY_PROMISE;
  OV_AI_COUNTRY_PROMISE=fetchOptional('/data/country_names.json').then(function(d){
    OV_AI_COUNTRY_NAMES=(d&&d.names)||{};
    return OV_AI_COUNTRY_NAMES;
  }).catch(function(){ OV_AI_COUNTRY_PROMISE=null; return {}; });
  return OV_AI_COUNTRY_PROMISE;
}
function ovAiLoadWorld(){
  if(OV_AI_WORLD) return Promise.resolve(OV_AI_WORLD);
  if(OV_AI_WORLD_PROMISE) return OV_AI_WORLD_PROMISE;
  OV_AI_WORLD_PROMISE=fetchOptional('/data/world.json').then(function(d){
    OV_AI_WORLD=d;
    return d;
  }).catch(function(){ OV_AI_WORLD_PROMISE=null; return null; });
  return OV_AI_WORLD_PROMISE;
}
function ovAiFetchGuide(slug,lang){
  var key=slug+'.'+lang;
  if(OV_AI_GUIDES[key]) return OV_AI_GUIDES[key];
  var p=fetchOptional('/data/virus_ai_guides/'+encodeURIComponent(slug)+'.'+encodeURIComponent(lang)+'.json')
    .then(function(d){
      if(d) return d;
      var other=lang==='en'?'zh':'en';
      return fetchOptional('/data/virus_ai_guides/'+encodeURIComponent(slug)+'.'+encodeURIComponent(other)+'.json')
        .then(function(x){ if(x) x._lang=other; return x; });
    });
  OV_AI_GUIDES[key]=p;
  p.catch(function(){ delete OV_AI_GUIDES[key]; });
  return p;
}
function ovAiFetchTaxon(slug){
  if(OV_AI_TAXA[slug]) return OV_AI_TAXA[slug];
  var p=fetchOptional('/data/taxa/species/'+encodeURIComponent(slug)+'.json').catch(function(){return null;});
  OV_AI_TAXA[slug]=p;
  return p;
}
function ovAiBarChart(title, rows, labelFn){
  if(!rows||!rows.length) return '';
  var max=0;
  rows.slice(0,7).forEach(function(row){ max=Math.max(max,Number(row.count||0)); });
  if(!max) return '';
  return '<div class="ai-chart"><h4>'+esc(title)+'</h4>'+
    rows.slice(0,7).map(function(row){
      var count=Number(row.count||0);
      return '<div class="ai-bar"><span class="ai-bar-label">'+esc(labelFn(row))+
        '</span><span class="ai-bar-track"><i style="width:'+
        Math.max(2,Math.round(count/max*100))+'%"></i></span><b>'+
        fmt(count)+'</b></div>';
    }).join('')+'</div>';
}
function ovAiCharts(record, taxon, b){
  var hosts=(taxon&&taxon.top_hosts)||[];
  if(!hosts.length){
    hosts=((b&&b.hosts&&b.hosts.rows)||[]).slice()
      .sort(function(a,c){return (c.records||0)-(a.records||0);})
      .map(function(h){return {name:h.host||'',count:h.records||0};})
      .filter(function(x){return x.name;});
  }
  var countries=(taxon&&taxon.top_countries)||(b&&b.countries_top)||[];
  var h=ovAiBarChart('主要宿主 · Top hosts',hosts,function(row){return row.name||'';});
  var c=ovAiBarChart('主要国家/地区 · Top countries',countries,function(row){return ovAiCountryName(row.iso3);});
  return h||c?'<div class="ai-charts">'+h+c+'</div>':'';
}
function ovAiMapSvg(record, world){
  var tops=((record&&record.top_countries)||[]).filter(function(row){return Number(row.count||0)>0;});
  if(!world||!(world.features||[]).length||!tops.length) return '';
  var aliases={
    'united states of america':'united states','czechia':'czech republic',
    'russian federation':'russia','republic of korea':'south korea',
    'democratic people s republic of korea':'north korea',
    'iran islamic republic of':'iran','viet nam':'vietnam',
    'lao people s democratic republic':'laos','republic of moldova':'moldova',
    'united republic of tanzania':'tanzania','bolivia plurinational state of':'bolivia',
    'venezuela bolivarian republic of':'venezuela','syrian arab republic':'syria',
    'taiwan province of china':'taiwan'
  };
  var active={};
  tops.forEach(function(row){
    var name=ovAiNorm(ovAiCountryName(row.iso3));
    active[name]=row.count;
    if(aliases[name]) active[aliases[name]]=row.count;
  });
  function px(lon){ return (Number(lon)+180)/360*720; }
  function py(lat){ return (90-Number(lat))/180*360; }
  function ringPath(ring){
    return ring.map(function(pt,i){
      return (i?'L':'M')+px(pt[0]).toFixed(1)+','+py(pt[1]).toFixed(1);
    }).join(' ')+'Z';
  }
  var paths=[];
  (world.features||[]).forEach(function(feature){
    var props=feature.properties||{};
    var name=ovAiNorm(props.name||'');
    var count=active[name];
    var geom=feature.geometry||{};
    var rings=[];
    if(geom.type==='Polygon') rings=[geom.coordinates];
    if(geom.type==='MultiPolygon') rings=geom.coordinates;
    if(!rings.length) return;
    var d=rings.map(function(poly){
      return (poly||[]).map(ringPath).join(' ');
    }).join(' ');
    paths.push('<path d="'+d+'" fill="'+(count?'#4c8bb8':'#e7eef4')+
      '" stroke="#fff" stroke-width="0.6"><title>'+esc(props.name||'')+
      (count?' · '+fmt(count):'')+'</title></path>');
  });
  if(!paths.length) return '';
  return '<svg class="ai-map" viewBox="0 0 720 360" role="img" aria-label="Geographic distribution">'+
    paths.join('')+'</svg>';
}
function profileMapGrid(manifest){
  const parts=manifest&&manifest.segments;
  if(!manifest||!manifest.panel||!Array.isArray(parts)||parts.length<2||!parts.every(p=>p&&p.svg&&p.svg!==manifest.panel))return '';
  const panel='/data/genome_maps/'+esc(manifest.panel);
  const cards=parts.map((p,i)=>{
    const file=String(p.svg).split('/').pop().replace(/[.]svg$/i,'');
    const name=p.segment||p.label||(/^(dna|rna)[-_]?[a-z0-9]+$/i.test(file)?file.toUpperCase():L('Segment ','节段 ')+(i+1));
    const url='/data/genome_maps/'+esc(p.svg);
    const meta=[p.length?fmt(p.length)+' nt':'',p.n_cds!=null?fmt(p.n_cds)+' CDS':''].filter(Boolean).join(' · ');
    return '<a class="vp-seg" target="_blank" rel="noopener" href="'+url+'">'+
      '<span class="vp-seg-name">'+esc(name)+'<span aria-hidden="true">↗</span></span>'+
      '<img decoding="async" loading="lazy" src="'+url+'" alt="'+esc(L('Genome map','基因组图谱')+' '+name)+'">'+
      '<span class="vp-seg-caption"><strong>'+esc(p.accession||'')+'</strong><span>'+esc(meta)+'</span></span></a>';
  }).join('');
  return '<div class="ai-visual-card wide vp-segments"><div class="vp-seg-heading"><h4>'+L('Genome map','基因组图谱')+' <small>'+parts.length+L(' segments',' 个节段')+'</small></h4><a href="'+panel+'" target="_blank" rel="noopener">'+L('Full map ↗','查看全图 ↗')+'</a></div><div class="vp-seg-grid" data-size="'+parts.length+'">'+cards+'</div><p class="muted">'+L('GBdraw · Representative RefSeq records. Select a segment to open the original SVG.','GBdraw · 基于代表性 RefSeq 记录绘制。点击节段查看原始 SVG。')+'</p></div>';
}
function ovAiGenomeSvg(manifest){
  if(!manifest) return '';
  if(manifest.panel) return manifest.panel;
  var segs=manifest.segments||[];
  for(var i=0;i<segs.length;i++){ if(segs[i]&&segs[i].svg) return segs[i].svg; }
  return '';
}
/* ---- AI Summary: inline protein-structure table (replaces the atlas iframe) ---
 * The card lists one best model per protein product and links "More" to the
 * full 3D library, so the profile page keeps its layout instead of embedding a
 * second website inside an iframe.
 * -------------------------------------------------------------------------- */

var OV_AI_STRUCT_LIMIT=8;
function ovAiStructKey(p){
  var k=String((p&&p.product)||'').trim().toLowerCase();
  return (k===''||k==='na'||k==='none'||k==='unknown')?'__other__':k;
}
function ovAiPickStructRows(rows){
  var sorted=(rows||[]).slice().sort(function(a,c){
    var pa=(a&&a.plddt!=null&&isFinite(Number(a.plddt)))?Number(a.plddt):-1;
    var pc=(c&&c.plddt!=null&&isFinite(Number(c.plddt)))?Number(c.plddt):-1;
    if(pa!==pc) return pc-pa;
    return String((a&&a.product)||'').localeCompare(String((c&&c.product)||''));
  });
  var seen={}, out=[];
  sorted.forEach(function(p){
    if(!p||(!p.fas&&!p.acc)) return;
    var key=(p.segment||'')+'|'+ovAiStructKey(p);
    if(seen[key]) return;
    seen[key]=1;
    out.push(p);
  });
  return out.slice(0,OV_AI_STRUCT_LIMIT);
}
function ovAiDominantSpecies(rows){
  var counts={}, order=[];
  (rows||[]).forEach(function(p){
    var sp=String((p&&p.viewer_species)||'').trim();
    if(!sp) return;
    if(!counts[sp]) order.push(sp);
    counts[sp]=(counts[sp]||0)+1;
  });
  var best='', n=0;
  order.forEach(function(sp){ if(counts[sp]>n){ best=sp; n=counts[sp]; } });
  return best;
}
function ovAiStructViewerHref(p, species){
  var sp=String((p&&p.viewer_species)||species||'').trim();
  var qs=[];
  if(sp) qs.push('species='+encodeURIComponent(sp));
  if(p&&p.fas) qs.push('fas='+encodeURIComponent(p.fas));
  return '/structures3d/rvpsd.html'+(qs.length?'?'+qs.join('&'):'');
}
function ovAiPlddtHtml(v){
  if(v==null||v==='') return '—';
  var n=Number(v);
  if(!isFinite(n)) return '—';
  var cls=n>=90?'pl-vh':(n>=70?'pl-hi':(n>=50?'pl-mid':'pl-lo'));
  return '<span class="'+cls+'">'+n.toFixed(1)+'</span>';
}
// The overview uses the same verified subset as the structure library.
var ovLibraryByLabel;
function ovAiResolveStructures(slug,b,record,taxon){
  if(!ovLibraryByLabel){
    ovLibraryByLabel=fetch('/structures3d/data/structures_best.json?v=20261220seg')
      .then(function(r){if(!r.ok) throw Error('Library '+r.status);return r.json();})
      .then(function(data){
        var index=new Map();
        data.species.forEach(function(group){
          [group.name].concat(group.profile_links||[]).forEach(function(label){index.set(label,group);});
        });
        return index;
      }).catch(function(err){ovLibraryByLabel=null;throw err;});
  }
  return ovLibraryByLabel.then(function(index){
    var label=(b&&b.ictv)||(record&&record.ictv)||(taxon&&taxon.ictv)||(record&&record.name);
    var group=index.get(label);
    return group ? {source:'library',rows:group.proteins,total:group.count,viewerSpecies:group.name} : null;
  });
}
function ovAiStructuresPlaceholder(){
  var desc=esc(L('Protein structure models load when this block becomes visible.',
    '蛋白结构模型将在该区块进入可视区域时加载。'));
  return '<div class="ai-visual-card wide" id="ov-ai-structures-host" data-structures-state="idle">'+
    '<div class="ai-visual-head"><h4>3D protein structures</h4>'+
    '<a class="ai-visual-more" href="/structures3d/rvpsd.html" target="_blank" rel="noopener">'+
    esc(L('Open the full 3D structure library','打开完整 3D 结构库'))+' ↗</a></div>'+
    '<p class="muted ov-ai-struct-msg">'+desc+'</p>'+
    '<p><button type="button" data-ov-struct-load="1">'+
    esc(L('Show protein structures','加载蛋白结构'))+'</button></p></div>';
}
function ovAiStructuresHtml(data, b, record){
  var rows=ovAiPickStructRows(data&&data.rows);
  var total=(data&&data.total)||((data&&data.rows)||[]).length||0;

  if(!total&&!rows.length) return '';
  var viewerSpecies=(data&&data.viewerSpecies)||ovAiDominantSpecies(rows)||
    (record&&record.name)||(b&&b.ictv)||(b&&b.name)||'';
  var more='/structures3d/rvpsd.html'+(viewerSpecies?'?species='+encodeURIComponent(viewerSpecies):'');
  var desc=esc(L('Verified library files. Up to 8 entries by segment and product.',
    '已核实的结构库文件，按节段及蛋白产物展示，最多 8 条。'));
  var html='<div class="ai-visual-card wide"><div class="ai-visual-head"><h4>3D protein structures</h4>'+
    '<a class="ai-visual-more" href="'+esc(more)+'" target="_blank" rel="noopener">'+
    esc(L('More','更多'))+(total?esc(L(' (all '+fmt(total)+')','（全部 '+fmt(total)+' 条）')):'')+' ↗</a></div>'+
    '<p class="muted">'+desc+'</p>';
  if(rows.length){
    html+='<div class="table-wrap"><table class="ai-struct-table"><caption class="sr-only">Representative protein structures</caption><thead><tr>'+
      '<th scope="col">'+esc(L('Protein','蛋白'))+'</th><th scope="col">'+esc(L('Accession','编号'))+'</th>'+
      '<th scope="col" class="num">pLDDT</th><th scope="col">'+esc(L('Host','宿主'))+'</th>'+
      '<th scope="col">3D</th></tr></thead><tbody>'+
      rows.map(function(p){
        var product=esc([p.segment,p.product].filter(Boolean).join(' · ')||'—');
        var acc=p.acc&&!p.acc.includes('_prot_')?('<a href="https://www.ncbi.nlm.nih.gov/protein/'+
          encodeURIComponent(p.acc)+'" target="_blank" rel="noopener">'+esc(p.acc)+'</a>'):'—';
        var host=p.host?esc(clip(String(p.host).replace(/_/g,' '),32)):'—';
        var href=ovAiStructViewerHref(p, viewerSpecies);
        return '<tr><td>'+product+'</td><td>'+acc+'</td><td class="num">'+ovAiPlddtHtml(p.plddt)+
          '</td><td>'+host+'</td><td><a href="'+esc(href)+
          '" target="_blank" rel="noopener" title="Open 3D model">3D ↗</a></td></tr>';
      }).join('')+'</tbody></table></div>';
  }
  html+='<p class="muted">'+esc(L('Click 3D to open a model in a new window; More opens the full 3D structure library.',
    '点击 3D 在新窗口打开对应模型；更多进入完整 3D 结构库。'))+'</p></div>';
  return html;
}
function ovAiVisualsHtml(b, record, world, manifest, structures){
  var html='';
  var mapSvg=ovAiMapSvg(record, world);
  if(mapSvg){
    html+='<div class="ai-visual-card wide"><h4>Geographic distribution</h4>'+
      mapSvg+'<p class="muted">按本地记录数高亮主要国家/地区；灰色表示当前记录中没有该国数据。</p></div>';
  }
  var svg=ovAiGenomeSvg(manifest),grid=profileMapGrid(manifest);
  if(grid){html+=grid;}else if(svg){
    html+='<div class="ai-visual-card wide"><h4>Genome map</h4>'+
      '<a href="/data/genome_maps/'+esc(svg)+'" target="_blank" rel="noopener">'+
      '<img loading="lazy" src="/data/genome_maps/'+esc(svg)+
      '" alt="Genome map for '+esc(record.name||b.name||'')+'"></a>'+
      '<p class="muted">由 gbdraw 根据代表性 RefSeq 记录生成；点击查看原图。</p></div>';
  }
  var photos=((b&&b.photos&&b.photos.rows)||[]).filter(function(x){return x&&(x.thumb||x.full);}).slice(0,4);
  if(photos.length){
    html+='<div class="ai-visual-card wide"><h4>Symptom photos</h4><div class="ai-photo-grid">'+
      photos.map(function(photo){
        var full=photo.full||photo.thumb;
        return '<a href="'+esc(full)+'" target="_blank" rel="noopener">'+
          '<img loading="lazy" src="'+esc(photo.thumb||full)+'" alt="'+
          esc(photo.caption||record.name||b.name||'')+'"><span>'+
          esc(clip(photo.caption||photo.source||'photo',90))+'</span></a>';
      }).join('')+'</div></div>';
  }
  var structHtml=structures===undefined
    ? ovAiStructuresPlaceholder()
    : ovAiStructuresHtml(structures, b, record);
  if(structHtml) html+=structHtml;
  return html;
}
function ovAiMdInline(text, ctx){
  var safe=esc(text);
  safe=safe.replace(/\*\*([^*\n]+)\*\*/g,'<strong>$1</strong>')
    .replace(/\*([^*\n]+)\*/g,'<em>$1</em>');
  if(!ctx) return safe;
  return safe.replace(/\[(E\d+|\d{1,3})\]/g,function(match,key){
    var isEvidence=key.charAt(0)==='E';
    var item=null;
    if(isEvidence) item=(ctx.evidence||[]).filter(function(row){return String(row.id)===key;})[0];
    else item=(ctx.sources||[]).filter(function(row){return String(row.ref)===key;})[0];
    var title=isEvidence?'Evidence '+key:'Source ['+key+']';
    if(item){
      title+=' · '+(item.title||item.source||'');
      if(item.section) title+=' · '+item.section;
      if(item.text) title+=' — '+String(item.text).slice(0,240);
    }
    var href=isEvidence?'#ai-evidence-'+key:'#ai-source-'+key;
    return '<a class="cite" href="'+href+'" title="'+esc(title)+
      '" data-cite="'+esc(key)+'"><sup>['+esc(key)+']</sup></a>';
  });
}
function ovAiMdGuide(text, ctx){
  var lines=String(text==null?'':text).split(/\r?\n/);
  var out=[],i=0;
  function inline(s){ return ovAiMdInline(s,ctx); }
  function cells(row){
    return row.trim().replace(/^\|/,'').replace(/\|$/,'').split('|').map(function(c){return c.trim();});
  }
  function isSep(row){
    return /^\s*\|?[\s:|-]+\|?\s*$/.test(row)&&row.indexOf('-')>=0;
  }
  while(i<lines.length){
    var line=lines[i];
    if(/^\s*```/.test(line)){
      var code=[];i++;
      while(i<lines.length&&!/^\s*```/.test(lines[i])){ code.push(lines[i]);i++; }
      if(i<lines.length) i++;
      out.push('<pre class="ai-code">'+esc(code.join('\n'))+'</pre>');
      continue;
    }
    if(/^\s*\|/.test(line)){
      var rows=[];
      while(i<lines.length&&/^\s*\|/.test(lines[i])){ rows.push(lines[i]);i++; }
      if(rows.length){
        var head=cells(rows[0]);
        var body=rows.slice(1).filter(function(row){return !isSep(row);});
        out.push('<table><thead><tr>'+head.map(function(c){return '<th>'+inline(c)+'</th>';}).join('')+
          '</tr></thead><tbody>'+body.map(function(row){
            return '<tr>'+cells(row).map(function(c){return '<td>'+inline(c)+'</td>';}).join('')+'</tr>';
          }).join('')+'</tbody></table>');
      }
      continue;
    }
    if(/^\s*[-*]\s+/.test(line)){
      var items=[];
      while(i<lines.length&&/^\s*[-*]\s+/.test(lines[i])){
        items.push(lines[i].replace(/^\s*[-*]\s+/,''));i++;
      }
      out.push('<ul>'+items.map(function(item){return '<li>'+inline(item)+'</li>';}).join('')+'</ul>');
      continue;
    }
    if(/^\s*#{3,6}\s+/.test(line)){
      var level=Math.min(6,line.match(/^\s*(#+)/)[1].length);
      out.push('<h'+level+'>'+inline(line.replace(/^\s*#+\s+/,''))+'</h'+level+'>');
      i++;
      continue;
    }
    if(/^\s*::/.test(line)){ i++; continue; }
    if(!line.trim()){ i++; continue; }
    var para=[];
    while(i<lines.length&&lines[i].trim()&&!/^\s*(```|\||[-*]\s+|#{3,6}\s+|::)/.test(lines[i])){
      para.push(lines[i]);i++;
    }
    out.push('<p>'+inline(para.join(' '))+'</p>');
  }
  return out.join('');
}
function ovAiBindCitations(root){
  if(!root) return;
  Array.prototype.forEach.call(root.querySelectorAll('a.cite'),function(a){
    a.addEventListener('click',function(ev){
      ev.preventDefault();
      var targetId=(a.getAttribute('href')||'').replace(/^#/,'');
      var details=document.getElementById('ai-sources');
      if(details) details.open=true;
      var target=document.getElementById(targetId);
      if(target){
        target.scrollIntoView({behavior:'smooth',block:'center'});
        target.classList.add('cite-flash');
        setTimeout(function(){ target.classList.remove('cite-flash'); },1600);
      }
    });
  });
}
function ovAiBuildRecord(b,taxon){
  var t=taxon||{};
  var names=t.names||{};
  return {
    slug:b.slug,
    name:t.name||b.ictv||b.name||'',
    ictv:names.ictv||b.ictv||'',
    names:names,
    synonyms:(t.synonyms||b.synonyms||[]),
    top_hosts:(t.top_hosts||[]),
    top_countries:(t.top_countries||b.countries_top||[]),
    counts:(t.counts||b.counts||{})
  };
}
function ovAiSummaryHtml(b,data){
  var guide=data.guide;
  var lang=data.lang||ovAiLang();
  var record=ovAiBuildRecord(b,data.taxon);
  var sources=(guide.ai&&guide.ai.sources)||[];
  var evidence=guide.evidence||[];
  var ctx={sources:sources,evidence:evidence};
  var html=ovAiCharts(record,data.taxon,b);
  var visuals=ovAiVisualsHtml(b,record,data.world,data.genomeMap,data.structures);
  if(visuals) html+='<div class="ai-visuals">'+visuals+'</div>';
  html+=(guide.sections||[]).filter(function(section){return section&&section.markdown;}).map(function(section){
    return '<h3 class="ai-sec-h">'+esc(section.title||'')+'</h3>'+
      '<div class="ai-body">'+ovAiMdGuide(section.markdown,ctx)+'</div>';
  }).join('');
  if(sources.length||evidence.length){
    html+='<details class="ai-sources" id="ai-sources"><summary>Sources & evidence（'+
      (sources.length+evidence.length)+'）</summary>';
    if(sources.length){
      html+='<h4>文献来源 [n]</h4><ol>'+sources.map(function(src,idx){
        var url=src.url||(src.doi?'https://doi.org/'+src.doi:'');
        var text=src.title||src.source||src.doi||'';
        var ref=src.ref||(idx+1);
        return '<li id="ai-source-'+esc(ref)+'">['+esc(ref)+'] '+
          (url?'<a href="'+esc(url)+'" target="_blank" rel="noopener">'+esc(text)+' ↗</a>':esc(text))+'</li>';
      }).join('')+'</ol>';
    }
    if(evidence.length){
      html+='<h4>证据包 [E#]</h4><ol>'+evidence.map(function(src){
        var url=src.url||(src.doi?'https://doi.org/'+src.doi:'');
        return '<li id="ai-evidence-'+esc(src.id)+'"><b>['+esc(src.id)+']</b> '+
          esc(src.title||'')+(src.section?' · '+esc(src.section):'')+
          (url?' · <a href="'+esc(url)+'" target="_blank" rel="noopener">来源 ↗</a>':'')+'</li>';
      }).join('')+'</ol>';
    }
    html+='</details>';
  }
  html+='<div class="wiki-attrib">AI Summary 依据平台数据库、ICTV/DPV/EPPO 与知识库证据生成；上标 [n]/[E#] 可悬停查看、点击跳到下方来源。</div>';
  return html;
}
function ovAiBindLazyStructures(root,b,record,taxon,slug,seq){
  var host=root.querySelector('#ov-ai-structures-host');
  if(!host) return;
  var started=false;
  function stillCurrent(){
    return seq===OV_AI_SEQ && CURRENT && CURRENT.slug===slug && host.isConnected;
  }
  function load(){
    if(started) return;
    started=true;
    host.setAttribute('data-structures-state','loading');
    var btn=host.querySelector('[data-ov-struct-load]');
    var msg=host.querySelector('.ov-ai-struct-msg');
    if(btn){ btn.disabled=true; btn.textContent=L('Loading protein structures…','正在加载蛋白结构…'); }
    if(msg) msg.textContent=L('Loading protein structures…','正在加载蛋白结构…');
    ovAiResolveStructures(slug,b,record,taxon).then(function(structures){
      if(!stillCurrent()) return;
      if(!structures){ host.remove(); return; }
      var html=ovAiStructuresHtml(structures,b,record);
      if(!html){ host.remove(); return; }
      var tmp=document.createElement('div');
      tmp.innerHTML=html;
      var card=tmp.firstElementChild;
      if(card) host.replaceWith(card); else host.remove();
    }).catch(function(){
      if(!stillCurrent()) return;
      started=false;
      host.setAttribute('data-structures-state','error');
      if(msg) msg.textContent=L('Protein structures could not be loaded.','蛋白结构加载失败。');
      if(btn){ btn.disabled=false; btn.textContent=L('Retry protein structures','重试加载蛋白结构'); }
    });
  }
  var btn=host.querySelector('[data-ov-struct-load]');
  if(btn) btn.addEventListener('click',load);
  if('IntersectionObserver' in window){
    var io=new IntersectionObserver(function(entries){
      if(entries.some(function(e){return e.isIntersecting;})){
        io.disconnect();
        load();
      }
    },{rootMargin:'320px'});
    io.observe(host);
  }
}
function renderAISection(b){
  return '<div id="ai-content"><div id="ai-overview-root">'+
    '<div class="omics-loading"><span class="spin"></span>'+esc(L('Loading AI Summary…','正在加载 AI 综述…'))+'</div>'+
    '</div></div>';
}
function loadOverviewAISummary(b){
  if(!b||!b.slug) return;
  var root=document.getElementById('ai-overview-root');
  var content=document.getElementById('ai-content');
  if(!root) return;
  var slug=b.slug, lang=ovAiLang();
  var seq=++OV_AI_SEQ;
  root.innerHTML='<div class="omics-loading"><span class="spin"></span>'+esc(L('Loading AI Summary…','正在加载 AI 综述…'))+'</div>';
  Promise.all([
    ovAiFetchGuide(slug,lang),
    ovAiFetchTaxon(slug),
    ovAiLoadCountryNames(),
    ovAiLoadWorld(),
    fetchOptional('/data/genome_maps/species/'+encodeURIComponent(slug)+'.json').catch(function(){return null;}),
    fetchOnce(OMICS_BASE+encodeURIComponent(slug)+'.genome.json').catch(function(){return null;})
  ]).then(function(out){
    if(seq!==OV_AI_SEQ||!CURRENT||CURRENT.slug!==slug) return;
    var guide=out[0],taxon=out[1],world=out[3],gmap=out[4],genome=out[5];
    if(!guide){
      root.innerHTML='<p class="note">'+esc(L('No pre-generated AI Summary is available for this virus yet.','该病毒暂无预生成的 AI 综述。'))+'</p>';
      if(content) content.dataset.rendered='1';
      return;
    }
    var record=ovAiBuildRecord(b,taxon);
    // Render immediately; the 5.22MB structures_best.json index is fetched
    // lazily when the structure block nears the viewport (or on button click).
    root.innerHTML=ovAiSummaryHtml(b,{guide:guide,taxon:taxon,world:world,
      genomeMap:gmap,structures:undefined,lang:(guide._lang||lang)});
    ovAiBindCitations(root);
    if(content) content.dataset.rendered='1';
    ovAiBindLazyStructures(root,b,record,taxon,slug,seq);
  }).catch(function(err){
    if(seq!==OV_AI_SEQ||!CURRENT||CURRENT.slug!==slug) return;
    root.innerHTML='<p class="note">'+esc(L('AI Summary unavailable: ','AI 综述暂不可用：'))+esc(err&&err.message?err.message:String(err))+'</p>';
    if(content) content.dataset.rendered='1';
  });
}

/* ── Overview: compact link cards for DPV / EPPO / Wikipedia / Literature ── */
function renderRecordLinks(b){
  if(!b) return '';
  var name=b.name||b.ictv||'';
  var query=encodeURIComponent(name);
  var dpv=(b.dpv&&b.dpv.url)?b.dpv:null;
  var dpvUrl=(dpv&&dpv.url)||('https://www.dpvweb.net/dpv/searchdpv?SearchForm%5Bq%5D='+query);
  var eppo=(b.eppo&&b.eppo.url)?b.eppo:null;
  var eppoId=b.ids&&b.ids.eppo;
  var eppoUrl=(eppo&&eppo.url)||(eppoId?'https://gd.eppo.int/taxon/'+encodeURIComponent(eppoId)+'/datasheet':'https://gd.eppo.int/search?k='+query);
  var wikiUrl='https://en.wikipedia.org/w/index.php?search='+query;
  var literatureUrl=(b.links&&b.links.literature)||('/literature/?q='+encodeURIComponent(b.name||name));
  var cards=[
    {key:'dpv',title:L('DPV Record','DPV 描述记录'),tag:'DPV',sub:'Descriptions of Plant Viruses',
      state:dpv?L('Open DPVweb','打开 DPVweb'):L('Search DPVweb','检索 DPVweb'),url:dpvUrl},
    {key:'eppo',title:L('EPPO Record','EPPO 数据库记录'),tag:'EPPO',sub:'EPPO Global Database',
      state:eppo?L('Open EPPO','打开 EPPO'):L('Search EPPO','检索 EPPO'),url:eppoUrl},
    {key:'wikipedia',title:'Wikipedia',tag:'WIKI',sub:L('Encyclopedia article','维基百科词条'),
      state:L('Open Wikipedia','打开 Wikipedia'),url:wikiUrl},
    {key:'literature',title:L('Literature','文献'),tag:'LIT',sub:L('Literature tracker','文献追踪'),
      state:L('Open literature','打开文献'),url:literatureUrl}
  ];
  return '<div id="links-content" class="link-grid">'+cards.map(function(c){
    var ext=/^https?:\/\//i.test(c.url);
    return '<a class="link-card" data-link-card="'+esc(c.key)+'" href="'+esc(c.url)+'"'+
      (ext?' target="_blank" rel="noopener"':'')+'>'+
      '<span class="lc-k">'+esc(c.tag)+'</span>'+
      '<b>'+esc(c.title)+'</b>'+
      '<small data-lc-sub>'+esc(c.sub)+'</small>'+
      '<span class="lc-go" data-lc-state>'+esc(c.state)+' ↗</span></a>';
  }).join('')+'</div>';
}
function loadRecordLinkExtras(b){
  var box=document.getElementById('links-content');
  if(!box||!b) return;
  if(box.dataset.rendered==='1') return;
  box.dataset.rendered='1';
  var wiki=box.querySelector('[data-link-card="wikipedia"]');
  if(!wiki) return;
  fetchOptional('/data/taxa/wiki/index.json').then(function(doc){
    if(!CURRENT||CURRENT.slug!==b.slug) return;
    var entry=doc&&doc.taxa&&doc.taxa['species/'+b.slug];
    if(!entry||!entry.url) return;
    wiki.href=entry.url;
    wiki.target='_blank';
    wiki.rel='noopener';
    var sub=wiki.querySelector('[data-lc-sub]');
    if(sub) sub.textContent=entry.title||'Wikipedia';
    var st=wiki.querySelector('[data-lc-state]');
    if(st) st.textContent=L('Open article','打开词条')+' ↗';
  }).catch(function(){});
}
var MD_DANGLING=null;
function mdInline(s){
  s=esc(s);
  s=s.replace(/\[(\d{1,3})\](?!\()/g,function(_,n){
    if(MD_DANGLING&&MD_DANGLING[String(Number(n))]) return '<sup class="cite">['+n+']</sup>';
    return '<sup class="cite"><a href="#ai-src-'+n+'">['+n+']</a></sup>';
  });
  s=s.replace(/`([^`\n]+)`/g,function(_,x){return '<code>'+x+'</code>';});
  s=s.replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g,function(_,t,u){
    return '<a href="'+esc(u)+'" target="_blank" rel="noopener">'+t+'</a>';
  });
  s=s.replace(/\*\*([^*\n]+)\*\*/g,'<strong>$1</strong>');
  s=s.replace(/\*([^*\n]+)\*/g,'<em>$1</em>');
  /* Leftover emphasis markers from `*text***` / `**text*` pairing bugs. */
  s=s.replace(/\*+/g,'');
  return s;
}
function mdRender(md,dangling){
  var prevDangling=MD_DANGLING;
  MD_DANGLING=dangling||null;
  var lines=String(md||'').replace(/\r\n/g,'\n').split('\n');
  var out=[],i=0,para=[];
  function flush(){ if(para.length){out.push('<p>'+mdInline(para.join(' '))+'</p>');para=[];} }
  function cells(line){
    var t=line.trim();
    if(t.charAt(0)==='|') t=t.slice(1);
    if(t.charAt(t.length-1)==='|') t=t.slice(0,-1);
    return t.split('|').map(function(x){return x.trim();});
  }
  while(i<lines.length){
    var t=lines[i].trim();
    if(!t){flush();i++;continue;}
    if(t.indexOf('|')>=0 && i+1<lines.length && /^\s*\|?\s*:?-{3,}/.test(lines[i+1])){
      flush();
      var head=cells(lines[i]); i+=2; var rows=[];
      while(i<lines.length && lines[i].trim().indexOf('|')>=0){rows.push(cells(lines[i]));i++;}
      out.push('<table class="ai-table"><caption class="sr-only">AI summary table</caption><thead><tr>'+head.map(function(x){return '<th scope="col">'+mdInline(x)+'</th>';}).join('')+
        '</tr></thead><tbody>'+rows.map(function(r){
          return '<tr>'+r.map(function(x){return '<td>'+mdInline(x)+'</td>';}).join('')+'</tr>';
        }).join('')+'</tbody></table>');
      continue;
    }
    var dm=t.match(/^::(taxonomy|hosts|countries)\s+(.+)$/);
    if(dm){
      flush();
      var dl={taxonomy:L('Taxonomy','分类'),hosts:L('Hosts','宿主'),countries:L('Countries','国家')};
      out.push('<div class="ai-directive"><b>'+esc(dl[dm[1]]||dm[1])+'</b><span>'+mdInline(dm[2])+'</span></div>');
      i++;continue;
    }
    var hm=t.match(/^(#{1,6})\s+(.*)$/);
    if(hm){flush();var lv=hm[1].length;out.push('<h'+lv+'>'+mdInline(hm[2])+'</h'+lv+'>');i++;continue;}
    if(/^(-{3,}|\*{3,}|_{3,})$/.test(t)){flush();out.push('<hr>');i++;continue;}
    if(/^>\s?/.test(t)){
      flush();var q=[];
      while(i<lines.length && /^>\s?/.test(lines[i].trim())){q.push(lines[i].trim().replace(/^>\s?/,''));i++;}
      out.push('<blockquote>'+mdInline(q.join(' '))+'</blockquote>');continue;
    }
    if(/^[-*+]\s+/.test(t)){
      flush();var li=[];
      while(i<lines.length && /^[-*+]\s+/.test(lines[i].trim())){li.push(lines[i].trim().replace(/^[-*+]\s+/,''));i++;}
      out.push('<ul>'+li.map(function(x){return '<li>'+mdInline(x)+'</li>';}).join('')+'</ul>');continue;
    }
    if(/^\d+[.)]\s+/.test(t)){
      flush();var oi=[];
      while(i<lines.length && /^\d+[.)]\s+/.test(lines[i].trim())){oi.push(lines[i].trim().replace(/^\d+[.)]\s+/,''));i++;}
      out.push('<ol>'+oi.map(function(x){return '<li>'+mdInline(x)+'</li>';}).join('')+'</ol>');continue;
    }
    para.push(t);i++;
  }
  flush();
  MD_DANGLING=prevDangling;
  return out.join('');
}
function aiSourcesHtml(sources,quality){
  var rows=[];
  var mm={};
  var mmSrc=(quality&&quality.mismatched_sources)||null;
  if(mmSrc&&Object.prototype.toString.call(mmSrc)==='[object Array]'){
    mmSrc.forEach(function(n){mm[String(n)]=1;});
  }else{
    var mmIdx=(quality&&(quality.mismatch_indices||quality.mismatch_refs))||[];
    mmIdx.forEach(function(n){mm[String(n)]=1;});
  }
  var ratio=Number((quality&&quality.mismatch_ratio)||0);
  var markAll=ratio>=0.5;
  (sources||[]).forEach(function(s,i){
    var ref=(s&&s.ref!=null&&s.ref!=='')?String(s.ref):String(i+1);
    var title=String((s&&s.title)||'').trim()||'Untitled source';
    var url=(s&&s.url)||'';
    if(!url&&s&&s.doi) url='https://doi.org/'+s.doi;
    if(!url&&s&&s.pmid) url='https://pubmed.ncbi.nlm.nih.gov/'+s.pmid+'/';
    rows.push('<li id="ai-src-'+esc(ref)+'"><span class="src-n">['+esc(ref)+']</span>'+
      (url?link(url,esc(title)):esc(title))+
      (s&&s.source?' <span class="muted">· '+esc(s.source)+'</span>':'')+
      ((markAll||mm[ref])?chip('may not match this virus','amber'):'')+'</li>');
  });
  return rows.length?'<div class="ai-sources"><h3>'+L('Sources','来源')+'</h3><ol>'+rows.join('')+'</ol></div>':'';
}
function aiAuditFailed(q){
  if(!q) return false;
  var rel=String(q.source_relevance||'').toLowerCase();
  return q.citations_ok===false||q.citations_ok==='false'||q.citations_ok===0||rel==='poor';
}
function aiAuditLabel(q){
  if(!q) return 'not yet audited';
  var bits=[];
  var dang=(q.dangling||[]).length;
  if(dang) bits.push(dang+' dangling');
  if(String(q.source_relevance||'').toLowerCase()==='poor') bits.push('relevance poor');
  if(!bits.length&&aiAuditFailed(q)) bits.push('failed');
  return bits.length?bits.join(' / '):'ok';
}
function renderAISummary(d){
  var out=document.getElementById('ai-out');
  var status=document.getElementById('ai-status');
  if(!out||!CURRENT) return;
  AI_LAST={
    name:CURRENT.name,ictv:CURRENT.ictv,lang:d.lang||'zh',
    answer:d.answer||'',sources:d.sources||[],route:d.route||'',quality:d.quality||null
  };
  var generated=d.generated?String(d.generated).replace('T',' ').replace('Z',' UTC'):'';
  var cached=!!(d.cached||d.source==='disk');
  var q=d.quality||null;
  var gated=aiAuditFailed(q);
  var audit=aiAuditLabel(q);
  var dang=(q&&q.dangling||[]).map(function(x){return String(Number(x));})
    .filter(function(x){return x&&x!=='NaN';});
  var dangMap={};
  dang.forEach(function(n){dangMap[n]=1;});
  var amber='<div class="item small" style="border-color:#f0dcb4;background:#fff7e8;margin:0 0 8px">'+
    'AI-generated · cached · citation audit: '+esc(audit)+' · verify against sources</div>';
  var warn='';
  var mr=Number((q&&q.mismatch_ratio)||0);
  var nSrc=(q&&q.mismatched_sources!=null&&typeof q.mismatched_sources!=='object')?Number(q.mismatched_sources):Math.round(mr*(d.sources||[]).length);
  var dangTxt=dang.length?'<div class="small">Unresolved citations / 未能对应来源的引文编号：['+esc(dang.join('], ['))+']</div>':'';
  var mismatchTxt=mr>=0.25?'<div class="small">'+fmt(nSrc)+' sources may not match this virus. 可能有来源与本病毒不匹配。</div>':'';
  if(gated||dangTxt||mismatchTxt){
    warn='<div class="item" style="border-color:#f0dcb4;background:#fff7e8;margin:0 0 8px">'+
      '<b>Citation check · 引文核对</b>'+dangTxt+mismatchTxt+'</div>';
  }
  var answerHtml;
  if(gated){
    answerHtml='<details class="acc ai-gated"><summary>Citation audit failed — show machine-generated text anyway</summary>'+
      mdRender(d.answer,dangMap)+'</details>';
  }else{
    answerHtml=mdRender(d.answer);
  }
  out.innerHTML=amber+warn+answerHtml+aiSourcesHtml(d.sources,q)+
    '<div class="ai-actions">'+
      '<button onclick="copyAISummary()">Copy / 复制</button>'+
      '<button onclick="downloadAISummary()">Download .md / 下载</button>'+
      '<a href="/knowledge/?aq='+encodeURIComponent(CURRENT.name)+'" target="_blank" rel="noopener">Continue in Knowledge RAG ↗</a>'+
    '</div>'+
    '<p class="note">'+(cached?'预生成版本':'本次生成并已写入缓存')+
      (generated?' · '+esc(generated):'')+
      (d.route?' · route: '+esc(d.route):'')+(d.model?' · model: '+esc(d.model):'')+(d.lang_fallback?' · zh fallback (no '+esc(d.lang_fallback)+' cache)':'')+
      (d.prompt_ver!=null?' · prompt v'+esc(String(d.prompt_ver)):'')+
      (d.data_version?' · data v'+esc(String(d.data_version)):'')+(d.db_counts?' · 库内权威计数 authoritative counts: '+(d.db_counts.sequences!=null?fmt(d.db_counts.sequences)+' seq':'')+(d.db_counts.hosts!=null?' · '+fmt(d.db_counts.hosts)+' hosts':'')+(d.db_counts.countries!=null?' · '+fmt(d.db_counts.countries)+' countries':''):'')+(d.number_qc&&d.number_qc!=='ok'?' · <span style="color:#b7791f">⚠ 正文数字与库内不一致，以本页数据为准 / text counts differ from DB</span>':'')+
      ' · '+fmt((d.sources||[]).length)+L(' sources · citation numbers map to the list below.',' 个来源 · 引文编号对应下方来源。')+'</p>';
  if(status) status.textContent=cached?L('Cached','预生成版本'):L('Generated & cached','已生成并缓存');
}
function loadAICached(lang, autoGenerate){
  if(!CURRENT){
    var so=document.getElementById('ai-status');
    if(so) so.textContent=L('Waiting for virus data…','等待病毒数据…');
    return;
  }
  var out=document.getElementById('ai-out');
  var status=document.getElementById('ai-status');
  if(!out) return;
  lang=lang||((document.getElementById('ai-lang')||{}).value)||'zh';
  if(status) status.textContent=L('Checking cached summary…','检查预生成版本…');
  var tryLangs=(lang==='zh')?['zh']:[lang,'zh'];
  function attempt(i){
    if(i>=tryLangs.length){ notGenerated(false); return; }
    var useLang=tryLangs[i];
    var url=AI_CACHE_BASE+encodeURIComponent(CURRENT.slug)+'.'+encodeURIComponent(useLang)+'.json';
    fetch(url,{cache:'no-store'}).then(function(r){
      if(r.status===404) return null;
      if(!r.ok) throw new Error('HTTP '+r.status);
      return r.json();
    }).then(function(d){
      if(d&&d.answer){
        d.cached=true; d.source='disk'; d.lang=useLang;
        if(useLang!==lang) d.lang_fallback=lang;
        renderAISummary(d);
        if(useLang!==lang && status) status.textContent+=' · zh fallback';
        return;
      }
      attempt(i+1);
    }).catch(function(err){
      if(i+1<tryLangs.length){ attempt(i+1); return; }
      if(status) status.textContent=L('Cache check failed','缓存检查失败');
      out.innerHTML='<p class="note">预生成摘要读取失败：'+esc(err&&err.message?err.message:String(err))+
        '<br>可以点 <b>Generate summary</b> 现场生成，或 <a href="/knowledge/?aq='+encodeURIComponent(CURRENT.name)+'" target="_blank" rel="noopener">在知识库中提问 ↗</a>。</p>';
    });
  }
  function notGenerated(auto){
    if(status) status.textContent=L('Not generated','尚未预生成');
    out.innerHTML='<p class="note">'+L('This virus has no pre-generated summary yet. Click <b>Generate summary</b> to generate one; it is then written to the static cache and later visits read it directly without repeating model calls.','这个病毒还没有预生成版本。点 <b>Generate summary</b> 生成一次；生成后会写入静态缓存，之后访问直接读取，不会重复调用模型。')+
      (auto?L(' Auto-generating…',' 正在自动生成…'):'')+
      ' Pre-generated summaries cover the full library (4,966 zh + 4,966 en); if this page is missing, use Generate or batch-run build_ai_summaries.py.</p>';
    if(auto) runAISummary(false);
  }
  attempt(0);
}
function initAISection(b){
  /* The Overview AI Summary is loaded lazily via loadModuleData(); language
     changes rebuild the page through the pvdb:langchange handler. */
}
function runAISummary(refresh){
  if(!CURRENT) return;
  var out=document.getElementById('ai-out');
  var status=document.getElementById('ai-status');
  var btn=document.getElementById('ai-run');
  var langEl=document.getElementById('ai-lang');
  var refreshEl=document.getElementById('ai-refresh');
  if(!out) return;
  var lang=langEl?langEl.value:'zh';
  var doRefresh=!!refresh||!!(refreshEl&&refreshEl.checked);
  if(btn) btn.disabled=true;
  if(status) status.textContent=doRefresh?'Regenerating… 重新生成中…':'Generating… 10–60 s';
  out.innerHTML='<div class="ai-loading"><span class="spin"></span>正在'+(doRefresh?'重新':'')+'生成综述，请稍候… / Generating summary…</div>';
  var ctrl=window.AbortController?new AbortController():null;
  var timer=ctrl?setTimeout(function(){ctrl.abort();},180000):null;
  fetch('/explorer/api/virus-summary?name='+encodeURIComponent(CURRENT.name)+
        '&ictv='+encodeURIComponent(CURRENT.ictv||'')+
        '&slug='+encodeURIComponent(CURRENT.slug)+
        '&lang='+encodeURIComponent(lang)+'&refresh='+(doRefresh?'1':'0'),
        {cache:'no-store',signal:ctrl?ctrl.signal:undefined})
    .then(function(r){return r.json().then(function(d){return {status:r.status,d:d};});})
    .then(function(res){
      if(timer) clearTimeout(timer);
      if(!res.d||!res.d.ok) throw new Error((res.d&&res.d.error)||('HTTP '+res.status));
      renderAISummary(res.d);
    })
    .catch(function(err){
      if(timer) clearTimeout(timer);
      if(status) status.textContent=L('Failed','生成失败');
      out.innerHTML='<p class="note" style="border-color:#f1c9c2;background:#fff5f4;color:#8e2f25">AI Summary 生成失败：'+esc(err&&err.message?err.message:String(err))+
        '<br>可稍后重试，或直接 <a href="/knowledge/?aq='+encodeURIComponent(CURRENT.name)+'" target="_blank" rel="noopener">在知识库中提问 ↗</a>。</p>';
    })
    .finally(function(){if(btn) btn.disabled=false;});
}
function copyAISummary(){
  if(!AI_LAST) return;
  var text=AI_LAST.answer+'\n\nSources:\n'+(AI_LAST.sources||[]).map(function(s,i){
    var ref=(s&&s.ref!=null&&s.ref!=='')?String(s.ref):String(i+1);
    return '['+ref+'] '+(String((s&&s.title)||'').trim()||'Untitled source')+(s&&s.source?' · '+s.source:'')+(s&&s.url?' '+s.url:'');
  }).join('\n');
  if(navigator.clipboard&&navigator.clipboard.writeText){
    navigator.clipboard.writeText(text);
  }else{
    var ta=document.createElement('textarea');ta.value=text;document.body.appendChild(ta);ta.select();
    try{document.execCommand('copy');}catch(e){}document.body.removeChild(ta);
  }
  var status=document.getElementById('ai-status');
  if(status){status.textContent=L('Copied ✓','已复制');setTimeout(function(){status.textContent=L('Generated','已生成');},1600);}
  announce('AI summary copied');
}
function downloadAISummary(){
  if(!AI_LAST) return;
  var text='# AI Summary — '+AI_LAST.name+'\n\n'+AI_LAST.answer+'\n\n## Sources\n'+
    (AI_LAST.sources||[]).map(function(s,i){
      var ref=(s&&s.ref!=null&&s.ref!=='')?String(s.ref):String(i+1);
      return '['+ref+'] '+(String((s&&s.title)||'').trim()||'Untitled source')+(s&&s.source?' · '+s.source:'')+(s&&s.url?' '+s.url:'');
    }).join('\n')+'\n';
  var blob=new Blob([text],{type:'text/markdown;charset=utf-8'});
  var a=document.createElement('a');
  a.href=URL.createObjectURL(blob);
  a.download='ai_summary_'+String(AI_LAST.ictv||AI_LAST.name).replace(/[^A-Za-z0-9]+/g,'_')+'.md';
  document.body.appendChild(a);a.click();setTimeout(function(){URL.revokeObjectURL(a.href);a.remove();},500);
  announce('AI summary downloaded');
}

/* ── Omics: genome / CDS / structures / sequences / trends / variation ─ */
var OMICS_BASE='/data/virus_omics/';
var VARIATION_BASE='/data/virus_variation/';
var RNA_BASE='/data/virus_rna/';
var CONTROL_BASE='/data/virus_control/';
var PAGED={};
function fetchOptional(url){
  return fetch(url,{cache:'no-cache'}).then(function(r){
    if(r.status===404) return null;
    if(!r.ok) throw new Error('HTTP '+r.status);
    return r.json();
  });
}
var BUNDLE_PROMISES={};
function fetchOnce(url){
  if(!BUNDLE_PROMISES[url]){
    BUNDLE_PROMISES[url]=fetchOptional(url).catch(function(e){
      delete BUNDLE_PROMISES[url];
      throw e;
    });
  }
  return BUNDLE_PROMISES[url];
}
var LAZY_IO=null;
var SCROLL_OFFSET=76;
function resetLazy(){
  if(LAZY_IO){try{LAZY_IO.disconnect();}catch(e){} LAZY_IO=null;}
}
function lazySection(id,fn){
  var el=document.getElementById(id);
  if(!el||el.dataset.lazyBound==='1') return;
  el.dataset.lazyBound='1';
  if(!('IntersectionObserver' in window)){el.dataset.loaded='1';fn();return;}
  if(!LAZY_IO){
    LAZY_IO=new IntersectionObserver(function(entries){
      entries.forEach(function(e){
        if(!e.isIntersecting) return;
        var t=e.target;
        LAZY_IO.unobserve(t);
        t.dataset.loaded='1';
        var f=t.__lazyFn;
        if(f){t.__lazyFn=null;f();}
      });
    },{rootMargin:'200px 0px'});
  }
  el.__lazyFn=fn;
  LAZY_IO.observe(el);
}
function sectionReady(id){
  var el=document.getElementById(id);
  if(!el) return true;
  if(!el.dataset.lazyBound) return true;
  if(el.dataset.loaded==='1'){
    var c=document.getElementById(id+'-content');
    if(!c||c.dataset.rendered==='1') return true;
  }
  return false;
}
function ensureSection(id){
  return new Promise(function(resolve){
    var el=document.getElementById(id);
    if(!el||sectionReady(id)){resolve();return;}
    var f=el.__lazyFn;
    if(f){el.dataset.loaded='1';el.__lazyFn=null;f();}
    var tries=0;
    var iv=setInterval(function(){
      tries++;
      var h=el.getBoundingClientRect().height;
      if(sectionReady(id)||h>170||tries>30){clearInterval(iv);resolve();}
    },100);
  });
}
function scrollToSection(id){
  var t=document.getElementById(id);
  if(!t) return;
  var y=t.getBoundingClientRect().top+window.pageYOffset-SCROLL_OFFSET;
  window.scrollTo(0,y);
  setTimeout(function(){
    var t2=document.getElementById(id);
    if(!t2) return;
    var y2=t2.getBoundingClientRect().top+window.pageYOffset-SCROLL_OFFSET;
    if(Math.abs(window.pageYOffset-y2)>2) window.scrollTo(0,y2);
  },420);
}
function loadModuleData(b){
  if(!b||!b.slug) return;
  var slug=encodeURIComponent(b.slug);
  if(MODULE==='sequence'){
    var err=function(id,label){
      return function(e){
        var el=document.getElementById(id);
        if(el) el.innerHTML='<p class="omics-note">'+esc(label)+' unavailable: '+esc(e&&e.message?e.message:String(e))+'</p>';
      };
    };
    lazySection('references',function(){
      fetchOnce(OMICS_BASE+slug+'.sequences.json').then(renderReferences).catch(err('references-content','Reference sequences'));
    });
    lazySection('sequences',function(){
      fetchOnce(OMICS_BASE+slug+'.sequences.json').then(renderOmicsSequences).catch(err('sequences-content','Sequence data'));
    });
    lazySection('trends',function(){
      fetchOnce(OMICS_BASE+slug+'.sequences.json').then(renderOmicsTrends).catch(err('trends-content','Trend data'));
    });
    var genomeLoader=function(){
      fetchOnce(OMICS_BASE+slug+'.genome.json').then(renderOmicsGenome).catch(function(e){
        ['genome-content','cds-content','structures-content'].forEach(function(id){
          var el=document.getElementById(id);
          if(el) el.innerHTML='<p class="omics-note">Genome data unavailable: '+esc(e&&e.message?e.message:String(e))+'</p>';
        });
      });
    };
    /* Eager: the three blocks have deterministic heights, so laying them out at
       load removes the big jump when the placeholder used to fill in while the
       reader was already at the structures section. */
    genomeLoader();
    lazySection('rna',function(){
      var rnaEl=document.getElementById('rna-content');
      var gtype=String((CURRENT&&CURRENT.genome&&CURRENT.genome.type)||'');
      if(rnaEl&&gtype.toUpperCase().indexOf('DNA')>=0){ renderRna({not_applicable:true,records:[]}); return; }
      fetchOnce(RNA_BASE+slug+'.json').then(renderRna).catch(err('rna-content','RNA structure data'));
    });
    lazySection('variation',function(){
      fetchOnce(VARIATION_BASE+slug+'.json').then(renderOmicsVariation).catch(err('variation-content','Variation data'));
    });
  } else if(MODULE==='distribution'){
    var root=document.getElementById('dist');
    if(root && window.mountDistribution) window.mountDistribution(root,b.slug);
    else if(root) root.querySelector('#status').textContent=L('Distribution script unavailable.','分布脚本加载失败。');
  } else if(MODULE==='dossier'){
    lazySection('hosts',function(){plotHostGenus(b.hosts?b.hosts.rows||[]:[]);});
  } else if(MODULE==='control'){
    /* Prefetch now, render when the section enters the viewport.  This keeps
       the first paint fast while avoiding a long text-only Loading state. */
    var ctlPromise=fetchOnce(CONTROL_BASE+slug+'.json');
    ctlPromise.catch(function(){});
    var ctlLoader=function(){
      ctlPromise.then(function(d){
        renderResistance(d);renderPrimers(d,b);
      }).catch(function(e){
        ['resistance-content','primers-content'].forEach(function(id){
          var el=document.getElementById(id);
          if(el) el.innerHTML='<p class="omics-note">Control data unavailable: '+esc(e&&e.message?e.message:String(e))+'</p>';
        });
      });
    };
    lazySection('resistance',ctlLoader);
    lazySection('primers',ctlLoader);
  } else {
    /* Overview: AI Summary (taxa-style) and the link-card Wikipedia target
       load when their sections approach the viewport. */
    lazySection('ai',function(){ loadOverviewAISummary(b); });
    lazySection('links',function(){ loadRecordLinkExtras(b); });
  }
}
function pagedTable(id,cols,rows,opts){
  opts=opts||{};
  PAGED[id]={cols:cols,rows:rows||[],page:1,pageSize:opts.pageSize||100,q:''};
  var tools='<div class="tbl-tools"><input type="search" placeholder="'+esc(L('Filter rows…','筛选行…'))+'" oninput="pagedFilter(\''+id+'\',this.value)" aria-label="'+esc(L('Filter rows: ','筛选行：')+tableCaption(id,opts))+'"></div>';
  if(opts.export) tools=exportBar(opts.export,id)+tools;
  return '<div class="paged">'+tools+
    '<div class="table-wrap" tabindex="0" role="region" aria-label="'+esc(L('Scrollable table: ','可滚动表格：')+tableCaption(id,opts))+'"'+(opts.max?' style="max-height:'+opts.max+'px"':'')+
    '><table><caption class="sr-only">'+esc(tableCaption(id,opts))+'</caption><thead id="'+id+'-head"></thead><tbody id="'+id+'-body"></tbody></table></div>'+
    '<div class="pager"><button type="button" aria-label="Previous page" onclick="pagedPage(\''+id+'\',-1)">‹ Prev</button><span id="'+id+'-info" role="status" aria-live="polite"></span><button type="button" aria-label="Next page" onclick="pagedPage(\''+id+'\',1)">Next ›</button></div>'+
  '</div>';
}
function pagedRows(id){
  var st=PAGED[id]; if(!st) return [];
  var q=st.q;
  if(!q) return st.rows;
  return st.rows.filter(function(r){
    for(var k in r){ if(String(r[k]||'').toLowerCase().indexOf(q)>=0) return true; }
    return false;
  });
}
function pagedRender(id){
  var st=PAGED[id]; if(!st) return;
  var rows=pagedRows(id);
  var pages=Math.max(1,Math.ceil(rows.length/st.pageSize));
  if(st.page>pages) st.page=pages;
  if(st.page<1) st.page=1;
  var start=(st.page-1)*st.pageSize;
  var slice=rows.slice(start,start+st.pageSize);
  var head=st.cols.map(function(c){
    return '<th scope="col"'+(c.w?' style="width:'+esc(c.w)+'"':'')+'>'+esc(L(c.en||c.zh||'', c.zh||c.en||''))+'</th>';
  }).join('');
  var body=slice.map(function(r,j){
    var orig=st.rows.indexOf(r);
    return '<tr>'+st.cols.map(function(c){
      var v;
      try{ v=c.fmt?c.fmt(r,c,orig):r[c.k]; }catch(e){ v=''; }
      return '<td class="'+(c.cls||'')+'">'+(v==null||v===''?'<span class="muted">—</span>':v)+'</td>';
    }).join('')+'</tr>';
  }).join('');
  document.getElementById(id+'-head').innerHTML='<tr>'+head+'</tr>';
  document.getElementById(id+'-body').innerHTML=body;
  document.getElementById(id+'-info').textContent=st.page+' / '+pages+' · '+fmt(rows.length)+' rows';
}
function pagedFilter(id,q){
  var st=PAGED[id];if(!st)return;
  st.q=String(q||'').toLowerCase();st.page=1;pagedRender(id);
  announce(fmt(pagedRows(id).length)+' rows match in '+id);
}
function pagedPage(id,d){var st=PAGED[id];if(!st)return;st.page+=d;pagedRender(id);}
function omicsFileLinks(acc){
  var out=[];
  function add(key,label){var f=acc.files&&acc.files[key];if(f)out.push(link('/virus/files/'+encodeURIComponent(acc.dir||'')+'/'+encodeURIComponent(f),label));}
  add('gff3','GFF3');add('gb','GB');add('genome_fasta','FASTA');add('cds_fasta','CDS');add('protein_fasta','Protein');
  return out.join(' ');
}
function genomeMapSvg(acc){
  var cds=acc.cds||[];
  var L=Number(acc.length)||0;
  if(!L) cds.forEach(function(c){L=Math.max(L,c.end||0);});
  if(!L) L=1;
  var rows=Math.min(cds.length,12);
  var H=26+rows*13;
  var parts=['<svg class="genome-svg" viewBox="0 0 1000 '+H+'" preserveAspectRatio="xMidYMid meet" role="img" aria-label="genome map">'];
  parts.push('<line x1="8" y1="12" x2="992" y2="12" stroke="#cfdae4" stroke-width="2"/>');
  cds.slice(0,12).forEach(function(c,i){
    var x=8+(c.start-1)/L*984;
    var w=Math.max(2,(c.end-c.start+1)/L*984);
    var y=19+i*13;
    parts.push('<rect x="'+x.toFixed(1)+'" y="'+y+'" width="'+w.toFixed(1)+'" height="8" rx="2" fill="'+(c.strand==='-'?'#c05a2a':'#1f6fa9')+'" opacity=".86"><title>'+esc(c.product||'CDS')+' · '+c.start+'–'+c.end+' ('+c.strand+')</title></rect>');
    if(w>70) parts.push('<text x="'+(x+3).toFixed(1)+'" y="'+(y+6.5)+'" font-size="5.5" fill="#fff">'+esc((c.product||'').slice(0,20))+'</text>');
  });
  if(cds.length>12) parts.push('<text x="8" y="'+(H-2)+'" font-size="7" fill="#5b7186">+ '+(cds.length-12)+' more CDS</text>');
  parts.push('</svg>');
  return '<div class="genome-map"><div class="gm-h"><b>'+esc(acc.accession)+'</b><span>'+fmt(L)+' nt · '+cds.length+' CDS</span></div>'+parts.join('')+'</div>';
}
function wrapSeq(seq,width){
  width=width||60;
  var out=[];
  for(var i=0;i<seq.length;i+=width) out.push(seq.slice(i,i+width));
  return out.join('\n');
}
function fastaBase(name){
  name=String(name==null?'':name).replace(/^>/,'').trim();
  name=name.replace(/\.(fasta|fa|fna)$/i,'');
  return name||'sequence';
}
function seqBlock(seq,label,filename){
  if(!seq) return '';
  var base=fastaBase(filename);
  var fasta='>'+base+'\n'+wrapSeq(seq,60)+'\n';
  return '<details class="acc seq-details"><summary>'+esc(label)+' · '+fmt(seq.length)+(label.indexOf('Protein')>=0?' aa':' nt')+'</summary>'+
    '<pre class="seqbox">'+esc(fasta)+'</pre>'+
    '<div class="seq-actions"><button type="button" class="btn" onclick="copySeq(this)">Copy FASTA</button>'+
    '<button type="button" class="btn" onclick="downloadSeq(this)">Download .fasta</button></div></details>';
}
function cdsSeqDetails(c){
  var nt=seqBlock(c.nt,'CDS nucleotide','CDS_'+c.accession+'_'+(c.protein_id||c.id||'cds')+'.fasta');
  var aa=seqBlock(c.aa,'Protein / PEP','PEP_'+c.accession+'_'+(c.protein_id||c.id||'pep')+'.fasta');
  if(!nt&&!aa) return '<span class="muted small">not in this build</span>';
  return nt+aa;
}
var CDS_DATA=[];
function showCdsSeq(i){
  var el=document.getElementById('cds-seq-panel');
  var c=CDS_DATA[i];
  if(!el||!c) return;
  el.innerHTML='<div class="cds-seq-panel-h"><b>'+esc(c.accession||'')+'</b> · '+esc(c.product||'CDS')+
    ' · '+fmt(c.start)+'–'+fmt(c.end)+' ('+esc(c.strand||'')+') · '+esc(c.protein_id||'')+'</div>'+
    cdsSeqDetails(c);
  var reduce=!!(window.matchMedia&&window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  el.scrollIntoView({behavior:reduce?'auto':'smooth',block:'nearest'});
}
/* Per-species genome-map manifest (~300 B) written by
   41.genome_maps/build_genome_maps.py next to the SVGs. Only a 404 (folder not
   deployed yet) falls back to the 4.6 MB master index. */
function genomeMapManifest(slug){
  return fetch('/data/genome_maps/species/'+encodeURIComponent(slug)+'.json',{cache:'force-cache'}).then(function(r){
    if(r.ok) return r.json();
    if(r.status!==404) throw new Error('HTTP '+r.status);
    return fetch('/data/genome_maps/index.json',{cache:'force-cache'}).then(function(x){
      if(!x.ok) throw new Error('HTTP '+x.status);
      return x.json();
    }).then(function(idx){ return (idx&&idx.species&&idx.species[slug])||{segments:[]}; });
  });
}
function renderGbdrawMap(g, acc, root){
  var box=root?root.querySelector('#gbdraw-map'):document.getElementById('gbdraw-map');
  if(!box) return;
  var slug=String((g&&g.slug)||(CURRENT&&CURRENT.slug)||'');
  if(!slug||!acc||!acc.accession){ box.innerHTML=genomeMapSvg(acc||{}); return; }
  genomeMapManifest(slug).then(function(sp){
    if(!sp||!sp.segments||!sp.segments.length) throw new Error('no genome map');
    var accNo=String(acc.accession||'').replace(/\.\d+$/,'');
    var seg=sp.segments.filter(function(s){return String(s.accession||'').replace(/\.\d+$/,'')===accNo;})[0]||sp.segments[0];
    var plot=seg;
    if(sp.segmented&&sp.panel){
      var totalLen=sp.segments.reduce(function(n,s){return n+(Number(s.length)||0);},0);
      var totalCds=sp.segments.reduce(function(n,s){return n+(Number(s.n_cds)||0);},0);
      plot={accession:sp.segments.map(function(s){return s.accession;}).join(' / '),mode:'segmented panel',length:totalLen,n_cds:totalCds,svg:sp.panel};
    }
    if(!plot||!plot.svg) throw new Error('no svg');
    return fetch('/data/genome_maps/'+plot.svg,{cache:'force-cache'}).then(function(r){
      if(!r.ok) throw new Error('HTTP '+r.status);
      return r.text();
    }).then(function(svg){
      box.innerHTML='<div class="gbdraw-head"><b>'+esc(plot.accession||acc.accession)+'</b><span>GBdraw '+esc(plot.mode||plot.topology||'')+' map · '+fmt(plot.length||acc.length||0)+' nt · '+fmt(plot.n_cds||(acc.cds||[]).length)+' CDS</span></div>'+svg;
      var s=box.querySelector('svg');
      if(s){ s.setAttribute('width','100%'); s.setAttribute('height','auto'); s.setAttribute('preserveAspectRatio','xMidYMid meet'); s.style.maxWidth='100%'; }
    });
  }).catch(function(){ box.innerHTML=genomeMapSvg(acc); });
}
function renderOmicsGenome(g){
  var el=document.getElementById('genome-content');
  var cdsEl=document.getElementById('cds-content');
  var stEl=document.getElementById('structures-content');
  if(!el && !cdsEl && !stEl) return;
  var anyPending=false;
  [el,cdsEl,stEl].forEach(function(x){ if(x&&!x.dataset.rendered){x.dataset.rendered='1';anyPending=true;} });
  if(!anyPending) return;
  if(!g||!g.accessions||!g.accessions.length){
    if(el) el.innerHTML='<p class="omics-note">No genome annotation in this build. Annotation files are generated from the local reference set; this virus has none yet.</p>';
    if(cdsEl) cdsEl.innerHTML='<p class="omics-note">No CDS annotation in this build.</p>';
    if(stEl) stEl.innerHTML='<p class="omics-note">No protein structure models in this build.</p>';
    return;
  }
  var accs=g.accessions;
  var allCds=[];
  accs.forEach(function(a){ (a.cds||[]).forEach(function(c){ var r={};for(var k in c)r[k]=c[k];r.accession=a.accession;r.dir=a.dir;allCds.push(r); }); });
  var withSeq=allCds.filter(function(c){return c.nt||c.aa;}).length;
  var summary='<div class="statline">'+
    '<span class="stat"><b>'+fmt(accs.length)+'</b>annotated accessions</span>'+
    '<span class="stat"><b>'+fmt(allCds.length)+'</b>CDS</span>'+
    '<span class="stat"><b>'+fmt(withSeq)+'</b>with CDS/PEP sequence</span>'+
    '<span class="stat"><b>'+fmt((g.structures||[]).length)+'</b>3D models</span></div>';
  var maps='<div id="gbdraw-map" class="gbdraw-map"><div class="omics-loading"><span class="spin"></span>Loading GBdraw genome map…</div></div>';
  var accCols=[
    {en:'Accession',zh:'编号',fmt:function(a){return link('https://www.ncbi.nlm.nih.gov/nuccore/'+encodeURIComponent(a.accession),esc(a.accession));}},
    {en:'Length',zh:'长度',cls:'num',fmt:function(a){return a.length?fmt(a.length)+' nt':'—';}},
    {en:'CDS',zh:'CDS 数',cls:'num',fmt:function(a){return fmt((a.cds||[]).length);}},
    {en:'Downloads',zh:'下载',fmt:function(a){return omicsFileLinks(a);}}
  ];
  if(el){
    el.innerHTML=summary+maps+table('genome-acc-table',accCols,accs,{max:420})+
      '<p class="omics-note">Genome maps are rendered by GBdraw from the representative GenBank record; circular genomes use a circular map and linear genomes use a linear map. The CDS/PEP table below is complete.</p>';
    renderGbdrawMap(g, accs[0], el);
  }
  if(cdsEl){
    if(!allCds.length){ cdsEl.innerHTML='<p class="omics-note">No CDS features in the annotation files.</p>'; }
    else{
      CDS_DATA=allCds;
      var cdsCols=[
        {en:'Accession',zh:'编号',fmt:function(c){return link('https://www.ncbi.nlm.nih.gov/nuccore/'+encodeURIComponent(c.accession),esc(c.accession));}},
        {en:'Segment',zh:'片段',k:'segment'},
        {en:'Type',zh:'类型',fmt:function(c){return c.feature_type==='mat_peptide'?chip('mat_peptide','amber'):chip('CDS','green');}},
        {en:'Product',zh:'产物',fmt:function(c){var t=c.product?esc(c.product):'—';if(c.nt&&c.nt.length%3!==0)t+=' '+chip('frame≠3','amber');return t;}},
        {en:'Start',zh:'起点',cls:'num',fmt:function(c){return fmt(c.start);}},
        {en:'End',zh:'终点',cls:'num',fmt:function(c){return fmt(c.end);}},
        {en:'Strand',zh:'链',k:'strand',cls:'nowrap'},
        {en:'Protein ID',zh:'蛋白编号',fmt:function(c){return c.protein_id?link('https://www.ncbi.nlm.nih.gov/protein/'+encodeURIComponent(c.protein_id),esc(c.protein_id)):'—';}},
        {en:'NT',zh:'CDS nt',cls:'num',fmt:function(c){return c.nt?fmt(c.nt.length):'—';}},
        {en:'PEP',zh:'蛋白 aa',cls:'num',fmt:function(c){return c.aa?fmt(c.aa.length):'—';}},
        {en:'Sequence',zh:'序列',fmt:function(c,cc,i){return '<button type="button" class="btn" onclick="showCdsSeq('+i+')">View NT/PEP</button>';}}
      ];
      var nParent=allCds.filter(function(c){return c.feature_type!=='mat_peptide';}).length;
      var nMature=allCds.length-nParent;
      cdsEl.innerHTML='<div class="statline"><span class="stat"><b>'+fmt(nParent)+'</b>CDS rows</span>'+
        (nMature?'<span class="stat"><b>'+fmt(nMature)+'</b>mature peptides (mat_peptide)</span>':'')+
        '<span class="stat"><b>'+fmt(withSeq)+'</b>with sequence</span></div>'+
        pagedTable('cds-table',cdsCols,allCds,{pageSize:50,max:520,caption:'CDS and PEP features',export:[{kind:'csv',filename:pvdbFileName('cds','csv'),label:'Download CSV'}]})+
        '<div id="cds-seq-panel" class="cds-seq-panel"><p class="omics-note">Select a CDS row to view, copy or download its nucleotide and protein (PEP) sequence.</p></div>'+
        '<p class="omics-note">GenBank structure layer: parent CDS coordinates/product from GFF3/GB (GB overrides GFF when a polyprotein was mislabelled with a mature-peptide product), plus separate <b>mat_peptide</b> rows for mature cleavage products. Nucleotide and protein (PEP) sequences come from the matching <code>*_cds.fasta</code> / <code>*_protein.fasta</code> or the GB translation. All rows are paged; use View NT/PEP to open sequences below. Rows marked frame≠3 have CDS nucleotide lengths not divisible by 3 (ribosomal frameshift or GenBank join parsing); coordinates/translations are shown as annotated.</p>';
      pagedRender('cds-table');
    }
  }
  if(stEl){
    if(!g.structures||!g.structures.length){ stEl.innerHTML='<p class="omics-note">No protein structure models in this build.</p>'; }
    else{
      var stCols=[
        {en:'Protein / product',zh:'蛋白/产物',fmt:function(p){return esc(p.product||'—');}},
        {en:'Accession',zh:'编号',fmt:function(p){return p.acc?link('https://www.ncbi.nlm.nih.gov/protein/'+encodeURIComponent(p.acc),esc(p.acc)):'—';}},
        {en:'pLDDT',zh:'pLDDT',cls:'num',fmt:function(p){
          if(p.plddt==null) return '—';
          var v=Number(p.plddt),cls=v>=70?'green':(v>=50?'amber':'red');
          return chip(v.toFixed(1),cls);
        }},
        {en:'Source',zh:'来源',fmt:function(p){return p.src?chip(p.src):'—';}},
        {en:'Variants',zh:'变体',cls:'num',fmt:function(p){return p.n_variants?fmt(p.n_variants):'—';}},
        {en:'3D',zh:'3D',fmt:function(p,c,i){
          if(!p.fas) return '—';
          return '<button type="button" class="btn sv-open" data-i="'+i+'">'+esc(L('View 3D','页面内查看'))+'</button> '+
            link('/structures3d/rvpsd.html?species='+encodeURIComponent(p.viewer_species||'')+'&fas='+encodeURIComponent(p.fas),'↗');
        }}
      ];
      if(!g.structures.length){
        stEl.innerHTML='<p class="omics-note">'+(g.structure_note?esc(g.structure_note)+'.':'No reference-sequence protein structure in the current best-model index.')+
          (g.structure_other_strains?' '+fmt(g.structure_other_strains)+' models exist for other strains/segments but are not shown (reference-only policy).':'')+
          ' <a href="/structures3d/rvpsd.html" target="_blank" rel="noopener">Browse the full structure atlas ↗</a></p>';
      }else{
        stEl.innerHTML='<div class="statline"><span class="stat"><b>'+fmt(g.structures.length)+'</b>reference-protein models</span>'+
          (g.structure_other_strains?'<span class="stat"><b>'+fmt(g.structure_other_strains)+'</b>other-strain models not shown</span>':'')+'</div>'+
          structViewerHtml(g.structures)+
          table('struct-table',stCols,g.structures,{max:520,caption:'Reference-sequence protein structures'})+
          '<p class="omics-note">Reference-sequence protein structures only (protein accessions matched to CDS of RefSeq/reference nucleotide records). '+(g.structure_source?('Source: '+esc(g.structure_source)+'.'):'')+' pLDDT bins: ≥90 very high, 70–90 confident, 50–70 low, &lt;50 very low.</p>';
        initStructViewer(g.structures);
      }
    }
  }
}
/* ---- inline protein-structure viewer (3Dmol) ----------------------------
 * The RVPSD atlas keeps models in /structures3d/<dir>/<fas>.pdb. The profile
 * page renders the same models in place so a row no longer has to leave the
 * page; the full viewer stays one click away.
 * ----------------------------------------------------------------------*/
var MOL3D_PROMISE = null, SV_VIEWER = null;
var SV_DIRS = ['structures_fullatom', 'structures_fullatom_afdb', 'structures_fullatom_domains',
  'structures_fullatom_candidates', 'structures_fullatom_vp', 'structures'];
function load3Dmol() {
  if (window.$3Dmol) return Promise.resolve();
  if (MOL3D_PROMISE) return MOL3D_PROMISE;
  MOL3D_PROMISE = new Promise(function (res, rej) {
    var s = document.createElement('script');
    s.src = '/lib/3dmol/3Dmol-min.js';
    s.async = true;
    s.onload = function () { res(); };
    s.onerror = function () { MOL3D_PROMISE = null; rej(new Error('3Dmol load failed')); };
    document.head.appendChild(s);
  });
  return MOL3D_PROMISE;
}
/* New RVPSD bundles carry the file path in `url`; older ones only have `fas`
 * and need the directory scan. */
function svModelUrl(p) {
  var u = String((p && p.url) || '');
  if (u) {
    if (/^https?:/i.test(u)) return Promise.resolve(u);
    return Promise.resolve(u.charAt(0) === '/' ? u : '/structures3d/' + u);
  }
  var fas = String((p && p.fas) || '');
  if (!fas) return Promise.reject(new Error('no model path'));
  var base = /\.(pdb|cif)$/i.test(fas) ? fas : fas + '.pdb';
  var i = 0;
  function next() {
    if (i >= SV_DIRS.length) return Promise.reject(new Error('model file not found'));
    var url = '/structures3d/' + SV_DIRS[i++] + '/' + encodeURIComponent(base);
    return fetch(url, { method: 'HEAD' }).then(function (r) {
      return r.ok ? url : next();
    }).catch(next);
  }
  return next();
}
function structViewerHtml(list) {
  if (!list || !list.length) return '';
  var opts = list.map(function (p, i) {
    return '<option value="' + i + '">' + esc(p.product || p.acc || p.fas) +
      ' · pLDDT ' + (p.plddt == null ? '—' : fmt(p.plddt)) + '</option>';
  }).join('');
  return '<div class="sv-card">' +
    '<div class="sv-h"><b>' + esc(L('3D structure preview', '3D 结构预览')) + '</b>' +
    '<select id="sv-pick" aria-label="' + esc(L('Choose a structure', '选择结构模型')) + '">' + opts + '</select>' +
    '<span class="sv-meta" id="sv-meta"></span>' +
    '<a class="sv-atlas" id="sv-atlas" href="/structures3d/rvpsd.html" target="_blank" rel="noopener">' +
    esc(L('Full viewer ↗', '完整查看器 ↗')) + '</a></div>' +
    '<div class="sv-canvas" id="sv-canvas"><span class="omics-note" style="padding:12px;display:block">' +
    esc(L('Loading the first model…', '正在载入第一个模型…')) + '</span></div>' +
    '<p class="omics-note">' + esc(L('Ribbon coloured by pLDDT when the model provides it, otherwise along the sequence; drag to rotate, scroll to zoom. Computational models, not experimental structures.',
      '有 pLDDT 时按 pLDDT 着色，否则按序列彩虹着色；拖动旋转、滚轮缩放。计算模型，非实验结构。')) + '</p></div>';
}
function showStructure(p) {
  var host = document.getElementById('sv-canvas');
  if (!host || !p || (!p.fas && !p.url)) return Promise.reject(new Error('no model'));
  var meta = document.getElementById('sv-meta');
  var atlas = document.getElementById('sv-atlas');
  var viewerUrl = '/structures3d/rvpsd.html?species=' + encodeURIComponent(p.viewer_species || '') +
    '&fas=' + encodeURIComponent(p.fas || '');
  if (atlas) atlas.href = viewerUrl;
  if (meta) meta.textContent = (p.product || p.acc || '') + ' · pLDDT ' + (p.plddt == null ? '—' : fmt(p.plddt));
  host.innerHTML = '<span class="omics-note" style="padding:12px;display:block">' +
    esc(L('Loading 3D model…', '正在载入三维模型…')) + '</span>';
  var fmtType = String(p.fmt || (/\.cif$/i.test(p.url || '') ? 'cif' : 'pdb'));
  return load3Dmol().then(function () {
    return svModelUrl(p).then(function (url) {
      return fetch(url, { cache: 'force-cache' }).then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.text();
      });
    });
  }).then(function (text) {
    if (!window.$3Dmol) throw new Error('3Dmol missing');
    host.innerHTML = '';
    if (!SV_VIEWER) SV_VIEWER = window.$3Dmol.createViewer(host, { backgroundColor: 'white' });
    var grad = new window.$3Dmol.Gradient.ROYGB(50, 100);
    SV_VIEWER.clear();
    SV_VIEWER.addModel(text, fmtType);
    /* Some bundles are CA-trace ensembles with one model per numeric chain;
       render the first model only and colour the ribbon along the sequence.
       pLDDT B-factors are used when present, otherwise the spectrum. */
    var chains = {};
    try {
      SV_VIEWER.getModel().selectedAtoms({}).forEach(function (a) {
        if (a.chain != null) chains[a.chain] = 1;
      });
    } catch (e) {}
    var keys = Object.keys(chains);
    var ensemble = keys.length > 1 && keys.every(function (c) { return /^\d+$/.test(c); });
    /* AlphaFold/ESMFold store pLDDT in the B column (0-100). Other bundles use
       B for something else, so colour by sequence position instead. */
    var bmax = 0;
    try {
      SV_VIEWER.getModel().selectedAtoms({}).forEach(function (a) {
        var b = Number(a.b) || 0;
        if (b > bmax) bmax = b;
      });
    } catch (e) {}
    var plddt = bmax > 0 && bmax <= 100;
    var style = plddt
      ? { cartoon: { colorfunc: function (atom) { return grad.valueToHex(atom.b || 0); } } }
      : { cartoon: { color: 'spectrum' } };
    SV_VIEWER.setStyle({}, {});
    SV_VIEWER.setStyle(ensemble ? { chain: keys[0] } : {}, style);
    if (ensemble && meta) meta.textContent += ' · ' + esc(L('model 1 of ' + keys.length, '第 1 / ' + keys.length + ' 个模型'));
    SV_VIEWER.zoomTo();
    SV_VIEWER.zoom(1.15);
    SV_VIEWER.rotate(12, 'y');
    SV_VIEWER.render();
    if (SV_VIEWER.spin) SV_VIEWER.spin('y', 0.55);
    return true;
  }).catch(function (e) {
    host.innerHTML = '<p class="omics-note" style="padding:12px">' +
      esc(L('This model could not be rendered in the page', '该模型无法在页面内渲染') + ' (' + e.message + '). ') +
      '<a href="' + viewerUrl + '" target="_blank" rel="noopener">' +
      esc(L('Open it in the full viewer ↗', '在完整查看器中打开 ↗')) + '</a></p>';
    throw e;
  });
}
function initStructViewer(list) {
  var box = document.getElementById('structures-content');
  var pick = document.getElementById('sv-pick');
  if (!box || !pick || !list || !list.length) return;
  function pickIndex(i) {
    var p = list[Number(i)];
    if (!p) return Promise.reject(new Error('no model'));
    pick.value = String(i);
    return showStructure(p);
  }
  pick.onchange = function () { pickIndex(this.value).catch(function () {}); };
  Array.prototype.forEach.call(box.querySelectorAll('.sv-open'), function (b) {
    b.onclick = function () {
      var i = Number(b.getAttribute('data-i'));
      pickIndex(i).catch(function () {});
      var cardEl = box.querySelector('.sv-card');
      if (cardEl && cardEl.scrollIntoView) cardEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
      var card = box.querySelector('.sv-card');
      if (card && card.scrollIntoView) card.scrollIntoView({ behavior: 'smooth', block: 'center' });
    };
  });
  /* Start with the first model that actually has a file in this deployment,
     once the card is near the viewport (3Dmol + the model are ~2 MB). */
  function autoStart() {
    (function autoPick(i) {
      if (i >= list.length) return;
      pickIndex(i).catch(function () { autoPick(i + 1); });
    })(0);
  }
  var card = box.querySelector('.sv-card');
  if (card && 'IntersectionObserver' in window) {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (!en.isIntersecting) return;
        io.disconnect();
        autoStart();
      });
    }, { rootMargin: '300px 0px' });
    io.observe(card);
  } else {
    autoStart();
  }
}
function renderReferences(d){
  var el=document.getElementById('references-content');
  if(!el||el.dataset.rendered==='1') return;
  el.dataset.rendered='1';
  var all=(d&&d.references)||[];
  if(!all.length){
    el.innerHTML='<p class="omics-note">No full reference sequence was attached for this virus in this build. The GenBank records table still lists every accession.</p>';
    return;
  }
  var mism=all.filter(function(r){return r&&r.species_mismatch===true;});
  var refs=all.filter(function(r){return !(r&&r.species_mismatch===true);});
  var total=refs.reduce(function(a,r){return a+(r.length||(r.sequence||'').length||0);},0);
  var head='<div class="statline">'+
    '<span class="stat"><b>'+fmt(refs.length)+'</b>reference sequences</span>'+
    '<span class="stat"><b>'+fmt(total)+'</b>nt total</span>'+
    '<span class="stat"><b>'+fmt((d.trends&&d.trends.segments||[]).length)+'</b>segments</span></div>';
  var cols=[
    {en:'Accession',zh:'编号',fmt:function(r){return link('https://www.ncbi.nlm.nih.gov/nuccore/'+encodeURIComponent(r.accession),esc(r.accession));}},
    {en:'Length',zh:'长度',cls:'num',fmt:function(r){return r.length?fmt(r.length)+' nt':'—';}},
    {en:'Segment',zh:'片段',k:'segment'},
    {en:'Status',zh:'状态',fmt:function(r){return r.status?chip(r.status):'—';}},
    {en:'Title',zh:'标题',fmt:function(r){return r.title?'<span title="'+esc(r.title)+'">'+esc(clip(r.title,120))+'</span>':'—';}},
    {en:'Sequence',zh:'序列',fmt:function(r){return seqBlock(r.sequence,'Reference FASTA',r.accession+'.fasta');}}
  ];
  var mismNote='';
  if(mism.length){
    mismNote='<p class="note">'+fmt(mism.length)+' reference records excluded: record species differs from this entity. '+
      '<details class="acc" style="margin-top:6px"><summary>Excluded reference records · 被排除的参考记录（'+fmt(mism.length)+'）</summary>'+
      '<ul>'+mism.map(function(r){
        return '<li><b>'+esc(r.accession||'—')+'</b>'+
          (r.species_ncbi?' · '+esc(r.species_ncbi):'')+
          (r.title?' · '+esc(clip(r.title,100)):'')+'</li>';
      }).join('')+'</ul></details></p>';
  }
  el.innerHTML=head+
    '<p class="omics-note">Full reference sequences are extracted from <code>Plant_Virus_Ref.fasta</code> by accession. Open a row to view, copy or download FASTA. Only reference/RefSeq records are shown here; all GenBank records are in the next section.</p>'+
    (refs.length?pagedTable('ref-seq-table',cols,refs,{pageSize:20,max:640}):'<p class="omics-note">All reference sequences for this entity were excluded by the species check.</p>')+
    mismNote;
  if(refs.length) pagedRender('ref-seq-table');
}

function renderOmicsSequences(d){
  var el=document.getElementById('sequences-content'); if(!el||el.dataset.rendered==='1')return;
  el.dataset.rendered='1';
  if(!d||!d.rows||!d.rows.length){el.innerHTML='<p class="omics-note">No GenBank records in this build.</p>';return;}
  var years=(d.trends&&d.trends.years)||[];
  var ymin=years.length?years[0][0]:'';var ymax=years.length?years[years.length-1][0]:'';
  var nref=(d.references||[]).length;
  var summary='<div class="statline">'+
    '<span class="stat"><b>'+fmt(d.total)+'</b>GenBank records</span>'+
    (nref?'<span class="stat"><b>'+fmt(nref)+'</b>reference sequences</span>':'')+
    '<span class="stat"><b>'+fmt((d.trends&&d.trends.countries||[]).length)+'</b>countries</span>'+
    '<span class="stat"><b>'+fmt((d.trends&&d.trends.hosts||[]).length)+'</b>hosts</span>'+
    (ymin?'<span class="stat"><b>'+esc(ymin+'–'+ymax)+'</b>years</span>':'')+'</div>';
  var cols=[
    {en:'Accession',zh:'编号',fmt:function(r){return link('https://www.ncbi.nlm.nih.gov/nuccore/'+encodeURIComponent(r.accession),esc(r.accession));}},
    {en:'Length',zh:'长度',cls:'num',fmt:function(r){return r.length?fmt(r.length)+' nt':'—';}},
    {en:'Segment',zh:'片段',k:'segment'},
    {en:'Completeness',zh:'完整性',fmt:function(r){return r.completeness?chip(r.completeness):'—';}},
    {en:'Ref',zh:'参考',fmt:function(r){return r.reference_sequence?chip('reference','green'):'—';}},
    {en:'Host',zh:'宿主',fmt:function(r){return r.host?esc(r.host):'—';}},
    {en:'Country',zh:'国家',fmt:function(r){return r.country?esc(r.country):'—';}},
    {en:'Year',zh:'年份',cls:'nowrap',fmt:function(r){return r.year||'—';}},
    {en:'Title',zh:'标题',fmt:function(r){return r.title?'<span title="'+esc(r.title)+'">'+esc(clip(r.title,120))+'</span>':'—';}},
    {en:'Status',zh:'状态',k:'status'}
  ];
  el.innerHTML=summary+'<p class="omics-note">All '+fmt(d.total)+' records; use the filter and pager. Titles link to NCBI NuCCORE. Reference rows also have full sequence in the section above.</p>'+
    pagedTable('seq-table',cols,d.rows,{pageSize:100,max:620,caption:'GenBank records',export:[{kind:'csv',filename:pvdbFileName('genbank-records','csv'),label:'Download CSV'}]});
  pagedRender('seq-table');
}
/* ── Explorer-style Plotly charts (lazy: library + render on demand) ── */
var CHART_FONT='-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"PingFang SC","Microsoft YaHei",sans-serif';
var PLOTLY_PROMISE=null;
function ensurePlotly(){
  if(window.Plotly) return Promise.resolve();
  if(!PLOTLY_PROMISE){
    PLOTLY_PROMISE=new Promise(function(resolve,reject){
      var s=document.createElement('script');
      s.src='/lib/plotly.min.js';
      s.async=true;
      s.onload=function(){setupPlotly();resolve();};
      s.onerror=function(){PLOTLY_PROMISE=null;reject(new Error('Plotly failed to load'));};
      document.head.appendChild(s);
    });
  }
  return PLOTLY_PROMISE;
}
function setupPlotly(){
  if(window.Plotly&&window.Plotly.setPlotConfig){
    try{window.Plotly.setPlotConfig({topojsonURL:'/lib/'});}catch(e){}
  }
}
function chartConfig(){
  var coarse=!!(window.matchMedia&&window.matchMedia('(pointer:coarse)').matches);
  return {responsive:true,displaylogo:false,displayModeBar:coarse?false:'hover',
    modeBarButtonsToRemove:['lasso2d','select2d','autoScale2d']};
}
function chartLayout(extra){
  var base={paper_bgcolor:'#fff',plot_bgcolor:'#fff',
    font:{family:CHART_FONT,size:11.5,color:'#2c3e50'},
    margin:{l:56,r:20,t:10,b:46},
    xaxis:{gridcolor:'#eef2f5',zeroline:false,linecolor:'#dbe4ec',tickfont:{size:11}},
    yaxis:{gridcolor:'#eef2f5',zeroline:false,linecolor:'#dbe4ec',tickfont:{size:11}},
    hoverlabel:{bgcolor:'#fff',bordercolor:'#cfdae4',font:{family:CHART_FONT,size:11.5,color:'#2c3e50'}},
    showlegend:false};
  for(var k in (extra||{})) base[k]=extra[k];
  return base;
}
function chartPanel(id,title,sub,cls,link){
  var c=cls||'';
  return '<div class="chart-panel '+c+'">'+
    '<div class="chart-h"><div><h3>'+esc(title)+'</h3>'+(sub?'<div class="chart-sub">'+esc(sub)+'</div>':'')+'</div>'+
    '<div class="chart-h-right">'+(link||'')+'<div class="chart-actions" data-chart-actions="'+esc(id)+'" hidden></div></div></div>'+
    '<div id="'+id+'" class="chart '+c+'"></div></div>';
}
function chartEmpty(id,msg){
  var el=document.getElementById(id); if(el){
    el.innerHTML='<div class="chart-empty">'+esc(msg||'No data')+'</div>';
    el.setAttribute('role','img');
    el.setAttribute('aria-label',(msg||'No data')+' ('+id+')');
  }
}
var CHART_DESC={
  'chart-temporal':'trend-year-table',
  'chart-geo-bars':'trend-country-table',
  'chart-geo-map':'trend-country-table',
  'chart-top-countries':'trend-country-table',
  'chart-host-genus':'host-genus-table',
  'chart-var-heatmap':'hot-table',
  'chart-var-rate':'hot-table'
};
function setChartA11y(id){
  var el=document.getElementById(id);
  if(!el) return;
  var panel=el.closest?el.closest('.chart-panel'):null;
  var h=panel?panel.querySelector('.chart-h h3'):null;
  var sub=panel?panel.querySelector('.chart-sub'):null;
  var label=((h&&h.textContent)||id)+((sub&&sub.textContent)?'. '+sub.textContent:'');
  el.setAttribute('role','img');
  el.setAttribute('aria-label',label.replace(/\s+/g,' ').trim());
  var desc=CHART_DESC[id];
  if(desc&&document.getElementById(desc)) el.setAttribute('aria-describedby',desc);
  else el.removeAttribute('aria-describedby');
}
function enableChartExport(id){
  if(!window.Plotly) return;
  var box=document.querySelector('[data-chart-actions="'+id+'"]');
  if(!box) return;
  if(!box.innerHTML){
    box.innerHTML='<button type="button" class="btn chart-export" data-chart-export="png" data-chart-id="'+esc(id)+'" aria-label="Download '+esc(id)+' as PNG">PNG</button>'+
      '<button type="button" class="btn chart-export" data-chart-export="svg" data-chart-id="'+esc(id)+'" aria-label="Download '+esc(id)+' as SVG">SVG</button>';
  }
  box.hidden=false;
}
function pvPlot(el,traces,layout,config){
  if(!window.Plotly) return Promise.reject(new Error('Plotly missing'));
  return window.Plotly.newPlot(el,traces,layout,config).then(function(){
    setChartA11y(el.id);
    enableChartExport(el.id);
  });
}
function setChartSub(id,text){
  var el=document.getElementById(id);
  var panel=el&&el.closest?el.closest('.chart-panel'):null;
  var sub=panel?panel.querySelector('.chart-sub'):null;
  if(!sub) return;
  sub.textContent=(sub.textContent?sub.textContent+' ':'')+text;
  setChartA11y(id);
}
function plotTemporal(years){
  var el=document.getElementById('chart-temporal');
  if(!el) return;
  if(!years||!years.length){chartEmpty('chart-temporal','No year data in this build.');return;}
  ensurePlotly().then(function(){
    var x=years.map(function(a){return a[0];}), y=years.map(function(a){return a[1];});
    return pvPlot(el,[{
      x:x,y:y,type:'scatter',mode:'lines+markers',
      line:{color:'#1f6fa9',width:2.6,shape:'linear'},
      marker:{size:7,color:'#1f6fa9',line:{color:'#fff',width:1.5}},
      hovertemplate:'%{x}<br><b>%{y}</b> records<extra></extra>'
    }],chartLayout({
      margin:{l:58,r:18,t:10,b:42},
      xaxis:{title:{text:'Year',font:{size:11.5}},gridcolor:'#eef2f5',zeroline:false,linecolor:'#dbe4ec'},
      yaxis:{title:{text:'Sequence Count',font:{size:11.5}},gridcolor:'#eef2f5',zeroline:false,linecolor:'#dbe4ec',rangemode:'tozero'},
      hovermode:'x unified'
    }),chartConfig());
  }).catch(function(){chartEmpty('chart-temporal','Plotly failed to load.');});
}
var PERIOD_DEFS=[
  {key:'<=1989',label:'≤1989',color:'#3b0f70',test:function(y){return y&&y<1990;}},
  {key:'1990-1999',label:'1990–1999',color:'#2c7fb8',test:function(y){return y>=1990&&y<2000;}},
  {key:'2000-2009',label:'2000–2009',color:'#41b6c4',test:function(y){return y>=2000&&y<2010;}},
  {key:'2010-2019',label:'2010–2019',color:'#41ab5d',test:function(y){return y>=2010&&y<2020;}},
  {key:'2020s',label:'2020s',color:'#a6d96a',test:function(y){return y>=2020;}},
  {key:'unknown',label:'Year unknown',color:'#bdbdbd',test:function(y){return !y;}}
];
function periodFor(year){
  for(var i=0;i<PERIOD_DEFS.length;i++) if(PERIOD_DEFS[i].test(year)) return PERIOD_DEFS[i];
  return PERIOD_DEFS[PERIOD_DEFS.length-1];
}
function geoBarData(rows){
  var map={};
  (rows||[]).forEach(function(r){
    var c=(r.country||'').trim()||'Unlabeled';
    if(!map[c]) map[c]={country:c,total:0,periods:{}};
    map[c].total++;
    var p=periodFor(r.year).key;
    map[c].periods[p]=(map[c].periods[p]||0)+1;
  });
  var list=Object.keys(map).map(function(k){return map[k];});
  var unlabeled=null,named=[];
  list.forEach(function(x){
    if(x.country==='Unlabeled') unlabeled=x; else named.push(x);
  });
  named.sort(function(a,b){return b.total-a.total;});
  var top=named.slice(0,15);
  if(named.length>15){
    var other={country:'Other ('+(named.length-15)+')',total:0,periods:{}};
    named.slice(15).forEach(function(c){
      other.total+=c.total;
      for(var k in c.periods) other.periods[k]=(other.periods[k]||0)+c.periods[k];
    });
    top.push(other);
  }
  if(unlabeled) top.push(unlabeled);
  return top.reverse();
}
function plotGeoBars(rows,totalRecords){
  var el=document.getElementById('chart-geo-bars');
  if(!el) return;
  var data=geoBarData(rows);
  if(!data.length){chartEmpty('chart-geo-bars','No country records.');return;}
  ensurePlotly().then(function(){
    var names=data.map(function(x){return x.country;});
    var traces=PERIOD_DEFS.map(function(p){
      return {
        x:data.map(function(c){return c.periods[p.key]||0;}),
        y:names,type:'bar',orientation:'h',name:p.label,
        marker:{color:p.color},
        hovertemplate:'%{y}<br>'+p.label+': <b>%{x}</b><extra></extra>'
      };
    });
    return pvPlot(el,traces,chartLayout({
      barmode:'stack',bargap:0.28,
      margin:{l:110,r:18,t:8,b:74},
      xaxis:{title:{text:'Sequence Count',font:{size:11.5}},gridcolor:'#eef2f5',zeroline:false},
      yaxis:{automargin:true,tickfont:{size:10.5},gridcolor:'#fff'},
      showlegend:true,legend:{orientation:'h',x:0,y:-0.42,font:{size:10.5},traceorder:'normal'}
    }),chartConfig());
  }).catch(function(){chartEmpty('chart-geo-bars','Plotly failed to load.');});
}
var COUNTRY_NAME_MAP={
  'China':'China','South Korea':'South Korea','Indonesia':'Indonesia','Thailand':'Thailand','Japan':'Japan',
  'USA':'United States','United States':'United States','India':'India','Brazil':'Brazil','Australia':'Australia',
  'Germany':'Germany','France':'France','Italy':'Italy','Spain':'Spain','United Kingdom':'United Kingdom',
  'Netherlands':'Netherlands','Canada':'Canada','Mexico':'Mexico','Vietnam':'Vietnam','Taiwan':'Taiwan',
  'Philippines':'Philippines','Malaysia':'Malaysia','Pakistan':'Pakistan','Bangladesh':'Bangladesh',
  'Turkey':'Turkey','Iran':'Iran','Egypt':'Egypt','South Africa':'South Africa','Kenya':'Kenya',
  'Nigeria':'Nigeria','Argentina':'Argentina','Colombia':'Colombia','Peru':'Peru','New Zealand':'New Zealand',
  'Belgium':'Belgium','Russia':'Russia','Poland':'Poland','Sweden':'Sweden','Norway':'Norway','Denmark':'Denmark',
  'Finland':'Finland','Austria':'Austria','Switzerland':'Switzerland','Portugal':'Portugal','Greece':'Greece',
  'Ireland':'Ireland','Chile':'Chile','Ecuador':'Ecuador','Costa Rica':'Costa Rica','Cuba':'Cuba',
  'Venezuela':'Venezuela','Bolivia':'Bolivia','Uruguay':'Uruguay','Paraguay':'Paraguay','Morocco':'Morocco',
  'Tunisia':'Tunisia','Ethiopia':'Ethiopia','Tanzania':'Tanzania','Uganda':'Uganda','Ghana':'Ghana',
  'Benin':'Benin','Cameroon':'Cameroon','Madagascar':'Madagascar','Zimbabwe':'Zimbabwe','Malawi':'Malawi',
  'Zambia':'Zambia','Sudan':'Sudan','Senegal':'Senegal','Mali':'Mali','Saudi Arabia':'Saudi Arabia',
  'Israel':'Israel','United Arab Emirates':'United Arab Emirates','Singapore':'Singapore','Myanmar':'Myanmar',
  'Cambodia':'Cambodia','Laos':'Laos','Nepal':'Nepal','Sri Lanka':'Sri Lanka','Czech Republic':'Czech Republic',
  'Slovakia':'Slovakia','Hungary':'Hungary','Romania':'Romania','Bulgaria':'Bulgaria','Ukraine':'Ukraine',
  'Serbia':'Serbia','Croatia':'Croatia','Slovenia':'Slovenia','Lithuania':'Lithuania','Latvia':'Latvia',
  'Estonia':'Estonia','Cyprus':'Cyprus','South Korea':'South Korea','Korea':'South Korea','IRAN':'Iran'
};
var PLOTLY_BLUES=[[0,'#deebf7'],[0.2,'#c6dbef'],[0.5,'#8dbfdd'],[1,'#08306b']];
var PLASMA=[[0,'#0d0887'],[0.25,'#6a00a8'],[0.5,'#b12a90'],[0.75,'#cc4778'],[0.9,'#e16462'],[1,'#f0f921']];
function countryPlotName(c){
  var name=(c||'').trim();
  if(!name||name==='Unlabeled') return '';
  return COUNTRY_NAME_MAP[name]||name;
}
function aggregateCountryCounts(list){
  var map={};
  (list||[]).forEach(function(x){
    var raw=Array.isArray(x)?x[0]:x.name;
    var cnt=Array.isArray(x)?Number(x[1])||0:Number(x.count)||0;
    var pn=countryPlotName(raw);
    if(!pn) return;
    if(!map[pn]) map[pn]={name:pn,count:0};
    map[pn].count+=cnt;
  });
  return Object.keys(map).map(function(k){return map[k];}).sort(function(a,b){return b.count-a.count;});
}
function plotGeoMap(countriesList,totalRecords,mappedRecords){
  var el=document.getElementById('chart-geo-map');
  if(!el) return;
  var rows=aggregateCountryCounts(countriesList);
  if(mappedRecords==null) mappedRecords=rows.reduce(function(a,x){return a+x.count;},0);
  if(totalRecords==null) totalRecords=mappedRecords;
  setChartSub('chart-geo-map','n = '+fmt(mappedRecords)+' mapped / '+fmt(totalRecords)+' total records');
  if(!rows.length){chartEmpty('chart-geo-map','No mappable country records.');return;}
  ensurePlotly().then(function(){
    var maxC=Math.max.apply(null,rows.map(function(x){return x.count;}))||1;
    return pvPlot(el,[
      /* Warm, low-contrast country shading; the blue scale is reserved for the
         bubbles so the map and the legend tell one story. */
      {type:'choropleth',locationmode:'country names',
       locations:rows.map(function(x){return x.name;}),
       z:rows.map(function(x){return x.count;}),
       colorscale:[[0,'#fdf1e4'],[0.5,'#f6ddc2'],[1,'#ecc79e']],
       showscale:false,zmin:0,zmax:maxC,
       marker:{line:{color:'#e9edf1',width:.4}},
       customdata:rows.map(function(x){return x.count;}),
       hovertemplate:'%{location}<br><b>%{customdata}</b> records<extra></extra>'},
      {type:'scattergeo',locationmode:'country names',
       locations:rows.map(function(x){return x.name;}),
       mode:'markers+text',
       text:rows.map(function(x){return x.name;}),
       /* cycle four anchor points so labels in dense regions (Europe) separate */
       textposition:rows.map(function(x,i){return ['top center','bottom center','middle right','middle left'][i%4];}),
       textfont:{size:9.5,color:'#2f4459',family:CHART_FONT},
       cliponaxis:false,
       marker:{size:9.5,color:rows.map(function(x){return x.count;}),
         colorscale:PLOTLY_BLUES,showscale:true,cmin:0,cmax:maxC,
         colorbar:{title:{text:'Sequences',font:{size:10.5}},thickness:11,len:.68,outlinewidth:0},
         line:{color:'#fff',width:1.2},opacity:.92},
       customdata:rows.map(function(x){return x.count;}),
       hovertemplate:'%{location}<br><b>%{customdata}</b> records<extra></extra>'}
    ],chartLayout({
      margin:{l:0,r:0,t:0,b:0},
      geo:{scope:'world',projection:{type:'natural earth'},
        showland:true,landcolor:'#fdf5e9',showocean:true,oceancolor:'#e3edf8',
        showcountries:true,countrycolor:'#d9e0e6',showcoastlines:true,coastlinecolor:'#b9c9d8',
        bgcolor:'#fff',lakecolor:'#e3edf8',showframe:false}
    }),chartConfig());
  }).catch(function(){chartEmpty('chart-geo-map','Plotly failed to load.');});
}
function plotTopCountries(countriesList,totalRecords,mappedRecords){
  var el=document.getElementById('chart-top-countries');
  if(!el) return;
  var all=aggregateCountryCounts(countriesList);
  var rows=all.slice(0,10);
  if(mappedRecords==null) mappedRecords=all.reduce(function(a,x){return a+x.count;},0);
  if(totalRecords==null) totalRecords=mappedRecords;
  setChartSub('chart-top-countries','n = '+fmt(mappedRecords)+' mapped / '+fmt(totalRecords)+' total records');
  if(!rows.length){chartEmpty('chart-top-countries','No country counts.');return;}
  rows=rows.slice().reverse();
  var max=Math.max.apply(null,rows.map(function(x){return x.count;}))||1;
  var head=el.parentNode?el.parentNode.querySelector('.chart-h h3'):null;
  if(head) head.textContent='Top '+rows.length+' countries · 国家 Top '+rows.length;
  ensurePlotly().then(function(){
    return pvPlot(el,[{
      x:rows.map(function(x){return x.count;}),y:rows.map(function(x){return x.name;}),
      type:'bar',orientation:'h',
      marker:{color:rows.map(function(x){return x.count;}),colorscale:PLOTLY_BLUES,cmin:0,cmax:max,showscale:false},
      text:rows.map(function(x){return fmt(x.count);}),textposition:'outside',
      hovertemplate:'%{y}<br><b>%{x}</b> records<extra></extra>'
    }],chartLayout({
      margin:{l:110,r:44,t:8,b:42},bargap:.28,
      xaxis:{title:{text:'Record Count',font:{size:11.5}},gridcolor:'#eef2f5',zeroline:false},
      yaxis:{automargin:true,tickfont:{size:11},gridcolor:'#fff'}
    }),chartConfig());
  }).catch(function(){chartEmpty('chart-top-countries','Plotly failed to load.');});
}
function hostGenusRows(rows){
  var map={},famMap={},familyRecords=0;
  (rows||[]).forEach(function(r){
    var host=(r.host||r.host_cn||'').trim()||'Unlabeled';
    var genus=host.split(/\s+/)[0]||'Unlabeled';
    var n=Number(r.records)||1;
    var target=/aceae$/i.test(genus)?famMap:map;
    if(target===famMap) familyRecords+=n;
    if(!target[genus]) target[genus]={genus:genus,records:0,species:[]};
    target[genus].records+=n;
    target[genus].species.push({name:host,records:n});
  });
  function sorted(m){return Object.keys(m).map(function(k){return m[k];}).sort(function(a,b){return b.records-a.records;});}
  return {genera:sorted(map),families:sorted(famMap),familyRecords:familyRecords};
}
function hostGenusAxis(max){
  var raw=Math.max(1,max)/5,p=Math.pow(10,Math.floor(Math.log10(raw))),f=raw/p;
  var nf=f<=1?1:f<=2?2:f<=2.5?2.5:f<=5?5:10;
  var step=nf*p,ticks=[];
  for(var i=5;i>=0;i--) ticks.push(Math.round(step*i*100)/100);
  return {max:step*5,ticks:ticks};
}
function hostGenusCssBars(el,data){
  var max=1;
  data.forEach(function(x){if(x.records>max)max=x.records;});
  var ax=hostGenusAxis(max);
  var top=data.slice(0,15);
  el.classList.add('chart-css-bars');
  var labels=top.map(function(x){
    var short=x.genus.replace(/\s*\(\d+\s*genera?\)\s*$/i,'');
    return '<span class="cl" title="'+esc(x.genus)+'"><span>'+esc(short)+'</span></span>';
  }).join('');
  el.innerHTML='<div class="col-chart-wrap">'+
    '<div class="col-yaxis" aria-hidden="true">'+ax.ticks.map(function(t,i){
      return '<span style="top:'+(i*20)+'%">'+fmt(t)+'</span>';
    }).join('')+'</div>'+
    '<div class="col-main">'+
      '<div class="col-chart">'+top.map(function(x){
        var pct=Math.max(1.5,x.records/ax.max*100);
        return '<div class="col" title="'+esc(x.genus)+' · '+fmt(x.records)+' records"><span class="cbar" style="height:'+pct.toFixed(2)+'%">'+
          '<span class="cv">'+fmt(x.records)+'</span></span></div>';
      }).join('')+'</div>'+
      '<div class="col-labels">'+labels+'</div>'+
    '</div></div>';
  el.setAttribute('role','img');
  el.setAttribute('aria-label','Host genus distribution: top '+top.length+' of '+data.length+' genera by record count.');
  if(document.getElementById('host-genus-table')) el.setAttribute('aria-describedby','host-genus-table');
}
function plotHostGenus(rows){
  var el=document.getElementById('chart-host-genus');
  if(!el) return;
  var all=hostGenusRows(rows).genera;
  var data=all.slice(0,6);
  var rest=all.slice(6);
  if(rest.length){
    var other=rest.reduce(function(s,x){return s+(Number(x.records)||0);},0);
    data.push({genus:'Other ('+rest.length+' genera)',records:other});
  }
  if(!data.length){chartEmpty('chart-host-genus','No host records.');return;}
  // A 7-category bar chart does not justify loading Plotly (~1 MB over the wire);
  // the CSS column chart keeps the dossier page Plotly-free.
  hostGenusCssBars(el,data);
}
function variationMatrix(v){
  var L=Math.max(Number(v.length)||0,0);
  var z={A:new Array(L),T:new Array(L),G:new Array(L),C:new Array(L)};
  for(var i=0;i<L;i++){z.A[i]=0;z.T[i]=0;z.G[i]=0;z.C[i]=0;}
  var ref=String(v.reference_sequence||'').toUpperCase();
  for(var j=0;j<Math.min(L,ref.length);j++){
    var b=ref.charAt(j);
    if(z[b]) z[b][j]=1;
  }
  (v.sites||[]).forEach(function(s){
    var p=Number(s.p)-1;
    if(p<0||p>=L) return;
    z.A[p]=Number(s.a)||0;z.T[p]=Number(s.t)||0;z.G[p]=Number(s.g)||0;z.C[p]=Number(s.c)||0;
  });
  return [z.A,z.T,z.G,z.C];
}
function plotVariationHeatmap(v){
  var el=document.getElementById('chart-var-heatmap');
  if(!el) return;
  var L=Number(v.length)||0;
  if(!L){chartEmpty('chart-var-heatmap','No alignment length.');return;}
  ensurePlotly().then(function(){
    var matrix=variationMatrix(v);
    return pvPlot(el,[{
      z:matrix,x:Array.from({length:L},function(_,i){return i+1;}),y:['A','T','G','C'],
      type:'heatmap',colorscale:PLASMA,zmin:0,zmax:1,
      colorbar:{title:{text:'Frequency',font:{size:10.5}},thickness:11,len:.72,outlinewidth:0},
      hovertemplate:'Position %{x}<br>%{y}: <b>%{z:.2f}</b><extra></extra>'
    }],chartLayout({
      margin:{l:42,r:72,t:8,b:44},height:350,
      xaxis:{title:{text:'Alignment Reference Coordinate (nt)',font:{size:11}},gridcolor:'#fff'},
      yaxis:{tickfont:{size:10.5},gridcolor:'#fff'}
    }),chartConfig());
  }).catch(function(){chartEmpty('chart-var-heatmap','Plotly failed to load.');});
}
function plotVariationRate(v){
  var el=document.getElementById('chart-var-rate');
  if(!el) return;
  var L=Number(v.length)||0;
  if(!L){chartEmpty('chart-var-rate','No alignment length.');return;}
  var rates=new Array(L).fill(0);
  (v.sites||[]).forEach(function(s){var p=Number(s.p)-1;if(p>=0&&p<L)rates[p]=Number(s.rate)||0;});
  var hot=(v.hotspots||[]).slice(0,10);
  var annotations=[],lastP=-999;
  hot.slice(0,10).forEach(function(sp,i){
    if(Math.abs(sp.p-lastP)<22) return;
    lastP=sp.p;
    annotations.push({x:sp.p,y:sp.rate,text:sp.p+'nt',showarrow:true,arrowhead:2,ax:0,
      ay:(i%2?-38:-18),font:{size:9.5,color:'#2c3e50'},bgcolor:'rgba(255,255,255,.85)',borderpad:1});
  });
  ensurePlotly().then(function(){
    return pvPlot(el,[{
      x:Array.from({length:L},function(_,i){return i+1;}),y:rates,type:'scatter',mode:'lines',
      line:{color:'#c0392b',width:1.5,shape:'linear'},name:'Polymorphism Rate',
      hovertemplate:'Position %{x}<br>Rate <b>%{y:.3f}</b><extra></extra>'
    },{
      x:hot.map(function(s){return s.p;}),y:hot.map(function(s){return s.rate;}),
      type:'scatter',mode:'markers',name:'Key hotspots',
      marker:{symbol:'triangle-down',size:9,color:'#c0392b',line:{color:'#fff',width:1}},
      hovertemplate:'Hotspot %{x}<br>Rate <b>%{y:.3f}</b><extra></extra>'
    }],chartLayout({
      margin:{l:52,r:18,t:18,b:42},height:330,showlegend:true,
      legend:{orientation:'h',x:1,y:1.12,xanchor:'right',font:{size:10.5}},
      xaxis:{title:{text:'Reference Coordinate (nt)',font:{size:11}},gridcolor:'#eef2f5',zeroline:false},
      yaxis:{title:{text:'Polymorphism Rate',font:{size:11}},gridcolor:'#eef2f5',zeroline:false,rangemode:'tozero'},
      annotations:annotations
    }),chartConfig());
  }).catch(function(){chartEmpty('chart-var-rate','Plotly failed to load.');});
}
function resizeCharts(){
  if(!window.Plotly) return;
  Array.prototype.forEach.call(document.querySelectorAll('.chart.js-plotly-plot'),function(p){
    try{window.Plotly.Plots.resize(p);}catch(e){}
  });
}
window.addEventListener('resize',function(){setTimeout(function(){resizeCharts();syncStripTop();},120);});
function prefetchPlotly(){
  if(window.Plotly) return;
  var warm=function(){ensurePlotly().catch(function(){});};
  if(typeof requestIdleCallback==='function') requestIdleCallback(warm,{timeout:4000});
  else setTimeout(warm,2500);
}

function renderOmicsTrends(d){
  var el=document.getElementById('trends-content'); if(!el||el.dataset.rendered==='1')return;
  el.dataset.rendered='1';
  if(!d||!d.trends){el.innerHTML='<p class="omics-note">No trend data in this build.</p>';return;}
  var t=d.trends;
  var countriesList=t.countries||[];
  var head='<div class="statline">'+
    '<span class="stat"><b>'+fmt(d.total)+'</b>GenBank records</span>'+
    '<span class="stat"><b>'+fmt((t.countries||[]).length)+'</b>countries</span>'+
    '<span class="stat"><b>'+fmt((t.hosts||[]).length)+'</b>hosts</span>'+
    '<span class="stat"><b>'+fmt((t.years||[]).length)+'</b>years with records</span></div>';
  var charts='<div class="chart-grid">'+
    chartPanel('chart-temporal','Temporal distribution · 时间分布','Records by collection year; hover for counts.', '' )+
    chartPanel('chart-geo-bars','Geographic distribution · 地理分布','Top 15 countries + Other; stacked by collection period.','')+
    chartPanel('chart-geo-map',L('Geographic map','地理地图'),'Background shading and bubbles use GenBank Geo_Location counts; country names mapped the same way as Explorer.','wide map')+
    chartPanel('chart-top-countries','','Ranked by GenBank record count; same Blues scale as the map.','wide')+
  '</div>';
  var countCols=[
    {en:'Name',zh:'名称',k:'0'},
    {en:'Records',zh:'记录数',cls:'num',fmt:function(x){return fmt(x[1]);}}
  ];
  function countRows(items){return (items||[]).map(function(x){return {'0':x[0],'1':x[1]};});}
  function block(label,rows,id){
    if(!rows.length) return '';
    return '<div class="count-card"><h4>'+esc(label)+'</h4>'+
      table(id,countCols,rows,{max:240})+'</div>';
  }
  /* The five count tables are short and narrow, so they sit in a responsive
     grid instead of five full-width stacks. */
  var details='<details class="acc" style="margin-top:12px"><summary>Count tables · 全部计数（年份 / 国家 / 宿主 / 片段 / 完整性）</summary>'+
    '<div class="count-grid">'+
      block('Records by year · 按年份',countRows(t.years),'trend-year-table')+
      block('Records by country · 按国家',countRows(t.countries),'trend-country-table')+
      block('Records by host · 按宿主',countRows(t.hosts),'trend-host-table')+
      block('Segments · 片段',countRows(t.segments),'trend-seg-table')+
      block('Completeness · 完整性',countRows(t.completeness),'trend-comp-table')+
    '</div></details>';
  el.innerHTML=head+charts+details+
    '<p class="omics-note">Charts are rendered from every GenBank record in this bundle. The map and Top-N chart use every GenBank Geo_Location country (Explorer name mapping); unmapped names are skipped. Counts are local database counts, not official prevalence.</p>';
  var totalRecords=Number(d.total)||0;
  if(!totalRecords) countriesList.forEach(function(x){totalRecords+=Number(Array.isArray(x)?x[1]:x.count)||0;});
  var rowsN=(d.rows||[]).length;
  var mappedRecords=aggregateCountryCounts(countriesList).reduce(function(a,x){return a+x.count;},0);
  plotTemporal(t.years);
  setChartSub('chart-temporal','n = '+fmt(rowsN)+' records / '+fmt(totalRecords)+' total records');
  plotGeoBars(d.rows,totalRecords);
  setChartSub('chart-geo-bars','n = '+fmt(rowsN)+' mapped / '+fmt(totalRecords)+' total records (Unlabeled kept)');
  plotGeoMap(countriesList,totalRecords,mappedRecords);
  plotTopCountries(countriesList,totalRecords,mappedRecords);
  setTimeout(resizeCharts,120);
}

/* ── Overview · Distribution & timeline (P2) ──────────────────────────────
 * The same sequence bundle that powers Sequence → Trends, promoted to the
 * overview: 1/2/5-year bins, grouping by country / host / completeness, and
 * click-to-filter on the record table. Deliberately no second chart stack —
 * the four full trend charts stay in the Sequence module. */
var OV_TL=null;
var OV_TL_COLORS=['#1f6fa9','#2c6e49','#b7553f','#6b5b95','#c98a2e','#3f8fa8','#8a5a83','#5d6b7a','#a8b3bd'];
function ovTlGroupOf(r,mode){
  if(mode==='host'){ var h=String(r.host||'').trim(); return h||'Unknown host'; }
  if(mode==='completeness'){
    var c=String(r.completeness||'').toLowerCase();
    return c==='complete'?'Complete':c==='partial'?'Partial':(c?'Other':'Unknown');
  }
  var co=String(r.country||'').trim(); return co||'Unknown';
}
function ovTlDated(){
  if(!OV_TL) return [];
  return OV_TL.rows.filter(function(r){
    var y=Number(r.year);
    return y>=1900&&y<=2100;
  });
}
function ovTlTableRows(){
  if(!OV_TL) return [];
  var rows=ovTlDated();
  var sel=OV_TL.sel;
  if(sel){
    rows=rows.filter(function(r){
      var y=Number(r.year);
      if(y<sel.from||y>sel.to) return false;
      var raw=ovTlGroupOf(r,OV_TL.group);
      return sel.group==='Other'?OV_TL.keep.indexOf(raw)<0:raw===sel.group;
    });
  }
  return rows;
}
function ovTlPaintTable(){
  var box=document.getElementById('ov-tl-table');
  if(!box) return;
  var rows=ovTlTableRows();
  if(!rows.length){
    box.innerHTML='<p class="omics-note">'+esc(L('No records in this selection.','该筛选下没有记录。'))+'</p>';
    return;
  }
  var cols=[
    {en:'Accession',zh:'编号',fmt:function(r){return link('https://www.ncbi.nlm.nih.gov/nuccore/'+encodeURIComponent(r.accession||''),esc(r.accession||'—'));}},
    {en:'Year',zh:'年份',cls:'num',k:'year'},
    {en:'Country',zh:'国家',fmt:function(r){return esc(r.country||'—');}},
    {en:'Host',zh:'宿主',fmt:function(r){return esc(clip(r.host||'—',70));}},
    {en:'Completeness',zh:'完整性',fmt:function(r){var c=String(r.completeness||'');return c?chip(c,c==='complete'?'green':'amber'):'—';}},
    {en:'Segment',zh:'片段',fmt:function(r){return esc(r.segment||'—');}},
    {en:'Reference',zh:'参考',fmt:function(r){return r.reference_sequence?chip('reference','green'):'—';}}
  ];
  box.innerHTML=pagedTable('ov-tl-records',cols,rows,{pageSize:50,max:420,caption:'Timeline records'});
  pagedRender('ov-tl-records');
}
function ovTlPaintSelection(){
  var box=document.getElementById('ov-tl-sel');
  if(!box) return;
  var sel=OV_TL&&OV_TL.sel;
  var n=ovTlTableRows().length;
  if(!sel){
    box.innerHTML='<span class="ov-tl-seln">'+fmt(n)+' '+esc(L('dated records shown','条有日期的记录'))+'</span>';
    return;
  }
  box.innerHTML='<span class="ov-tl-selchip"><b>'+esc(sel.group)+'</b> · '+esc(sel.from+'–'+sel.to)+'</span>'+
    '<button type="button" class="btn ghost" id="ov-tl-clear">'+esc(L('Clear ×','清除 ×'))+'</button>'+
    '<span class="ov-tl-seln">'+fmt(n)+' '+esc(L('records in selection','条记录'))+'</span>';
  var clear=document.getElementById('ov-tl-clear');
  if(clear) clear.onclick=function(){
    OV_TL.sel=null;
    ovTlPaintSelection();ovTlPaintTable();ovTlDraw();
  };
}
function ovTlDraw(){
  if(!OV_TL) return;
  var el=document.getElementById('chart-ov-timeline');
  if(!el) return;
  var mode=OV_TL.group, bin=OV_TL.bin;
  var coarse=!!(window.matchMedia&&window.matchMedia('(max-width:700px)').matches);
  var dated=ovTlDated();
  if(!dated.length){
    el.innerHTML='<div class="chart-empty">'+esc(L('No dated records in this build.','本次构建没有带日期的记录。'))+'</div>';
    return;
  }
  var totals={};
  dated.forEach(function(r){
    var g=ovTlGroupOf(r,mode);
    totals[g]=(totals[g]||0)+1;
  });
  var byCount=Object.keys(totals).sort(function(a,b){return totals[b]-totals[a]||a.localeCompare(b);});
  var keep=byCount.slice(0,8);
  var useOther=byCount.length>keep.length;
  var groups=keep.concat(useOther?['Other']:[]);
  OV_TL.keep=keep;
  var buckets={};
  groups.forEach(function(g){buckets[g]={};});
  dated.forEach(function(r){
    var raw=ovTlGroupOf(r,mode);
    var g=keep.indexOf(raw)>=0?raw:(useOther?'Other':raw);
    if(!buckets[g]) buckets[g]={};
    var y=Number(r.year);
    var start=Math.floor(y/bin)*bin;
    var e=buckets[g][start]||(buckets[g][start]={n:0,accs:[]});
    e.n++;
    if(e.accs.length<6) e.accs.push(r.accession||'');
  });
  var minYear=Infinity,maxYear=-Infinity;
  dated.forEach(function(r){var y=Number(r.year);if(y<minYear)minYear=y;if(y>maxYear)maxYear=y;});
  var traces=[],legend=[];
  groups.forEach(function(g,i){
    var color=OV_TL_COLORS[Math.min(i,OV_TL_COLORS.length-1)];
    var data=buckets[g]||{};
    var xs=[],ys=[],sizes=[],custom=[];
    Object.keys(data).map(Number).sort(function(a,b){return a-b;}).forEach(function(start){
      var e=data[start];
      var lo=Math.max(start,minYear), hi=Math.min(start+bin-1,maxYear);
      xs.push((start+bin/2));
      ys.push(g);
      sizes.push(Math.min(34,6+Math.sqrt(e.n)*(coarse?2.0:2.4)));
      custom.push({label:(lo===hi?String(lo):lo+'–'+hi),n:e.n,accs:e.accs.join(', ')});
    });
    traces.push({
      type:'scatter',mode:'markers',name:g,x:xs,y:ys,
      marker:{size:sizes,color:color,line:{color:'#fff',width:1},opacity:0.88,sizemode:'diameter'},
      cliponaxis:false,
      customdata:custom,
      hovertemplate:'<b>%{y}</b> · %{customdata.label}<br><b>%{customdata.n}</b> records'+
        '<br><span style="opacity:.75">%{customdata.accs}</span><extra></extra>'
    });
    legend.push('<span><i style="background:'+color+'"></i>'+esc(g)+'</span>');
  });
  var height=Math.max(coarse?240:220,(coarse?74:84)+groups.length*(coarse?32:34));
  el.style.height=height+'px';
  ensurePlotly().then(function(){
    var layout=chartLayout({
      height:height,
      margin:{l:coarse?104:150,r:coarse?34:24,t:12,b:38},
      showlegend:false,
      hovermode:'closest',
      xaxis:{title:{text:L('Year','年份'),font:{size:11.5}},gridcolor:'#eef2f5',zeroline:false,linecolor:'#dbe4ec',range:[minYear-2,maxYear+2]},
      yaxis:{type:'category',categoryorder:'array',categoryarray:groups.slice().reverse(),
        tickvals:groups.slice().reverse(),
        ticktext:groups.slice().reverse().map(function(x){return coarse&&x.length>22?x.slice(0,20)+'…':x;}),
        gridcolor:'#f3f6f8',zeroline:false,linecolor:'#dbe4ec',tickfont:{size:coarse?10:11}},
      hoverlabel:{bgcolor:'#fff',bordercolor:'#cfdae4',font:{family:CHART_FONT,size:11.5,color:'#2c3e50'}}
    });
    return window.Plotly.react(el,traces,layout,chartConfig()).then(function(){
      if(el.removeAllListeners) el.removeAllListeners('plotly_click');
      el.on('plotly_click',function(ev){
        var p=ev&&ev.points&&ev.points[0];
        if(!p) return;
        var start=Math.floor((Number(p.x)-bin/2)/bin)*bin;
        var lo=Math.max(start,minYear), hi=Math.min(start+bin-1,maxYear);
        OV_TL.sel={group:String(p.y),from:lo,to:hi};
        ovTlPaintSelection();ovTlPaintTable();
      });
      el.setAttribute('role','img');
      el.setAttribute('aria-label','Dated records by '+(mode==='host'?'host':mode==='completeness'?'completeness':'country')+', '+bin+'-year bins. Click a point to filter the table.');
    });
  }).catch(function(){
    el.innerHTML='<div class="chart-empty">Plotly failed to load.</div>';
  });
  var leg=document.getElementById('ov-tl-legend');
  if(leg) leg.innerHTML=legend.join('')+'<span class="note">'+esc(L('circle size = records in the bin','圆点大小＝该时间段记录数'))+'</span>';
}
function renderOverviewTimeline(d){
  var el=document.getElementById('timeline-content');
  if(!el||el.dataset.rendered==='1') return;
  el.dataset.rendered='1';
  if(!d||!d.rows||!d.rows.length){
    el.innerHTML='<p class="omics-note">'+esc(L('No GenBank records with dates in this build.','本次构建没有带日期的 GenBank 记录。'))+'</p>';
    return;
  }
  var rows=d.rows, dated=rows.filter(function(r){var y=Number(r.year);return y>=1900&&y<=2100;});
  var years=dated.map(function(r){return Number(r.year);});
  var ymin=years.length?Math.min.apply(null,years):'—';
  var ymax=years.length?Math.max.apply(null,years):'—';
  var t=d.trends||{};
  /* Phones: 1-year bins turn 57 years into a hairball and long country rows
     leave no room for markers. Start at 5 years there, keep 1 year on desktop. */
  var coarse=!!(window.matchMedia&&window.matchMedia('(max-width:700px)').matches);
  var initialBin=coarse?5:1;
  OV_TL={rows:rows,bin:initialBin,group:'country',sel:null,keep:[]};
  var href=moduleHref('sequence',CURRENT&&CURRENT.slug)+'#trends';
  el.innerHTML='<div class="statline">'+
      '<span class="stat"><b>'+fmt(dated.length)+'</b>'+esc(L('dated records','有日期'))+'</span>'+
      '<span class="stat"><b>'+esc(years.length?ymin+'–'+ymax:'—')+'</b>'+esc(L('year range','年份'))+'</span>'+
      '<span class="stat"><b>'+fmt((t.countries||[]).length)+'</b>'+esc(L('countries','国家'))+'</span>'+
      '<span class="stat"><b>'+fmt((t.hosts||[]).length)+'</b>'+esc(L('hosts','宿主'))+'</span>'+
    '</div>'+
    '<div class="ov-tl-tools">'+
      '<div class="ov-tl-seg" role="group" aria-label="Time bin"><span class="ov-tl-lab">Time bin</span>'+
        '<button type="button" class="btn'+(initialBin===1?' on':'')+'" data-ov-bin="1">1 yr</button>'+
        '<button type="button" class="btn'+(initialBin===2?' on':'')+'" data-ov-bin="2">2 yr</button>'+
        '<button type="button" class="btn'+(initialBin===5?' on':'')+'" data-ov-bin="5">5 yr</button></div>'+
      '<label class="ov-tl-field">Group by <select id="ov-tl-group">'+
        '<option value="country">Region / country 国家</option>'+
        '<option value="host">Host 宿主</option>'+
        '<option value="completeness">Completeness 完整性</option>'+
      '</select></label>'+
      '<a class="btn ghost" href="'+esc(href)+'">Full trends 完整趋势 ↗</a>'+
    '</div>'+
    '<div id="chart-ov-timeline" class="chart ov-tl-chart" role="img" aria-label="Dated records by country"></div>'+
    '<div class="ov-tl-legend" id="ov-tl-legend"></div>'+
    '<div class="ov-tl-sel" id="ov-tl-sel"></div>'+
    '<div id="ov-tl-table"></div>'+
    '<p class="omics-note">'+esc(L('Each circle is one group × time bin; circle size is the number of records. Click a circle to filter the record table below. Year is the local sequence table year (collection date where available, otherwise the GenBank release year). Counts are local-database counts, not official prevalence.','每个圆点＝一个分组 × 一个时间段，圆点大小是该段内记录数。点击圆点可筛选下方记录表。年份来自本地序列表（有采集日期时用采集日期，否则用 GenBank 发布日期）。计数为本地数据库计数，不代表官方流行率。'))+'</p>';
  var bins=el.querySelectorAll('[data-ov-bin]');
  Array.prototype.forEach.call(bins,function(btn){
    btn.onclick=function(){
      Array.prototype.forEach.call(bins,function(x){x.classList.remove('on');});
      btn.classList.add('on');
      OV_TL.bin=Number(btn.getAttribute('data-ov-bin'))||1;
      OV_TL.sel=null;
      ovTlPaintSelection();ovTlPaintTable();ovTlDraw();
    };
  });
  var sel=document.getElementById('ov-tl-group');
  if(sel) sel.onchange=function(){
    OV_TL.group=sel.value;
    OV_TL.sel=null;
    ovTlPaintSelection();ovTlPaintTable();ovTlDraw();
  };
  ovTlPaintSelection();
  ovTlPaintTable();
  ovTlDraw();
}
function renderOmicsVariation(v){
  var el=document.getElementById('variation-content'); if(!el||el.dataset.rendered==='1')return;
  el.dataset.rendered='1';
  if(!v){el.innerHTML='<p class="omics-note">Variation has not been precomputed for this virus yet. The page will show it once build_variation.py has processed this slug.</p>';return;}
  var nSeq=Number(v.n_sequences)||0;
  var vLen=Number(v.length)||0;
  var vNv=Number(v.n_variable)||0;
  var pdist=vLen?vNv/vLen:0;
  if(nSeq<3){
    var accChips=(v.accessions||[]).map(function(a){
      return link('https://www.ncbi.nlm.nih.gov/nuccore/'+encodeURIComponent(a),esc(a),'');
    }).join(' ');
    var rateValues=nSeq>=2?'0 or 1/(n−1) (0.5 for two sequences)':'0 (a single sequence)';
    el.innerHTML='<div class="statline">'+
      '<span class="stat"><b>'+fmt(nSeq)+'</b>sequences aligned</span>'+
      '<span class="stat"><b>'+fmt(vLen)+'</b>reference nt</span>'+
      '<span class="stat"><b>'+fmt(vNv)+'</b>differing sites</span>'+
      '<span class="stat"><b>'+esc((pdist*100).toFixed(1))+'%</b>pairwise p-distance (differing sites / length)</span></div>'+
      '<div class="item" style="border-color:#f0dcb4;background:#fff7e8">'+
        '<b>Too few sequences for polymorphism statistics \u00b7 序列过少，未绘制多态性图</b>'+
        '<p class="omics-note" style="margin-top:6px">With only '+fmt(nSeq)+' complete same-segment sequence'+(nSeq===1?'':'s')+
        ' aligned, the per-site polymorphism rate can only take the value '+rateValues+
        ', so the alignment matrix and polymorphism-rate curve are not statistically meaningful and are not drawn. '+
        'The listed accessions differ at '+fmt(vNv)+' of '+fmt(vLen)+' nt ('+esc((pdist*100).toFixed(1))+'% pairwise p-distance, differing sites / length; gaps excluded). '+
        'Charts appear automatically once build_variation.py has \u22653 complete sequences for this segment.</p>'+
        '<div class="small muted" style="margin-top:4px">Aligned accessions \u00b7 比对序列：'+(accChips||'\u2014')+'</div>'+
      '</div>'+
      '<p class="omics-note">Reference '+esc(v.reference)+' \u00b7 segment '+esc(v.segment||'\u2014')+' \u00b7 method: pairwise global alignment (see <a href="/viruspage/methods.html">Methods &amp; provenance</a>).</p>';
    return;
  }
  var maxSeq=Number(v.max_seqs)||0;
  var summary='<div class="statline">'+
    '<span class="stat"><b>'+fmt(v.n_sequences)+'</b>sequences aligned</span>'+
    '<span class="stat"><b>'+fmt(v.length)+'</b>reference nt</span>'+
    '<span class="stat"><b>'+fmt(v.n_variable)+'</b>variable sites</span>'+
    '<span class="stat"><b>'+esc((v.mean_rate*100).toFixed(2))+'%</b>mean 1−max allele frequency</span></div>';
  var varExport='<div class="export-bar"><button type="button" class="btn" data-export="csv" data-table="var-table" data-filename="'+esc(pvdbFileName('variation-sites','csv'))+'">Download variable sites CSV</button></div>';
  var heat=chartPanel('chart-var-heatmap','Alignment matrix · 比对矩阵','Per-site A/T/G/C frequency; invariant positions are the reference base, variable sites use aligned frequencies.','wide var-chart');
  var rate=chartPanel('chart-var-rate',L('Polymorphism rate curve','多态率曲线'),'Red line = polymorphism rate; triangles mark the Top 10 hotspots.','wide var-rate');
  var hotCols=[
    {en:'Position',zh:'位点',cls:'num',fmt:function(x){return fmt(x.p);}},
    {en:'Ref',zh:'参考碱基',fmt:function(x){return esc(x.r);}},
    {en:'Rate',zh:'变异率',cls:'num',fmt:function(x){return (x.rate*100).toFixed(1)+'%';}},
    {en:'A / T / G / C',zh:'碱基频率',fmt:function(x){return [x.a,x.t,x.g,x.c].map(function(y){return (y*100).toFixed(0)+'%';}).join(' / ');}}
  ];
  var siteCols=[
    {en:'Position',zh:'位点',cls:'num',fmt:function(x){return fmt(x.p);}},
    {en:'Ref',zh:'参考',fmt:function(x){return esc(x.r);}},
    {en:'A',zh:'A',cls:'num',fmt:function(x){return (x.a*100).toFixed(1)+'%';}},
    {en:'T',zh:'T',cls:'num',fmt:function(x){return (x.t*100).toFixed(1)+'%';}},
    {en:'G',zh:'G',cls:'num',fmt:function(x){return (x.g*100).toFixed(1)+'%';}},
    {en:'C',zh:'C',cls:'num',fmt:function(x){return (x.c*100).toFixed(1)+'%';}},
    {en:'Rate',zh:'变异率',cls:'num',fmt:function(x){return (x.rate*100).toFixed(1)+'%';}}
  ];
  var details='<details class="acc" style="margin-top:12px"><summary>Hotspots and all variable sites · 高变异位点与全部变异位点</summary>'+
    '<div style="padding:4px 12px 12px">'+
      '<h4 style="margin:8px 0 5px;font-size:12.5px;color:var(--navy)">'+L('Top variable sites','高变异位点')+'</h4>'+
      table('hot-table',hotCols,(v.hotspots||[]).slice(0,20),{filter:false})+
      '<h4 style="margin:14px 0 5px;font-size:12.5px;color:var(--navy)">All variable sites · 全部变异位点</h4>'+
      pagedTable('var-table',siteCols,v.sites||[],{pageSize:100,max:520,caption:'All variable sites',export:[{kind:'csv',filename:pvdbFileName('variation-sites','csv'),label:'Download CSV'}]})+
    '</div></details>';
  el.innerHTML=summary+varExport+'<div class="chart-grid">'+heat+rate+'</div>'+details+
    '<p class="omics-note">Reference '+esc(v.reference)+' · segment '+esc(v.segment||'—')+' · '+fmt(v.n_sequences)+' complete sequences aligned. '+
      'Pairwise global alignment of up to '+esc(maxSeq?String(maxSeq):'20–30')+' complete same-segment sequences to the first chosen sequence (reference '+esc(v.reference)+'); gaps excluded; invariant positions are drawn as the reference base; rates/hotspots depend on this reference choice. '+
      'This is a polymorphism rate, not a mutation rate; it is reference-dependent; the alignment is pairwise, not an MSA; current live max '+esc(maxSeq?String(maxSeq):'20–30')+' sequences.</p>';
  plotVariationHeatmap(v);
  plotVariationRate(v);
  var hEl=document.getElementById('chart-var-heatmap');
  var rEl=document.getElementById('chart-var-rate');
  if(hEl){hEl.setAttribute('role','img');hEl.setAttribute('aria-label','Alignment matrix: '+fmt(v.n_sequences)+' sequences, '+fmt(v.length)+' nt reference, '+fmt(v.n_variable)+' variable sites');}
  if(rEl){rEl.setAttribute('role','img');rEl.setAttribute('aria-label','Polymorphism-rate curve: '+fmt(v.n_sequences)+' sequences aligned to '+esc(v.reference)+', '+fmt(v.length)+' nt');}
  pagedRender('var-table');
  setTimeout(resizeCharts,120);
}
var RNA_DATA=null;
function dbnPairs(dbn){
  var st=[],ps=[];
  for(var i=0;i<(dbn||'').length;i++){
    var c=dbn.charAt(i);
    if(c==='(') st.push(i);
    else if(c===')'&&st.length) ps.push([st.pop(),i]);
  }
  return ps;
}
/* ---- RNA figures ---------------------------------------------------------
 * Delegates geometry to /lib/rna-figure.js so this module and /features/ cannot
 * drift apart. The previous local implementation placed each arc with radius
 * span/2 in pixels inside a fixed 220 px viewBox, so long-range pairs were
 * clipped above the top edge; RNAFigure derives the viewBox height from the
 * tallest arc and caps the height with a sqrt() mapping instead.
 * ------------------------------------------------------------------------*/
/* 5'/3' terminal-window dot-bracket per accession (~2 KB), written by
 * tools/split_rna_window_dbn.py. The library-wide 14 MB bundle stays only as
 * the fallback for a rolling deploy, so a long-genome virus no longer pulls it
 * just to draw its own two windows. */
var RNA_WINDOW_ACC = {};
function rnaWindowRow(acc) {
  if (!RNA_WINDOW_ACC[acc]) {
    RNA_WINDOW_ACC[acc] = fetch("/data/rna_window/" + encodeURIComponent(acc) + ".json", { cache: "force-cache" })
      .then(function (r) {
        if (r.ok) return r.json();
        if (r.status !== 404) throw new Error("HTTP " + r.status);
        return fetch("/data/rna_window_dbn.json", { cache: "force-cache" })
          .then(function (x) { if (!x.ok) throw new Error("HTTP " + x.status); return x.json(); })
          .then(function (idx) { return (idx && idx.records && idx.records[acc]) || null; });
      })
      .then(function (row) { return { row: row || null }; })
      .catch(function () { delete RNA_WINDOW_ACC[acc]; return { error: true }; });
  }
  return RNA_WINDOW_ACC[acc];
}

function rnaPairsToArc(pairs) {
  return pairs.map(function (p) { return { i: p[0], j: p[1], c: "rf" }; });
}
function rnaArcSvg(rec, width, label) {
  var dbn = rec.dbn || "";
  var pairs = dbnPairs(dbn);
  if (!pairs.length) return "";
  var svg;
  if (window.RNAFigure) {
    svg = RNAFigure.arcSvg({
      len: Math.max(dbn.length, 1),
      pairs: rnaPairsToArc(pairs),
      width: width || 1160,
      ariaLabel: "RNA secondary structure arc plot"
    });
  } else {
    svg = "";
  }
  return '<div class="rna-figure"><div class="rna-fig-h">' + (label || "Arc plot · 弧形图") +
    ' <span>' + pairs.length + ' base pairs · 滚轮缩放 / 拖动平移</span></div>' + svg + '</div>';
}
function rnaMountainSvg(rec, width) {
  var dbn = rec.dbn || "";
  var pairs = dbnPairs(dbn);
  if (!dbn.length) return "";
  var svg = window.RNAFigure
    ? RNAFigure.mountainSvg({ len: dbn.length, pairs: rnaPairsToArc(pairs), width: width || 1160 })
    : "";
  return '<div class="rna-figure"><div class="rna-fig-h">Mountain plot · 配对深度 <span>纵轴 = 嵌套深度</span></div>' + svg + '</div>';
}

/* Attach pan/zoom to every figure that was just injected into `root`. */
function rnaZoomAll(root) {
  if (!root || !window.SVGZoom) return;
  var svgs = root.querySelectorAll(".rna-figure svg");
  for (var i = 0; i < svgs.length; i++) {
    var sv = svgs[i];
    var host = sv.parentElement;
    if (!host || host.__svgZoom) continue;
    if (host.style.position === "" || host.style.position === "static") host.style.position = "relative";
    SVGZoom.attach(host, sv, {});
  }
}

function rnaSummary(rec) {
  return '<div class="statline">' +
    '<span class="stat"><b>' + (rec.mfe_5 != null ? rec.mfe_5 : "\u2014") + '</b>5\u2032 MFE kcal/mol</span>' +
    '<span class="stat"><b>' + (rec.mfe_3 != null ? rec.mfe_3 : "\u2014") + '</b>3\u2032 MFE kcal/mol</span>' +
    '<span class="stat"><b>' + fmt(rec.bp_mean_pairs) + '</b>BPfold mean pairs</span>' +
    '<span class="stat"><b>' + fmt(rec.bp_windows) + '</b>windows</span></div>';
}

/* For records longer than 1,500 nt the local per-virus file carries no
 * dot-bracket, but the 5'/3' terminal-window dot-brackets do exist library-wide.
 * Fetch that index once on demand and render real arc plots instead of a note. */
function rnaWindowFigures(rec, box) {
  function paint(res) {
    if (res && res.error) {
      box.innerHTML = rnaSummary(rec) +
        '<p class="omics-note">5′/3′ 末端窗口结构图加载失败。可到 <a href="/features/?acc=' +
        encodeURIComponent(rec.accession) + '">/features/</a> 查看。</p>';
      return;
    }
    var row = res && res.row;
    if (!row) {
      box.innerHTML = rnaSummary(rec) +
        '<p class="omics-note">This segment is longer than 1,500 nt, so the full-length dot-bracket layer does not cover it, ' +
        'and no 5′/3′ terminal-window dot-bracket is archived for this accession either. ' +
        'The RNAfold/BPfold statistics above are still available; the cross-virus explorer is at <a href="/features/?acc=' +
        encodeURIComponent(rec.accession) + '">/features/</a>.</p>';
      return;
    }
    var html = rnaSummary(rec);
    var w5 = row.w && row.w.w5, w3 = row.w && row.w.w3;
    if (w5) html += rnaArcSvg({ dbn: w5.d }, 620, '5′ 末端 Arc plot');
    if (w3) html += rnaArcSvg({ dbn: w3.d }, 620, '3′ 末端 Arc plot');
    var d = (w5 && w3 && w5.mfe != null && w3.mfe != null) ? (w3.mfe - w5.mfe) : null;
    html += '<p class="omics-note">' +
      (d == null ? '' : 'ΔMFE(3′−5′) = <b>' + d.toFixed(1) + '</b> kcal/mol' +
        (d < 0 ? '（3′ 更稳定）' : d > 0 ? '（5′ 更稳定）' : '（两端相当）') + '。') +
      '5′/3′ 末端 500 nt 窗口的 RNAfold 点括号；BPfold 滑窗只保留统计。' +
      ' 计算预测，非实验验证。</p>';
    box.innerHTML = html;
    rnaZoomAll(box);
  }
  box.innerHTML = rnaSummary(rec) + '<p class="omics-note">正在载入 5′/3′ 末端结构图…</p>';
  rnaWindowRow(rec.accession).then(function (res) {
    if (box.isConnected === false) return;
    paint(res);
  });
}

/* ---- ScanFold 2D structure panel (forna) --------------------------------
 * /features/ and /virus-structure/ render the stable-region windows with a
 * forna force-directed layout; the profile page reuses the same
 * /api/scanfold/record/<acc> payload and the vendored forna build, loaded only
 * when a record card is opened.
 * ----------------------------------------------------------------------*/
var FORNA_PROMISE = null;
function loadForna() {
  if (window.FornaContainer) return Promise.resolve();
  if (FORNA_PROMISE) return FORNA_PROMISE;
  function js(src) {
    return new Promise(function (res, rej) {
      var sc = document.createElement('script');
      sc.src = src; sc.onload = res; sc.onerror = rej;
      document.body.appendChild(sc);
    });
  }
  FORNA_PROMISE = js('/lib/fornac/jquery.js')
    .then(function () { return js('/lib/fornac/d3.js'); })
    .then(function () { return js('/lib/fornac/fornac.js'); })
    .catch(function (e) { FORNA_PROMISE = null; throw e; });
  return FORNA_PROMISE;
}
function sfPanelHtml(rec) {
  var acc = rec && rec.accession;
  if (!acc) return '';
  return '<details class="sf-panel" data-sf-acc="' + esc(acc) + '" open>' +
    '<summary>' + esc(L('2D structure panel · forna', '2D 结构面板 · forna 力导向')) + '</summary>' +
    '<div class="sf-body"><p class="omics-note">' + esc(L('Loading window data…', '正在加载窗口数据…')) + '</p></div>' +
    '</details>';
}
function renderSfPanel(details) {
  if (details.getAttribute('data-sf-loaded') === '1') return;
  details.setAttribute('data-sf-loaded', '1');
  var body = details.querySelector('.sf-body');
  var acc = details.getAttribute('data-sf-acc') || '';
  if (!body || !acc) return;
  body.innerHTML = '<p class="omics-note">' + esc(L('Loading window data for ', '正在加载 ') + acc + L('…', ' 的窗口数据…')) + '</p>';
  fetch('/api/scanfold/record/' + encodeURIComponent(acc)).then(function (r) {
    if (!r.ok) throw new Error('HTTP ' + r.status);
    return r.json();
  }).then(function (d) {
    var regions = (d.regions || []).slice(0, 30);
    if (!regions.length) throw new Error('no stable regions');
    var id = 'sf-forna-' + String(acc).replace(/[^a-z0-9]/gi, '_');
    body.innerHTML = '<div class="sf-panel-h"><b>' + esc(L('Structure panel', '结构面板')) + '</b><span>' +
      esc(L('forna force-directed 2D', 'forna 力导向 2D')) + '</span><span class="sf-meta"></span></div>' +
      '<div class="sf-dregions"></div>' +
      '<div class="sf-forna" id="' + id + '"></div>' +
      '<pre class="sf-ddbn"></pre>' +
      '<p class="omics-note">' + esc(L('Click a stable region to redraw. Computational prediction, not experimental validation.',
        '点击稳定区可切换；计算预测，非实验验证。')) + '</p>';
    var chips = body.querySelector('.sf-dregions');
    regions.forEach(function (rg, i) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'sfreg';
      b.textContent = rg.start + '\u2013' + rg.end + ' (z ' + fmt(rg.min_z, 1) + ')';
      b.onclick = function () { pickSfRegion(body, d, i); };
      chips.appendChild(b);
    });
    pickSfRegion(body, d, 0);
  }).catch(function (e) {
    var why = L('Per-window ScanFold data is not available for this record',
                '该记录没有逐窗 ScanFold 数据');
    body.innerHTML = '<p class="omics-note">' + esc(why) + ' (' + esc(e.message) + '). ' +
      L('Open the cross-virus explorer at ', '可到 ') +
      link('/features/?acc=' + encodeURIComponent(acc), '/features/') + L('.', ' 查看。') + '</p>';
  });
}
function pickSfRegion(body, d, i) {
  var rg = (d.regions || [])[i];
  if (!rg) return;
  Array.prototype.forEach.call(body.querySelectorAll('.sfreg'), function (b, k) {
    b.classList.toggle('on', k === i);
  });
  var meta = body.querySelector('.sf-meta');
  if (meta) meta.textContent = rg.start + '\u2013' + rg.end + ' · z ' + fmt(rg.min_z, 2);
  var pre = body.querySelector('.sf-ddbn');
  if (pre) pre.textContent = rg.structure || '';
  loadForna().then(function () {
    var box = body.querySelector('.sf-forna');
    if (!box || !box.isConnected) return;
    box.innerHTML = '';
    try {
      var w = Math.max(320, box.clientWidth || 600);
      new FornaContainer('#' + box.id, {
        initialSize: [w, 380], applyForce: true, allowPanning: true, zoomable: true
      }).addRNA(rg.structure, { sequence: String(rg.seq || '').replace(/T/g, 'U') });
    } catch (e) {
      box.innerHTML = '<p class="omics-note" style="padding:10px">' + esc(L('forna render failed', 'forna 渲染失败')) + '</p>';
    }
  }).catch(function () {});
}
function rnaDetailHtml(rec) {
  var out = sfPanelHtml(rec);
  if (rec.svg) {
    out += '<div class="rna-figure"><div class="rna-fig-h">Pre-rendered full 2D · ' + (rec.svg_kind || "SVG") +
      ' <span>' + link(rec.svg, 'open \u2197') + '</span></div><div class="rna-svg-embed" data-svg="' +
      esc(rec.svg) + '"><span class="muted small">Loading SVG\u2026</span></div></div>';
  }
  if (rec.dbn) {
    out += rnaArcSvg(rec) + rnaMountainSvg(rec);
    out += '<details class="acc">'+L('Dot-bracket (' + fmt(rec.dbn.length) + ' nt)','点括号结构（' + fmt(rec.dbn.length) + ' nt）')+'</summary>' +
      '<pre class="dbn">' + esc(rec.dbn) + '</pre></details>';
    out += seqBlock(rec.sequence, 'RNA sequence', ((rec.accession || 'rna') + '.fasta'));
  } else {
    out += '<div data-rna-windows="1"></div>';
  }
  return out;
}
function renderRnaDetail(el) {
  var box = el.querySelector ? el.querySelector('.rna-detail') : null;
  if (!box || box.getAttribute('data-rendered') === '1') return;
  var i = parseInt(el.getAttribute('data-idx'), 10);
  if (!RNA_DATA || !RNA_DATA.records || !RNA_DATA.records[i]) return;
  var rec = RNA_DATA.records[i];
  box.innerHTML = rnaDetailHtml(rec);
  box.setAttribute('data-rendered', '1');
  var sf = box.querySelector('details.sf-panel');
  if (sf) {
    if (sf.open) renderSfPanel(sf);
    else sf.addEventListener('toggle', function () { if (sf.open) renderSfPanel(sf); });
  }
  rnaZoomAll(box);
  var win = box.querySelector('[data-rna-windows]');
  if (win) rnaWindowFigures(rec, win);
  var holder = box.querySelector('.rna-svg-embed');
  if (holder) {
    var url = holder.getAttribute('data-svg');
    if (window.SVGZoom) {
      holder.style.position = 'relative';
      SVGZoom.inlineSvg(holder, url).then(function (svg) {
        SVGZoom.attach(holder, svg, { maxHeight: 560 });
      }).catch(function (e) {
        holder.innerHTML = '<span class="muted small">SVG unavailable: ' + esc(e && e.message ? e.message : String(e)) +
          ' · ' + link(url, 'open ↗') + '</span>';
      });
    } else {
      fetch(url, { cache: 'force-cache' }).then(function (r) { return r.text(); }).then(function (t) {
        t = t.replace(/<\?xml[^>]*>/, '').replace(/<!DOCTYPE[^>]*>/, '').replace(/<script[\s\S]*?<\/script>/gi, '');
        holder.innerHTML = t;
        var svg = holder.querySelector('svg');
        if (svg) {
          try { var bb = svg.getBBox(); if (bb && bb.width && bb.height) svg.setAttribute('viewBox', [bb.x, bb.y, bb.width, bb.height].join(' ')); } catch (e2) {}
          svg.setAttribute('width', '100%'); svg.setAttribute('height', '100%'); svg.setAttribute('preserveAspectRatio', 'xMidYMid meet');
        }
      }).catch(function (e3) {
        holder.innerHTML = '<span class="muted small">SVG unavailable: ' + esc(e3 && e3.message ? e3.message : String(e3)) + '</span>';
      });
    }
  }
}

function renderRna(d){
  var el=document.getElementById('rna-content');
  if(!el||el.dataset.rendered==='1') return;
  el.dataset.rendered='1';
  var gtype=String((CURRENT&&CURRENT.genome&&CURRENT.genome.type)||'');
  if((d&&d.not_applicable)||gtype.toUpperCase().indexOf('DNA')>=0){
    el.innerHTML='<div class="item" style="border-color:#f0dcb4;background:#fff7e8">'+
      '<b>RNA secondary structure is not applicable — DNA genome. 该病毒为 DNA 病毒，不做 RNA 二级结构预测。</b></div>';
    return;
  }
  if(!d||!d.records||!d.records.length){
    el.innerHTML='<p class="omics-note">No RNA secondary-structure prediction is indexed for this virus. The cross-virus layer is at <a href="/features/">/features/</a>.</p>';
    return;
  }
  RNA_DATA=d;
  var s=d.summary||{};
  var records=d.records.slice();
  var rep=records.filter(function(r){return /^NC_/.test(String(r.accession||''));})[0] ||
          records.slice().sort(function(a,b){return (Number(b.length)||0)-(Number(a.length)||0);})[0];
  var repIdx=records.indexOf(rep);
  var others=records.filter(function(r){return r!==rep;});
  var head='<div class="statline">'+
    '<span class="stat"><b>1</b>representative</span>'+
    '<span class="stat"><b>'+fmt(others.length)+'</b>other records</span>'+
    '<span class="stat"><b>'+fmt(s.full_length_2d||0)+'</b>full-length 2D</span>'+
    '<span class="stat"><b>'+fmt(s.with_svg||0)+'</b>pre-rendered SVG</span>'+
    '<span class="stat"><b>'+fmt((s.segments||[]).length)+'</b>'+esc(L('segments','片段'))+'</span>'+
    '<span class="stat"><b>'+fmt(s.bp_windows||0)+'</b>BPfold windows</span></div>';
  if(!s.full_length_2d) head+='<p class="omics-note">This virus has no full-length RNAfold dot-bracket record in the ≤1,500 nt layer (all its segments are &gt;1,500 nt). Each card below carries the 5′/3′ terminal-window RNAfold/BPfold statistics and, on expand, the 5′ and 3′ dot-bracket arc plots. Cross-virus explorer: <a href="/features/">/features/</a>.</p>';
  function rnaCard(r,i,isRep){
    var meta=[];
    if(r.length) meta.push(fmt(r.length)+' nt');
    if(r.mfe_5!=null||r.mfe_3!=null) meta.push('MFE 5′/3′ '+(r.mfe_5!=null?r.mfe_5:'—')+' / '+(r.mfe_3!=null?r.mfe_3:'—')+' kcal/mol');
    if(r.bp_mean_pairs!=null) meta.push('BPfold '+fmt(r.bp_mean_pairs)+' pairs');
    if(r.srfm_cluster!=null) meta.push('cluster '+r.srfm_cluster);
    return '<div class="rna-card'+(isRep?' rna-rep':'')+'">'+
      '<div class="rna-card-h"><b>'+esc(r.accession||'—')+'</b>'+
        (isRep?chip('representative','green'):'')+
        (r.length&&r.length<1000?chip('partial','amber'):'')+
        (r.segment?chip(r.segment):'')+
        (r.mode?chip(r.mode,r.mode==='full_length_2d'?'green':'ghost'):'')+
        (r.accession?link('/features/?acc='+encodeURIComponent(r.accession),'Features ↗'):'')+
        (r.accession?link('/features/?sfacc='+encodeURIComponent(r.accession),'ScanFold ↗'):'')+
        (r.svg?link(r.svg,'SVG ↗'):'')+'</div>'+
      '<div class="rna-meta">'+esc(meta.join(' · '))+'</div>'+
      '<details class="acc rna-details"'+(isRep?' open':'')+' data-idx="'+i+'" ontoggle="renderRnaDetail(this)"><summary>'+
        (r.dbn
          ? 'Arc plot / mountain plot / dot-bracket / sequence · 弧形图 / 点括号'
          : '5′/3′ terminal-window arc plots · 末端窗口弧形图')+
        '</summary><div class="rna-detail"></div></details>'+
    '</div>';
  }
  var repCard=rnaCard(rep,repIdx,true);
  var otherCards=others.map(function(r){return rnaCard(r,records.indexOf(r),false);}).join('');
  var othersBlock=others.length
    ? '<details class="acc rna-others"><summary>Other isolates / partial records · 其他分离物/部分序列 ('+others.length+')</summary><div class="rna-list">'+otherCards+'</div></details>'
    : '';
  var repNote=rep
    ? '<p class="omics-note"><b>Representative '+esc(rep.accession||'')+'</b>'+(rep.length?' · '+fmt(rep.length)+' nt':'')+
      (rep.dbn?' has a full-length RNAfold dot-bracket.':' is above the 1,500 nt full-length RNAfold limit; only 5′/3′ terminal-window arc plots are available.')+
      (others.some(function(r){return r.dbn;})?' Full-length 2D is available only for the partial record(s) listed under Other records.':'')+'</p>'
    : '';
  var viroidNote=isViroid(CURRENT)&&(d.records||[]).some(function(r){return r.dbn;})
    ?'<p class="omics-note">Viroid sequences are folded linearly; the native circular/rod-like structure is not modelled. 类病毒序列按线性折叠，未模拟天然环状/棒状结构。</p>':'';
  el.innerHTML=head+repNote+
    '<p class="omics-note">RNA structure is predicted, not experimentally validated: full-length RNAfold dot-bracket (ViennaRNA 2.7.2, ≤1,500 nt) plus BPfold contact-map statistics for longer segments. Pre-rendered VARNA/RNAplot SVGs are inlined when a record has one; data: /data/rna_svg/ + /data/rna_svg_rnaplot/.</p>'+
    '<div class="rna-list">'+repCard+'</div>'+othersBlock+viroidNote;
  var repDet=el.querySelector('.rna-card.rna-rep .rna-details');
  if(repDet){repDet.setAttribute('open','');renderRnaDetail(repDet);}
}

function renderMissing(present,b){
  var defs={
    overview:[],
    sequence:[['references','Reference sequences · 参考序列','/reference/'],['genome','Genome annotation · 基因组注释','/explorer/'],['cds','CDS / PEP · GenBank 结构','/explorer/'],['rna','RNA secondary structure · RNA 二级结构','/features/'],['structures','Protein structures · 蛋白结构','/structures3d/'],['sequences','GenBank records · 序列记录','/reference/'],['trends','Trends · 趋势','/explorer/'],['variation','Variation · 变异','/explorer/']],
    dossier:[['diseases','Diseases · 病害','/diseases/'],['transmission','Transmission · 传播','/relations/'],['vectors','Vectors · 媒介','/relations/'],['hosts','Hosts · 宿主','/relations/'],['symptoms','Symptoms · 症状','/diseases/'],['photos','Photos · 图片','/photos/']],
    regulation:[['regulations','Regulations · 各国规定','/regulatory/'],['outbreaks','Outbreak events · 疫情事件','/alerts/']],
    control:[['control','Control measures · 防治措施','/control/'],['resistance','Resistance genes & compounds · 抗性基因与化合物','/genes/'],['primers','Primers & detection · 引物与检测','/primers/']]
  }[MODULE]||[];
  defs=defs.map(function(d){
    var p=String(d[1]).split(' · ');
    return [d[0], (p.length===2?L(p[0].trim(),p[1].trim()):d[1]), d[2]];
  });
  var missing=defs.filter(function(d){return present.indexOf(d[0])<0;});
  if(!missing.length) return '';
  return '<section class="missing"><h3>'+L('No local record in this module','本模块暂无记录')+'</h3>'+
    '<p>这些层在站内存在，但这个病毒在当前模块没有匹配记录。空层不会渲染成空表。</p>'+
    '<div class="chips">'+missing.map(function(d){
      var url=d[2];
      if(CURRENT&&CURRENT.links){
        if(d[0]==='diseases') url=CURRENT.links.diseases;
        else if(d[0]==='hosts'||d[0]==='vectors'||d[0]==='transmission') url=CURRENT.links.relations;
        else if(d[0]==='symptoms') url=CURRENT.links.diseases;
        else if(d[0]==='photos') url=CURRENT.links.photos;
        else if(d[0]==='regulations'||d[0]==='outbreaks') url=CURRENT.links.alerts;
        else if(d[0]==='control') url=CURRENT.links.control;
        else if(d[0]==='primers') url=CURRENT.links.primers;
        else if(d[0]==='references'||d[0]==='sequences') url=CURRENT.links.reference;
        else if(d[0]==='literature') url=CURRENT.links.literature;
        else if(d[0]==='dpv'&&CURRENT.links.dpv) url=CURRENT.links.dpv;
        else if(d[0]==='eppo'&&CURRENT.links.eppo) url=CURRENT.links.eppo;
      }
      return link(url,esc(d[1]),'');
    }).join('')+'</div>'+
    '<p class="small muted" style="margin:8px 0 0">Method &amp; provenance · 方法与来源：'+link('/viruspage/methods.html','Methods &amp; provenance')+'</p>'+
    '<p class="small muted" style="margin:8px 0 0">Switch module: '+MODULES.map(function(m){
      return link(moduleHref(m.key,b.slug),esc(L(m.en,m.zh)));
    }).join(' · ')+'</p></section>';
}
var MODULES=[
  {key:'overview',en:'Overview',zh:'总览',icon:'🧾',color:'#1f6fa9'},
  {key:'sequence',en:'Sequence',zh:'序列',icon:'🧬',color:'#4b5fa8'},
  {key:'distribution',en:'Distribution',zh:'地理分布',icon:'🗺️',color:'#14695f'},
  {key:'dossier',en:'Dossier',zh:'档案',icon:'🦠',color:'#b23a48'},
  {key:'regulation',en:'Regulation',zh:'监管',icon:'🌍',color:'#2d5f8a'},
  {key:'control',en:'Control',zh:'防治',icon:'🛡️',color:'#3f6d6a'}
];
var MODULE_BY_KEY={}; MODULES.forEach(function(m){MODULE_BY_KEY[m.key]=m;});
function moduleHref(key,slug){
  if(key==='distribution'){
    var params=new URLSearchParams(),year=new URLSearchParams(location.search).get('year');
    if(slug)params.set('v',slug);
    if(slug&&year)params.set('year',year);
    return '/viruspage/distribution.html'+(slug?'?'+params.toString():'');
  }
  var file=key==='overview'?'/viruspage/':'/viruspage/'+key+'.html';
  return file+(slug?'?v='+encodeURIComponent(slug):'');
}
function moduleCount(key,b){
  if(!b) return 0;
  var c=b.counts||{}, g=b.genome||{};
  if(key==='overview') return 0;
  if(key==='sequence') return g.n_full||g.n_complete||g.n_refseq||0;
  if(key==='dossier') return (c.diseases||0)+(c.hosts||0)+(c.vectors||0)+(c.symptoms||0)+(c.photos||0);
  if(key==='regulation') return (c.regulations||0)+(c.outbreaks||0);
  if(key==='control') return (c.control_strategies||0)+(c.primers||0)+(c.lamp||0);
  return 0;
}
function setupProfileBar(b){
  const bar=document.getElementById('toc'), app=document.getElementById('app');
  if(!bar||!app)return;
  const change=document.createElement('a');
  change.className='profile-change';change.href='/viruspage/';
  change.textContent=b.name||b.ictv||b.slug;
  change.title=change.textContent+' · '+L('Search another virus','检索其他病毒');
  change.setAttribute('aria-label',change.title);
  const mark=document.createElement('div');mark.className='profile-mark';
  if(!bar.dataset.pinnedReady){
    bar.before(mark);bar.dataset.pinnedReady='1';
    const site=document.getElementById('pvdb-nav');
    function update(){
      const top=site&&['sticky','fixed'].includes(getComputedStyle(site).position)?Math.max(0,Math.round(site.getBoundingClientRect().bottom)):0;
      app.style.setProperty('--profile-top',top+'px');
      bar.classList.toggle('pinned',mark.getBoundingClientRect().top<=top+1);
      SCROLL_OFFSET=top+bar.offsetHeight+12;
      app.style.setProperty('--profile-offset',SCROLL_OFFSET+'px');
    }
    let frame;
    function schedule(){if(!frame)frame=requestAnimationFrame(()=>{frame=0;update();});}
    window.addEventListener('scroll',schedule,{passive:true});
    window.addEventListener('resize',schedule);
    if(window.ResizeObserver){const ro=new ResizeObserver(schedule);ro.observe(bar);if(site)ro.observe(site);}
    bar.addEventListener('click',e=>{
      const link=e.target.closest('a:not(.profile-change)');
      if(!link||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey||!bar.classList.contains('pinned'))return;
      try{sessionStorage.setItem('pv-profile-switch',JSON.stringify([link.href,Date.now()]));}catch(_){}
    });
    bar.syncPosition=update;
  }
  bar.prepend(change);
  requestAnimationFrame(()=>{
    bar.syncPosition();
    const active=bar.querySelector('[aria-current="page"]');
    if(active&&bar.scrollWidth>bar.clientWidth)bar.scrollLeft=active.offsetLeft-(bar.clientWidth-active.offsetWidth)/2;
  });
}
function restoreProfilePosition(){
  try{
    const k='pv-profile-switch',v=JSON.parse(sessionStorage.getItem(k)||'null');
    sessionStorage.removeItem(k);
    if(!v||v[0]!==location.href||Date.now()-v[1]>15000)return false;
    requestAnimationFrame(()=>{
      document.getElementById('toc').syncPosition();
      const mark=document.querySelector('#app .profile-mark');
      const top=parseFloat(getComputedStyle(mark).getPropertyValue('--profile-top'))||0;
      window.scrollTo({top:window.scrollY+mark.getBoundingClientRect().top-top+10,behavior:'instant'});
    });return true;
  }catch(_){return false;}
}
function renderModuleTabs(b){
  var el=document.getElementById('toc');
  if(!el) return;
  var slug=b&&b.slug?b.slug:'';
  el.setAttribute('aria-label',L('Profile modules','档案模块'));
  el.onkeydown=function(e){
    if(e.altKey||e.ctrlKey||e.metaKey||e.shiftKey) return;
    var links=Array.from(el.querySelectorAll('a:not(.profile-change)'));
    var i=links.indexOf(e.target);
    if(i<0) return;
    if(e.key==='ArrowLeft') i=(i+links.length-1)%links.length;
    else if(e.key==='ArrowRight') i=(i+1)%links.length;
    else if(e.key==='Home') i=0;
    else if(e.key==='End') i=links.length-1;
    else return;
    e.preventDefault();links[i].focus();
  };
  el.innerHTML=MODULES.map(function(m){
    var count=moduleCount(m.key,b);
    var isOn=m.key===MODULE;
    return '<a href="'+moduleHref(m.key,slug)+'" style="--tc:'+m.color+'" class="'+(isOn?'on':'')+'"'+
      (isOn?' aria-current="page"':'')+' title="'+esc(L(m.en,m.zh))+'">'+
      '<span class="tic" aria-hidden="true">'+vpModuleIcon(m.key)+'</span>'+
      '<span class="tlabel">'+esc(L(m.en,m.zh))+'</span>'+
      (count?'<span class="n">'+fmt(count)+'</span>':'')+'</a>';
  }).join('');
}
/* ── Reading path: one narrative over the parallel module pages ───────── */
var READ_PATH=[
  {key:'overview',en:'Overview',zh:'总览',hash:''},
  {key:'sequence',en:'Sequences & structure',zh:'序列与结构',hash:'#references'},
  {key:'distribution',en:'Distribution',zh:'地理分布',hash:''},
  {key:'dossier',en:'Dossier',zh:'档案',hash:''},
  {key:'regulation',en:'Regulation',zh:'监管',hash:''},
  {key:'control',en:'Control',zh:'防治',hash:''}
];
function readPathHref(step,slug){
  return moduleHref(step.key,slug)+(step.hash||'');
}
function currentReadStep(){
  return MODULE;
}
function nextReadStep(){
  var cur=currentReadStep();
  var keys=READ_PATH.map(function(s){return s.key;});
  var i=keys.indexOf(cur);
  if(i<0) return null;
  if(i<READ_PATH.length-1) return READ_PATH[i+1];
  return {key:'overview',en:'Back to overview',zh:'回到总览',hash:''};
}
function renderNextStep(b){
  var n=nextReadStep();
  if(!n) return '';
  var slug=b&&b.slug?b.slug:'';
  return '<section class="sec next-step"><div class="ns-k">'+esc(L('Next step','下一步'))+'</div>'+
    '<a class="ns-link" href="'+esc(readPathHref(n,slug))+'"><span>'+esc(L(n.en,n.zh))+'</span>'+
    '<span class="ns-arw" aria-hidden="true">→</span></a>'+
    '<span class="ns-note">'+esc(L('The six modules share one virus; switching keeps the current profile.','六个模块共享同一个病毒，切换时保留当前档案。'))+'</span></section>';
}
var NAV_GROUPS={
  overview:[
    {key:'core',en:'Overview',zh:'总览',members:['basic','ai','links']}
  ],
  sequence:[
    {key:'seq',en:'Sequences & structure',zh:'序列与结构',members:['references','genome','cds','rna','structures']},
    {key:'records',en:'Records & variation',zh:'记录与变异',members:['sequences','trends','variation']}
  ],
  distribution:[
    {key:'dist',en:'Distribution atlas',zh:'分布图谱',members:['atlas','map-view','annual','countries','coverage']}
  ],
  dossier:[
    {key:'disease',en:'Disease & spread',zh:'病害与传播',members:['diseases','transmission','vectors']},
    {key:'host',en:'Hosts & symptoms',zh:'宿主与症状',members:['hosts','symptoms','photos']}
  ],
  regulation:[
    {key:'reg',en:'Regulation & events',zh:'监管与事件',members:['regulations','outbreaks']}
  ],
  control:[
    {key:'ctl',en:'Control & detection',zh:'防治与检测',members:['control','resistance','primers']}
  ]
};
function renderSubnav(secs,current){
  var el=document.getElementById('subnav');
  if(!el) return;
  var m=MODULE_BY_KEY[MODULE]||MODULES[0];
  var byId={}; secs.forEach(function(s){byId[s.id]=s;});
  var groups=NAV_GROUPS[MODULE]||[];
  var stamp=(META&&META.generated)?String(META.generated).substr(0,10):'';
  el.setAttribute('aria-label',L('On this page','本页目录'));
  var html='<div class="sn-head"><span class="ic" aria-hidden="true">'+vpModuleIcon(m.key)+'</span><span>'+esc(L(m.en,m.zh))+(stamp?'<small>'+esc(L('Built ','构建日期 ')+stamp)+'</small>':'')+'</span></div>';
  groups.forEach(function(g){
    var members=g.members.filter(function(id){return !!byId[id];});
    if(!members.length) return;
    var count=members.reduce(function(a,id){return a+(parseInt(String(byId[id].count||'0').replace(/,/g,''),10)||0);},0);
    html+='<details class="nav-group" open><summary><span>'+esc(L(g.en,g.zh))+'</span>'+
      (count?'<span class="ng-n">'+fmt(count)+'</span>':'')+'</summary><div class="nav-items">'+
      members.map(function(id){
        var s=byId[id];
        return '<a href="#'+id+'" data-sec="'+id+'" class="sn-i'+(id===current?' on':'')+'">'+
          '<span>'+esc(L(s.en,s.zh))+'</span>'+
          (s.count?'<span class="n">'+esc(s.count)+'</span>':'')+'</a>';
      }).join('')+'</div></details>';
  });
  el.innerHTML=html;
  el.onclick=function(e){
    var a=e.target.closest?e.target.closest('a[data-sec]'):null;
    if(!a||e.defaultPrevented||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey||e.button!==0) return;
    e.preventDefault();
    var id=a.getAttribute('data-sec');
    ensureSection(id).then(function(){
      var section=document.getElementById(id);
      var heading=section&&section.querySelector('h2');
      if(heading){heading.tabIndex=-1;heading.focus({preventScroll:true});}
      scrollToSection(id);
      paintToc();
      try{history.replaceState(null,'',location.pathname+location.search+'#'+id);}catch(err){}
    });
  };
}
function renderSectionStrip(secs){
  var el=document.getElementById('section-strip');
  if(!el) return;
  el.innerHTML=secs.map(function(s){
    return '<a href="#'+esc(s.id)+'" data-sec="'+esc(s.id)+'">'+esc(L(s.en,s.zh))+'</a>';
  }).join('');
  el.onclick=function(e){
    var a=e.target.closest?e.target.closest('a[data-sec]'):null;
    if(!a) return;
    e.preventDefault();
    var id=a.getAttribute('data-sec');
    ensureSection(id).then(function(){
      scrollToSection(id);
      paintToc();
      try{history.replaceState(null,'',location.pathname+location.search+'#'+id);}catch(err){}
    });
  };
  syncStripTop();
}
function syncStripTop(){
  var toc=document.getElementById('toc'),strip=document.getElementById('section-strip');
  if(!toc||!strip) return;
  if(window.matchMedia&&window.matchMedia('(max-width:640px)').matches){
    var h=Math.ceil(toc.getBoundingClientRect().height);
    strip.style.top=(h>0?h:64)+'px';
  }else{
    strip.style.top='';
  }
}
function paintToc(){
  var secs=document.querySelectorAll('main .sec, #dist [data-atlas-section]');
  var current='';
  var atBottom=window.innerHeight+window.pageYOffset>=document.documentElement.scrollHeight-4;
  if(atBottom&&secs.length){
    current=secs[secs.length-1].id;
  }else{
    for(var i=0;i<secs.length;i++){
      if(secs[i].getBoundingClientRect().top<=110) current=secs[i].id;
    }
    if(!current&&secs.length) current=secs[0].id;
  }
  Array.prototype.forEach.call(document.querySelectorAll('#subnav .sn-i'),function(a){
    var on=a.getAttribute('data-sec')===current;
    a.classList.toggle('on',on);
    if(on) a.setAttribute('aria-current','location');
    else a.removeAttribute('aria-current');
    if(on){
      var grp=a.closest?a.closest('details.nav-group'):null;
      if(grp) grp.open=true;
      // Scroll only the sidebar box. Element.scrollIntoView() would also move
      // Chrome's sequential-focus starting point to this anchor, making the
      // first Tab skip the skip-link.
      var sub=document.getElementById('subnav');
      if(sub){
        var ar=a.getBoundingClientRect(),sr=sub.getBoundingClientRect();
        if(ar.top<sr.top) sub.scrollTop-=(sr.top-ar.top)+4;
        else if(ar.bottom>sr.bottom) sub.scrollTop+=(ar.bottom-sr.bottom)+4;
      }
    }
  });
}
var tocRaf=null;
window.addEventListener('scroll',function(){
  if(tocRaf) return;
  tocRaf=requestAnimationFrame(function(){paintToc();tocRaf=null;});
},{passive:true});

function moduleSections(b){
  var secs=[];
  if(MODULE==='sequence'){
    secs.push(sec('references','Reference Sequences','参考序列','<div id="references-content" class="omics-loading"><span class="spin"></span>Loading reference sequences…</div>'));
    secs.push(sec('genome','Genome Map & Annotation','基因组图谱与注释','<div id="genome-content" class="omics-loading"><span class="spin"></span>Loading genome annotation…</div>'));
    secs.push(sec('cds','GenBank Structure · CDS/PEP','GenBank 结构 · CDS/PEP','<div id="cds-content" class="omics-loading"><span class="spin"></span>Loading CDS and protein sequences…</div>'));
    secs.push(sec('rna','RNA Secondary Structure','RNA 二级结构','<div id="rna-content" class="omics-loading"><span class="spin"></span>Loading RNA structure predictions…</div>'));
    secs.push(sec('structures','Protein Structures','蛋白结构','<div id="structures-content" class="omics-loading"><span class="spin"></span>Loading protein structures…</div>'));
    secs.push(sec('sequences','GenBank Records','GenBank 序列记录','<div id="sequences-content" class="omics-loading"><span class="spin"></span>Loading GenBank records…</div>',fmt((b.genome||{}).n_full||0)));
    secs.push(sec('trends','Year & Country Trends','年份与国家趋势','<div id="trends-content" class="omics-loading"><span class="spin"></span>Loading trends…</div>'));
    secs.push(sec('variation','Variation','序列变异','<div id="variation-content" class="omics-loading"><span class="spin"></span>Loading variation…</div>'));
  } else if(MODULE==='distribution'){
    var template=document.getElementById('distribution-panel');
    secs.push(sec('atlas','Distribution atlas','分布图谱',template ? template.innerHTML :
      '<p role="alert">'+L('Distribution panel unavailable.','分布面板加载失败。')+'</p>'));
  } else if(MODULE==='dossier'){
    if(b.diseases) secs.push(sec('diseases','Diseases','病害',renderDiseases(b.diseases),fmt(b.diseases.total)));
    if(b.vectors) secs.push(sec('transmission','Transmission','传播方式',renderTransmission(b.vectors),fmt((b.vectors.triplets||[]).length||b.vectors.total)));
    if(b.vectors) secs.push(sec('vectors','Vectors','媒介',renderVectors(b.vectors),fmt(b.vectors.total)));
    if(b.hosts) secs.push(sec('hosts','Host Plants','宿主植物',renderHosts(b.hosts),fmt(b.hosts.total)));
    if(b.symptoms) secs.push(sec('symptoms','Plant Parts & Symptoms','部位与症状',renderSymptoms(b.symptoms),fmt(b.symptoms.total)));
    if(b.photos) secs.push(sec('photos','Symptom Photos','症状图片',renderPhotos(b.photos),fmt(b.photos.total)));
  } else if(MODULE==='regulation'){
    if(b.regulations) secs.push(sec('regulations','Country Regulations','各国规定',renderRegulations(b.regulations),fmt(b.regulations.total)));
    if(b.outbreaks) secs.push(sec('outbreaks','Outbreak Reports','疫情报告',renderOutbreaks(b.outbreaks),fmt(b.outbreaks.total)));
  } else if(MODULE==='control'){
    if(b.control) secs.push(sec('control','Control Measures','防治措施',renderControl(b.control,b),fmt(((b.control.strategies||[]).length||0)+((b.control.records||[]).length||0))));
    secs.push(sec('resistance','Resistance Genes & Compounds','抗性基因与化合物','<div id="resistance-content" class="omics-loading"><span class="spin"></span>Loading resistance and compound records…</div>'));
    secs.push(sec('primers','Primers & Detection','引物与检测','<div id="primers-content" class="omics-loading"><span class="spin"></span>Loading primers and LAMP sets…</div>',((b.counts&&b.counts.primers)||0)+((b.counts&&b.counts.lamp)||0)||''));
  } else {
    secs.push(sec('basic','Basic Information','基本信息',renderBasic(b)));
    if(window.profileHistory) secs.push(sec('history','Historical records & surveillance','历史记录与监测','<div id="vh" aria-live="polite"></div>'));
    secs.push(sec('ai','AI Summary','智能综述',renderAISection(b)));
    secs.push(sec('links','Database Links','数据库链接',renderRecordLinks(b)));
  }
  return secs.filter(Boolean);
}
var SEC_LINKS={
  diseases:[['diseases','','Diseases']],
  transmission:[['relations','','Relations']],
  vectors:[['relations','','Relations']],
  hosts:[['relations','','Relations']],
  symptoms:[['diseases','','Diseases']],
  photos:[['photos','','Photos']],
  regulations:[['alerts','','Quarantine']],
  outbreaks:[['alerts','','Quarantine']],
  control:[['control','','Control']],
  resistance:[['litmin','tab=resistance','Litmin'],['genes','','Genes & chemistry'],['docking','','Docking']],
  primers:[['primers','','Primers']],
  references:[['reference','','Reference DB']],
  genome:[['reference','','Reference DB'],['features','','RNA features']],
  cds:[['orfann','','ORF annotator']],
  rna:[['features','','Features']],
  sequences:[['reference','','Reference DB']],
  trends:[['reference','','Reference DB']],
  variation:[['reference','','Reference DB']],
  dpv:[['dpv','','DPV']],
  eppo:[['eppo','','EPPO']],
  literature:[['literature','','Literature']]
};
function secLinkUrl(key,extra){
  var L=(CURRENT&&CURRENT.links)||{};
  var url=L[key]||'';
  if(!url){
    var nm=encodeURIComponent((CURRENT&&(CURRENT.name||CURRENT.ictv))||'');
    if(key==='features') url='/features/?q='+nm;
    else if(key==='litmin') url='/litmin/?virus='+nm;
    else if(key==='docking') url='/docking/';
    else if(key==='genes') url='/genes/';
    else if(key==='orfann') url='/orfann/';
    else return '';
  }
  if(extra) url+=(url.indexOf('?')>=0?'&':'?')+extra;
  return url;
}
function injectSecLinks(){
  document.querySelectorAll('main .sec').forEach(function(secEl){
    var conf=SEC_LINKS[secEl.id];
    var right=secEl.querySelector('.sec-h .right');
    if(!conf||!right||right.querySelector('.sec-src-link')) return;
    var html='';
    conf.forEach(function(item){
      var url=secLinkUrl(item[0],item[1]);
      if(url) html+='<a class="sec-src-link" href="'+esc(url)+'" target="_blank" rel="noopener">Open in '+esc(item[2])+' ↗</a>';
    });
    if(html) right.insertAdjacentHTML('afterbegin',html);
  });
}
function renderBundle(b){
  CURRENT=b;
  resetLazy();
  document.getElementById('app').hidden=false;
  document.getElementById('landing').hidden=true;
  document.getElementById('error').hidden=true;
  renderHero(b);
  renderPrintHead(b);
  renderKPIs(b);
  var counts=document.getElementById('profile-counts');
  if(counts){
    counts.hidden=!document.getElementById('kpis').childElementCount;
  }
  var secs=moduleSections(b);
  var only=new URLSearchParams(location.search).get('only');
  if(only) secs=secs.filter(function(s){return s.id===only;});
  var present=secs.map(function(s){return s.id;});
  document.getElementById('main').innerHTML=secs.map(function(s){return s.html;}).join('')+renderNextStep(b)+renderMissing(present,b);
  if(RELATED_DOC) paintRelated();
  injectSecLinks();
  renderModuleTabs(b);setupProfileBar(b);
  // The atlas controls and charts share one filter state inside one panel.
  if(MODULE==='distribution' && document.getElementById('dist')){
    secs=secs.concat([
      {id:'map-view',en:'Collection map',zh:'采集地图'},
      {id:'annual',en:'Annual counts',zh:'年度记录'},
      {id:'countries',en:'Countries & regions',zh:'国家与地区'},
      {id:'coverage',en:'Coverage & sources',zh:'完整度与来源'}
    ]);
  }
  renderSubnav(secs,secs[0]?secs[0].id:'');
  renderSectionStrip(secs);
  if(document.getElementById('vh') && window.profileHistory) window.profileHistory(b,L);
  if(MODULE==='overview') initAISection(b);
  loadModuleData(b);
  paintToc();
  if(location.hash){
    var hid=location.hash.replace('#','');
    ensureSection(hid).then(function(){scrollToSection(hid);paintToc();});
  } else {
    if(!restoreProfilePosition())window.scrollTo(0,0);
  }
}
function vpModuleIcon(key){
 const paths={
 overview:'M5 3h10l4 4v14H5z M14 3v6h5 M9 12h6 M9 16h6',
 sequence:'M5 2c0 11 14 9 14 20M19 2C19 13 5 11 5 22M6 5h12M9 9h6M9 15h6M6 19h12',
 distribution:'M3 5l6-2 6 3 6-2v15l-6 2-6-3-6 2z M9 3v15 M15 6v15',
 dossier:'M4 19C-1 6 14 8 20 3c1 15-7 19-16 16z M3 21L15 10M9 15l5 1',
 regulation:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M3 12h18 M12 3c-5 4-5 14 0 18 5-4 5-14 0-18z',
 control:'M12 2l8 3v6q0 7-8 11-8-4-8-11V5z M8 12l3 3 5-6'
 };
 return '<svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="'+paths[key]+'"/></svg>';
}
function showLanding(){
  document.getElementById('loading').hidden=true;
  document.getElementById('landing').hidden=false;
  document.getElementById('error').hidden=true;
  var n=(LANDING&&LANDING.count)?LANDING.count:(INDEX?INDEX.entities.length:0);
  var m=MODULE_BY_KEY[MODULE]||MODULES[0];
  var examples=['Citrus tristeza virus','Tomato yellow leaf curl virus','Cucumber mosaic virus','Potato virus Y','Tobacco mosaic virus','Peach latent mosaic viroid'];
  var desc={
    overview:L('Virus-centred entry: basic information, AI Summary and database links.','以病毒为核心的入口：基本信息、AI 综述与数据库链接。'),
    sequence:L('Reference sequences → GenBank CDS/PEP → RNA secondary structure → protein structures → year/country trends → variation sites.','参考序列 → GenBank CDS/PEP → RNA 二级结构 → 蛋白结构 → 年份/国家趋势 → 变异位点。'),
    distribution:L('Map collection records and compare annual counts by source.','查看采集记录地图，按来源比较年度统计。'),
    dossier:L('Diseases → transmission modes → vectors → hosts → plant parts and symptoms → symptom photos.','病害 → 传播方式 → 媒介 → 宿主 → 部位与症状 → 症状照片。'),
    regulation:L('National regulatory status, mentions in legal documents, quarantine and outbreak reports.','各国监管状态、法规文件提及、检疫与疫情报道。'),
    control:L('Control measures → resistance genes/compounds/inducers → primers and LAMP.','防治措施 → 抗性基因/化合物/诱导剂 → 完整引物与 LAMP。')
  };
  var cards=MODULES.map(function(x){
    return '<a class="land-card module-card" href="'+moduleHref(x.key,'')+'"'+(x.key===MODULE?' aria-current="page"':'')+' style="--mc:'+x.color+'">'+
      '<div class="mc-ic" aria-hidden="true">'+vpModuleIcon(x.key)+'</div><b>'+esc(L(x.en,x.zh))+'</b>'+
      '<small>'+esc(L({overview:'Virus overview, AI Summary and database links',sequence:'Sequences, structures, trends, variation',distribution:'Collection map, trends and evidence quality',dossier:'Diseases, transmission, hosts, symptoms',regulation:'National regulation and quarantine events',control:'Control, resistance, compounds, primers'}[x.key],{overview:'病毒总览、AI 综述与数据库链接',sequence:'序列、结构、趋势、变异',distribution:'历史采集地图、年度趋势与数据质量',dossier:'病害、传播、宿主、症状',regulation:'各国监管与检疫事件',control:'防治、抗性、化合物、引物'}[x.key]))+'</small></a>';
  }).join('');
  var breadthKeys=['diseases','hosts','vectors','symptoms','photos','regulations','outbreaks','control_strategies','primers','dpv','eppo'];
  function breadth(e){var c=e.c||{};return breadthKeys.filter(function(k){return c[k];}).length;}
  function weight(e){var c=e.c||{};return Object.keys(c).reduce(function(x,k){return x+(c[k]||0);},0);}
  var top=(LANDING&&LANDING.entities&&LANDING.entities.length)?LANDING.entities:
    (INDEX?INDEX.entities:[]).slice().sort(function(a,b){
      return breadth(b)-breadth(a) || weight(b)-weight(a);
    }).slice(0,12);
  var ph=L('Virus name or abbreviation, e.g. TYLCV','病毒名称或缩写，例如 TYLCV');
  var openLabel=L('Search','搜索');
  var pageTitle=MODULE==='overview'?L('Virus profiles','病毒档案'):L(m.en+' profiles',m.zh+'档案');
  var subtitle=MODULE==='overview'?L('Search '+fmt(n)+' profiles by virus name or abbreviation.','按名称或缩写检索 '+fmt(n)+' 份病毒档案。'):desc[MODULE];
  var h2profiles=L('Most complete profiles','收录信息最全的档案');
  var h2inside=L('Inside this module','模块内容');
  document.getElementById('landing').innerHTML=
    '<section class="landing"><div class="profile-intro"><h1>'+esc(pageTitle)+'</h1><p class="lead">'+esc(subtitle)+'</p>'+
    '<div class="bigsearch"><input id="landing-q" class="virus-search" type="search" placeholder="'+esc(ph)+'" aria-label="'+esc(L('Search for a virus','搜索病毒'))+'"><button id="landing-go">'+esc(openLabel)+'</button></div>'+
    '<div class="examples">'+examples.map(function(x){return '<a href="?q='+encodeURIComponent(x)+'">'+esc(x)+'</a>';}).join('')+'</div>'+
    '</div><h2 class="vp-module-heading">'+L('Browse by module','按模块浏览')+'</h2><div class="land-grid vp-modules">'+cards+'</div></section>'+
    '<section class="sec"><div class="sec-h"><div><h2>'+esc(h2profiles)+'</h2></div></div>'+
    '<div class="land-grid">'+top.map(function(e){
      var c=e.c||{}, bits=[];
      ['hosts','diseases','photos','regulations','outbreaks','primers'].forEach(function(k){
        if(c[k]) bits.push(countChip(k,c[k]));
      });
      return '<a class="land-card" href="?v='+encodeURIComponent(e.s)+'"><b>'+esc(e.n)+'</b><small>'+esc(e.i)+(e.f?' · '+esc(e.f):'')+(e.z?' · '+esc(e.z):'')+'</small><div class="chips">'+bits.join('')+'</div></a>';
    }).join('')+'</div></section>'+
    '<section class="sec"><div class="sec-h"><div><h2>'+esc(h2inside)+'</h2></div></div>'+
    '<div class="kvgrid">'+
      (MODULE==='sequence'?
        kv('Reference sequences','参考序列','Full-length RefSeq/reference FASTA; expand, copy or download','RefSeq/参考记录全长 FASTA，可展开、复制、下载')+
        kv('GenBank structure','GenBank 结构','CDS coordinates, product, Protein ID from GFF3/GB, plus CDS nucleotide and PEP protein sequences','GFF3/GB 的 CDS 坐标、产物、Protein ID，以及 CDS 核苷酸与 PEP 蛋白序列')+
        kv('RNA secondary structure','RNA 二级结构','RNAfold dot-bracket, arc/mountain plots, VARNA/RNAplot renders, BPfold terminal-window statistics','RNAfold dot-bracket、弧形图/山图、VARNA/RNAplot 预渲染图、BPfold 末端窗口统计')+
        kv('Protein structure','蛋白结构','Local 3D models, pLDDT, source host and structure viewer','局部 3D 模型、pLDDT、来源宿主与结构查看器')+
        kv('Trends','趋势','Year, country, host, segment, completeness','年份、国家、宿主、片段、完整性')+
        kv('Variation','变异','Reference alignment, all variable sites, top hotspots','参考序列比对、全部可变位点、Top 热点'):
       MODULE==='distribution'?
        kv('Collection map','采集地图','Collection records by country and year','按国家和年份查看采集记录')+
        kv('Annual counts','年度记录','Accessions, official notices and SRA runs are counted separately','分别统计登录号、官方通报和 SRA 运行数'):
       MODULE==='dossier'?
        kv('Diseases','病害','Virus–disease associations, evidence sentences, PVDCDB symptom classes, PlantPAD module','病毒–病害关联、证据句、PVDCDB 症状类、PlantPAD 模块')+
        kv('Transmission','传播','Transmission modes, routes, vector–host triplets, source evidence','传播模式、途径、媒介–宿主三元组、证据原文')+
        kv('Vectors','媒介','Vector species, order/family, persistence, associated hosts, DOI','媒介物种、目/科、持久性、关联宿主、DOI')+
        kv('Hosts','宿主','Host species, family/genus, crop category, record count, source','宿主物种、科属、作物类别、记录数、来源')+
        kv('Symptoms','症状','Host × plant part × bilingual symptom × evidence tier','宿主 × 部位 × 双语症状 × 证据等级')+
        kv('Photos','照片','EPPO / DPV / monographs / paper plates, source page preserved','EPPO / DPV / 专著 / 论文图版，保留来源页'):
       MODULE==='regulation'?
        kv('National regulation','各国监管','Country/jurisdiction, authority, status text, year, provision, plant material','国家/辖区、主管机构、状态原文、年份、条款、植物材料')+
        kv('Mentions in legal documents','法规文件提及','Name hits in national legal documents; weak evidence is flagged separately','各国法规文件中的名称命中，弱证据单独标注')+
        kv('Quarantine events','检疫事件','WTO ePing, EPPO, IPPC, NAPPO, EFSA reports','WTO ePing、EPPO、IPPC、NAPPO、EFSA 报告'):
       MODULE==='control'?
        kv('Control measures','防治措施','12 strategy classes, evidence tiers, EPPO/DPV source sentences','12 类策略、证据等级、EPPO/DPV 原文句')+
        kv('Resistance genes','抗性基因','RNAi pathway genes, host-resistance literature evidence','RNAi 通路基因、宿主抗性文献证据')+
        kv('Compounds','化合物','Antiviral compounds, formula/molecular weight, SMILES, PubChem/ChEMBL','抗病毒化合物、分子式/分子量、SMILES、PubChem/ChEMBL')+
        kv('Inducers','诱导剂','Immune inducers, crop, application method, effect, mechanism','免疫诱导剂、作物、施用方式、效果、机制')+
        kv('Primers','引物','PCR/qPCR/degenerate/tiled primers, LAMP six-primer sets, Tm, amplicon length','PCR/qPCR/简并/叠瓦引物、LAMP 六引物、Tm、产物长度'):
        kv('Basic information','基本信息','Scientific name, common name, Chinese name, abbreviation, synonyms, family/genus, genome, EPPO/NCBI/DPV IDs','学名、通用名、中文名、缩写、异名、科属、基因组、EPPO/NCBI/DPV 编号')+
        kv('AI summary','AI 综述','Pre-generated static cache with [n] citations and source list','预生成静态缓存，带 [n] 引文与来源列表')+
        kv('DPV','DPV','Full original description, sectioned','原始描述全文分节')+
        kv('EPPO','EPPO','Taxonomic placement, synonyms, datasheet sections','分类位置、异名、datasheet 分节')+
        kv('Literature','文献','Local literature index, Europe PMC counts, top DOI/PMID','本地文献索引、Europe PMC 计数、Top DOI/PMID'))+
    '</div></section>';
  var inp=document.getElementById('landing-q');
  if(inp){
    inp.addEventListener('keydown',function(e){if(e.key==='Enter'){var q=inp.value.trim();if(q)location.assign('?q='+encodeURIComponent(q));}});
  }
  var go=document.getElementById('landing-go');
  if(go) go.addEventListener('click',function(){var q=inp.value.trim();if(q)location.assign('?q='+encodeURIComponent(q));});
}
function showError(msg,extra,q){
  document.getElementById('loading').hidden=true;
  document.getElementById('app').hidden=true;
  document.getElementById('landing').hidden=true;
  var box=document.getElementById('error');
  box.hidden=false;
  var sug=q?suggestEntities(q,5):[];
  var sugHtml=sug.length?'<div style="margin-top:10px" class="small"><b>Did you mean / 你是不是想找：</b>'+
    '<div class="chips">'+sug.map(function(e){
      return '<a class="chip" href="?v='+encodeURIComponent(e.s)+'">'+esc(e.n)+(e.z?' · '+esc(e.z):'')+'</a>';
    }).join('')+'</div></div>':'';
  box.innerHTML='<div class="error"><b>Could not open the profile · 无法打开病毒档案</b><br>'+esc(msg)+
    (extra?'<div style="margin-top:8px">'+extra+'</div>':'')+sugHtml+
    '<div style="margin-top:10px"><a href="/explore/">Explore by dimension ↗</a> · <a href="/viruspage/">Search another virus</a></div></div>';
}
function loadProfile(q){
  document.getElementById('loading').hidden=false;
  document.getElementById('landing').hidden=true;
  document.getElementById('app').hidden=true;
  var hits=exactEntities(q);
  var p;
  if(hits.length) p=Promise.resolve(hits);
  else if(q&&slugify(q)) p=fetchJSON(BASE+'aliases.json').then(function(doc){
    ALIASES=doc;
    var al=doc.aliases||{};
    var s=al[searchNorm(q)]||al[norm(q)];
    return s?INDEX.entities.filter(function(e){return e.s===s;}):[];
  }).catch(function(){return [];});
  else p=Promise.resolve([]);
  p.then(function(list){
    if(list.length>1){ showAmbiguous(q,list.slice().sort(byRichness)); return; }
    var e=list[0];
    if(!e){
      var fuzzy=fuzzyEntities(q,20);
      if(fuzzy.length){ showAmbiguous(q,fuzzy); return; }
      showError('No virus entity matches “'+q+'”.','Try an ICTV species name, an English common name, an acronym (e.g., TYLCV), or a Chinese name.',q);
      return;
    }
    var cached=e.s&&PREFETCH[e.s];
    return (cached||fetchJSON(BASE+encodeURIComponent(e.s)+'.json')).then(function(b){
      if(b) return b;
      return fetchJSON(BASE+encodeURIComponent(e.s)+'.json');
    }).then(function(b){
      var params=new URLSearchParams(location.search);
      if(!params.get('v')){
        params.delete('q');params.delete('name');params.delete('virus');
        params.set('v',e.s);
        try{history.replaceState(null,'',location.pathname+'?'+params.toString()+(location.hash||''));}catch(err){}
      }
      document.getElementById('loading').hidden=true;
      renderBundle(b);
    });
  }).catch(function(err){
    showError(err&&err.message?err.message:String(err));
  });
}
function showAmbiguous(q,list){
  document.getElementById('loading').hidden=true;
  var box=document.getElementById('error');
  box.hidden=false;
  document.getElementById('app').hidden=true;
  document.getElementById('landing').hidden=true;
  list=(list||[]).slice().sort(byRichness);
  box.innerHTML='<div class="sec"><div class="sec-h"><div><h2>'+L('Multiple entities match','多义词')+'</h2><div class="zh">'+L('“'+esc(q)+'” can match several virus entities; choose one.','“'+esc(q)+'” 可能对应多个病毒实体，请选择。')+'</div></div></div>'+
    '<div class="items">'+list.map(function(e){
      var c=e.c||{};
      var top=Object.keys(c).map(function(k){return [k,c[k]];})
        .filter(function(x){return x[1];})
        .sort(function(a,b){return b[1]-a[1];}).slice(0,3);
      return '<div class="item"><div class="item-h"><b>'+link('?v='+encodeURIComponent(e.s),esc(e.n))+'</b>'+
        (e.z?'<span class="id">'+esc(e.z)+'</span>':'')+
        '<span class="id">'+esc(e.i)+'</span><span class="small muted">'+esc(e.f||'')+'</span></div>'+
        '<div class="item-meta">'+top.map(function(x){return esc(x[0])+' '+fmt(x[1]);}).join(' · ')+'</div></div>';
    }).join('')+'</div></div>';
}


function copySeq(btn){
  var box=btn.closest?btn.closest('.seq-details'):null;
  var pre=box?box.querySelector('pre'):null;
  if(!pre) return;
  var text=pre.textContent;
  if(navigator.clipboard&&navigator.clipboard.writeText){
    navigator.clipboard.writeText(text).then(function(){btn.textContent='Copied ✓';setTimeout(function(){btn.textContent='Copy FASTA';},1400);announce('FASTA copied');});
  }else{
    var ta=document.createElement('textarea');ta.value=text;document.body.appendChild(ta);ta.select();
    try{document.execCommand('copy');}catch(e){}
    document.body.removeChild(ta);btn.textContent='Copied ✓';setTimeout(function(){btn.textContent='Copy FASTA';},1400);announce('FASTA copied');
  }
}
function downloadSeq(btn){
  var box=btn.closest?btn.closest('.seq-details'):null;
  var pre=box?box.querySelector('pre'):null;
  if(!pre) return;
  var text=pre.textContent;
  var first=fastaBase(text.split('\n')[0]).replace(/[^A-Za-z0-9_.-]+/g,'_')||'sequence';
  var blob=new Blob([text],{type:'text/plain;charset=utf-8'});
  var a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download=first+'.fasta';
  document.body.appendChild(a);a.click();setTimeout(function(){URL.revokeObjectURL(a.href);a.remove();},500);
  announce('FASTA downloaded');
}

/* ── exports ─────────────────────────────────────────────────────────── */
window.filterTable=filterTable;
window.filterPhotos=filterPhotos;
window.toggleAcc=toggleAcc;
window.runAISummary=runAISummary;
window.copyAISummary=copyAISummary;
window.downloadAISummary=downloadAISummary;
window.pagedFilter=pagedFilter;
window.pagedPage=pagedPage;
window.renderRnaDetail=renderRnaDetail;
window.showCdsSeq=showCdsSeq;
window.copySeq=copySeq;
window.downloadSeq=downloadSeq;
window.downloadTableCSV=downloadTableCSV;
window.downloadTableTSV=downloadTableTSV;
window.copyAllSequences=copyAllSequences;
window.openCiteModal=openCiteModal;
window.openGlossModal=openGlossModal;
window.addEventListener('beforeprint',function(){
  Array.prototype.forEach.call(document.querySelectorAll('details'),function(d){d.open=true;});
});
function boot(){
  // site-nav.js injects #pvdb-nav as body.firstChild on DOMContentLoaded;
  // re-assert the skip link as the first focusable element afterwards.
  var skip=document.querySelector('a.skip');
  if(skip&&document.body.firstChild!==skip) document.body.insertBefore(skip,document.body.firstChild);
  if(skip) skip.addEventListener('click',function(e){
    var target=document.querySelector('#landing:not([hidden]),#app:not([hidden]) #main,#error:not([hidden])');
    if(target){e.preventDefault();target.focus();target.scrollIntoView({block:'start'});}
  });
  var ss=document.querySelector('.skip-search');
  if(ss&&skip&&skip.nextSibling!==ss) document.body.insertBefore(ss,skip.nextSibling);
  if(ss) ss.onclick=function(e){
    e.preventDefault();
    var t=document.getElementById('q');
    if(!t||t.offsetParent===null) t=document.getElementById('landing-q');
    if(t) t.focus();
  };
  ensureLive();
  setupPlotly();
  // Opt in only on deployments with a published thumbnail bundle.
  if(MODULE==='dossier' && document.documentElement.dataset.photoThumbs==='enabled') probePhotoThumbs();
  bindSearch(document.getElementById('q'));
  var q=currentQuery();
  var pv=new URLSearchParams(location.search).get('v');
  var directSlug=(pv&&/^[a-z0-9][a-z0-9-]*$/i.test(pv))?slugify(pv):'';
  var metaReady=fetchJSON(BASE+'meta.json').then(function(m){META=m;}).catch(function(){});
  function showIndexError(err){
    showError(L('The profile index is temporarily unavailable. Please retry or open Explorer.','档案索引暂时不可用，请重试或打开病毒浏览器。'));
  }
  function bootLanding(){
    /* The landing page only needs 12 profiles + a total; the 1.1 MB index is
       not fetched until the user actually searches. */
    fetchJSON(BASE+'landing.json').then(function(l){
      LANDING=l;
      document.getElementById('loading').hidden=true;
      showLanding();
    }).catch(function(){
      metaReady.then(loadFullIndex).then(function(){
        document.getElementById('loading').hidden=true;
        showLanding();
      }).catch(showIndexError);
    });
  }
  function bootWithQuery(){
    loadSearchIndex().then(function(lite){
      if(!lite) return loadFullIndex();
      return null;
    }).then(function(){
      document.getElementById('loading').hidden=true;
      loadProfile(q);
    }).catch(showIndexError);
  }
  if(directSlug){
    prefetchProfile(directSlug).then(function(b){
      if(!b){ if(q) bootWithQuery(); else bootLanding(); return; }
      if(!b.slug) b.slug=directSlug;
      document.getElementById('loading').hidden=true;
      renderBundle(b);
    /* No module needs the index at boot: Overview gets Related from the
       per-virus file and loads the lite index on the first search keystroke;
       the others have neither search nor Related. */
  });
  } else if(q){
    bootWithQuery();
  } else {
    bootLanding();
  }
}

function compoundLinks(c){
  var out=[];
  if(c.pubchem_cid) out.push(link('https://pubchem.ncbi.nlm.nih.gov/compound/'+encodeURIComponent(c.pubchem_cid),'PubChem ↗'));
  if(c.chembl_id) out.push(link('https://www.ebi.ac.uk/chembl/compound_report_card/'+encodeURIComponent(c.chembl_id)+'/','ChEMBL ↗'));
  var doi=(c.evidence||[]).filter(function(e){return e.doi;})[0];
  if(doi) out.push(link(doi.doi.indexOf('http')===0?doi.doi:'https://doi.org/'+doi.doi,'DOI ↗'));
  return out.join(' ');
}
function compoundEvidence(c){
  var ev=c.evidence||[];
  if(!ev.length) return '—';
  var first=ev[0];
  var out='<span title="'+esc(first.evidence||'')+'">'+esc(clip(first.evidence||'',170))+'</span>';
  if(ev.length>1) out+='<div class="small muted">+'+fmt(ev.length-1)+' more evidence rows</div>';
  if(first.virus) out+='<div class="small muted">'+esc(first.virus)+'</div>';
  return out;
}
function renderResistance(d){
  var el=document.getElementById('resistance-content');
  if(!el||el.dataset.rendered==='1') return;
  el.dataset.rendered='1';
  if(!d){el.innerHTML='<p class="omics-note">No resistance/compound bundle for this virus yet.</p>';return;}
  var c=d.counts||{};
  var rnai=d.rnai||[];
  var genes={};
  rnai.forEach(function(x){(x.pathway_genes||[]).forEach(function(g){genes[g]=1;});});
  var geneList=Object.keys(genes).sort();
  var comps=d.compounds||[];
  function isChemical(x){return !!(x&&(x.formula||x.smiles||x.pubchem_cid||x.chembl_id));}
  var chemEntries=comps.filter(isChemical).length;
  var bioEntries=comps.length-chemEntries;
  var head='<div class="statline">'+
    '<span class="stat"><b>'+fmt(c.compounds||0)+'</b>'+esc(L('compounds','化合物'))+'</span>'+
    '<span class="stat"><b>'+fmt(chemEntries)+'</b>chemical entries</span>'+
    '<span class="stat"><b>'+fmt(bioEntries)+'</b>biomolecule entries</span>'+
    '<span class="stat"><b>'+fmt(c.inducers||0)+'</b>'+esc(L('inducers','诱导剂'))+'</span>'+
    '<span class="stat"><b>'+fmt(c.resistance||0)+'</b>'+esc(L('resistance claims','抗性证据'))+'</span>'+
    '<span class="stat"><b>'+fmt(geneList.length)+'</b>'+esc(L('RNAi genes RNAi','基因'))+'</span></div>';
  var rnaiHtml='';
  if(rnai.length){
    rnaiHtml='<h3 class="sub-h">RNAi / resistance genes · RNAi 与抗性基因</h3>'+
      (geneList.length?'<div class="chips" style="margin-bottom:8px">'+geneList.map(function(g){return chip(g,'green');}).join('')+'</div>':'')+
      rnai.map(function(x){
        var axes=x.axes||{};
        return '<div class="item"><div class="item-h"><b>'+esc(x.virus_species||x.virus_common||'')+'</b>'+
          '<span class="id">'+fmt(x.n_edges||0)+' literature edges · '+fmt(x.n_papers||0)+' papers</span></div>'+
          '<div class="item-meta">'+(x.virus_family?esc(x.virus_family):'')+(x.virus_genus?' · '+esc(x.virus_genus):'')+
            ' · usable edges '+fmt(x.usable_edges||0)+' · hosts '+fmt(x.n_hosts||0)+'</div>'+
          '<div class="chips" style="margin-top:5px">'+Object.keys(axes).map(function(k){return chip(k+' · '+fmt(axes[k]));}).join('')+'</div>'+
          (x.top_quote&&x.top_quote.quote?'<blockquote>'+esc(clip(x.top_quote.quote,420))+
            '<div class="small muted" style="margin-top:3px">'+esc(x.top_quote.journal||'')+' · '+esc(x.top_quote.year||'')+
            (x.top_quote.doi?' · '+link('https://doi.org/'+x.top_quote.doi,'DOI ↗'):'')+'</div></blockquote>':'')+
        '</div>';
      }).join('');
  }
  var claims=d.resistance||[];
  var claimCols=[
    {en:'Host',zh:'宿主',fmt:function(x){return (x.host_latin?esc(x.host_latin):'—')+(x.host_common?'<div class="small muted">'+esc(x.host_common)+'</div>':'');}},
    {en:'Claim',zh:'类型',fmt:function(x){return chip(x.claim_type||'—');}},
    {en:'Evidence',zh:'证据',fmt:function(x){return chip(x.evidence_status||'—',x.evidence_status==='supported'?'green':'ghost');}},
    {en:'Sentence',zh:'原文',fmt:function(x){return x.sentence?'<span title="'+esc(x.sentence)+'">'+esc(clip(x.sentence,220))+'</span>':'—';}},
    {en:'Source',zh:'来源',fmt:function(x){var out=[];if(x.doi)out.push(link('https://doi.org/'+x.doi,'DOI ↗'));if(x.pmid)out.push(link('https://pubmed.ncbi.nlm.nih.gov/'+x.pmid,'PMID ↗'));var lit=secLinkUrl('litmin','tab=resistance');if(lit)out.push(link(lit,'Litmin ↗'));return out.join(' ');}}
  ];
  var compCols=[
    {en:'Type',zh:'类型',fmt:function(x){return isChemical(x)?chip('chemical','green'):chip('biomolecule','amber');}},
    {en:'Compound',zh:'化合物',fmt:function(x){return '<b>'+esc(x.name||'—')+'</b>'+(x.pref_name?'<div class="small muted">'+esc(x.pref_name)+'</div>':'');}},
    {en:'Formula / MW',zh:'分子式/分子量',fmt:function(x){return (x.formula?esc(x.formula):'—')+(x.mw?' · '+Number(x.mw).toFixed(1):'');}},
    {en:'Evidence',zh:'抗病毒证据',fmt:function(x){return compoundEvidence(x);}},
    {en:'Links',zh:'链接',fmt:function(x){return compoundLinks(x)||'—';}},
    {en:'Structure',zh:'结构',fmt:function(x){
      return x.smiles?'<details class="acc"><summary>SMILES</summary><pre class="dbn">'+esc(x.smiles)+'</pre></details>':'—';
    }}
  ];
  var inds=d.inducers||[];
  var indCols=[
    {en:'Inducer',zh:'诱导剂',fmt:function(x){return '<b>'+esc(x.name_zh||x.name_latin||x.name_canonical||'—')+'</b>'+(x.name_latin&&x.name_zh?'<div class="small muted">'+esc(x.name_latin)+'</div>':'');}},
    {en:'Type',zh:'类型',fmt:function(x){return chip(x.type_zh||x.type||'—');}},
    {en:'Crop / application',zh:'作物/施用',fmt:function(x){
      var crops=(x.crops||[]).map(function(y){return y.zh||y.latin;}).filter(Boolean);
      var app=(x.application_text||[]).join('; ');
      return (crops.length?esc(crops.join(', ')):'—')+(app?'<div class="small muted">'+esc(clip(app,140))+'</div>':'');
    }},
    {en:'Efficacy',zh:'效果',fmt:function(x){
      var ef=(x.efficacy_detail||[]).join('; ')||(x.effect_text||[]).join('; ');
      return ef?'<span title="'+esc(ef)+'">'+esc(clip(ef,180))+'</span>':'—';
    }},
    {en:'Mechanism',zh:'机制',fmt:function(x){return (x.mechanism_text||[]).length?esc(clip((x.mechanism_text||[]).join('; '),180)):(x.mechanism_tags||[]).map(function(t){return chip(t);}).join(' ');}}
  ];
  el.innerHTML=head+
    (rnaiHtml||'')+
    '<h3 class="sub-h">Host resistance evidence · 宿主抗性证据</h3>'+
    (claims.length?table('resist-claim-table',claimCols,claims,{max:460,caption:'Host resistance claims',export:[{kind:'csv',filename:pvdbFileName('resistance-claims','csv'),label:'Download CSV'}]}):'<p class="omics-note">No host-resistance claim matched this virus.</p>')+
    '<h3 class="sub-h">Antiviral compounds · 抗病毒化合物</h3>'+
    (comps.length?pagedTable('compound-table',compCols,comps,{pageSize:40,max:560,caption:'Antiviral compounds',export:[{kind:'csv',filename:pvdbFileName('compounds','csv'),label:'Download CSV'}]}):'<p class="omics-note">No antiviral compound matched this virus.</p>')+
    '<h3 class="sub-h">Immunostimulant inducers · 免疫诱导剂</h3>'+
    (inds.length?table('inducer-table',indCols,inds,{max:420}):'<p class="omics-note">No inducer matched this virus.</p>')+
    '<p class="note">Resistance claims are literature assertions about a host genotype/phenotype, not validated resistance-gene assignments. Compound activity rows are extracted from papers and may be unverified. RNAi genes come from the siRNA/antiviral-gene literature layer; the gene browser is at <a href="/genes/">/genes/</a>.</p>';
  pagedRender('compound-table');
}
function renderPrimers(d,b){
  var el=document.getElementById('primers-content');
  if(!el||el.dataset.rendered==='1') return;
  el.dataset.rendered='1';
  d=d||{};
  var det=(b&&b.detection)||{};
  var primers=(d.primers&&d.primers.length)?d.primers:(det.primers||[]);
  var lamp=(d.lamp&&d.lamp.length)?d.lamp:(det.lamp||[]);
  var types={};
  primers.forEach(function(p){types[p.type||'other']=(types[p.type||'other']||0)+1;});
  var ds=det.summary||{};
  var detCount=(b&&b.counts&&b.counts.detection_records)||(det.records||[]).length;
  var head='<div class="mini-cards">'+
    mini('PCR / RT-PCR',fmt(types.PCR||ds.pcr_pairs||0))+
    mini('qPCR',fmt(types.qPCR||0))+
    mini('Tiled',fmt(types.TILED||0))+
    mini('LAMP sets',fmt(lamp.length||ds.lamp_sets||0))+
    mini('Serology / ELISA',fmt(ds.serology||0))+
    mini('Sequencing',fmt(ds.sequencing||0))+
    '</div>'+
    (Object.keys(types).length?'<div class="chips" style="margin:4px 0 8px">'+Object.keys(types).map(function(k){return chip(k+' · '+fmt(types[k]));}).join('')+'</div>':'');
  var pcols=[
    {en:'Type',zh:'类型',fmt:function(x){return chip(x.type||'',x.type==='qPCR'?'green':(x.type==='TILED'?'amber':''));}},
    {en:'Pair ID',zh:'编号',k:'id',cls:'nowrap'},
    {en:'Segment',zh:'片段',k:'segment'},
    {en:'Forward',zh:'正向',cls:'seq',fmt:function(x,c,i){
      return x.forward?'<code>'+esc(x.forward)+'</code> <button type="button" class="btn seq-copy" data-copy-table="primer-full-table" data-copy-row="'+i+'" data-copy-field="forward" aria-label="Copy forward primer for row '+(i+1)+'">Copy</button>':'—';
    }},
    {en:'Reverse',zh:'反向',cls:'seq',fmt:function(x,c,i){
      return x.reverse?'<code>'+esc(x.reverse)+'</code> <button type="button" class="btn seq-copy" data-copy-table="primer-full-table" data-copy-row="'+i+'" data-copy-field="reverse" aria-label="Copy reverse primer for row '+(i+1)+'">Copy</button>':'—';
    }},
    {en:'Probe',zh:'探针',cls:'seq',fmt:function(x,c,i){
      return x.probe?'<code>'+esc(x.probe)+'</code> <button type="button" class="btn seq-copy" data-copy-table="primer-full-table" data-copy-row="'+i+'" data-copy-field="probe" aria-label="Copy probe sequence for row '+(i+1)+'">Copy</button>':'—';
    }},
    {en:'Tm F/R',zh:'Tm',fmt:function(x){return (x.fwd_tm||'—')+' / '+(x.rev_tm||'—');}},
    {en:'Product',zh:'产物',k:'product',cls:'nowrap'},
    {en:'Degeneracy',zh:'简并度',k:'degeneracy'},
    {en:'Penalty',zh:'罚分',k:'penalty'}
  ];
  var lcols=[
    {en:'Rank',zh:'排名',cls:'num',k:'rank'},
    {en:'Score',zh:'评分',cls:'num',k:'score'},
    {en:'Accession',zh:'编号',k:'accession'},
    {en:'Product',zh:'产物',k:'product_bp',cls:'num'},
    {en:'Coverage',zh:'覆盖',fmt:function(x){return (x.cov_mean||'—')+' mean · '+(x.cov_min||'—')+' min';}},
    {en:'Primers',zh:'引物',fmt:function(x){
      return '<details class="acc"><summary>F3/B3/FIP/BIP/LF/LB</summary><pre class="dbn">'+
        'F3  '+esc(x.f3||'')+'\nB3  '+esc(x.b3||'')+'\nFIP '+esc(x.fip||'')+'\nBIP '+esc(x.bip||'')+'\nLF  '+esc(x.lf||'')+'\nLB  '+esc(x.lb||'')+
        '\nTm  F3 '+esc(x.f3_tm||'')+' · B3 '+esc(x.b3_tm||'')+' · FIP '+esc(x.fip_tm||'')+' · BIP '+esc(x.bip_tm||'')+
        '</pre></details>';
    }},
    {en:'Cross %',zh:'交叉',cls:'num',k:'max_cross_pct'}
  ];
  var detCols=[
    {en:'Category',zh:'类别',fmt:function(x){return chip(x.category_label_zh||x.category_label_en||x.category||'');}},
    {en:'Method',zh:'方法',k:'method_label'},
    {en:'Action',zh:'内容',fmt:function(x){return x.action?'<span title="'+esc(x.action)+'">'+esc(clip(x.action,220))+'</span>':'—';}},
    {en:'Evidence',zh:'证据',fmt:function(x){return [chip(x.confidence||''),chip(x.evidence_class||'','ghost')].join(' ');}},
    {en:'Source',zh:'来源',fmt:function(x){var out=[];if(x.reference)out.push(esc(clip(x.reference,70)));if(x.url)out.push(link(x.url,'link ↗'));return out.join(' · ');}}
  ];
  el.innerHTML=head+
    '<p class="note">'+esc(L(
      'Count basis: '+primers.length+' primer pairs + '+lamp.length+' LAMP sets = '+(primers.length+lamp.length)+
        '. Detection/diagnostic records are listed separately ('+detCount+').',
      '计数口径：'+primers.length+' 对引物 + '+lamp.length+' 套 LAMP = '+(primers.length+lamp.length)+
        '；检测/诊断记录单独列出（'+detCount+' 条）。'))+'</p>'+
    '<h3 class="sub-h">Primer pairs · in-silico design / 引物对（计算机设计）（'+fmt(primers.length)+'）</h3>'+
    (primers.length?pagedTable('primer-full-table',pcols,primers,{pageSize:100,max:620,caption:'Primer pairs',export:[{kind:'tsv',filename:pvdbFileName('primers','tsv'),label:'Download TSV'},{kind:'copyall',label:'Copy all sequences'}]}):'<p class="omics-note">No primer pair in the local reference table for this virus.</p>')+
    '<h3 class="sub-h">LAMP sets · in-silico design / LAMP 引物组（计算机设计）（'+fmt(lamp.length)+'）</h3>'+
    (lamp.length?pagedTable('lamp-table',lcols,lamp,{pageSize:50,max:520,caption:'LAMP sets',export:[{kind:'tsv',filename:pvdbFileName('lamp','tsv'),label:'Download TSV'}]}):'<p class="omics-note">No LAMP set in the local design table for this virus.</p>')+
    ((det.records&&det.records.length)?'<h3 class="sub-h">Detection / diagnostic records · 检测与诊断记录</h3>'+table('detect-rec-table',detCols,det.records,{max:420}):'')+
    truncNote((det.records||[]).length,b&&b.counts&&b.counts.detection_records)+
    '<p class="note">Primer and LAMP rows are <b>in-silico designs</b> or curated entries, not wet-lab validated or EPPO-adopted protocols. Open <a href="/primers/">/primers/</a> for the full primer database and design parameters.</p>';
  pagedRender('primer-full-table');
  pagedRender('lamp-table');
}

if(document.readyState==='loading') document.addEventListener('DOMContentLoaded',boot);
else boot();
})();
