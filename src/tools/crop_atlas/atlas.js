'use strict';
const $=id=>document.getElementById(id),geo=__GEO__,crops=__CROPS__;
const W=1486,H=621,N=W*H,cv=$('map'),ctx=cv.getContext('2d'),stage=$('stage');
const labels=['历史基线','RCP 4.5','RCP 8.5'], years=['2008–2019','2050–2061','2050–2061'];
const colors=['eee8d9','f6db7d','b8ce60','58ac70','168475','06483f'].map(h=>h.match(/../g).map(x=>parseInt(x,16)));
const palette=colors=>Array.from({length:1025},(_,i)=>{const pos=i*(colors.length-1)/1024,k=Math.min(colors.length-2,Math.floor(pos));return colors[k].map((v,j)=>Math.round(v+(colors[k+1][j]-v)*(pos-k)))});
const lut=palette(colors);
const linework=new Path2D(geo.lines);
let layers=[],data=[],counts=[],cropIndex=-1,requested=0,requestSeq=0,leftId=0;
let active=0,swipe=false,diff=false,cut=.5,zoom=1,mx=W/2,my=H/2,width,height,scale,ox,oy,ratio,pinned=-1,ready=false;
function raster(values,scaleColors=lut){const surface=document.createElement('canvas');surface.width=W;surface.height=H;
 const c=surface.getContext('2d'),img=c.createImageData(W,H),u=img.data;
 for(let i=0;i<N;i++){const x=values[i];if(!Number.isFinite(x))continue;
 const col=scaleColors[Math.round(Math.min(1,Math.max(0,x))*1024)];u[i*4]=col[0];u[i*4+1]=col[1];u[i*4+2]=col[2];u[i*4+3]=255;}
 c.putImageData(img,0,0);return surface;
}

