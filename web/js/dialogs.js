// Export, Settings (where the AI runs) and the project list.
import { S, P, on, save, duration, tc } from './state.js';
import { api, el, toast } from './api.js';
import { thumbnailDesigner } from './studio.js';
import * as keys from './keys.js';

const modal = document.getElementById('modal');
const sheet = document.getElementById('sheet');
const close = () => { modal.classList.add('hidden'); sheet.classList.remove('wide'); };
modal.addEventListener('mousedown', e => { if (e.target === modal) close(); });

function field(label, input) { return [el('span', {}, label), input]; }
function sel(options, value) { return el('select', {}, options.map(([v, t]) => el('option', { value: v, selected: String(v) === String(value) }, t))); }

// ------------------------------------------------------------- Export

let lastExport = null;
export function exportDialog() {
  const p = P();
  if (!duration()) return toast('Put something on the timeline first');
  const name = el('input', { type: 'text', value: p.exportName || p.name || 'Editroom' });
  const shape = sel([['project', `As the project (${p.width}×${p.height})`], ['horizontal', 'Horizontal 16:9'], ['vertical', 'Vertical 9:16 (Reels, TikTok, Shorts)'],
    ['square', 'Square 1:1'], ['portrait', 'Portrait 4:5']], 'project');
  const focus = el('input', { type: 'range', min: -1, max: 1, step: .05, value: 0 });
  const res = sel([['', 'As the project'], ['720', '720p'], ['1080', '1080p'], ['1440', '1440p'], ['2160', '4K (2160p)']], '');
  const codec = sel([['h264', 'H.264 (plays everywhere)'], ['hevc', 'HEVC / H.265 (smaller)']], 'h264');
  const lufs = sel([['', 'As mixed'], ['-14', '−14 LUFS · web, YouTube'], ['-16', '−16 LUFS · podcasts'], ['-23', '−23 LUFS · broadcast']], '-14');
  const hasRange = p.inPoint != null || p.outPoint != null;
  const range = sel([['all', `Whole edit (${tc(duration())})`], ...(hasRange ? [['inout', 'In to out only']] : [])], 'all');
  const hasCaptions = p.clips.some(c => c.caption);
  const cc = sel(hasCaptions ? [['timeline', 'The ones on the timeline']] : [['', 'Off'], ['captions', 'On: white, outlined'], ['karaoke', 'On: word by word (yellow)'],
    ['boxed', 'On: black on a white box'], ['bold', 'On: bold with shadow']], hasCaptions ? 'timeline' : '');
  const bar = el('div', {});
  const prog = el('div', { class: 'bar' }, bar);
  const msg = el('div', { class: 'note' }, '');
  const go = el('button', { class: 'pill primary' }, 'Export');
  const cancel = el('button', {}, 'Close');
  const focusRow = field('What stays in frame', el('div', { style: { display: 'flex', gap: '8px', alignItems: 'center' } }, el('span', { class: 'dim' }, 'Left'), focus, el('span', { class: 'dim' }, 'Right')));
  const grid = el('div', { class: 'grid' },
    field('Name', name), field('Shape', shape), ...focusRow, field('Resolution', res), field('Video', codec), field('Loudness', lufs), field('Range', range),
    field('Captions (CC)', cc));
  const showFocus = () => { focusRow.forEach(x => x.style.display = shape.value === 'project' ? 'none' : ''); };
  shape.addEventListener('change', showFocus);
  showFocus();
  let eid = null;
  go.onclick = async () => {
    await save();
    const opts = { name: name.value.trim() || 'Editroom', shape: shape.value, focus: +focus.value, height: res.value ? +res.value : null,
      codec: codec.value, lufs: lufs.value === '' ? null : +lufs.value, captions: !!cc.value && cc.value !== 'timeline', caption_style: cc.value || null };
    if (range.value === 'inout') { opts.start = p.inPoint ?? 0; opts.end = p.outPoint ?? duration(); }
    p.exportName = opts.name;
    go.disabled = true;
    msg.textContent = 'Starting…';
    const r = await api.post(`/api/projects/${S.pid}/export`, { project: P(), options: opts });
    eid = r.id;
    lastExport = { id: eid, show: s => {
      bar.style.width = `${Math.round(s.progress * 100)}%`;
      msg.replaceChildren(s.message || s.state);
      if (s.state === 'done') {
        go.disabled = false;
        msg.replaceChildren(el('div', { class: 'ok' }, `${s.message} in ${s.seconds}s`), el('div', { style: { userSelect: 'text' } }, s.output),
          el('a', { href: `/api/exports/${s.id}/file`, download: '' }, 'Download to this computer'),
          (cc.value ? el('div', {}, el('a', { href: `/api/exports/${s.id}/srt`, download: '' }, 'Download the captions (.srt)')) : ''));
      }
      if (s.state === 'failed' || s.state === 'cancelled') {
        go.disabled = false;
        msg.replaceChildren(el('div', { class: 'bad', style: { whiteSpace: 'pre-wrap', userSelect: 'text', maxHeight: '160px', overflow: 'auto' } }, s.message));
      }
    } };
  };
  cancel.onclick = async () => { if (eid && go.disabled) await api.post(`/api/exports/${eid}/cancel`); close(); };
  // A thumbnail from the video's own frames, with styled text: designed with a live preview.
  const thumbBox = el('div', { class: 'section' }, el('span', { class: 'label' }, 'THUMBNAIL'),
    el('div', { style: { display: 'flex', gap: '10px', alignItems: 'center' } },
      el('button', { onclick: () => thumbnailDesigner() }, 'Design a thumbnail…'),
      el('span', { class: 'dim' }, 'Pick frames, write the title, style it, and see it before you save.')));
  sheet.replaceChildren(el('h2', {}, 'Export'), grid, prog, msg, thumbBox, el('p', { class: 'note' },
    'Rendered on the server: decoded on NVDEC and encoded on NVENC when the GPU has them. Saved in the server\'s exports folder; download it from here.'),
    el('div', { class: 'foot' }, cancel, go));
  modal.classList.remove('hidden');
}
export function exportEvent(m) { if (lastExport && m.id === lastExport.id) lastExport.show(m); }

