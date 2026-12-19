// Compare an immutable, dated preview with the public catalogue, not a local build.
(async function () {
  const box = document.getElementById('comparison');
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 12000);
  function show(en, zh, state, target=box) {
    target.dataset.state = state;
    target.dataset.i18n = en + '|' + zh;
    function render() { target.textContent = document.documentElement.lang.startsWith('zh') ? zh : en; }
    render();
    document.addEventListener('pvdb:langchange', render);
  }
  async function get(path) {
    const res = await fetch(path, {cache:'no-store', signal:controller.signal, redirect:'error'});
    if (!res.ok) throw Error('Unavailable');
    return res.arrayBuffer();
  }
  async function digest(data) {
    return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data)), n=>n.toString(16).padStart(2,'0')).join('');
  }
  function entries(files) {
    const index=new Map();
    for (const f of files) {
      if (!f.href || typeof f.href!=='string' || index.has(f.href)) throw Error('Ambiguous link');
      index.set(f.href, JSON.stringify([f.status,f.size_bytes,f.sha256]));
    }
    return index;
  }
  try {
    const [raw, metadata, saved] = await Promise.all([get('/data/download_manifest.json'),get('/api/v1/stats/platform'),get('/help/catalogue-source-20261218.json')]);
    const live = JSON.parse(new TextDecoder().decode(raw));
    const d = JSON.parse(new TextDecoder().decode(metadata)).downloads;
    const hash = await digest(raw);
    const files = live.resources.flatMap(r=>r.files);
    if (hash!==d.sha256 || live.verified_at!==d.checked_at || !Number.isFinite(Date.parse(d.checked_at)) ||
        files.length!==d.links || d.cards!==live.resources.length || d.verified+d.size_only+d.unavailable!==d.links ||
        ['verified','size-only','unavailable'].some(key=>files.filter(f=>f.status===key).length!==d[key.replace('-','_')])) throw Error('Unverified');
    const prior=await digest(saved);
    if (prior!==document.getElementById('digest').textContent.trim()) throw Error('Archive mismatch');
    const same = hash===prior;
    const before=entries(JSON.parse(new TextDecoder().decode(saved)).resources.flatMap(r=>r.files));
    const current=entries(files);
    const added=[...current.keys()].filter(k=>!before.has(k));
    const removed=[...before.keys()].filter(k=>!current.has(k));
    const changed=[...current.keys()].filter(k=>before.has(k) && current.get(k)!==before.get(k));
    const unchanged=current.size-added.length-changed.length;
    const summary=document.getElementById('differences');
    show('File metadata: '+unchanged+' unchanged, '+changed.length+' changed, '+added.length+' added, '+removed.length+' removed.',
         '文件元数据：'+unchanged+' 项不变，'+changed.length+' 项变化，新增 '+added.length+' 项，移除 '+removed.length+' 项。','verified',summary);
    summary.hidden=false;
    for (const [group,en,zh] of [[changed,'Changed','变化'],[added,'Added','新增'],[removed,'Removed','移除']]) {
      if (!group.length) continue;
      const details=document.createElement('details'), title=document.createElement('summary');
      show(en+' ('+group.length+')',zh+'（'+group.length+'）','verified',title);
      details.appendChild(title);
      for (const href of group) {
        const item=document.createElement('div'); item.textContent=href; details.appendChild(item);
      }
      summary.parentNode.insertBefore(details,summary.nextSibling);
    }
    const when = new Date(d.checked_at).toISOString().replace('T',' ').slice(0,19)+' UTC';
    show((same?'Same catalogue. ':'Different catalogue digest. ')+when+': '+d.links+' links; '+d.verified+' with checksums, '+d.size_only+' size only, '+d.unavailable+' unavailable.',
         (same?'同一份清单。':'清单摘要已变化。')+when+'：'+d.links+' 个链接，其中 '+d.verified+' 个有校验值，'+d.size_only+' 个仅有大小，'+d.unavailable+' 个不可用。',same?'same':'changed');
  } catch (_) {
    show('The current catalogue could not be verified. The saved result above is unchanged.', '当前清单暂时无法核对。上方仍为保存时的结果。','unverified');
  } finally { clearTimeout(timeout); }
})();