const stages=['historic','RCP4.5','RCP8.5'];
const display=n=>n.toLocaleString('en-US');
const search=$('search'),results=$('results'),strip=$('strip');
let matches=[],cursor=0;
function closeResults(){
 results.hidden=true;
 search.setAttribute('aria-expanded','false');
 search.removeAttribute('aria-activedescendant');
}
function highlight(i){
 if(!matches.length)return;
 cursor=(i+matches.length)%matches.length;
 Array.from(results.children).forEach((b,n)=>b.setAttribute('aria-selected',n===cursor));
 const selected=results.children[cursor];
 search.setAttribute('aria-activedescendant',selected.id);
 selected.scrollIntoView({block:'nearest'});
}
function filter(){
 const normalize=s=>s.normalize('NFKC').toLowerCase().replace(/[\s.\-]/g,'');
 const key=normalize(search.value);
 matches=crops.map((c,i)=>i).filter(i=>{
  const c=crops[i];
  return [c.name,c.cn,c.latin,c.alias].some(v=>normalize(v).includes(key));
 });
 results.innerHTML=matches.map(i=>`<div id="option-${i}" role="option" data-index="${i}">${crops[i].cn} · ${crops[i].name}<small><i>${crops[i].latin}</i></small></div>`).join('')||'<div>未找到作物，试试“玉米”或“corn”</div>';
 results.hidden=false;
 search.setAttribute('aria-expanded','true');
 search.removeAttribute('aria-activedescendant');
 highlight(0);
}
search.onfocus=search.oninput=search.onclick=filter;
search.onblur=closeResults;
results.onmousedown=e=>e.preventDefault();
results.onclick=e=>{
 const row=e.target.closest('[data-index]');
 if(row)selectCrop(+row.dataset.index);
};
search.onkeydown=e=>{
 if(e.isComposing)return;
 if(e.key==='Escape'){closeResults();return}
 if(!['ArrowDown','ArrowUp','Enter'].includes(e.key))return;
 e.preventDefault();
 if(results.hidden)filter();
 else if(e.key!=='Enter')highlight(cursor+(e.key==='ArrowUp'?-1:1));
 if(e.key==='Enter'&&matches.length)selectCrop(matches[cursor]);
};
strip.innerHTML=crops.map((c,i)=>`<button data-index="${i}" title="${c.name} · ${c.latin}">${c.cn}</button>`).join('');
strip.onclick=e=>{if(e.target.matches('button'))selectCrop(+e.target.dataset.index)};
$('prev').onclick=()=>selectCrop((requested+crops.length-1)%crops.length);
$('next').onclick=()=>selectCrop((requested+1)%crops.length);
$('cropRows').onclick=e=>{
 const b=e.target.closest('button');
 if(b){selectCrop(+b.dataset.index);$('selectCrop').scrollIntoView({block:'start'})}
};
async function selectCrop(i){
 const token=++requestSeq,c=crops[i];
 requested=i;
 search.value='';
 closeResults();
 search.blur();
 $('issue').hidden=false;
 $('issue').textContent='正在读取'+c.cn+'的三个图层…';
 $('shot').disabled=true;
 try {
  const bytes=Uint8Array.fromBase64?Uint8Array.fromBase64(c.packed):Uint8Array.from(atob(c.packed),ch=>ch.charCodeAt(0));
  const stream=new Blob([bytes]).stream().pipeThrough(new DecompressionStream('deflate'));
  const buffer=await new Response(stream).arrayBuffer();
  if(token!==requestSeq)return;
  if(buffer.byteLength!==N*12)throw Error('Invalid raster size');
  const values=stages.map((s,k)=>new Float32Array(buffer,k*N*4,N));
  const surfaces=values.map(a=>raster(a));
  data=values;
  layers=surfaces;
  diffKey='';
  counts=c.counts;
  cropIndex=i;
  $('title').textContent=c.cn+'全球气候适宜性';
  $('latin').textContent=c.latin;
  document.title=c.cn+' · 全球作物气候图谱';
  document.querySelector('.tools').dataset.crop=c.cn;
  $('counter').textContent=String(i+1).padStart(2,'0')+' / '+crops.length;
  Array.from(strip.children).forEach((el,n)=>el.setAttribute('aria-pressed',n===i));
  const button=strip.children[i];
  strip.scrollLeft+=button.getBoundingClientRect().left-strip.getBoundingClientRect().left+(button.offsetWidth-strip.clientWidth)/2;
  $('sourceNames').textContent='当前作物：'+c.name+'。文件：'+stages.map(s=>c.prefix+s+'.tif').join('、')+'。';
  $('samples').textContent=c.cn+'的三个图层依次有 '+c.coverage.map(display).join('、')+' 个有效像元。面积统计仅使用共同有效的 '+display(c.common)+' 格，其余像元仍可在各自图层中浏览。';
  $('info').hidden=true;
  $('issue').hidden=true;
  stage.hidden=false;
  ready=true;
  switchMode();
  statistics();
 }catch(e){
  if(token!==requestSeq)return;
  $('issue').textContent=c.cn+'加载失败，请用近期版本的 Edge 或 Chrome 打开。'+e.message;
  requested=Math.max(cropIndex,0);
  console.error(e);
 }finally{
  if(token===requestSeq)$('shot').disabled=!ready;
 }
}
function nCells(c,k,idx){
 return c.counts[k].reduce((n,band)=>n+band[idx],0);
}
function overview(idx){
 $('tableNote').textContent='评分 ≥ '+(idx/20).toFixed(2)+' 的网格面积（万 km²）。点击作物名称查看地图。';
 $('cropRows').innerHTML=crops.map((c,i)=>{
  const cells=stages.map((s,k)=>{
   const area=nCells(c,k,idx)*geo.area/10000;
   return '<td>'+area.toLocaleString('en-US',{minimumFractionDigits:1,maximumFractionDigits:1})+'</td>';
  });
  return `<tr class="${i===cropIndex?'current':''}"><td><button data-index="${i}">${c.cn}</button><small>${c.name}</small></td>${cells.join('')}<td>${display(c.common)}</td></tr>`;
 }).join('');
}
function download(blob,name){
 const url=URL.createObjectURL(blob),a=document.createElement('a');
 a.href=url;a.download=name;a.click();
 setTimeout(()=>URL.revokeObjectURL(url),5000);
}
$('csv').onclick=()=>{
 const idx=+$('limit').value/5,threshold=(idx/20).toFixed(2);
 const lines=['作物,数据集名称,文件,时期,情景,有效像元,三图层共同有效像元,参考阈值,达标像元,达标网格面积_km2'];
 for(const c of crops)stages.forEach((s,k)=>{
  const n=nCells(c,k,idx);
  lines.push([c.cn,c.name,c.prefix+s+'.tif',years[k],s,c.coverage[k],c.common,threshold,n,(n*geo.area).toFixed(2)].join(','));
 });
 download(new Blob(['\ufeff'+lines.join('\r\n')],{type:'text/csv;charset=utf-8'}),'crop-areas-'+threshold+'.csv');
};
function statistics(){
 if(!ready)return;
 const idx=+$('limit').value/5;
 overview(idx);
 $('num').textContent=(idx/20).toFixed(2);
 const splits=counts.map(group=>group.map(row=>row[idx]*geo.area/10000));
 const totals=splits.map(row=>row.reduce((a,b)=>a+b)),max=Math.max(1,...totals);
 $('bars').innerHTML=totals.map((sum,k)=>`<div class="stat" data-area="${sum.toFixed(4)}"><span>${labels[k]}</span><div class="track">${splits[k].map((a,j)=>`<i title="${['低纬','中纬','高纬'][j]}：${a.toFixed(2)} 万 km²" style="width:${100*a/max}%;background:${['#17634f','#6ea990','#becf7f'][j]}"></i>`).join('')}</div><b>${sum.toLocaleString('en-US',{minimumFractionDigits:1,maximumFractionDigits:1})}</b></div>`).join('');
}
let diffKey='';
const diffColors=['963825','e99252','fbf8ed','58b3a2','03534f'].map(h=>h.match(/../g).map(x=>parseInt(x,16)));
const diffLut=palette(diffColors);
function changeValue(i){
 if(i<0)return '—';
 const v=data[active][i]-data[leftId][i];
 if(!Number.isFinite(v))return '无数据';
 return (v>=.0005?'+':'')+(Math.abs(v)<.0005?0:v).toFixed(3);
}
function changeRow(i){
 return comparing()?'<div class="row metric change"><span>差值（右 − 左）</span><b>'+changeValue(i)+'</b></div>':'';
}
function setLegend(){
 const key=[cropIndex,leftId,active].join('/');
 if(diff&&ready&&key!==diffKey){
  const values=new Float32Array(N);
  for(let i=0;i<N;i++)values[i]=.5+(data[active][i]-data[leftId][i])/.6;
  layers[3]=raster(values,diffLut);
  diffKey=key;
 }
 $('panel').classList.toggle('diff',diff);
 $('legendTitle').textContent=diff?'评分差值':'适宜性评分';
 const ticks=diff?['≤−0.30','−0.15','0','+0.15','≥+0.30']:['0','0.2','0.4','0.6','0.8','1'];
 document.querySelector('.ticks').innerHTML=ticks.map(t=>'<span>'+t+'</span>').join('');
}
const comparing=()=>swipe||diff;
function coordinate(i){const x=geo.lons[i%W],y=geo.lats[Math.floor(i/W)];return Math.abs(y).toFixed(2)+'°'+(y>=0?'N':'S')+'　'+Math.abs(x).toFixed(2)+'°'+(x>=0?'E':'W')}
function value(k,i){return i<0?'—':Number.isFinite(data[k][i])?data[k][i].toFixed(3):'无数据'}
function readout(i){$('clear').disabled=pinned<0;$('clear').style.visibility=pinned<0?'hidden':'visible';
 $('position').textContent=i<0?'在地图上点选位置，即可对照三个图层的评分。':(pinned>=0?'已固定 · ':'像元中心 · ')+coordinate(i);
 $('readings').innerHTML=labels.map((l,k)=>`<div class="metric row"><span>${l}　<small>${years[k]}</small></span><b>${(k===active||(comparing()&&k===leftId))?'<mark>'+value(k,i)+'</mark>':value(k,i)}</b></div>`).join('')+changeRow(i);
}
function bounds(){
 scale=Math.min(width/W,height/H)*zoom;
 const limX=Math.min(W/2,width/scale/2),limY=Math.min(H/2,height/scale/2);
 mx=Math.max(limX,Math.min(W-limX,mx));my=Math.max(limY,Math.min(H-limY,my));
 ox=width/2-mx*scale;oy=height/2-my*scale;
}
function draw(){if(!ready)return;
 width=stage.clientWidth;height=stage.clientHeight;ratio=Math.min(3,Math.max(1.5,window.devicePixelRatio||1));
 if(cv.width!==Math.round(width*ratio)||cv.height!==Math.round(height*ratio)){cv.width=Math.round(width*ratio);cv.height=Math.round(height*ratio)}
 bounds();ctx.setTransform(ratio,0,0,ratio,0,0);ctx.fillStyle='#e4eff1';ctx.fillRect(0,0,width,height);
 function layer(k,l,r){ctx.save();ctx.beginPath();ctx.rect(l,0,r-l,height);ctx.clip();ctx.translate(ox,oy);ctx.scale(scale,scale);ctx.imageSmoothingEnabled=false;ctx.drawImage(layers[k],0,0);ctx.restore()}
 if(swipe){layer(leftId,0,cut*width);layer(active,cut*width,width)}else layer(diff?3:active,0,width);
 ctx.save();ctx.translate(ox,oy);ctx.scale(scale,scale);ctx.beginPath();
 for(const x of geo.gridX){ctx.moveTo(x,0);ctx.lineTo(x,H)}for(const y of geo.gridY){ctx.moveTo(0,y);ctx.lineTo(W,y)}
 ctx.lineWidth=.65/scale;ctx.strokeStyle='rgba(67,102,99,.18)';ctx.setLineDash([2/scale,5/scale]);ctx.stroke();ctx.setLineDash([]);
 if($('borders').checked){ctx.lineWidth=.58/scale;ctx.lineJoin='round';ctx.strokeStyle='rgba(34,64,57,.44)';ctx.stroke(linework)}ctx.restore();
 if(pinned>=0){const px=ox+(pinned%W+.5)*scale,py=oy+(Math.floor(pinned/W)+.5)*scale;
 ctx.beginPath();ctx.arc(px,py,5,0,Math.PI*2);ctx.fillStyle='#173932';ctx.fill();ctx.lineWidth=2;ctx.strokeStyle='white';ctx.stroke()}
 $('factor').textContent=zoom.toFixed(1)+'×';$('divider').style.left=cut*100+'%';$('divider').setAttribute('aria-valuenow',Math.round(cut*100));
}
const caption=k=>labels[k]+' · '+years[k];
for(const select of [$('left'),$('right')]){
 labels.forEach((l,k)=>select.add(new Option(l,k)));
}
function switchMode(){
 for(const b of $('tabs').children)b.setAttribute('aria-pressed',+b.dataset.id===active);
 $('compare').setAttribute('aria-pressed',swipe);
 $('difference').setAttribute('aria-pressed',diff);
 $('tabs').hidden=comparing();
 $('pair').hidden=$('leftTag').hidden=!comparing();
 setLegend();
 for(const id of ['divider','rightTag'])$(id).hidden=!swipe;
 $('left').value=leftId;
 $('right').value=active;
 $('leftTag').textContent=diff?labels[active]+' − '+labels[leftId]:caption(leftId);
 $('rightTag').textContent=caption(active);
 $('guide').textContent=diff?'右侧评分 − 左侧评分 · 橙色降低，绿色升高 · 点选查看差值':swipe?'拖动白色分隔线对比 · 选择左右情景或点击 ⇄ 互换':'悬停或点按查看原始像元 · 滚轮或双指缩放 · 拖动平移';
 draw();
 if(ready)readout(pinned);
}
$('tabs').onclick=e=>{
 if(e.target.dataset.id===undefined)return;
 active=+e.target.dataset.id;
 leftId=active===0?1:0;
 switchMode();
};
function toggleMode(mode){
 const open=comparing();
 if(!open&&active===0){active=1;leftId=0}
 else if(!open)leftId=0;
 swipe=mode==='swipe'&&!swipe;
 diff=mode==='diff'&&!diff;
 switchMode();
}
$('compare').onclick=()=>toggleMode('swipe');
$('difference').onclick=()=>toggleMode('diff');
$('left').onchange=e=>{
 const n=+e.target.value;
 if(n===active)active=leftId;
 leftId=n;
 switchMode();
};
$('right').onchange=e=>{
 const n=+e.target.value;
 if(n===leftId)leftId=active;
 active=n;
 switchMode();
};
$('swap').onclick=()=>{[leftId,active]=[active,leftId];switchMode()};
$('limit').oninput=statistics;
function reset(){zoom=1;mx=W/2;my=H/2;cut=.5;pinned=-1;draw();readout(-1)}
function changeZoom(f,x=width/2,y=height/2){if(!ready)return;const nx=(x-ox)/scale,ny=(y-oy)/scale;
 zoom=Math.max(1,Math.min(14,zoom*f));bounds();mx=nx-(x-width/2)/scale;my=ny-(y-height/2)/scale;draw()}