// ------------------------------------------------------------- Settings

/** One line on where Magic's model stands: found, downloading, or not found. */
export function setupLine(st) {
  if (!st) return '';
  const pulls = Object.entries(st.pulls || {}).filter(([, v]) => v.percent < 100 && !String(v.status).startsWith('failed'));
  if (st.step === 'searching') return 'Looking for Ollama…';
  if (st.step === 'pulling' && pulls.length) return `Downloading ${pulls.map(([n, v]) => `${n} ${Math.round(v.percent)}%${v.gb ? ` of ${v.gb} GB` : ''}`).join(', ')}`;
  if (st.step === 'warming') return 'Loading Whisper and SigLIP…';
  if (st.step === 'none') return 'No Ollama found yet (still looking)';
  if (st.step === 'error') return 'Setup error: ' + st.error;
  if (st.url) return `${st.model}${st.vision_model ? ' + ' + st.vision_model : ''} on ${new URL(st.url).host}`;
  return '';
}

let liveSetup = null;
export function setupEvent(st) { liveSetup?.(st); }

export async function settingsDialog() {
  const [s, sys] = await Promise.all([api.get('/api/settings'), api.get('/api/system').catch(() => null)]);
  const auto = v => (v === 'auto' ? '' : v || '');
  const llmUrl = el('input', { type: 'text', value: auto(s.llm.url), placeholder: 'auto: find Ollama by itself' });
  // Where Magic's requests are read: Ollama, a local OpenAI-compatible server, or a cloud model (Claude, ChatGPT, Grok, MiniMax).
  const SERVICES = {
    ollama: { label: 'Ollama (this PC, or a DGX Spark)', provider: 'ollama', url: '', model: '', key: false },
    local: { label: 'Another local server (LM Studio, vLLM, llama.cpp, Jan, LocalAI…)', provider: 'openai', url: 'http://host.docker.internal:1234', model: '', key: false },
    anthropic: { label: 'Claude (Anthropic)', provider: 'anthropic', url: 'https://api.anthropic.com', model: 'claude-opus-5-5', key: true, vision: true },
    openai: { label: 'ChatGPT (OpenAI)', provider: 'openai', url: 'https://api.openai.com', model: 'gpt-5-mini', key: true, vision: true },
    xai: { label: 'Grok (xAI)', provider: 'openai', url: 'https://api.x.ai', model: 'grok-4.6', key: true, vision: true },
    minimax: { label: 'MiniMax', provider: 'openai', url: 'https://api.minimax.io', model: 'MiniMax-M3', key: true, vision: true },
    custom: { label: 'Other OpenAI-compatible service', provider: 'openai', url: '', model: '', key: true },
  };
  const svcNow = s.llm.service || (s.llm.provider === 'openai' ? (s.llm.url && s.llm.url !== 'auto' ? 'custom' : 'local') : 'ollama');
  const service = sel(Object.entries(SERVICES).map(([k, v]) => [k, v.label]), svcNow);
  const provider = { value: SERVICES[svcNow]?.provider || s.llm.provider || 'ollama' };
  const modelList = el('datalist', { id: 'llmModels' }, (sys?.llm?.models || []).map(m => el('option', { value: m })));
  const model = el('input', { type: 'text', value: auto(s.llm.model), placeholder: 'auto: installed, or sized for your GPU', list: 'llmModels' });
  const vmodel = el('input', { type: 'text', value: auto(s.llm.vision_model), placeholder: 'auto (type "off" to turn off)' });
  if (s.llm.vision_model === '') vmodel.value = 'off';
  const pullBox = el('input', { type: 'checkbox', checked: s.llm.auto_pull !== false });
  const key = el('input', { type: 'password', value: s.llm.api_key || '', placeholder: 'only if your server needs one', autocomplete: 'off' });
  service.onchange = () => {
    const v = SERVICES[service.value];
    provider.value = v.provider;
    llmUrl.value = v.url;
    model.value = v.model;
    vmodel.value = v.vision ? v.model : (v.provider === 'ollama' ? '' : 'off');
    key.value = (s.llm.api_keys || {})[service.value] || '';
    key.placeholder = v.key ? 'paste the API key for ' + v.label.split(' (')[0] : 'only if your server needs one';
    toast(v.key ? 'Paste the key, then Save and test: the model list fills in from your account' : 'Check the address, then Save and test', 5000);
  };
  const wmodel = sel([['auto', 'Auto (large-v3-turbo on a GPU, small without)'], ['large-v3-turbo', 'large-v3-turbo'], ['large-v3', 'large-v3'],
    ['medium', 'medium'], ['small', 'small'], ['base', 'base']], s.speech.model);
  const wdev = sel([['auto', 'Auto (GPU when there is one)'], ['cuda', 'GPU (CUDA)'], ['cpu', 'CPU']], s.speech.device);
  const lang = el('input', { type: 'text', value: s.speech.language || '', placeholder: 'empty: detect (en, es, ru…)' });
  const offset = el('input', { type: 'number', value: s.tags.offset ?? 3, step: .5, style: { width: '80px' } });
  const enc = sel([['auto', 'Auto (NVENC when there)'], ['nvenc', 'NVENC (GPU)'], ['x264', 'x264 / x265 (CPU)']], s.video.encoder);
  const roots = el('textarea', { rows: 3, style: { width: '100%' } }, (s.media_roots || []).join('\n'));
  const xi = s.elevenlabs || {};
  const xiKey = el('input', { type: 'password', value: xi.api_key || '', placeholder: 'paste your ElevenLabs API key', autocomplete: 'off' });
  const xiVoice = sel([[xi.voice_id || '', xi.voice_id ? xi.voice_id : 'First of my voices']], xi.voice_id || '');
  const xiTts = sel([['eleven_multilingual_v2', 'Multilingual v2 (natural, 29 languages)'], ['eleven_v3', 'v3 (most expressive)'],
    ['eleven_flash_v2_5', 'Flash v2.5 (fastest)'], ['eleven_turbo_v2_5', 'Turbo v2.5']], xi.tts_model || 'eleven_multilingual_v2');
  const xiMusic = sel([['music_v1', 'Music v1'], ['music_v2', 'Music v2'], ['music_v2_5', 'Music v2.5']], xi.music_model || 'music_v1');
  const xiState = el('span', { class: 'dim' });
  const loadVoices = async () => {
    const r = await api.get('/api/eleven/voices?refresh=true').catch(e => ({ error: e.message }));
    xiState.textContent = r.error ? r.error : r.configured ? `${r.voices.length} voices` : 'Not set up';
    if (r.voices?.length) xiVoice.replaceChildren(el('option', { value: '' }, 'First of my voices'),
      ...r.voices.map(v => el('option', { value: v.id, selected: v.id === xi.voice_id }, `${v.name}${v.labels?.gender ? ' · ' + v.labels.gender : ''}${v.labels?.accent ? ', ' + v.labels.accent : ''}`)));
  };
  if (xi.api_key) loadVoices();
  const status = el('div', { class: 'status' }, describe(sys));
  const setupBox = el('div', { class: 'status' });
  const paint = st => {
    if (!st) return;
    const L = [setupLine(st) || st.step];
    if (st.chosen_because) L.push('Why: ' + st.chosen_because);
    for (const [n, v] of Object.entries(st.pulls || {})) L.push(`  ${n}: ${v.percent >= 100 ? 'downloaded' : v.status + ' ' + Math.round(v.percent) + '%'}`);
    for (const [n, v] of Object.entries(st.warm || {})) L.push(`  ${n}: ${v}`);
    if (st.note) L.push('Note: ' + st.note);
    if (st.step === 'none') L.push('Tried: ' + (st.tried || []).join(', '));
    setupBox.textContent = L.join('\n');
  };
  paint(sys?.setup);
  liveSetup = paint;
  const body = () => ({
    llm: { url: llmUrl.value.trim() || 'auto', provider: provider.value, service: service.value, model: model.value.trim() || 'auto',
      vision_model: vmodel.value.trim().toLowerCase() === 'off' ? '' : (vmodel.value.trim() || 'auto'), api_key: key.value.trim(), auto_pull: pullBox.checked },
    speech: { model: wmodel.value, device: wdev.value, language: lang.value.trim() },
    tags: { offset: +offset.value },
    video: { encoder: enc.value },
    media_roots: roots.value.split('\n').map(x => x.trim()).filter(Boolean),
    elevenlabs: { api_key: xiKey.value.trim(), voice_id: xiVoice.value, tts_model: xiTts.value, music_model: xiMusic.value },
  });
  const find = el('button', { onclick: async () => { await api.put('/api/settings', body()); } }, 'Save and find again');
  const pullNow = el('button', { onclick: async () => { await api.post('/api/setup/run', { pull: true }); } }, 'Download models now');
  const test = el('button', { onclick: async () => { await api.put('/api/settings', body()); status.replaceChildren(describe(await api.get('/api/system'))); } }, 'Save and test');
  const shut = () => { liveSetup = null; close(); };
  sheet.replaceChildren(el('h2', {}, 'Settings'),
    el('div', { class: 'label', style: { margin: '6px 0 10px' } }, 'LOCAL AI FOR MAGIC'),
    setupBox,
    el('div', { style: { display: 'flex', gap: '8px', margin: '8px 0 12px', flexWrap: 'wrap' } }, find, pullNow),
    el('div', { class: 'grid' }, field('Service', service), field('Address', llmUrl), field('Model', el('div', {}, model, modelList)), field('Vision model', vmodel),
      field('Download models', el('label', {}, pullBox, ' automatically, when missing')), field('API key', key)),
    el('p', { class: 'note' }, 'Ollama: leave Address and Model empty and Editroom finds it and picks models for your GPU (a DGX Spark: http://spark.local:11434). Another local server: its address as Docker sees your PC (host.docker.internal; LM Studio uses port 1234, llama.cpp 8080, vLLM 8000). Claude, ChatGPT, Grok, MiniMax: pick it, paste your key, Save and test; the Model box then lists what your account offers. Only Magic\'s reading of your request goes there; the editing runs here. Each service keeps its own key.'),
    el('div', { class: 'label', style: { margin: '14px 0 10px' } }, 'SPEECH AND SCENES (ON THIS SERVER\'S GPU)'),
    el('div', { class: 'grid' }, field('Whisper model', wmodel), field('Device', wdev), field('Language', lang), field('Tag sensitivity', offset)),
    el('div', { class: 'label', style: { margin: '14px 0 10px' } }, 'VIDEO AND FILES'),
    el('div', { class: 'grid' }, field('Encoder', enc), field('Media folders', roots)),
    el('p', { class: 'note' }, sys?.docker ? 'In Docker, your footage folder is /media (set MEDIA when starting). Exports go to the exports folder next to the start script.' : ''),
    el('div', { class: 'label', style: { margin: '14px 0 10px' } }, 'ELEVENLABS (VOICEOVERS AND MUSIC)'),
    el('div', { class: 'grid' }, field('API key', el('div', { style: { display: 'flex', gap: '6px' } }, xiKey,
      el('button', { onclick: async () => { await api.put('/api/settings', body()); await loadVoices(); } }, 'Save and check'))),
      field('Default voice', xiVoice), field('Voice model', xiTts), field('Music model', xiMusic), field('', xiState)),
    el('p', { class: 'note' }, 'Find your key at elevenlabs.io › Developers › API keys. Then use 🎙 and ♫ on an audio track, Magic ("add a voiceover…", "make music that fits the vibe") or Claude.'),
    el('p', { class: 'note' }, (s.keys_in_env || []).length
      ? `Keys from .env: ${s.keys_in_env.join(', ')} (they win over keys typed here and are never saved by Editroom).`
      : 'Safest: put API keys in the .env file next to the start script (see .env.example) instead of typing them here; keys typed here are kept in the Editroom settings on this server, never in projects or the repo.'),
    el('div', { class: 'label', style: { margin: '14px 0 10px' } }, 'KEYBOARD SHORTCUTS'),
    shortcutEditor(),
    el('div', { class: 'label', style: { margin: '14px 0 10px' } }, 'THIS SERVER'),
    status,
    el('div', { class: 'foot' }, el('button', { onclick: shut }, 'Cancel'), test,
      el('button', { class: 'pill primary', onclick: async () => { await api.put('/api/settings', body()); shut(); toast('Saved. Whisper changes apply after a restart.'); } }, 'Save')));
  modal.classList.remove('hidden');
}

