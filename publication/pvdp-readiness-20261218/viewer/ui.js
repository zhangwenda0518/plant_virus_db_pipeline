'use strict';
(() => {
  const $ = id => document.getElementById(id);
  const ar = JSON.parse($('archive').textContent);
  const engine = PVDPCompare;
  const original = engine.parse(ar.tsv);
  let rows = original, subset = [], page = 0, openId = '', busy = false;
  let zh = new URLSearchParams(location.search).get('lang') === 'zh';
  if (!location.search) {
    try {zh = localStorage.getItem('pvdb_lang') === 'zh';} catch (_) { /* optional */ }
  }
  const t = (en,cn) => zh ? cn : en;
  const node = (tag,text,cls) => {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent=text;
    if (cls) el.className=cls;
    return el;
  };
  const translations = [...document.querySelectorAll('[data-zh]')].map(el=>[el,el.textContent]);
  const compareLabels = {
    same:['Match','一致'], different:['Different','不同'], unavailable:['Unavailable','缺失'],
    both:['Matches both','在线年、印刷年均一致'],print_only:['Matches print only','仅印刷年一致'],
    online_only:['Matches online only','仅在线年一致'],neither:['Matches neither','两者均不同'],
    neither_same_dates:['Neither · source dates agree','两者均不同，来源年份相同'],incomplete:['Incomplete dates','年份不全']
  };
  const labels = {
    all:['All records','全部记录'], online:['Different online year','与在线年不同'],
    explained:['Different online year · print matches','在线年不同，印刷年一致'],
    unresolved:['Different online year · no print match','在线年不同，印刷年缺失或不一致'],
    indexed:['Different index year','与索引年不同'], bothdates:['Online and print years differ','在线和印刷年份不同'],
    missing:['Online year not comparable','在线年无法比较'], doi:['DOIs differ','DOI 不一致'],
    absent:['DOI not comparable','DOI 无法比较']
  };
  const predicates = {
    all:()=>true, online:r=>r.online_relation==='different',
    explained:r=>r.year_interpretation==='print_only',
    unresolved:r=>r.online_relation==='different' && r.year_interpretation!=='print_only',
    indexed:r=>r.med_year_relation==='different',
    bothdates:r=>r.online_year && r.print_year && r.online_year!==r.print_year,
    missing:r=>r.online_relation==='unavailable',doi:r=>r.identity==='different',absent:r=>r.identity==='unavailable'
  };
  const errors = {
    size:['Use 1 to 1,000 data rows and a file no larger than 2 MiB.','请提供 1 至 1,000 行数据，文件不得超过 2 MiB。'],
    header:['Keep the exact header and order of a downloaded input template.','请保留下载模板中的列名与顺序。'],
    columns:['Check the number of tab-separated fields. Keep blank cells.','请核对制表符分隔的列数。保留空单元格。'],
    id:['Use a numeric PMID and row labels such as L001.','PMID 必须为数字，完整表行号格式如 L001。'],
    repeat:['Use a unique PMID and row label for each article.','每篇文献的 PMID 和行号必须唯一。'],
    year:['Use a four-digit year or leave the field blank.','年份为四位数，缺失时留空。'],
    doi:['Check DOI format or leave the field blank.','请核对 DOI 格式，缺失时留空。'],
    status:['Provider status and supplied fields disagree.','来源查询状态与所填字段不一致。'],
    join:['Online and print fields require the same DOI in all three DOI columns.','填写在线年或印刷年时，三处 DOI 均须存在且一致。'],
    file:['Choose a UTF-8 text file and try again.','请选择 UTF-8 文本文件后重试。']
  };
  const pagesize = 10;
  let errorCode = null;
  function renderError() {
    $('alert').hidden = !errorCode;
    if (!errorCode) { $('alert').textContent = ''; return; }
    const n = errorCode.line;
    $('alert').textContent = t('File not loaded. ','未载入文件。') + (n ? t('Line '+n+': ','第 '+n+' 行：') : '') +
      t(...(errors[errorCode.code] || errors.file)) + t(' The previous table is still shown.','当前仍显示上一份表格。');
  }
  function renderSummary() {
    const data = engine.summary(rows), demo = rows===original;
    $('asof').hidden = !demo;
    $('data-label').textContent = (demo?t('Archived sample','存档示例'):t('Your local table','本地导入表')) + ' · ' + rows.length + t(rows.length===1?' record':' records',' 条记录');
    $('restore').hidden = demo;
    $('guide').hidden = !demo;
    $('search').placeholder = demo?'L094':t('Search this table','搜索当前表格');
    $('bars').replaceChildren();
    const charts = [ ['identity',t('DOI vs. Europe PMC','DOI 与 Europe PMC')],
      ['med_year_relation',t('Local vs. indexed year','本地年与索引年')],['online_relation',t('Local vs. online year','本地年与在线年')] ];
    for (const [key, label] of charts) {
      const c = data[key], den = c.same+c.different;
      const bar=node('div',undefined,'barrow');
      const top=node('div',undefined,'barheading');
      top.append(node('span',label),node('b',den?c.same+' / '+den:t('No pairs','无可比对')));
      const track=node('div',undefined,'track'), numbers=node('div',undefined,'barvalues');
      track.setAttribute('aria-hidden','true');
      for(const k of ['same','different','unavailable']) {
        const seg=node('i',undefined,'seg-'+k);
        seg.style.width = 100*c[k]/data.n + '%';
        track.append(seg);
        numbers.append(node('span',t(...compareLabels[k])+' '+c[k]));
      }
      bar.append(top,track,numbers); $('bars').append(bar);
    }
    $('denominator').textContent = t('Ratio = matches / comparable pairs. Bars include all '+data.n+' records.', '比例为一致数 / 可比较数。条形图包含全部 '+data.n+' 条记录。');
    const d=data.online_relation.different, hits=data.online_disagreement_matches_print;
    const miss = rows.filter(r=>r.online_relation==='different' && !r.print_year).length;
    const card=$('finding');card.replaceChildren();
    if (d) {
      card.append(node('strong', hits+' / '+d,'ratio'));
      card.append(node('p', t('Of the records with a different online year, '+hits+' match the print year.', '在 '+d+' 条在线年差异中，有 '+hits+' 条的本地年与印刷年一致。')));
      card.append(node('p',t('Print year missing: '+miss+'. Different from both years: '+(d-hits-miss)+'.', '缺少印刷年：'+miss+' 条。与两种年份均不同：'+(d-hits-miss)+' 条。'),'more'));
    } else {
      card.append(node('p', data.online_relation.same ? t('No differences in comparable online years.','可比较的在线年份中未发现差异。') : t('No comparable online years. This does not imply agreement.','没有可比的在线年份，不能据此认定一致。')));
    }
    card.append(node('p', t('Both dates available: '+data.two_dates_present+'. Online and print years differ: '+data.two_dates_differ+'.', '在线与印刷年均有记录：'+data.two_dates_present+' 条；两种年份不同：'+data.two_dates_differ+' 条。'),'more'));
    $('review').hidden=!d;
    const k = $('group').value || 'all';
    $('group').replaceChildren(...Object.entries(labels).map(([id,pair])=>new Option(t(...pair)+' ('+rows.filter(predicates[id]).length+')',id)));
    $('group').value=k;
  }
  function external(url,label) {
    const link=node('a',label);link.href=url;link.target='_blank';link.rel='noopener noreferrer';return link;
  }
  function details(r) {
    const line=node('tr',undefined,'detail-row');line.id='info-'+r.row;line.hidden=openId!==r.row;
    const cell=node('td');cell.colSpan=7;
    const dl=node('dl');
    for (const [term,v] of [[t('Catalogue DOI','本地 DOI'),r.doi],['Europe PMC DOI',r.med_doi],['Crossref DOI',r.crossref_doi],
      [t('Index year','索引年'),t(...compareLabels[r.med_year_relation])],
      [t('Online year','在线年'),t(...compareLabels[r.online_relation])],
      [t('Source status','来源状态'),'Europe PMC: '+r.med_status+' · Crossref: '+r.crossref_status]]) {
      dl.append(node('dt',term),node('dd',v || t('Not supplied','未提供')));
    }
    cell.append(node('h3',r.row+' · PMID '+r.pmid),dl);
    if(rows===original) {
      const p=node('p');
      p.append(external('https://europepmc.org/article/MED/'+r.pmid,'Europe PMC ↗'));
      if(r.crossref_doi) p.append(' · ',external('https://api.crossref.org/works/'+encodeURIComponent(r.crossref_doi),'Crossref ↗'));
      p.append(t('  Links open current records.','  链接打开来源的当前记录。')); cell.append(p);
    } else cell.append(node('p',t('Compared using the fields in your file. No external request was made.','仅比较文件中的字段，没有发起外部查询。')));
    line.append(cell);return line;
  }
  function renderList() {
    const q=$('search').value.trim().toLowerCase();
    subset=rows.filter(predicates[$('group').value] || predicates.all).filter(r=>!q || engine.columns.some(k=>!k.endsWith('status') && r[k].toLowerCase().includes(q)));
    const pages=Math.ceil(subset.length/pagesize);
    page=Math.max(0,Math.min(page,pages-1));
    const start=page*pagesize, end=Math.min(start+pagesize,subset.length);
    $('export').disabled=!subset.length; $('export-count').textContent='('+subset.length+')';
    $('count').textContent=t(subset.length+' of '+rows.length+' records. Select a row label for sources and details.', '已筛选 '+subset.length+' / '+rows.length+' 条记录。选择行号可查看来源和详情。');
    $('prev').disabled=page===0;$('next').disabled=page+1>=pages;
    $('empty').hidden=!!subset.length;$('table').hidden=!subset.length;
    $('page').textContent=pages?t('Page '+(page+1)+' of '+pages,'第 '+(page+1)+' / '+pages+' 页'):'0 / 0';
    const frag=document.createDocumentFragment();
    const cols=[...$('table').querySelectorAll('th')].map(th=>th.textContent);
    for (const r of subset.slice(start,end)) {
      const tr=node('tr'), id=node('td'), button=node('button',r.row,'link');
      button.type='button';button.id='record-'+r.row;
      button.setAttribute('aria-expanded',String(openId===r.row));button.setAttribute('aria-controls','info-'+r.row);
      button.setAttribute('aria-label', t('Details for ','记录详情 ')+r.row);
      button.addEventListener('click',()=>{
        if (openId && openId!==r.row && $('info-'+openId)) {
          $('info-'+openId).hidden=true;$('record-'+openId).setAttribute('aria-expanded','false');
        }
        openId=openId===r.row?'':r.row;
        $('info-'+r.row).hidden=!openId;button.setAttribute('aria-expanded',String(!!openId));
      });
      id.append(button,node('span',r.pmid,'pmid'));tr.append(id);
      const vals = [t(...compareLabels[r.identity]),r.local_year,r.med_year,r.online_year,r.print_year,t(...compareLabels[r.year_interpretation])];
      const cl = [r.identity,'',r.med_year_relation==='different'?'attn':'',r.online_relation==='different'?'attn':'','',''];
      vals.forEach((v,i)=>{const td=node('td',v||'—',cl[i]);td.dataset.label=cols[i+1];tr.append(td);});
      frag.append(tr,details(r));
    }
    $('list').replaceChildren(frag);
  }
  function language() {
    document.documentElement.lang=zh?'zh-Hans':'en';
    document.title=t('Publication year check · PVDP','文献发表年份核对 · PVDP');
    for(const [el,en] of translations) el.textContent=t(en,el.dataset.zh);
    $('lang').lang=zh?'en':'zh-Hans';
    document.querySelector('.pager').setAttribute('aria-label',t('Record pages','记录翻页'));
    renderError();renderSummary();renderList();
  }
  function filter(group='all',q='',id='') {
    $('group').value=group;$('search').value=q;page=0;openId=id;renderList();
  }
  function replace(next) {
    errorCode=null;rows=next;renderError();renderSummary();filter();
    $('data-label').setAttribute('tabindex','-1');$('data-label').focus();
  }
  function focusList() { $('record-title').focus();$('records').scrollIntoView({block:'start'}); }
  function save(name,text,mime='text/tab-separated-values') {
    const url=URL.createObjectURL(new Blob([text],{type:mime+';charset=utf-8'}));
    const a=node('a');a.href=url;a.download=name;document.body.append(a);a.click();a.remove();
    setTimeout(()=>URL.revokeObjectURL(url),2000);
  }
  $('lang').onclick=()=>{zh=!zh;language();};
  $('format-open').onclick=()=>{ $('format').open=true;$('format').querySelector('summary').focus(); };
  $('template').onclick=()=>save('pvdp-date-template.tsv',engine.tsv([original.find(r=>r.row==='L094')],engine.compact));
  $('example-file').onclick=()=>save('literature-sample.tsv',ar.tsv);
  $('receipt').onclick=()=>save('literature-receipt.json',ar.receipt,'application/json');
  $('export').onclick=()=>save('pvdp-'+(rows===original?'example':'local')+'-results.tsv',engine.tsv(subset));
  $('restore').onclick=()=>{if(!busy) replace(original);};
  $('import').onclick=()=>$('file').click();
  $('file').onchange=async()=>{
    const file=$('file').files[0];if(!file || busy)return;
    $('file').value='';busy=true;$('import').disabled=true;$('restore').disabled=true;
    try {
      if(file.size>2*1024*1024) throw {code:'size'};
      const text=new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer());
      replace(engine.parse(text));
    } catch(err) {
      errorCode={code:err.code,line:err.line};renderError();$('alert').scrollIntoView({block:'nearest'});
    } finally {busy=false;$('import').disabled=false;$('restore').disabled=false;}
  };
  $('review').onclick=()=>{filter('online');focusList();};
  $('inspect').onclick=()=>{filter('all','L094','L094');focusList();$('record-L094').focus({preventScroll:true});};
  $('clear').onclick=()=>{filter();$('search').focus();};
  for (const [key,evt] of [['search','input'],['group','change']]) $(key).addEventListener(evt,()=>{page=0;openId='';renderList();});
  for(const [key,dir] of [['prev',-1],['next',1]]) $(key).onclick=()=>{page+=dir;openId='';renderList();focusList();};
  language();
})();
