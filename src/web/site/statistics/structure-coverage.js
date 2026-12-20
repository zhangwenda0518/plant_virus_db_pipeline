// Structure coverage has its own denominator. Do not mix it with the matrix snapshot.
(() => {
 const root=document.getElementById('structure-coverage'),$=q=>root.querySelector(q);
 const fmt=n=>n.toLocaleString('en-US'),pct=(a,b)=>(a*100/b).toFixed(1)+'%';
 const esc=x=>String(x).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
 const A=(en,cn)=>localStorage.getItem('pvdb_lang')==='zh'?cn:en;
 let s,rows,loading=false,page=0;
 const size=50;
 async function read(name){
   const r=await fetch('/structures3d/atlas/data/'+name+'.json',{cache:'no-cache'});
   if(!r.ok)throw Error(r.status);return r.json();
 }
 function draw(){
   const combo=$('select').selectedIndex===1;
   const entries=Object.entries(combo?s.combos:s.selected).sort((a,b)=>b[1]-a[1]);
   const bars=$('.sc-bars');bars.classList.toggle('combos',combo);
   bars.innerHTML=entries.map(([key,n])=>'<div><span>'+esc(key.replace('HOMOLOGY',A('Homology','同源')).replace('No verified file',A('No verified file','暂无已核实文件')))+'</span><div><i style="width:'+100*n/entries[0][1]+'%"></i></div><b>'+fmt(n)+'</b></div>').join('');bars.scrollTop=0;
   $('.sc-note').textContent=combo?A('All indexed proteins, grouped by available sources.','按可用来源组合统计全部已索引蛋白。'):A('One selected model per protein · ','每个蛋白计一个选定模型 · ')+fmt(s.own);
 }
 function render(){
   if(!s)return;
   const nums=[s.species_full_own,s.species_partial_own,s.species_zero_own];
   const a=pct(nums[0],s.species),b=pct(nums[0]+nums[1],s.species);
   const colors=['#008579','#4588c0','#e4a044'];
   $('.lede').textContent=A(fmt(s.own)+' of '+fmt(s.proteins)+' proteins ('+pct(s.own,s.proteins)+') have a verified model. '+fmt(s.none)+' have no verified file.',fmt(s.proteins)+' 条蛋白记录中，'+fmt(s.own)+' 条有已核实的结构模型（'+pct(s.own,s.proteins)+'），'+fmt(s.none)+' 条暂无已核实文件。');
   $('.sc-pie').innerHTML='<b>'+fmt(s.species)+'</b>'+A('species labels','物种标签');
   $('.sc-pie').style.background='conic-gradient('+colors[0]+' 0 '+a+','+colors[1]+' '+a+' '+b+','+colors[2]+' '+b+' 100%)';
   $('.sc-legend').innerHTML=nums.map((n,i)=>'<div><i style="background:'+colors[i]+'"></i>'+[A('Full','完整'),A('Partial','部分'),A('None','未覆盖')][i]+'<strong>'+fmt(n)+'</strong><span>'+pct(n,s.species)+'</span></div>').join('');
   $('.sc-split + p').textContent=fmt(s.species_any)+' ('+pct(s.species_any,s.species)+') '+A('labels have at least one modeled protein.','个物种标签至少有一条蛋白有模型。');
   $('#structure-notes').textContent=A('Files pending verification: ','待核实文件：')+s.unverified+' · '+Object.entries(s.pipeline_notes).map(([k,n],i)=>A(k,['参考记录','参考名称标签','含索引蛋白的参考记录','含多个记录节段的标签'][i]||k)+': '+fmt(n)).join(' · ');
   draw(); if(rows)showPage();
 }
 function showPage(){
   const q=$('input').value.trim().toLowerCase();
   const filtered=q?rows.filter(x=>x.organism.toLowerCase().includes(q)):rows;
   const i=page*size;
   const heads=[A('Species label','物种标签'),A('Proteins','蛋白'),A('Segments','节段'),'RVPSD','AF3','ESM','SELF','VAD',A('Homology','同源'),A('Modeled','有模型'),A('No file','暂无文件')];
   $('#sc-table').innerHTML='<table><thead><tr>'+heads.map(x=>'<th>'+x+'</th>').join('')+'</tr></thead><tbody>'+filtered.slice(i,i+size).map(v=>'<tr><td><a href="/structures3d/?species='+encodeURIComponent(v.organism)+'#search">'+esc(v.organism)+'</a></td>'+[v.n_proteins,v.segments.join(', ')||'—',v.n_rvpsd,v.n_af3,v.n_esm,v.n_self,v.n_vad,v.n_homology,v.n_any+' ('+v.any_pct+'%)',v.n_none].map(x=>'<td>'+esc(x??0)+'</td>').join('')+'</tr>').join('')+'</tbody></table>';
   $('#sc-table').scrollTop=0;$('#sc-prev').disabled=!page;$('#sc-next').disabled=i+size>=filtered.length;
   $('#sc-range').textContent=filtered.length?(i+1)+'–'+Math.min(i+size,filtered.length)+' / '+fmt(filtered.length):A('No matches','无匹配记录');
 }
 async function loadRows(){
   if(!$('#structure-species').open||rows||loading)return;
   loading=true;$('#sc-range').textContent=A('Loading…','加载中…');
   try{rows=await read('virus_coverage');rows.sort((a,b)=>b.n_proteins-a.n_proteins);showPage()}
   catch(e){rows=null;$('#sc-range').textContent=A('Reopen to retry','请重新展开重试')}
   finally{loading=false}
 }
 function anchor(){
   const id=location.hash.slice(1);if(!['structure-coverage','structure-species','structure-scope'].includes(id))return;
   const target=document.getElementById(id);if(target.tagName==='DETAILS')target.open=true;
   requestAnimationFrame(()=>target.scrollIntoView({block:'start'}));
 }
 $('#structure-species').ontoggle=loadRows;
 $('#sc-next').onclick=()=>{page++;showPage()};$('#sc-prev').onclick=()=>{page--;showPage()};
 $('input').oninput=()=>{page=0;if(rows)showPage()};$('select').onchange=draw;
 document.addEventListener('pvdb:langchange',render);window.addEventListener('hashchange',anchor);
 read('stats').then(data=>{
   const total=o=>Object.values(o).reduce((a,b)=>a+b,0);
   if(data.species_full_own+data.species_partial_own!==data.species_any||data.species_any+data.species_zero_own!==data.species||data.own+data.none!==data.proteins||total(data.selected)!==data.own||total(data.combos)!==data.proteins)throw Error('Inconsistent coverage counts');
   s=data;render();$('.sc-grid').hidden=false;anchor();
   if(document.readyState!=='complete')window.addEventListener('load',anchor,{once:true});
 }).catch(()=>{$('.lede').textContent=A('Coverage totals unavailable. Reload to retry.','覆盖统计暂时不可用，请刷新重试。')});
})();