/** Every shortcut, with its key: click one, then press the new key (Esc cancels, Delete leaves it without one). */
function shortcutEditor() {
  const box = el('div', { class: 'keylist' });
  const draw = () => box.replaceChildren(...keys.list().map(a => {
    const b = el('button', { class: 'keycap' + (a.key !== a.default ? ' changed' : ''), title: a.key !== a.default ? `Default: ${a.default}` : '' }, a.key || '—');
    b.onclick = () => {
      b.textContent = 'Press a key…';
      window.__capturingKey = true;
      const take = e => {
        e.preventDefault(); e.stopImmediatePropagation();
        const c = keys.combo(e);
        if (!c) return;  // a modifier on its own: wait for the key
        document.removeEventListener('keydown', take, true);
        window.__capturingKey = false;
        if (c !== 'Escape') keys.setKey(a.id, c === 'Delete' || c === 'Backspace' ? '' : c);
        draw();
      };
      document.addEventListener('keydown', take, true);
    };
    return el('div', { class: 'keyrow' }, el('span', {}, a.label), b);
  }));
  draw();
  return el('div', {}, box, el('div', { style: { display: 'flex', gap: '8px', marginTop: '8px' } },
    el('button', { onclick: () => { keys.reset(); draw(); } }, 'Reset all to defaults'),
    el('span', { class: 'note' }, 'Click a key, then press the new one. Delete clears it, Esc cancels. Kept in this browser.')));
}

