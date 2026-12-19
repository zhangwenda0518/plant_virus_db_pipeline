(function(){
'use strict';
function init(){
  if(document.getElementById('to-top')) return;
  var btn=document.createElement('button');
  btn.id='to-top';
  btn.type='button';
  btn.className='to-top';
  btn.setAttribute('aria-label','回到顶部 / Back to top');
  btn.title='回到顶部 / Back to top';
  btn.innerHTML='<span aria-hidden="true">↑</span>';
  btn.addEventListener('click',function(){
    var reduce=false;
    try{ reduce=window.matchMedia&&window.matchMedia('(prefers-reduced-motion: reduce)').matches; }catch(e){}
    window.scrollTo({top:0,left:0,behavior:reduce?'auto':'smooth'});
  });
  document.body.appendChild(btn);
  var raf=null;
  function paint(){
    var y=window.pageYOffset||document.documentElement.scrollTop||document.body.scrollTop||0;
    btn.classList.toggle('show',y>420);
  }
  window.addEventListener('scroll',function(){
    if(raf) return;
    raf=requestAnimationFrame(function(){paint();raf=null;});
  },{passive:true});
  window.addEventListener('resize',paint,{passive:true});
  paint();
}
if(document.readyState==='loading') document.addEventListener('DOMContentLoaded',init);
else init();
})();
