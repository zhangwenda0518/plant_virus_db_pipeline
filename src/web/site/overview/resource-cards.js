// Mouse and keyboard show a preview. The badge also works on touch screens.
(() => {
  let active, timer;
  function hide() {
    clearTimeout(timer);
    if (!active) return;
    active.note.hidden = true;
    active.button.setAttribute('aria-expanded','false');
    active.card.classList.remove('rc-open','rc-above','rc-inline');
    active = null;
  }
  function show(item, inline = false) {
    hide();
    active = item;
    const {card, note, button} = item;
    card.classList.add('rc-open');
    card.classList.toggle('rc-inline', inline);
    note.hidden = false;
    button.setAttribute('aria-expanded','true');
    if (!inline) {
      const rect = card.getBoundingClientRect();
      const below = innerHeight - rect.bottom;
      if (below < note.offsetHeight + 12 && rect.top - 88 > below) card.classList.add('rc-above');
    }
  }
  for (const card of document.querySelectorAll('.rc-card')) {
    const item = {card, button:card.querySelector('button'), note:card.querySelector('.rc-note')};
    card.addEventListener('pointerenter', e => {
      if (e.pointerType !== 'mouse' || item === active) return;
      clearTimeout(timer);
      timer = setTimeout(() => show(item), 130);
    });
    card.addEventListener('pointerleave', e => {
      if (e.pointerType !== 'mouse') return;
      clearTimeout(timer);
      if (item === active && !card.classList.contains('rc-inline')) hide();
    });
    card.addEventListener('focusin', e => {
      if (e.target.matches('a:focus-visible')) show(item);
    });
    card.addEventListener('focusout', e => {
      if (active === item && !card.contains(e.relatedTarget)) hide();
    });
    item.button.addEventListener('click', () => item === active ? hide() : show(item,true));
  }
  document.addEventListener('keydown', e => { if (e.key === 'Escape') hide(); });
  document.addEventListener('pointerdown', e => { if (active && !active.card.contains(e.target)) hide(); });
  window.addEventListener('resize', hide);
  document.addEventListener('pvdb:langchange', hide);
})();
