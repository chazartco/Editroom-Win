// Panel sizes, like Premiere: drag the dividers between media, viewer, inspector and the timeline. Kept in this browser.
const app = document.getElementById('app');
const KEY = 'editroom.layout';
let sizes = {};
try { sizes = JSON.parse(localStorage.getItem(KEY) || '{}') || {}; } catch { sizes = {}; }

function apply() {
  for (const [k, v] of Object.entries({ left: sizes.left, right: sizes.right, top: sizes.top }))
    if (v) app.style.setProperty('--' + k, v + 'px'); else app.style.removeProperty('--' + k);
}
function keep() { try { localStorage.setItem(KEY, JSON.stringify(sizes)); } catch {} }

function drag(id, which, compute) {
  const el = document.getElementById(id);
  el.addEventListener('mousedown', e => {
    e.preventDefault();
    el.classList.add('drag'); document.body.classList.add('resizing');
    const box = app.getBoundingClientRect();
    const move = ev => { sizes[which] = Math.round(compute(ev, box)); apply(); };
    const up = () => { el.classList.remove('drag'); document.body.classList.remove('resizing');
      removeEventListener('mousemove', move); removeEventListener('mouseup', up); keep(); };
    addEventListener('mousemove', move); addEventListener('mouseup', up);
  });
  el.addEventListener('dblclick', () => { delete sizes[which]; apply(); keep(); });
}
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

export function init() {
  apply();
  drag('splitLeft', 'left', (e, b) => clamp(e.clientX - b.left, 160, b.width * .45));
  drag('splitRight', 'right', (e, b) => clamp(b.right - e.clientX, 220, b.width * .45));
  drag('splitTop', 'top', (e, b) => clamp(e.clientY - b.top, 160, b.height - 120));
  // A window made smaller keeps the timeline on screen.
  addEventListener('resize', () => {
    const b = app.getBoundingClientRect();
    if (sizes.top && sizes.top > b.height - 120) { sizes.top = Math.max(160, b.height - 120); apply(); }
  });
}
