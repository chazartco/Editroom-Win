// The transitions, video effects and audio effects the server knows (server/fx.py), shared by the panels and menus.
import { api } from './api.js';
import { emit } from './state.js';

export const CAT = {
  transitions: [{ name: 'dissolve', label: 'Dissolve', about: 'a soft cross-fade', kind: 'fade' }],
  effects: [],
  audioEffects: [],
};
export const loaded = api.get('/api/fx').then(c => { Object.assign(CAT, c); emit('catalogue'); }).catch(() => {});

export const effectLabel = n => CAT.effects.find(e => e.name === n)?.label || n;
export const audioLabel = n => CAT.audioEffects.find(e => e.name === n)?.label || n;
export const transitionLabel = n => CAT.transitions.find(e => e.name === n)?.label || n;
export const effectImg = n => `/api/fx/preview/${encodeURIComponent(n)}.jpg`;

// Audio effects get a symbol on their cards, and two of them are only heard in the export (the browser has no
// noise gate or noise reduction built in).
export const AUDIO_ICONS = { compressor: '⇲', gate: '⊓', limiter: '⊤', denoise: '≋', echo: '))))', reverb: '◎', lowCut: '⟋',
  highCut: '⟍', bassBoost: '♒', telephone: '☎' };
export const EXPORT_ONLY = new Set(['gate', 'denoise']);

/** Which effects list of a clip an effect of this group lives in. */
export const listOf = group => group === 'audio' ? 'audioEffects' : 'effects';
