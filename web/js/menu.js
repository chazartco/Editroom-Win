// Right-click menus: a list of actions, with submenus that slide out to the side (on hover or click).
// An item: { label, key (shown on the right), run(), items: [...] or () => [...], disabled, checked, danger, icon, img, note }
// or '-' for a separator, or { title } for a small heading. items may also give `panel: () => element` for a custom slide-out.
import { el } from './api.js';

let open = [];   // the menu and its open submenus, outermost first

export function closeMenus() {
  for (const m of open) m.remove();
  open = [];
}

function place(m, x, y, from) {
  document.body.append(m);
  const r = m.getBoundingClientRect(), W = innerWidth, H = innerHeight;
  if (from) {
    // A submenu: to the right of its item, or to the left when there's no room.
    x = from.right - 2; y = from.top - 5;
    if (x + r.width > W - 4) x = Math.max(4, from.left - r.width + 2);
  }
  if (x + r.width > W - 4) x = Math.max(4, W - r.width - 4);
  if (y + r.height > H - 4) y = Math.max(4, H - r.height - 4);
  m.style.left = `${x}px`; m.style.top = `${y}px`;
}

function build(items, level) {
  const m = el('div', { class: 'ctxmenu', role: 'menu' });
  m.addEventListener('contextmenu', e => e.preventDefault());
  m.addEventListener('mousedown', e => e.stopPropagation());
  let timer = null;
  for (const it of items.filter(Boolean)) {
    if (it === '-') { m.append(el('div', { class: 'sep' })); continue; }
    if (it.title) { m.append(el('div', { class: 'mtitle' }, it.title)); continue; }
    const sub = it.items || it.panel;
    const row = el('div', { class: `mi ${it.disabled ? 'off' : ''} ${it.danger ? 'danger' : ''} ${sub ? 'has' : ''}`, title: it.note || '' },
      el('span', { class: 'ic' }, it.img ? el('img', { src: it.img, alt: '' }) : it.checked ? '✓' : (it.icon || '')),
      el('span', { class: 'lb' }, it.label),
      el('span', { class: 'ky' }, sub ? '▸' : (it.key || '')));
    const openSub = () => {
      while (open.length > level + 1) open.pop().remove();
      for (const r of m.querySelectorAll('.mi.on')) r.classList.remove('on');
      if (!sub || it.disabled) return;
      row.classList.add('on');
      let s;
      if (it.panel) {
        s = el('div', { class: 'ctxmenu panel' }, it.panel());
        s.addEventListener('mousedown', e => e.stopPropagation());
        s.addEventListener('contextmenu', e => e.preventDefault());
      } else s = build(typeof it.items === 'function' ? it.items() : it.items, level + 1);
      open.push(s);
      place(s, 0, 0, row.getBoundingClientRect());
      s.querySelector('input')?.focus();
    };
    row.addEventListener('mouseenter', () => { clearTimeout(timer); timer = setTimeout(openSub, sub ? 120 : 60); });
    row.addEventListener('click', e => {
      e.stopPropagation();
      if (it.disabled) return;
      if (sub) { clearTimeout(timer); openSub(); return; }
      closeMenus();
      it.run?.();
    });
    m.append(row);
  }
  return m;
}

/** Shows a menu at the mouse (an event) or at x, y. */
export function showMenu(e, items) {
  closeMenus();
  const x = e.clientX ?? e.x, y = e.clientY ?? e.y;
  const m = build(items, 0);
  open.push(m);
  place(m, x, y);
}

/** A searchable list for a slide-out (the effects to add, say): [{ label, about, img, icon, group, run }]. */
export function pickList(entries, placeholder = 'Search…') {
  const box = el('div', { class: 'picklist' });
  const q = el('input', { type: 'search', placeholder });
  const list = el('div', { class: 'pl' });
  const paint = () => {
    const s = q.value.trim().toLowerCase();
    list.replaceChildren();
    let group = null;
    for (const x of entries) {
      if (s && !(`${x.label} ${x.about || ''}`.toLowerCase().includes(s))) continue;
      if (x.group && x.group !== group) { group = x.group; list.append(el('div', { class: 'mtitle' }, group)); }
      list.append(el('div', { class: 'mi', title: x.about || '', onclick: () => { closeMenus(); x.run(); } },
        el('span', { class: 'ic' }, x.img ? el('img', { src: x.img, alt: '' }) : (x.icon || '')),
        el('span', { class: 'lb' }, x.label, x.about ? el('small', {}, x.about) : null)));
    }
    if (!list.children.length) list.append(el('div', { class: 'dim', style: { padding: '8px 10px' } }, 'Nothing matches.'));
  };
  q.addEventListener('input', paint);
  q.addEventListener('keydown', e => {
    e.stopPropagation();
    if (e.key === 'Escape') closeMenus();
    if (e.key === 'Enter') list.querySelector('.mi')?.click();
  });
  paint();
  box.append(q, list);
  return box;
}

addEventListener('mousedown', () => { if (open.length) closeMenus(); });
addEventListener('blur', closeMenus);
addEventListener('resize', closeMenus);
addEventListener('keydown', e => { if (e.key === 'Escape' && open.length) { closeMenus(); e.stopPropagation(); } }, true);
document.addEventListener('wheel', e => { if (open.length && !e.target.closest?.('.ctxmenu')) closeMenus(); }, { passive: true });
