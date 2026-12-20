// Filter page destinations, not records. Use public navigation for deeper links.
(() => {
 const box=document.querySelector('.filter input'), list=document.getElementById('results');
 const sections=document.querySelectorAll('main section,main .hub-route,main .ov-coverage');
 function filter(){
   const term=box.value.trim().toLowerCase();
   sections.forEach(el=>el.hidden=!!term || (el.matches(".ov-coverage") && !el.childElementCount));
   list.hidden=!term; list.replaceChildren();
   if(!term)return;
   const here=document.querySelector('#pvdb-nav .pv-overview[aria-current]');
   const menu=here && here.closest('.menu');
   const links=[...document.querySelectorAll('main section:not([data-visuals]) a[href]'), ...(menu ? menu.querySelectorAll('a[href]') : [])];
   const results=new Map();
   let zh=document.documentElement.lang.startsWith('zh');
   try{zh=zh||localStorage.getItem('pvdb_lang')==='zh';}catch(e){}
   for(const a of links){
     if(a===here || a.closest('.admin-only') || a.origin!==location.origin)continue;
     const label=a.dataset.i18n||a.querySelector('[data-i18n]')?.dataset.i18n||a.textContent;
     if(!label.toLowerCase().includes(term) || results.has(a.href))continue;
     const item=document.createElement('a');item.className='result';item.href=a.href;
     item.textContent=(label.split('|')[Number(zh)]||label.split('|')[0])+' →';
     results.set(a.href,item);
   }
   const title=document.createElement('h2');title.textContent=(zh?'搜索结果':'Results')+' · '+results.size;
   list.append(title,...results.values());
   if(!results.size){const reset=document.createElement('button');reset.className='result';reset.textContent=zh?'没有匹配的入口，显示全部':'No matching pages. Show all';reset.onclick=()=>{box.value='';filter();box.focus()};list.append(reset)}
 }
 box.addEventListener('input',filter);document.addEventListener('pvdb:langchange',filter);filter();
})();