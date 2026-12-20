async function layer(key){
 if(!manifest[key])throw Error(key);
 const script=document.createElement('script');
 await new Promise((resolve,reject)=>{
  script.onload=resolve;script.onerror=()=>reject(Error(key));
  script.src='layers/'+key+'.js';document.head.appendChild(script);
 });
 script.remove();
 const bytes=Uint8Array.from(atob(window.packed),s=>s.charCodeAt(0));window.packed=null;
 const stream=new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
 let values=new Uint8Array(await new Response(stream).arrayBuffer());
 const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',values)),v=>v.toString(16).padStart(2,'0')).join('');
 if(digest!==manifest[key]||values.length!==W*H)throw Error(key);