export function describe(sys) {
  if (!sys) return 'Server not reachable';
  const L = [];
  L.push(sys.gpus.length ? `GPU: ${sys.gpus.map(g => `${g.name} (${Math.round(g.memory_mb / 1024)} GB)`).join(', ')}` : 'GPU: none found (nvidia-smi). Everything runs on the CPU.');
  L.push(`NVENC encode: ${sys.nvenc ? 'yes' : 'no'}   NVDEC decode: ${sys.cuda_decode ? 'yes' : 'no'}${sys.docker ? '   (in Docker)' : ''}`);
  L.push(`PyTorch: ${sys.torch ? `${sys.torch.version}, CUDA ${sys.torch.cuda ? 'yes (' + sys.torch.device + ')' : 'no'}` : 'not installed'}`);
  L.push(`Speech: ${sys.ai.speech ? (sys.engines.speech || 'ready (loads on first file)') : 'not installed'}`);
  L.push(`Scene tags: ${sys.ai.tags ? (sys.engines.tags || 'ready (loads on first file)') : 'not installed'}`);
  L.push(sys.llm.ok ? `Model server: ${sys.llm.url}${sys.llm.auto ? ' (found by itself)' : ''}  ${sys.llm.model}${sys.llm.model_found ? ' ✓' : ' (not downloaded)'}${sys.llm.vision_model ? `, ${sys.llm.vision_model}${sys.llm.vision_found ? ' ✓' : ' (not downloaded)'}` : ''}`
    : `Model server: none reachable yet (${sys.llm.url})`);
  L.push(`Data folder: ${sys.data}`);
  return L.join('\n');
}

