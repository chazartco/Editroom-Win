// Keyboard shortcuts: every action has a name and a default key; changes are kept in this browser.
const STORE = 'editroom.keys';
const actions = [];          // { id, label, key (default), run(e) }
let custom = {};
try { custom = JSON.parse(localStorage.getItem(STORE) || '{}') || {}; } catch { custom = {}; }

/** "Ctrl+Shift+Z", "Space", "S", "Alt+X", "=": a key press as text (Cmd counts as Ctrl). */
export function combo(e) {
  let k = e.key;
  if (k === ' ' || k === 'Spacebar') k = 'Space';
  if (['Control', 'Shift', 'Alt', 'Meta'].includes(k)) return '';
  const letter = k.length === 1 && /[a-z]/i.test(k);
  if (letter) k = k.toUpperCase();
  const parts = [];
  if (e.ctrlKey || e.metaKey) parts.push('Ctrl');
  if (e.altKey) parts.push('Alt');
  // Shift is part of "+" or "?" already; only letters and named keys show it.
  if (e.shiftKey && (letter || k.length > 1)) parts.push('Shift');
  parts.push(k);
  return parts.join('+');
}

export function register(list) { actions.push(...list); }
export const keyOf = id => (id in custom ? custom[id] : actions.find(a => a.id === id)?.key) || '';
export function list() { return actions.map(a => ({ id: a.id, label: a.label, key: keyOf(a.id), default: a.key })); }
function store() { try { localStorage.setItem(STORE, JSON.stringify(custom)); } catch {} }

/** Gives an action a key (taking it away from any other action that had it). '' leaves it without one. */
export function setKey(id, key) {
  if (key) for (const a of actions) if (a.id !== id && keyOf(a.id) === key) custom[a.id] = '';
  custom[id] = key;
  store();
}
export function reset() { custom = {}; store(); }

/** The action for a key press, if any. */
export function lookup(e) {
  const c = combo(e);
  return c ? actions.find(a => keyOf(a.id) === c) : null;
}
