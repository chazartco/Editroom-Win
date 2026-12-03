// Controls the right panel's tabs share: sliders with a number box, drop-downs, sections. Dragging a slider shows the
// change at once; letting go makes it one undo step.
import { S, P, emit, mutate, changed } from './state.js';
import { el } from './api.js';
import { redraw } from './viewer.js';

let liveBefore = null;
export const isLive = () => !!liveBefore;

export function live(apply) {
  if (!liveBefore) liveBefore = JSON.stringify(P());
  apply(P());
  redraw();
  emit('preview');
}
export function commit(apply) {
  if (liveBefore) {
    const before = liveBefore;
    liveBefore = null;
    apply(P());
    if (JSON.stringify(P()) !== before) { S.undo.push(before); S.redo = []; changed(); }
  } else mutate(apply);
}

export function row(label, value, { min, max, step = .01, fmt = v => v, apply, unit = '' }) {
  const range = el('input', { type: 'range', min, max, step, value });
  const num = el('input', { type: 'number', min, max, step, value: (+fmt(value)).toString() });
  range.addEventListener('input', () => { num.value = fmt(+range.value); live(() => apply(+range.value)); });
  range.addEventListener('change', () => commit(() => apply(+range.value)));
  num.addEventListener('change', () => { const v = Math.min(max, Math.max(min, +num.value || 0)); range.value = v; commit(() => apply(v)); });
  range.addEventListener('dblclick', () => { const v = Math.max(min, Math.min(max, 0)); range.value = v; num.value = fmt(v); commit(() => apply(v)); });
  return el('div', { class: 'row' }, el('span', {}, label + unit), range, num);
}

export function select(label, value, options, apply) {
  const s = el('select', { onchange: e => mutate(() => apply(e.target.value)) },
    options.map(([v, t]) => el('option', { value: v, selected: v === value }, t)));
  return el('div', { class: 'row two' }, el('span', {}, label), s);
}

export function section(title, ...kids) { return el('div', { class: 'section' }, el('span', { class: 'label' }, title), ...kids); }
