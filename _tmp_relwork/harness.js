// Minimal DOM stub harness: loads the page's inline JS, feeds real data, inspects output.
const fs = require('fs');
const path = require('path');

const merged = JSON.parse(fs.readFileSync(String.raw`D:\桌面\C-host_classify\plant_virus_db_pipeline\8.plant-insect\virus_vector_merged.json`, 'utf8')).viruses;
const nmap = {};
// build nmap equivalent: common name -> ictv (from merged matched_names + ictv_name)
for (const v of merged) {
  if (v.ictv_name) nmap[v.canonical_name] = v.ictv_name;
  for (const n of v.matched_names || []) if (v.ictv_name) nmap[n] = v.ictv_name;
}

function el(id) {
  return {
    id, value: id === 'q' ? '' : '', innerHTML: '', style: {}, dataset: {},
    appendChild(c) { (this.children = this.children || []).push(c); },
    textContent: '',
    setAttribute(){}, addEventListener(){},
  };
}
const els = {};
function getEl(id) { return els[id] || (els[id] = el(id)); }

global.document = {
  getElementById: getEl,
  createElement: () => ({ appendChild(c){(this.children=this.children||[]).push(c)}, label:'', value:'', textContent:'' }),
  querySelectorAll: () => [],
  querySelector: () => null,
  addEventListener(){}, readyState: 'complete',
};
global.window = { top: null, self: {}, addEventListener(){} };
global.location = { search: '', pathname: '/vector/', hash: '' };
global.URLSearchParams = URLSearchParams;
global.fetch = async (u) => ({ ok: true, json: async () => { throw new Error('not needed'); } });
global.Plotly = { react(){} };
global.localStorage = { getItem: () => 'en' };
global.PVDB_i18n = { init(){}, lang: () => 'en' };

const js = fs.readFileSync(String.raw`D:\桌面\C-host_classify\plant_virus_db_pipeline\_tmp_relwork\page_inline.js`, 'utf8');
// strip the top-window redirect (window.top undefined -> would throw? it's try/catch'd, fine) and VirusSearch tail
eval(js);

// feed data and run the render pipeline
MERGED = merged; NTMAP = nmap;
_dataLoaded.merged = true; _dataLoaded.nmap = true;
drawMaster();

const rows = els['m-tbody'].innerHTML;
console.log('== facet options ==');
console.log('fam options:', (els['fam'].children||[]).length);
console.log('vecf groups:', (els['vecf'].children||[]).map(c=>c.label), 'total opts:', (els['vecf'].children||[]).reduce((a,g)=>a+(g.children||[]).length,0));
console.log('tmodef groups:', (els['tmodef'].children||[]).map(c=>c.label), 'total opts:', (els['tmodef'].children||[]).reduce((a,g)=>a+(g.children||[]).length,0));
console.log('evf opts:', (els['evf'].children||[]).length);
console.log('== first row ==');
console.log(rows.slice(0, 1500));
console.log('== detail sample (Orthotospovirus tomatomaculae) ==');
// find its index in filtered order
const d = masterFilter();
const i = d.findIndex(r => r.canonical_name === 'Orthotospovirus tomatomaculae');
if (i >= 0 && i < 20) console.log('detail rendered in first page:', els['d' + i] ? els['d' + i].innerHTML.slice(0, 700) : 'NO');
else console.log('card at row', i, '(page pos', i % 20, ')');
console.log('== count line ==');
console.log(els['m-count'].innerHTML);
console.log('== legend ==');
console.log(els['ev-legend'].innerHTML.slice(0, 300));
console.log('== filter smoke ==');
els['srcf'].value = 'litonly';
console.log('LIT only filter count:', masterFilter().length);
els['srcf'].value = 'vh'; 
console.log('Has VH filter count:', masterFilter().length);
els['tmodef'].value = 'Persistent-Propagative';
els['srcf'].value = '';
console.log('Persistent-Propagative filter count:', masterFilter().length);
els['q'].value = 'tswv';
els['tmodef'].value = '';
console.log('q=tswv count:', masterFilter().length);