// ------------------------------------------------------------- Projects

export async function projectsDialog(open) {
  const list = await api.get('/api/projects');
  const box = el('div', { class: 'projlist' });
  for (const p of list) box.append(el('div', { onclick: () => { close(); open(p.id); } },
    el('span', {}, p.name), el('span', { class: 'dim' }, `${p.assets} media · ${p.clips} clips · ${(p.modified || '').slice(0, 16).replace('T', ' ')}`)));
  const name = el('input', { type: 'text', placeholder: 'New project name', style: { flex: 1 } });
  const create = async () => { const p = await api.post('/api/projects', { name: name.value.trim() || 'Untitled' }); close(); open(p.id); };
  // Save As: the same media (and all their tags, transcripts and analysis), with the edit or an empty timeline.
  const cur = P();
  const asName = el('input', { type: 'text', value: cur ? `${cur.name || 'Untitled'} copy` : '', style: { flex: 1 } });
  const empty = el('input', { type: 'checkbox' });
  const saveAs = async () => {
    await save();
    const p = await api.post(`/api/projects/${S.pid}/save_as`, { project: P(), name: asName.value.trim() || 'Untitled copy', empty: empty.checked });
    close(); open(p.id);
    toast(`Saved as "${p.name}"${empty.checked ? ' with an empty timeline' : ''}. All the media, tags and transcripts came along.`, 5000);
  };
  sheet.replaceChildren(el('h2', {}, 'Projects'), box,
    el('div', { class: 'foot', style: { justifyContent: 'space-between' } }, name, el('button', { class: 'pill primary', onclick: create }, 'New project')),
    cur ? el('div', { class: 'section' }, el('span', { class: 'label' }, 'EXPORT THIS PROJECT'),
      el('div', { style: { display: 'flex', gap: '8px', flexWrap: 'wrap' } },
        el('a', { class: 'filebtn', href: `/api/projects/${S.pid}/package?media=true`, download: '', onclick: async () => { await save(); toast('Packing the project, its media and analysis… the download starts when it\'s ready', 8000); } },
          'Project + media (.editroom.zip)'),
        el('a', { class: 'filebtn', href: `/api/projects/${S.pid}/package?media=false`, download: '', onclick: async () => { await save(); } }, 'Project file only (.editroom.json)')),
      el('p', { class: 'note' }, 'The zip has everything to open it on another computer (media, transcripts, tags, LUTs). The project file alone points at the media where they are now.')) : '',
    el('div', { class: 'section' }, el('span', { class: 'label' }, 'IMPORT A PROJECT'),
      el('label', { class: 'filebtn' }, 'Open an Editroom project file…', el('input', { type: 'file', accept: '.zip,.json', hidden: true, onchange: async e => {
        const f = e.target.files[0]; e.target.value = '';
        if (!f) return;
        try {
          const r = await api.upload('/api/projects/import', [f], x => toast(`Uploading ${f.name}… ${Math.round(x * 100)}%`, 60000));
          close(); open(r.id);
          toast(`Opened "${r.name}": ${r.assets} media` + (r.missing ? `, ${r.missing} not found (they're marked; import them again to relink)` : ''), 7000);
        } catch (err) { toast('Couldn\'t open it: ' + err.message, 8000); }
      } }))),
    cur ? el('div', { class: 'section' }, el('span', { class: 'label' }, `SAVE "${(cur.name || 'Untitled').toUpperCase()}" AS…`),
      el('div', { style: { display: 'flex', gap: '8px', alignItems: 'center' } }, asName, el('button', { class: 'pill primary', onclick: saveAs }, 'Save As')),
      el('label', { style: { display: 'block', marginTop: '6px' } }, empty, ' Start with an empty timeline (keep the media, tags and transcripts)')) : '');
  modal.classList.remove('hidden');
}