$('plus').onclick=()=>changeZoom(1.5);$('minus').onclick=()=>changeZoom(1/1.5);$('home').onclick=reset;
$('clear').onclick=()=>{pinned=-1;readout(-1);draw()};
function local(e){const r=cv.getBoundingClientRect();return [e.clientX-r.left,e.clientY-r.top]}
function idx(x,y){const i=Math.floor((x-ox)/scale),j=Math.floor((y-oy)/scale);return i>=0&&i<W&&j>=0&&j<H?j*W+i:-1}
function hover(x,y){const i=idx(x,y),pop=$('info');pop.hidden=i<0;if(pinned<0)readout(i);if(i<0)return;
 pop.innerHTML=`<h3>${coordinate(i)}</h3>`+labels.map((s,k)=>`<div class="row"><span>${s}</span><b>${value(k,i)}</b></div>`).join('')+changeRow(i);
 pop.style.left=Math.max(3,x+pop.offsetWidth+20>width?x-pop.offsetWidth-12:x+12)+'px';pop.style.top=Math.max(2,Math.min(y+12,height-pop.offsetHeight-5))+'px';
}
const pts=new Map();let moved=false,startXY;
cv.onwheel=e=>{e.preventDefault();changeZoom(Math.exp(-.0014*e.deltaY),...local(e));$('info').hidden=true};
cv.onpointerdown=e=>{if(e.button!==0)return;cv.setPointerCapture(e.pointerId);startXY=local(e);pts.set(e.pointerId,startXY);moved=pts.size>1;cv.style.cursor='grabbing';$('info').hidden=true};
cv.onpointermove=e=>{const [x,y]=local(e);if(!pts.has(e.pointerId)){if(e.pointerType!=='touch')hover(x,y);return}
 const [px,py]=pts.get(e.pointerId);pts.set(e.pointerId,[x,y]);if(Math.hypot(x-startXY[0],y-startXY[1])>4)moved=true;
 if(pts.size>1){const [tx,ty]=[...pts.entries()].find(([id])=>id!==e.pointerId)[1];changeZoom(Math.hypot(x-tx,y-ty)/Math.max(1,Math.hypot(px-tx,py-ty)),(x+tx)/2,(y+ty)/2)}
 else if(moved){mx-=(x-px)/scale;my-=(y-py)/scale;draw()}};
