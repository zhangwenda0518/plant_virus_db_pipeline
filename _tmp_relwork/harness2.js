const fs = require('fs');
const merged = JSON.parse(fs.readFileSync(String.raw`D:\桌面\C-host_classify\plant_virus_db_pipeline\8.plant-insect\virus_vector_merged.json`, 'utf8')).viruses;
const nmap = {};
for (const v of merged) { if (v.ictv_name) nmap[v.canonical_name] = v.ictv_name; for (const n of v.matched_names||[]) if (v.ictv_name) nmap[n]=v.ictv_name; }
function el(id){return {id,value:id==='q'?'':'',innerHTML:'',style:{},dataset:{},appendChild(c){(this.children=this.children||[]).push(c)},textContent:'',setAttribute(){},addEventListener(){}}}
const els={}; function getEl(id){return els[id]||(els[id]=el(id))}
global.document={getElementById:getEl,createElement:()=>({appendChild(c){(this.children=this.children||[]).push(c)},label:'',value:'',textContent:''}),querySelectorAll:()=>[],querySelector:()=>null,addEventListener(){},readyState:'complete'};
global.window={top:null,self:{},addEventListener(){}};
global.location={search:'',pathname:'/vector/',hash:''};
global.URLSearchParams=URLSearchParams;
global.fetch=async()=>({ok:true,json:async()=>{throw new Error('stub')}});
global.Plotly={react(){}};
global.localStorage={getItem:()=>'en'};
global.PVDB_i18n={init(){},lang:()=>'en'};
eval(fs.readFileSync(String.raw`D:\桌面\C-host_classify\plant_virus_db_pipeline\_tmp_relwork\page_inline.js`,'utf8'));
MERGED=merged; NTMAP=nmap; _dataLoaded.merged=true; _dataLoaded.nmap=true;
drawMaster();
const rows=els['m-tbody'].innerHTML;
// 1) first group row present + tier order
console.log('group rows in page 1:',(rows.match(/group-row/g)||[]).length);
console.log('first 3 tier labels on page:',[...rows.matchAll(/td colspan="9">([^<]+)</g)].slice(0,3).map(m=>m[1]));
// 2) tier ordering check: positions of tiers across full sorted list
const d=masterFilter();
const tiers=d.slice(0,100).map(srcTier);
console.log('tiers monotonic in first 100:',tiers.every((t,i)=>i===0||t>=tiers[i-1]));
console.log('tier counts:',d.reduce((a,r)=>{const t=srcTier(r);a[t]=(a[t]||0)+1;return a},[]));
// 3) curated-only filter
els['srcf'].value='curated'; const cd=masterFilter();
console.log('curated filter:',cd.length,'| any lit-only?',cd.some(r=>srcTier(r)===6));
// 4) lit-only rows styled
els['srcf'].value='litonly'; const ld=masterFilter();
console.log('litonly filter:',ld.length,'| row-lit class present:',els['m-tbody'].innerHTML.indexOf('row-lit')>=0);
els['srcf'].value='';
// 5) search still works and curated card sorts first
els['q'].value='tomato spotted wilt';
const qd=masterFilter().slice(0,5).map(r=>r.canonical_name+' ['+r.sources.join('+')+']');
console.log('q=tomato spotted wilt top5:'); qd.forEach(x=>console.log('  ',x));
// 6) default page size 50
console.log('ps default value:',els['ps'].value==='50'?'50':els['ps'].value);

// 4b) proper render check for row-lit class
els['srcf'].value='litonly'; mpage=1; renderMaster();
console.log('litonly render row-lit present:', els['m-tbody'].innerHTML.indexOf('row-lit')>=0);
els['srcf'].value=''; mpage=1; renderMaster();
// 7) jump to last page: LIT-only group row present there
const dd=masterFilter(); const pages=Math.ceil(dd.length/50); mpage=pages; renderMaster();
console.log('last page group label:', (els['m-tbody'].innerHTML.match(/td colspan="9">([^<]+)</)||[])[1]);
console.log('last page row-lit present:', els['m-tbody'].innerHTML.indexOf('row-lit')>=0);
mpage=1;
