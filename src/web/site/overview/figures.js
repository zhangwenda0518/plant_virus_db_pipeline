// Overview figures read public display data only. Keep each collection's denominator separate.
(() => {
  const root = document.querySelector('[data-visuals]');
  if (!root) return;
  const area = root.dataset.visuals;
  const media = root.querySelector('.ov-media'), chart = root.querySelector('.ov-chart');
  const T = (en, zh) => {
    let lang = document.documentElement.lang || '';
    try { lang = localStorage.getItem('pvdb_lang') || lang; } catch (e) {}
    return String(lang).startsWith('zh') ? zh : en;
  };
  const E = x => String(x ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
  const fmt = n => Number(n).toLocaleString('en-US');
  const pct = (n,t) => (100*n/t).toFixed(1)+'%';
  const colors = ['#008579','#3787bd','#e3a043','#7369ac','#4baea4','#829bae'];
  const arrow = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 5l7 7-7 7"/></svg>';
  const expand = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 9V3h6m6 0h6v6M3 15v6h6m6 0h6v-6"/></svg>';
  const link = (url,label) => '<a href="'+E(url)+'">'+E(label)+' →</a>';
  const heading = (label,extra='') => '<div class="ov-head"><h2>'+E(label)+'</h2>'+extra+'</div>';
  const note = (caption,url,label) => '<div class="ov-note"><span>'+E(caption)+'</span>'+link(url,label)+'</div>';
  const intro = (n,label,more='') => '<div class="ov-tally"><b>'+fmt(n)+'</b><span>'+E(label)+'</span><small>'+E(more)+'</small></div>';
  const read = async path => {
    const res = await fetch(path,{cache:'no-cache'});
    if(!res.ok) throw Error('Unavailable: '+path);
    return res.json();
  };
  let pictures=[], pos=0, mode=0, figures, selected=0;
  const isSeq=area==='sequences', isBook=area==='knowledge', isPhoto=area==='diseases';
  const dialog=document.createElement('dialog');dialog.className='ov-dialog';document.body.append(dialog);
  const href = value => /^\/(?!\/)|^https:\/\//.test(value) ? value : '#';
  function picture(item,number) {
    const el=document.createElement('button');el.type='button';el.className='ov-picture';
    el.setAttribute('aria-label',T('Enlarge: ','放大：')+item.name);
    const img=new Image();img.alt=item.name;img.decoding='async';
    img.onerror=()=>{ el.classList.add('ov-failed');el.textContent=T('Image unavailable','图片暂不可用');el.disabled=true; };
    img.src=href(item.image);el.append(img);
    const credit=isPhoto?'<span class="ov-credit">'+E(item.name)+'<br>'+E(item.credit)+'</span>':'';
    const acc=area==='analysis'?'<span class="ov-acc">'+E(item.id)+'</span>':'';
    el.insertAdjacentHTML('beforeend',credit+acc+'<span class="ov-expand">'+expand+'</span>');
    el.onclick=()=>{selected=number;lightbox();dialog.showModal()};
    return el;
  }
  function lightbox(){
    const x=pictures[selected];
    dialog.innerHTML='<div class="ov-head"><strong id="ov-img-label">'+E(x.name)+'</strong><button type="button" aria-label="'+T('Close','关闭')+'" class="ov-close">×</button></div>'+
      '<img class="ov-large" src="'+E(href(x.image))+'" alt="'+E(x.name)+'"><div class="ov-detail">'+E(x.caption)+'</div>'+
      '<div class="ov-note"><span>'+E(x.credit+(x.photoId?' · #'+x.photoId:''))+'</span>'+(isPhoto?link(href(x.image),T('Photo file','图片文件')):'')+link(href(x.url),isPhoto?T('Related photos','相关照片'):T('Open record','查看记录'))+'</div>'+
      '<div class="ov-pager"><button type="button" aria-label="'+T('Previous image','上一张')+'">'+arrow+'</button><span>'+(selected+1)+' / '+pictures.length+'</span><button type="button" aria-label="'+T('Next image','下一张')+'">'+arrow+'</button></div>';
    dialog.querySelectorAll('.ov-pager button').forEach((button,i)=>button.onclick=()=>step(i?1:-1));
    dialog.setAttribute('aria-labelledby','ov-img-label');dialog.querySelector('button').onclick=()=>dialog.close();
  }
  function step(delta){
    selected=(selected+delta+pictures.length)%pictures.length;
    lightbox();dialog.querySelectorAll('.ov-pager button')[delta>0?1:0].focus({preventScroll:true});
  }
  dialog.addEventListener('click',e=>{
    if(e.target!==dialog)return;
    const r=dialog.getBoundingClientRect();
    if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)dialog.close();
  });
  dialog.addEventListener('keydown',e=>{
    if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();step(e.key==='ArrowRight'?1:-1)}
  });
  function swipe(el,move){
    let start;
    el.addEventListener('touchstart',e=>{start=e.touches.length===1?e.touches[0]:null},{passive:true});
    el.addEventListener('touchend',e=>{
      if(!start)return;
      const x=e.changedTouches[0].clientX-start.clientX,y=e.changedTouches[0].clientY-start.clientY;
      start=null;if(Math.abs(x)>54&&Math.abs(x)>Math.abs(y)*1.6)move(x<0?1:-1);
    },{passive:true});
  }
  swipe(dialog,step);
  swipe(media,delta=>media.querySelectorAll('.ov-pager button')[delta>0?1:0]?.click());
  function getPictures(doc){
    // The same displayed name can resolve to another profile. Use the panel's stable key.
    if(isSeq) return doc.genomes.map(g=>({
      image:g.panel,name:g.name,url:g.slug?'/viruspage/?v='+encodeURIComponent(g.slug):g.url,
      credit:g.family,caption:g.segments+' '+T(g.segments===1?'segment':'segments','个节段'),
      profile:g.slug==='tomato-interveinal-chlorosis-virus-2'?'Tomato interveinal chlorosis virus-2':''
    }));
    if(area==='analysis')return doc.rna.map(g=>({image:g.thumb,name:g.species,url:g.url,id:g.acc,credit:g.acc,caption:g.len+' nt · '+T('Predicted secondary structure','预测二级结构')}));
    // Archive headings are source titles, not aliases from the current taxonomy.
    const archiveTitles={'65':'Robinia mosaic virus','67':'Rice tungro virus'};
    return doc.featured.filter(p=>isBook?p.source==='DPV':p.source==='Bugwood').map(p=>{
      const params=new URL(p.page,location.href).searchParams;
      const number=params.get(isBook?'dpvno':'imgnum');
      const credit=p.source+(p.credit && p.credit!=='DPV Database'?' · '+p.credit:'');
      return {
        name:(isBook && archiveTitles[number])||p.virus,caption:p.caption,credit,image:p.thumb,
        id:isBook?'DPV '+number:'',photoId:isPhoto?number:null,
        // The gallery's vr filter only restores its top 30 chips. Search works for all labels.
        url:isBook?p.page:'/photos/?q='+encodeURIComponent(p.virus_key||p.virus)
      };
    });
  }
  function renderMedia(){
    if(!pictures.length)return;
    const x=pictures[pos], count=isPhoto||area==='analysis'?3:1;
    const label={sequences:T('Genome maps','基因组图谱'),knowledge:T('From the DPV archives','DPV 历史图版'),diseases:T('Symptom gallery','症状图库'),analysis:T('RNA structure gallery','RNA 结构图集')}[area];
    const total=Math.ceil(pictures.length/count);
    const pager='<div class="ov-pager"><button type="button" aria-label="'+T('Previous','上一组')+'">'+arrow+'</button><span>'+ (Math.floor(pos/count)+1)+' / '+total+'</span><button type="button" aria-label="'+T('Next','下一组')+'">'+arrow+'</button></div>';
    if(!media.querySelector('.ov-plates'))media.innerHTML=heading(label,pager)+'<div class="ov-plates"></div><div class="ov-caption" aria-live="polite"></div>';
    const buttons=media.querySelectorAll('.ov-pager button');
    buttons.forEach((btn,i)=>{btn.onclick=()=>{pos=((Math.floor(pos/count)+(i?1:-1)+total)%total)*count;renderMedia()}});
    media.querySelector('.ov-pager span').textContent=(Math.floor(pos/count)+1)+' / '+total;
    const plates=media.querySelector('.ov-plates');plates.replaceChildren();
    for(let i=pos;i<Math.min(pos+count,pictures.length);i++)plates.append(picture(pictures[i],i));
    const text=media.querySelector('.ov-caption');
    if(isBook){
      plates.insertAdjacentHTML('beforeend','<div class="ov-archive"><small>'+E(x.id)+'</small><strong>'+E(x.name)+'</strong><p>'+E(x.caption)+'</p></div>');
      text.innerHTML=note('Descriptions of Plant Viruses',href(x.url),T('Original entry','查看原文'));
    }else if(isSeq){
      text.innerHTML=note(x.name+' · '+x.caption,href(x.url),x.profile||T('Virus profile','病毒档案'));
    }else if(isPhoto){
      text.innerHTML=note(T('Select a photo for details and credits','点击照片查看说明与署名'),'/photos/',T('Photo index','图库索引'));
    }else{
      text.innerHTML=note(T('Predicted structures · Select a plot to enlarge','预测结构 · 点击图形放大'),'/features/',T('RNA records','RNA 记录'));
    }
  }
  function tabs(names){return '<div class="ov-tabs">'+names.map((name,i)=>'<button type="button" aria-pressed="'+(i===mode)+'">'+E(name)+'</button>').join('')+'</div>'}
  function rank(rows){
    const max=Math.max(1,...rows.map(r=>r[1]));
    return '<div class="ov-rank">'+rows.map(([label,n])=>'<div><span title="'+E(label)+'">'+E(label)+'</span><i><b style="width:'+n*100/max+'%"></b></i><strong>'+fmt(n)+'</strong></div>').join('')+'</div>';
  }
  function ring(data,total){
    const rows=data.slice(0,5);
    if(data.length>5)rows.push([T('Other','其他'),data.slice(5).reduce((s,row)=>s+row[1],0)]);
    let end=0;
    const paint=rows.map((row,i)=>{const start=end;end+=100*row[1]/total;return colors[i]+' '+start+'% '+end+'%'}).join(',');
    return '<div class="ov-dist"><div class="ov-ring" style="background:conic-gradient('+paint+')"><strong>'+fmt(total)+'</strong>'+T('records','记录')+'</div><div class="ov-key">'+rows.map(([label,n],i)=>'<div><i style="background:'+colors[i]+'"></i>'+E(label)+'<strong>'+fmt(n)+'</strong><span>'+pct(n,total)+'</span></div>').join('')+'</div></div>';
  }
  function recentYears(pairs){
    return pairs.filter(([y,n])=>/^[0-9]{4}$/.test(y)&&Number.isFinite(n)).sort((a,b)=>a[0]-b[0]).slice(-15);
  }
  function years(rows){
    const top=Math.max(1,...rows.map(r=>r[1]));
    const roof=Math.ceil(top/(top<1000?100:1000))*(top<1000?100:1000);
    const columns=rows.map(([y,n],i)=>'<button type="button" title="'+y+' · '+fmt(n)+'" aria-label="'+y+' · '+fmt(n)+'" data-info="'+y+' · '+fmt(n)+'" aria-pressed="'+(i===rows.length-1)+'"><i style="height:'+100*n/roof+'%"></i><span>'+((i%2===0 && i!==rows.length-2 || i===rows.length-1)?y:'')+'</span></button>').join('');
    return '<div class="ov-year-info"><span>'+T(isSeq?'Records by release year':'Tracked subset by year',isSeq?'按发布年份统计':'追踪子集 · 发表年份')+'</span><strong>'+rows.at(-1)[0]+' · '+fmt(rows.at(-1)[1])+'</strong></div><div class="ov-bars"><div class="ov-axis" aria-hidden="true"><span>'+fmt(roof)+'</span><span>'+fmt(roof/2)+'</span><span>0</span></div><div class="ov-columns">'+columns+'</div></div>';
  }
  // Each page reads only its own feeds. Statistics letters change between builds.
  const sum = xs => xs.reduce((a,b)=>a+b,0);
  const count = n => Number.isSafeInteger(n) && n>=0;
  function check(ok, label){ if(!ok)throw Error('Invalid overview: '+label); }
  const values = new Map();
  function setKpi(key,n){
    check(count(n),key);values.set(key,n);
    for(const el of document.querySelectorAll('[data-kpi="'+key+'"]'))el.textContent=fmt(n);
  }
  const feeds=new Map();
  function sources(){
    const panel=document.querySelector('.ov-sources div');
    if(!panel)return;
    const entries=[];
    for(const [path,doc] of feeds){
      let label,date,detail;
      if(path==='/data/overview.json'){
        label=T('Statistics · Dataset overview','统计 · 数据概况');date=doc.generated.slice(0,10);
        detail=isSeq?T('Full archive, taxonomy and reference resources. Species labels include pending names.','全库、分类与参考资源；物种标签包括待定名称。'):isBook?T('ICTV documents and knowledge base totals.','ICTV 文档和知识库统计。'):T('Photos, diseases, vector entries and control measures.','照片、病害、媒介记录与防控措施。');
      }else if(path.includes('structures3d')){
        label=T('Statistics · Structure coverage','统计 · 结构覆盖');date=doc.release;
        detail=T('Indexed protein accessions across annotated segments. A species label is covered if it has a verified model.','按各注释节段的已索引蛋白登录号计数；有至少一个已核实模型即计入覆盖物种标签。');
      }else if(path.includes('literature')){
        label=T('Literature tracker','文献追踪');date=doc.last_updated.slice(0,10);
        detail=T('The index total covers all papers. Annual, journal and topic charts use the tracked subset.','索引为全部文献，年份、期刊和主题图仅统计追踪子集。');
      }else if(path.includes('virus_pages')){
        label=T('Virus profiles','病毒档案');date=doc.generated.slice(0,10);detail=T('Profile entries, not species counts.','档案条目数，不是物种数。');
      }else if(path.includes('statistics.json')){
        label=T('Statistics · Platform snapshot','统计 · 平台快照');date=doc.as_of_date;
        const nr=doc.data_scale.find(r=>r.key==='ref_nr_records')?.value;
        detail=T('Primer pairs.','引物对。');
        if(count(nr)&&values.has('nr')&&nr!==values.get('nr'))detail+=T(' This separate snapshot lists '+fmt(nr)+' non-redundant records. The reference card uses Dataset overview.','此独立快照列出 '+fmt(nr)+' 条非冗余记录；参考库卡片按「数据概况」统计。');
      }else continue;
      entries.push('<p>'+link(path,label)+' · '+E(date)+'<br>'+E(detail)+'</p>');
    }
    if(area==='analysis')entries.push('<p>'+T('Tool links are deduplicated across the public menu groups. RNA previews count only the featured gallery.','工具按公开菜单链接跨组去重；RNA 预览仅统计精选图集。')+'</p>');
    panel.innerHTML=entries.join('');
  }
  function formatStats(){
    sources();
    for(const el of document.querySelectorAll('[data-summary]')){
      const spec=el.dataset.summary.split(';').map(s=>s.split('|'));
      if(!spec.every(([key])=>values.has(key)))continue;
      el.textContent=spec.map(([key,en,zh])=>fmt(values.get(key))+' '+T(en,zh)).join(' · ');
    }
  }
  function parseOverview(doc){
    const panels=new Map(doc.panels.filter(p=>p.available!==false).map(p=>[p.title,p.data]));
    function panel(title){const p=panels.get(title);check(p,title);return p;}
    function pairs(title){
      const p=panel(title);check(p.labels.length && p.labels.length===p.values.length,title);
      return p.labels.map((label,i)=>[label,p.values[i]]);
    }
    function field(title,name){return new Map(pairs(title)).get(name);}
    function ranking(title){const rows=pairs(title);check(rows.every(r=>count(r[1])),title);return rows.sort((a,b)=>b[1]-a[1]);}
    const date=doc.generated.slice(0,10);
    if(isSeq){
      const molecules=ranking('Genome molecule types'),total=sum(molecules.map(r=>r[1]));
      check(total>0 && total===sum(ranking('Record source').map(r=>r[1])),'sequence totals');
      const releases=panel('Sequences by release year');
      const yearly=releases.years.map((year,i)=>[String(year),sum(releases.types.map(t=>releases.series[t][i]))]);
      check(yearly.length && yearly.every(r=>count(r[1])) && sum(yearly.map(r=>r[1]))===releases.total,'release totals');
      const hosts=ranking('Top host plants'),countries=ranking('Top countries');
      setKpi('full.kpis.sequences',total);
      for(const label of ['Species','Genera','Families'])setKpi('full.kpis.'+label.toLowerCase(),field('Taxonomy composition',label));
      for(const [key,name] of Object.entries({nr:'Ref seq (non-redundant)',rna:'RNA2D records',refProteins:'Reference proteins'})){
        const v=field('Reference resources',name);if(count(v))setKpi(key,v);
      }
      return {date,molecules,total,yearly,hosts,countries};
    }
    if(isBook){
      const docs=ranking('Knowledge base documents'),passages=ranking('Knowledge base passages');
      setKpi('overview.ictvDocs',new Map(docs).get('ICTV'));
      setKpi('docs',sum(docs.map(r=>r[1])));setKpi('passages',sum(passages.map(r=>r[1])));
      return {docs,passages,date};
    }
    const gallery=panel('Symptom photographs'),sources=ranking('Photo sources');
    check(sum(sources.map(r=>r[1]))===gallery.photos && sources.length===gallery.sources,'gallery');
    setKpi('overview.photos',gallery.photos);setKpi('overview.photoHosts',gallery.hosts);setKpi('sources',sources.length);
    const disease='Quarantine and disease',relations='Virus–host–vector–transmission';
    setKpi('overview.diseaseEntities',field(disease,'Disease entities'));
    setKpi('pairs',field(relations,'Host–virus links'));
    setKpi('rules',field(disease,'Quarantine entries'));
    setKpi('areas',field(disease,'Jurisdictions'));
    setKpi('overview.vectorEntries',field(relations,'Vector entries'));
    setKpi('links',field(disease,'Disease links'));setKpi('triplets',field(relations,'Vector triplets'));
    setKpi('control',panel('Control measures').summary.strategies);
    setKpi('controlLinks',panel('Control measures').summary.relations);
    return {date,total:gallery.photos,sources,parts:ranking('Symptom photographs')};
  }
  function structureStats(s){
    const nums=[s.species_full_own,s.species_partial_own,s.species_zero_own];
    check([...nums,s.own,s.none,s.species_any,s.species,s.proteins,...Object.values(s.selected),...Object.values(s.combos)].every(count) &&
      nums[0]+nums[1]===s.species_any && sum(nums)===s.species && s.own+s.none===s.proteins &&
      sum(Object.values(s.selected))===s.own && sum(Object.values(s.combos))===s.proteins,'structure totals');
    for(const key of ['proteins','species','own','species_any'])setKpi('structure.'+key,s[key]);
    coverage=s;showCoverage();
  }
  let coverage;
  function showCoverage(){
    const box=document.querySelector('.ov-coverage');if(!box||!coverage)return;
    const s=coverage;
    const meters=[ [T('Proteins with a verified model','有已核实模型的蛋白'),s.own,s.proteins],
      [T('Species labels with a model','至少有一个模型的物种标签'),s.species_any,s.species] ];
    box.innerHTML=meters.map(([label,n,total])=>'<div><span>'+label+'</span><b>'+fmt(n)+' / '+fmt(total)+' ('+pct(n,total)+')</b><progress aria-label="'+label+'" max="'+total+'" value="'+n+'"></progress></div>').join('')+link('/statistics/#structure-coverage',T('Structure coverage','结构覆盖'));box.hidden=!document.getElementById('results').hidden;
  }
  function renderCatalog(){
    // Count public menu destinations, not jobs, algorithms or completed analyses.
    const groups=[...document.querySelectorAll('#pvdb-nav .am-choice')].filter(c=>c.querySelector('a')?.pathname!=='/analyze/').map(choice=>{
      const anchor=choice.querySelector('a'), panel=choice.nextElementSibling;
      const unique=new Map();
      for(const el of panel.querySelectorAll('a[href]')){
        if(!el.closest('.admin-only')&&!unique.has(el.href))unique.set(el.href,el.textContent.trim());
      }
      return {label:anchor.textContent.trim(), links:[...unique]};
    }).filter(g=>g.links.length);
    if(!groups.length){chart.hidden=true;return}
    setKpi('analysis.destinations',new Set(groups.flatMap(g=>g.links.map(([url])=>url))).size);
    chart.hidden=false;
    if(mode>=groups.length)mode=0;
    chart.innerHTML=heading(T('Analysis directory','分析工具导览'),link('/analyze/',T('Workbench','工作台')))+
      '<div class="ov-strip" aria-hidden="true">'+groups.map((g,i)=>'<i style="flex:'+g.links.length+';background:'+colors[i]+'"></i>').join('')+'</div>'+
      '<div class="ov-groups">'+groups.map((g,i)=>'<button type="button" aria-pressed="'+(mode===i)+'"><i style="background:'+colors[i]+'"></i>'+E(g.label)+'<strong>'+g.links.length+'</strong>'+arrow+'</button>').join('')+'</div>'+
      '<div class="ov-tools"></div><small class="ov-disclaimer">'+T('Counts show distinct links within each group.','按各分组内不同的页面链接计数。')+'</small>';
    const buttons=chart.querySelectorAll('.ov-groups button');
    function select(i){
      mode=i;buttons.forEach((button,j)=>button.setAttribute('aria-pressed',i===j));
      const list=chart.querySelector('.ov-tools');list.scrollTop=0;
      list.innerHTML=groups[i].links.map(([url,label])=>'<a href="'+E(href(url))+'">'+E(label)+'</a>').join('');
    }
    buttons.forEach((button,i)=>button.onclick=()=>select(i));select(mode);
  }
  function renderChart(){
    if(area==='analysis')return renderCatalog();
    if(!figures)return;
    const d=figures;
    const dataset=(caption,date)=>note(caption+' · '+date,'/statistics/overview/',T('Dataset overview','数据概况'));
    if(isSeq){
      const labels=[T('Molecule','分子类型'),T('Year','发布年份'),T('Top hosts','主要宿主'),T('Top countries','主要国家')];
      const view=[()=>ring(d.molecules,d.total),()=>years(d.yearly),()=>rank(d.hosts.slice(0,8)),()=>rank(d.countries.slice(0,8))];
      const yearTotal=sum(d.yearly.map(r=>r[1]));
      const caption=[T('Full archive by molecule','全库记录按分子类型统计'),fmt(yearTotal)+T(' releases in years shown',' 条记录在所示年份发布'),T('Records per host','按宿主统计记录数'),T('Records by reported origin','按记录所报来源地统计')];
      chart.innerHTML=heading(T('Full database','完整数据库'),tabs(labels))+view[mode]()+dataset(caption[mode],d.date);
    }else if(isBook){
      const shown=recentYears(Object.entries(d.by_year));
      const n=sum(shown.map(r=>r[1]));
      const topics=Object.entries(d.by_category).sort((a,b)=>b[1]-a[1]).slice(0,8).map(([name,v])=>[name.replaceAll('_',' '),v]);
      const views=[()=>years(shown),()=>rank(d.top_journals.slice(0,5)),()=>rank(topics)];
      const captions=[fmt(n)+T(' tracked papers in years shown',' 篇追踪文献在所示年份发表'),T('Tracked subset by journal','按期刊统计追踪子集'),T('Topic tags may overlap','同一篇文献可有多个主题')];
      chart.innerHTML=heading(T('Literature tracker','文献追踪'),tabs([T('Year','年份'),T('Journal','期刊'),T('Topics','主题')]))+
        intro(d.master_total,T('indexed papers','篇收录文献'),fmt(d.ai_summarized)+T(' AI summaries',' 篇 AI 摘要'))+
        views[mode]()+note(captions[mode]+' · '+d.last_updated.slice(0,10),'/literature/',T('Literature','文献库'));
    }else{
      const views=[d.sources.slice(0,5),d.sources,d.parts];
      chart.innerHTML=heading(T('Photo collections','图片来源与部位'),tabs([T('Top 5','前五'),T('All sources','全部来源'),T('Plant parts','植物部位')]))+
        intro(d.total,T('photos','张照片'),d.sources.length+T(' sources',' 个来源'))+rank(views[mode])+
        dataset(mode===2?T('Plant parts can overlap','单张照片可标注多个部位'):T('Photos by source','各来源照片数'),d.date);
    }
    chart.querySelectorAll('.ov-tabs button').forEach((btn,i)=>btn.onclick=()=>{
      if(mode===i)return;mode=i;renderChart();chart.querySelectorAll('.ov-tabs button')[i].focus({preventScroll:true});
    });
    const yearsButtons=chart.querySelectorAll('.ov-columns button');
    yearsButtons.forEach(btn=>{
      const choose=()=>{
        yearsButtons.forEach(x=>x.setAttribute('aria-pressed',x===btn));
        chart.querySelector('.ov-year-info strong').textContent=btn.dataset.info;
      };
      btn.onpointerenter=choose;btn.onfocus=choose;btn.onclick=choose;
    });
  }
  let showcase;
  async function load(path,apply,onError){
    try{const doc=await read(path);apply(doc);feeds.set(path,doc);formatStats()}
    catch(err){console.warn('Overview data unavailable',path,err);onError?.()}
  }
  function updateMedia(){
    pictures=getPictures(showcase);
    if(!pictures.length)throw Error('No preview');
    if(isPhoto)pictures.push(pictures.shift());
    if(area==='analysis')pictures.push(...pictures.splice(0,2));
    media.replaceChildren();renderMedia();
    if(area==='analysis')setKpi('analysis.rna',pictures.length);
  }
  load('/data/home_showcase.json',doc=>{showcase=doc;updateMedia()},()=>{showcase=null;media.hidden=true});
  const missingChart=()=>{chart.innerHTML=note(T('Statistics unavailable','统计暂不可用'),'/statistics/',T('Statistics','统计'))};
  if(area==='analysis'||isSeq)load('/structures3d/atlas/data/stats.json',structureStats);
  if(isSeq)load('/data/statistics.json',doc=>setKpi('primers',doc.data_scale.find(x=>x.key==='primer_pairs')?.value));
  if(area==='analysis')renderCatalog();
  else load('/data/overview.json',doc=>{
    const overview=parseOverview(doc);
    if(!isBook){figures=overview;renderChart()}
  },isBook?null:missingChart);
  if(isBook){
    load('/literature/data/stats.json',doc=>{
      check(doc.ai_summarized<=doc.master_total && Object.values(doc.by_year).every(count) &&
        Object.values(doc.by_category).every(count) && doc.top_journals.every(r=>count(r[1])),'literature');
      setKpi('literature.master_total',doc.master_total);setKpi('literature.ai_summarized',doc.ai_summarized);
      figures=doc;renderChart();
    },missingChart);
    load('/data/virus_pages/index.json',doc=>{
      check(doc.entities.length===doc.count,'profile count');setKpi('profiles.count',doc.count);
    });
  }
  document.addEventListener('pvdb:langchange',()=>{
    if(showcase)updateMedia();renderChart();showCoverage();formatStats();if(dialog.open)lightbox();
  });
})();