cv.onpointerup=e=>{if(!pts.delete(e.pointerId))return;if(!moved){pinned=idx(...local(e));draw();readout(pinned);if(e.pointerType==='touch')hover(...local(e))}cv.style.cursor='crosshair'};
cv.onpointercancel=e=>{pts.delete(e.pointerId);moved=true;cv.style.cursor='crosshair'};
cv.onpointerleave=()=>{$('info').hidden=true;if(pinned<0)readout(-1)};
cv.onkeydown=e=>{if(['+','=','-','0','ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(e.key)){e.preventDefault();
 if(e.key==='0')reset();else if(e.key==='-')changeZoom(2/3);else if(e.key==='+'||e.key==='=')changeZoom(1.5);else{const step=50/scale;mx+=step*((e.key==='ArrowRight')-(e.key==='ArrowLeft'));my+=step*((e.key==='ArrowDown')-(e.key==='ArrowUp'));draw()}}};
function slide(v){cut=Math.max(.05,Math.min(.95,v));draw()}
$('divider').onpointerdown=e=>{$('divider').setPointerCapture(e.pointerId);$('info').hidden=true};
$('divider').onpointermove=e=>{if($('divider').hasPointerCapture(e.pointerId))slide(local(e)[0]/width)};
$('divider').onkeydown=e=>{if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();slide(cut+(e.key==='ArrowLeft'?-.05:.05))}};
$('sourceBtn').onclick=()=>{$('source').open=true};
$('full').hidden=!document.fullscreenEnabled;
$('full').onclick=()=>document.fullscreenElement?document.exitFullscreen():$('panel').requestFullscreen();
document.onfullscreenchange=()=>{$('full').textContent=document.fullscreenElement?'退出全屏':'全屏'};
$('shot').onclick=()=>{
 if(!ready)return;
 const o=document.createElement('canvas');
 o.width=Math.max(cv.width,900);
 const h=Math.round(o.width*cv.height/cv.width);
 o.height=h+158;
 const c=o.getContext('2d');
 c.fillStyle='white';c.fillRect(0,0,o.width,o.height);
 c.drawImage(cv,0,72,o.width,h);
 c.fillStyle='#173932';c.font='bold 24px sans-serif';
 const crop=crops[cropIndex];
 const title=diff?caption(active)+'  −  '+caption(leftId):(swipe?caption(leftId)+'  /  ':'')+caption(active);
 c.fillText(crop.cn+'气候适宜性'+(diff?'差值':'')+'   ·   '+title,20,45,o.width-40);
 if(swipe){c.fillStyle='white';c.fillRect(cut*o.width-2,72,4,h)}
 const fill=c.createLinearGradient(24,0,324,0),ramp=diff?diffColors:colors;
 ramp.forEach((col,i)=>fill.addColorStop(i/(ramp.length-1),'rgb('+col.join(',')+')'));
 c.fillStyle=fill;c.fillRect(24,o.height-66,300,13);
 c.fillStyle='#173932';c.font='16px sans-serif';
 c.fillText(diff?'≤−0.30':'0',24,o.height-32);
 if(diff)c.fillText('0',169,o.height-32);
 c.textAlign='right';c.fillText(diff?'≥+0.30':'1',324,o.height-32);
 c.fillText('Gardner et al. 2023  ·  doi:10.5281/zenodo.8407962  ·  Natural Earth',o.width-24,o.height-43,o.width-376);
 const file=diff?stages[active]+'-minus-'+stages[leftId]:(swipe?stages[leftId]+'-vs-':'')+stages[active];
 o.toBlob(blob=>download(blob,crop.name+'-'+file+'.png'));
};
new ResizeObserver(draw).observe(stage);
const initial=new URLSearchParams(location.search).get('crop')||location.hash.slice(1);
selectCrop(Math.max(0,crops.findIndex(c=>c.name.toLowerCase()===initial.toLowerCase()||c.cn===initial)));
