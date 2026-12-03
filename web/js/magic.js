// Magic: say what you want; the local model (on your Spark or this PC) reads it and Local Magic cuts it.
import { S, P, on, emit, replaceProject, asset, clipName } from './state.js';
import { api, el, toast } from './api.js';
import { setupLine } from './dialogs.js';

const pop = document.getElementById('magicPop');
const input = document.getElementById('magicInput');
const go = document.getElementById('magicGo');
const status = document.getElementById('magicStatus');
const noteBox = document.getElementById('magicNote');
const list = document.getElementById('mentionList');
const hist = document.getElementById('magicHistory');
let busy = false;
let mentionAt = -1, mentionIdx = 0, mentionItems = [];

export function toggle(show = pop.classList.contains('hidden')) {
  pop.classList.toggle('hidden', !show);
  if (show) { input.focus(); renderHistory(); engine(); }
}

let lastSetup = null;
async function engine() {
  try {
    const s = await api.get('/api/system');
    lastSetup = s.setup;
    showEngine(s);
  } catch {}
}
function showEngine(s) {
  const st = lastSetup;
  const box = document.getElementById('magicEngine');
  if (st && ['searching', 'pulling', 'warming'].includes(st.step)) { box.textContent = setupLine(st); return; }
  if (s?.llm) box.textContent = s.llm.ok ? `${s.llm.model}${s.llm.model_found ? '' : ' (not downloaded)'} · ${new URL(s.llm.url).host}` : 'No Ollama yet: word rules only';
  else if (st?.step === 'ready') box.textContent = `${st.model} · ${new URL(st.url).host}`;
}

function renderHistory() {
  hist.innerHTML = '';
  for (const h of (P()?.magicHistory || []).slice(0, 8)) hist.append(el('div', { onclick: () => { input.value = h.prompt; input.focus(); } }, h.prompt));
}

// "@" mentions: library items by name, and @playhead.
function names() {
  return [{ label: 'playhead', id: null }, ...P().assets.map(a => ({ label: a.name.replace(/\.[^.]+$/, '').replace(/\s+/g, '-'), id: a.id, name: a.name }))];
}
input.addEventListener('input', () => {
  const v = input.value, i = input.selectionStart;
  const m = /@([\w\-.]*)$/.exec(v.slice(0, i));
  if (!m) { list.classList.add('hidden'); mentionAt = -1; return; }
  mentionAt = i - m[0].length;
  const q = m[1].toLowerCase();
  mentionItems = names().filter(n => n.label.toLowerCase().includes(q)).slice(0, 12);
  mentionIdx = 0;
  drawMentions();
});
function drawMentions() {
  if (!mentionItems.length) { list.classList.add('hidden'); return; }
  list.innerHTML = '';
  mentionItems.forEach((n, i) => list.append(el('div', { class: i === mentionIdx ? 'on' : '', onmousedown: e => { e.preventDefault(); pick(n); } }, '@' + n.label)));
  list.classList.remove('hidden');
}
function pick(n) {
  const v = input.value, i = input.selectionStart;
  input.value = v.slice(0, mentionAt) + '@' + n.label + ' ' + v.slice(i);
  list.classList.add('hidden');
  mentionAt = -1;
  input.focus();
}
input.addEventListener('keydown', e => {
  if (!list.classList.contains('hidden')) {
    if (e.key === 'ArrowDown') { mentionIdx = (mentionIdx + 1) % mentionItems.length; drawMentions(); e.preventDefault(); return; }
    if (e.key === 'ArrowUp') { mentionIdx = (mentionIdx - 1 + mentionItems.length) % mentionItems.length; drawMentions(); e.preventDefault(); return; }
    if (e.key === 'Enter' || e.key === 'Tab') { pick(mentionItems[mentionIdx]); e.preventDefault(); return; }
    if (e.key === 'Escape') { list.classList.add('hidden'); e.preventDefault(); return; }
  }
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); run(); }
  if (e.key === 'Escape') toggle(false);
  e.stopPropagation();
});

function pointed(text) {
  const out = new Set();
  const all = names();
  for (const m of text.matchAll(/@([\w\-.]+)/g)) {
    const n = all.find(x => x.label.toLowerCase() === m[1].toLowerCase());
    if (n?.id) out.add(n.id);
  }
  return [...out];
}

export async function run() {
  const typed = input.value.trim();
  if (!typed || busy) return;
  busy = true;
  go.disabled = true;
  status.textContent = 'Reading your request…';
  noteBox.classList.add('hidden');
  // The model sees file names, not @handles; the playhead is said in words.
  const t = S.playhead.toFixed(2);
  const request = typed.replace(/@playhead\b/gi, `at ${t} seconds (the playhead)`).replace(/@([\w\-.]+)/g, (m, h) => {
    const a = P().assets.find(x => x.name.replace(/\.[^.]+$/, '').replace(/\s+/g, '-').toLowerCase() === h.toLowerCase());
    return a ? a.name : h;
  });
  try {
    const r = await api.post(`/api/projects/${S.pid}/magic`, { request, project: P(), pointed: pointed(typed),
      selection: [...S.selection], playhead: S.playhead });
    if (r.changed && r.project) {
      replaceProject(r.project, 'Magic');
      emit('project-shape');
    }
    noteBox.replaceChildren(el('div', {}, r.said), el('div', { class: 'detail' },
      [r.engine, r.recipe ? `read as: ${r.recipe}` : '', r.changed ? 'Ctrl+Z undoes it' : '', ...(r.notes || [])].filter(Boolean).join(' · ')),
      r.thumbnail ? el('div', {}, el('img', { src: r.thumbnail.url + '?v=' + Date.now(), style: { width: '100%', borderRadius: '6px', marginTop: '6px' } }),
        el('a', { href: r.thumbnail.url + '?download=true', download: '' }, `Download ${r.thumbnail.file}`)) : null);
    noteBox.classList.remove('hidden');
    if (r.changed) input.value = '';
    renderHistory();
  } catch (e) {
    noteBox.replaceChildren(el('div', { class: 'bad' }, e.message));
    noteBox.classList.remove('hidden');
  } finally {
    busy = false;
    go.disabled = false;
    status.textContent = '';
  }
}

export function init() {
  document.getElementById('magicBtn').addEventListener('click', () => toggle());
  go.addEventListener('click', run);
  on('magicStatus', s => { if (busy) status.textContent = s || ''; });
  on('setup', st => { lastSetup = st; if (!pop.classList.contains('hidden')) showEngine(null); });
  document.addEventListener('mousedown', e => {
    if (!pop.classList.contains('hidden') && !pop.contains(e.target) && e.target.id !== 'magicBtn') toggle(false);
  });
}
