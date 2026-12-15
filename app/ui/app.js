'use strict';
const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const el = (tag, props = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props))
    k.startsWith('on') ? e.addEventListener(k.slice(2), v) : k in e && k !== 'list' ? e[k] = v : e.setAttribute(k, v);
  e.append(...kids.filter(k => k != null));
  return e;
};
/* Portuguese is the source text; en.json holds the English. {x} are filled in. */
let table = {}, ui = 'pt';
const T = (s, p) => { if (ui === 'en') { if (!(s in table)) (window.untranslated ||= new Set()).add(s); s = table[s] ?? s; } return p ? s.replace(/\{(\w+)\}/g, (_, k) => p[k]) : s; };
const NAMES = {original: 'Original', traducao: 'Tradução', ambos: 'Ambos'}, LANG = {pt: 'Português', en: 'Inglês', es: 'Espanhol', fr: 'Francês', de: 'Alemão', it: 'Italiano', nl: 'Neerlandês', pl: 'Polaco', ro: 'Romeno', sv: 'Sueco', uk: 'Ucraniano', ru: 'Russo'};
const KINDS = [['txt', 'TXT'], ['csv', 'Excel (CSV)'], ['srt-original', 'SRT original'], ['srt-traducao', 'SRT tradução']];
let S = null, lists = {devices: [], outputs: [], ips: [], fonts: {}}, rows = [], ws, host = window.chrome?.webview, monitors = [], hdmiOn = false;
const view = {
  get: (k, d) => { try { return localStorage.getItem(k) || d; } catch { return d; } },
  set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* only a preference */ } },
};
const send = (c, m = {}) => ws?.readyState === 1 && ws.send(JSON.stringify({c, ...m}));
const tell = (...a) => host?.postMessage(a.join('|'));

/* ---------- connection ---------- */
function connect() {
  ws = new WebSocket(`ws://${location.host}/ws`);
  ws.onmessage = e => {
    const m = JSON.parse(e.data);
    if (m.t === 'state') {
      const first = !S;
      S = m;
      if (!S.machine.ui) send('ui', {lang: navigator.language.startsWith('pt') ? 'pt' : 'en'});
      else if (S.machine.ui !== ui) return location.reload();
      paint();
      if (first && !view.get('visto', '')) { view.set('visto', '1'); tab('sobre'); }
    } else if (m.t === 'pack') { S.pack = m.pack; packLog(); }
    else if (m.t === 'update') { S.update = m.update; version(); }
    else if (m.t === 'meter') meter(m);
    else if (m.t === 'rows') { rows = m.rows; script(); }
    else if (m.t === 'live') nowRow(m);
    else if (m.t === 'phrase') {
      const i = rows.findIndex(r => r.id === m.row.id);
      i < 0 ? rows.push(m.row) : rows[i] = m.row;
      phrase(m.row);
    } else if (m.t === 'error') notice(m.text);
  };
  ws.onclose = () => { notice('A ligação à app caiu. A tentar de novo.'); setTimeout(connect, 1000); };
  ws.onopen = () => { $('#notice').hidden = true; loadLists(); };
}
async function loadLists(refresh) {
  lists = await (await fetch('/api/lists' + (refresh ? '?refresh' : ''))).json();
  settings(true); styleForm(true);
}
let noticeTimer;
function notice(text, stay) {
  $('#notice span').textContent = T(text); $('#notice').hidden = false;
  clearTimeout(noticeTimer);
  if (!stay) noticeTimer = setTimeout(() => { $('#notice').hidden = true; }, 7000);
}
$('#notice button').onclick = () => { $('#notice').hidden = true; if (S?.warn) send('dismiss'); };

/* ---------- native window (HDMI, folders) ---------- */
host?.addEventListener('message', e => {
  const d = e.data;
  if (d.monitors) monitors = d.monitors;
  if ('hdmi' in d) hdmiOn = d.hdmi;
  if (S) { outputs(); settings(true); }
});
const label = m => m ? `${T('Ecrã')} ${m.number}, ${m.size}` : T('Ecrã');
const target = () => monitors.find(m => m.id === S.machine.hdmi.monitor) || monitors.find(m => !m.primary);
function hdmi(on) {
  const m = target(), h = S.machine.hdmi;
  if (!on) return tell('hdmi', 'off');
  if (!m) { notice('Liga um segundo ecrã ou projetor para usar o HDMI.'); return outputs(); }
  tell('hdmi', 'on', m.id, h.content, h.key.slice(1));
}

/* ---------- frame ---------- */
function tab(name) {
  $$('main>section').forEach(s => s.classList.toggle('on', s.id === name));
  $$('#tabs button').forEach(b => b.dataset.tab === name ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current'));
  const f = $('#sample iframe'), want = '/legendas/ambos?amostra';
  // The sample picture is only drawn while someone is looking at it.
  if (name === 'aspeto' && !f.src) f.src = want; else if (name !== 'aspeto' && f.src) f.removeAttribute('src');
  if (name === 'transcricoes') sessions();
  if (name === 'sobre') about();
  if (name === 'definicoes') { tell('monitors'); settings(true); disk(); }
}
$$('#tabs button').forEach(b => b.onclick = () => tab(b.dataset.tab));
const busy = () => S.state !== 'parado';
$('#go').onclick = () => {
  if (S.state === 'parado') return send('live');
  if (S.state === 'ao vivo' && confirm(T('Terminar o direto? A transcrição já está guardada.'))) send('stop');
};
$('#hide').onclick = () => send('hide', {on: !S.hidden});
$('#listen').onclick = () => send('listen', {on: !S.listen.on});
$('#volume').oninput = e => { clearTimeout(volumeTimer); volumeTimer = setTimeout(() => send('listen', {volume: +e.target.value}), 60); };
let volumeTimer, earError = '';
$('#clear').onclick = () => send('clear');
document.addEventListener('keydown', e => {
  if (e.ctrlKey || e.altKey || e.metaKey || e.target.closest('input,select,textarea')) return;
  if (e.key.toLowerCase() === 'e') send('hide', {on: !S.hidden});
  if (e.key.toLowerCase() === 'l') send('clear');
  if (e.key.toLowerCase() === 'o') send('listen', {on: !S.listen.on});
});
$('#event').onchange = e => {
  if (e.target.value !== '+') return send('open', {id: e.target.value});
  const name = prompt(T('Nome do novo evento'), '');
  e.target.value = S.event.id;
  if (name?.trim()) send('new', {name, copy: true});
};
$('#swap').onclick = () => send('event', {lang: S.event.target});
for (const [id, k] of [['#from', 'lang'], ['#to', 'target']]) $(id).onchange = e => {
  const v = e.target.value; e.target.blur();
  if (v !== '+') return send('event', {[k]: v});
  paint(); tab('definicoes'); $('#packs')?.scrollIntoView();
};
$('#translate').onchange = e => send('event', {translate: e.target.checked});
function seg(id, key, def, fn) {
  const pick = v => { view.set(key, v); $$(id + ' button').forEach(b => b.setAttribute('aria-pressed', b.dataset.v === v)); fn(v); };
  $$(id + ' button').forEach(b => b.onclick = () => pick(b.dataset.v));
  pick(view.get(key, def));
}
seg('#view', 'ver', 'ambos', v => { $('#air iframe').src = '/legendas/' + v; });
seg('#back', 'fundo', 'escuro', v => { $('#air').className = 'monitor ' + v; $('#sample').className = 'monitor ' + v; });

function paint() {
  const live = S.state !== 'parado', E = S.engine;
  document.body.classList.toggle('live', live);
  tell('live', live ? 1 : 0);
  document.documentElement.style.setProperty('--key', S.machine.hdmi.key);
  const ev = $('#event');
  ev.replaceChildren(...S.events.map(x => el('option', {value: x.id, textContent: x.name})), el('option', {value: '+', textContent: T('Novo evento…')}));
  ev.value = S.event.id; ev.disabled = live;
  const go = $('#go');
  go.textContent = T({parado: 'Entrar ao vivo', 'ao vivo': 'Terminar', 'a terminar': 'A terminar…'}[S.state]);
  go.disabled = S.state === 'a terminar' || (!live && E.state !== 'ready');
  clock();
  $('#hide').setAttribute('aria-pressed', S.hidden);
  $('#hide').textContent = T(S.hidden ? 'Mostrar legendas' : 'Esconder legendas');
  $('#airnote').textContent = T(S.hidden ? 'Legendas escondidas' : live ? '' : 'Nada no ar');
  const E1 = S.event, langs = Object.fromEntries(S.langs.installed.map(c => [c, T(LANG[c])]));
  for (const [id, v] of [['#from', E1.lang], ['#to', E1.target]]) {
    const x = $(id);
    if (document.activeElement !== x) x.replaceChildren(...opts(langs, v), el('option', {value: '+', textContent: T('Mais línguas…')}));
  }
  $('.langs').classList.toggle('off', !E1.translate);
  $('#translate').checked = E1.translate;
  $('#listen').setAttribute('aria-pressed', S.listen.on); $('#listen').textContent = T(S.listen.on ? 'A ouvir' : 'Ouvir entrada');
  if (document.activeElement !== $('#volume')) $('#volume').value = S.machine.listen.volume;
  if (!S.listen.on && S.listen.msg && S.listen.msg !== earError) notice(S.listen.msg);
  const G = S.machine.audio.gain;
  if (document.activeElement !== $('#gain')) $('#gain').value = G;
  gainText(G);
  earError = S.listen.on ? '' : S.listen.msg;
  const a = S.machine.audio, n = $('#soundnote');
  const bad = S.source.msg || (S.source.silent ? T('Sem som há mais de 8 segundos') : '');
  n.className = bad ? 'bad' : '';
  n.textContent = bad || (a.kind === 'stream' ? T(a.url ? (S.source.ok ? 'Stream ligada' : live ? 'A ligar à stream…' : 'A stream liga quando entrares ao vivo') : 'Sem entrada de áudio')
    : a.device ? (S.source.ok ? a.device : T('A abrir {x}…', {x: a.device})) : T('Escolhe a entrada de áudio nas Definições'));
  if (S.warn) notice(S.warn, true);
  if (!rows.length) script();
  outputs(); settings(); styleForm(); terms(); version();
  if ($('#sobre').classList.contains('on')) about();
}
function clock() {
  if (!S) return;
  const E = S.engine, p = $('#engine');
  if (S.since) {
    const s = Math.max(0, Math.floor(Date.now() / 1000 - S.since)), z = x => String(x).padStart(2, '0');
    const engine = E.state !== 'ready' ? T('Motor a reiniciar') : lag == null ? T('Ao vivo') : T('Ao vivo, atraso {s} s', {s: num(lag)});
    p.replaceChildren(el('strong', {textContent: `${z(s / 3600 | 0)}:${z((s / 60 | 0) % 60)}:${z(s % 60)}`}), engine);
  } else p.textContent = E.state === 'ready' ? T('Pronto') + (E.gpu ? ', ' + E.gpu.replace('NVIDIA GeForce ', '') : '') : E.state === 'loading' ? T('Motor a carregar…') : E.state === 'error' ? T('O motor falhou: {x}', {x: E.text}) : '';
}
const num = (v, d = 1) => ui === 'pt' ? v.toFixed(d).replace('.', ',') : v.toFixed(d);
setInterval(clock, 500);
let lag = null, loud = 0, loudAt = 0;
const hold = [0, 0], LOW = -60, place = v => v < 0.001 ? 0 : Math.max(0, Math.min(1, 1 - 20 * Math.log10(v) / LOW));
$('.scale').append(...[-60, -48, -36, -24, -18, -12, -6, 0].map(d => el('span', {textContent: String(d).replace('-', '−'), style: `left:${100 * (1 - d / LOW)}%`})));
function meter(m) {
  lag = m.lag;
  $$('.vu').forEach((v, i) => {
    v.hidden = i >= m.lv.length;
    if (v.hidden) return;
    const [peak, rms] = m.lv[i];
    hold[i] = Math.max(place(peak), hold[i] - 0.015);
    v.children[0].style.clipPath = `inset(0 ${100 - place(Math.max(rms * 1.4, peak * 0.5)) * 100}% 0 0)`;
    v.children[1].style.left = `calc(${hold[i] * 100}% - ${hold[i] * 3}px)`;
  });
  const peak = Math.max(...m.lv.map(x => x[0])), now = performance.now();
  if (peak >= loud || now - loudAt > 1500) { loud = peak; loudAt = now; }
  const d = $('#db');
  d.textContent = loud < 0.001 ? '−∞ dB' : `${(20 * Math.log10(loud)).toFixed(0).replace('-', '−')} dB`;
  d.className = loud >= 0.99 ? 'hot' : '';
}
const gainText = v => { $('#gaindb').textContent = (v > 0 ? '+' : '') + num(+v).replace('-', '−') + ' dB'; };
let gainTimer;
const setGain = v => { gainText(v); clearTimeout(gainTimer); gainTimer = setTimeout(() => send('gain', {db: v}), 40); };
$('#gain').oninput = e => setGain(+e.target.value);
$('#gain').ondblclick = e => { e.target.value = 0; setGain(0); };

/* ---------- transcript beside the monitor ---------- */
const item = r => {
  const li = el('li', {id: 'r' + r.id}, el('time', {textContent: r.hora}), el('span', {textContent: r.text}));
  if (r.tr) li.append(el('span', {className: 'tr', textContent: r.tr}));
  return li;
};
const atEnd = fn => { const b = $('#script'), stick = b.scrollHeight - b.scrollTop - b.clientHeight < 60; fn(b); if (stick) b.scrollTop = b.scrollHeight; };
function script() {
  $('#script').replaceChildren(...(rows.length ? rows.map(item) : [el('li', {className: 'empty', textContent: T(S && busy() ? 'À espera de alguém falar.' : 'O que for dito aparece aqui, com a hora e a tradução. Fica tudo guardado em ficheiro.')})]));
  $('#script').scrollTop = 1e9;
}
function phrase(r) {
  atEnd(b => {
    b.querySelector('.empty')?.remove();
    const old = document.getElementById('r' + r.id);
    old ? old.replaceWith(item(r)) : b.append(item(r));
    while (b.children.length > 300) b.firstChild.remove();
  });
}
function nowRow(m) {
  atEnd(b => {
    b.querySelector('.empty')?.remove();
    let li = document.getElementById('r' + m.id);
    if (!li) b.append(li = el('li', {id: 'r' + m.id, className: 'now'}, el('time', {textContent: m.hora}), el('span')));
    li.children[1].textContent = m.text;
  });
}
const exports = id => KINDS.map(([k, t]) => el('a', {href: `/api/export/${encodeURIComponent(id)}/${k}`, textContent: T(t), onclick: e => { if (id === 'atual' && !rows.length) { e.preventDefault(); notice('Ainda não há nada para guardar.'); } }}));

/* ---------- outputs ---------- */
const opts = (o, v) => Object.entries(o).map(([k, t]) => el('option', {value: k, textContent: T(t), selected: k === v}));
function webUrls() {
  const w = S.machine.web, ips = w.ip === '0.0.0.0' ? lists.ips.filter(i => i !== '127.0.0.1') : [w.ip];
  return (ips.length ? ips : ['127.0.0.1']).map(ip => `http://${ip}:${w.port}/legendas/`);
}
function copy(text) { navigator.clipboard.writeText(text).then(() => notice(T('Endereço copiado: {x}', {x: text})), () => notice(text)); }
function outputs() {
  const M = S.machine;
  const card = (id, on, value, text, bad, extra) => {
    const a = $('#o-' + id), sel = a.querySelector('select'), p = a.querySelector('p');
    a.classList.toggle('on', on); a.querySelector('input').checked = on;
    if (document.activeElement !== sel) sel.replaceChildren(...opts(NAMES, value));
    p.className = bad ? 'bad' : ''; p.replaceChildren(text, ...(extra || []));
  };
  card('ndi', M.ndi.on, M.ndi.content, S.ndi.msg || (M.ndi.on ? T('A enviar como “{x}”', {x: M.ndi.name}) : T('Desligado')), S.ndi.msg);
  const c = view.get('copiar', 'original'), url = webUrls()[0] + c;
  card('web', M.web.on, c, S.web.msg || (M.web.on ? T(S.web.viewers === 1 ? '1 ligação' : '{n} ligações', {n: S.web.viewers}) : T('Desligada')), S.web.msg,
    M.web.on && !S.web.msg ? [' ', el('button', {textContent: T('Copiar'), title: T('Copiar o endereço para o vMix ou OBS'), onclick: () => copy(url)})] : null);
  const m = target();
  card('hdmi', hdmiOn, M.hdmi.content, !host ? T('Só na janela da app') : hdmiOn ? T('No ar: {x}', {x: label(m)}) : m ? T('Pronto: {x}', {x: label(m)}) : T('Sem segundo ecrã'));
  const v = S.voice, A = $('#o-voice'), P = A.querySelector('p'), vol = A.querySelector('[type=range]');
  A.classList.toggle('on', M.voice.on); A.querySelector('[type=checkbox]').checked = M.voice.on;
  if (document.activeElement !== vol) vol.value = M.voice.volume;
  P.className = v.msg ? 'bad' : '';
  P.textContent = v.msg || T(!v.ready ? 'Por descarregar' : !M.voice.on ? 'Desligada' : v.state === 'loading' ? 'A carregar…' : !S.event.translate ? 'Liga a tradução para a ouvires'
    : v.speaks.includes(S.event.target) ? 'A ler a tradução' : 'Ainda não há voz para esta língua.');
  $('#o-hdmi input').disabled = !host;
  carried();
}
function carried() {
  // Under the monitor, each version names the outputs that are showing it.
  const on = {original: [], traducao: [], ambos: []}, M = S.machine;
  if (M.ndi.on) on[M.ndi.content].push('NDI');
  if (hdmiOn) on[M.hdmi.content].push('HDMI');
  $$('#view button').forEach(b => { b.textContent = T(NAMES[b.dataset.v]) + (on[b.dataset.v].length ? ` (${on[b.dataset.v].join(', ')})` : ''); });
}
$('#o-voice [type=checkbox]').onchange = e => {
  if (S.voice.ready) return send('voice', {on: e.target.checked});
  e.target.checked = false; tab('definicoes'); $('#voicebox')?.scrollIntoView(); notice('Descarrega primeiro a voz em Definições, Voz.');
};
$('#o-voice [type=range]').oninput = e => { clearTimeout(volumeTimer); volumeTimer = setTimeout(() => send('voice', {volume: +e.target.value}), 60); };
$('#o-ndi input').onchange = e => send('ndi', {on: e.target.checked});
$('#o-ndi select').onchange = e => { send('ndi', {content: e.target.value}); e.target.blur(); };
$('#o-web input').onchange = e => send('web', {on: e.target.checked});
$('#o-web select').onchange = e => { view.set('copiar', e.target.value); e.target.blur(); outputs(); };
$('#o-hdmi input').onchange = e => hdmi(e.target.checked);
$('#o-hdmi select').onchange = e => { S.machine.hdmi.content = e.target.value; send('hdmi', {content: e.target.value}); e.target.blur(); if (hdmiOn) hdmi(true); };

/* ---------- look ---------- */
const RANGES = {size: ['Tamanho', 20, 200], spacing: ['Entre linhas', 90, 180], width: ['Largura', 30, 100], margin: ['Margem', 0, 500], outline: ['Espessura', 0, 20],
  shadowOpacity: ['Opacidade', 0, 100], shadowBlur: ['Desfoque', 0, 40], shadowX: ['Horizontal', -40, 40], shadowY: ['Vertical', -40, 40], boxOpacity: ['Opacidade', 0, 100], boxPad: ['Folga', 0, 80]};
let styleKey = '', throttle = {};
const setStyle = (k, v) => {
  S.event.style[k] = v;
  clearTimeout(throttle[k]); throttle[k] = setTimeout(() => send('style', {style: {[k]: v}}), 60);
};
function styleForm(force) {
  if (!S) return;
  const s = S.event.style, key = [S.event.id, s.font, s.shadow, s.box].join('|');
  if (!force && (key === styleKey || $('#style').contains(document.activeElement) && key.split('|')[0] === styleKey.split('|')[0] && key === styleKey)) return;
  styleKey = key;
  const range = k => { const [t, a, b] = RANGES[k], o = el('output', {textContent: s[k]}); return el('div', {className: 'f'}, el('label', {textContent: T(t)}), el('input', {type: 'range', min: a, max: b, value: s[k], 'aria-label': t, oninput: e => { o.textContent = e.target.value; setStyle(k, +e.target.value); }}), o); };
  const color = (k, t) => el('div', {className: 'f'}, el('label', {textContent: T(t)}), el('input', {type: 'color', value: s[k], 'aria-label': t, oninput: e => setStyle(k, e.target.value)}));
  const pick = (k, t, o) => el('div', {className: 'f'}, el('label', {textContent: T(t)}), el('select', {className: 'wide', 'aria-label': t, onchange: e => setStyle(k, k === 'lines' ? +e.target.value : e.target.value)}, ...opts(o, String(s[k]))));
  const onoff = (k, t) => el('label', {className: 'switch'}, el('input', {type: 'checkbox', checked: s[k], onchange: e => setStyle(k, e.target.checked)}), el('span', {textContent: T(t)}));
  const set = (t, ...k) => el('fieldset', {}, el('legend', {textContent: T(t)}), ...k);
  const same = a => Object.fromEntries(a.map(x => [x, x]));
  $('#style').replaceChildren(
    set('Letra', pick('font', 'Tipo de letra', same(Object.keys(lists.fonts).length ? Object.keys(lists.fonts) : [s.font])), pick('variant', 'Peso', same(lists.fonts[s.font] || [s.variant])), range('size'), range('spacing'), color('color', 'Original'), color('color2', 'Tradução')),
    set('Posição', pick('lines', 'Linhas', {1: '1 linha', 2: '2 linhas'}), pick('place', 'Onde', {baixo: 'Em baixo', cima: 'Em cima'}), pick('align', 'Alinhar', {esquerda: 'À esquerda', centro: 'Ao centro', direita: 'À direita'}), range('margin'), range('width')),
    set('Contorno', range('outline'), color('outlineColor', 'Cor')),
    set('Sombra', onoff('shadow', 'Com sombra'), ...(s.shadow ? [color('shadowColor', 'Cor'), range('shadowOpacity'), range('shadowBlur'), range('shadowX'), range('shadowY')] : [])),
    set('Caixa de fundo', onoff('box', 'Com caixa'), ...(s.box ? [color('boxColor', 'Cor'), range('boxOpacity'), range('boxPad')] : [])),
    el('p', {className: 'hint', textContent: T('No HDMI com chroma usa contorno sólido, sem sombra e com a caixa a 100%: transparências deixam restos da cor.')}));
}
$('#style').onsubmit = e => e.preventDefault();

/* ---------- terms ---------- */
let termsKey = '';
function terms() {
  const key = S.event.id + JSON.stringify(S.event.terms);
  if (key === termsKey || $('#terms').contains(document.activeElement)) return;
  termsKey = key;
  $('#terms').replaceChildren(...S.event.terms.map(t => term(...t)));
  if (!S.event.terms.length) $('#terms').append(term('', ''));
}
const saveTerms = () => send('event', {terms: $$('#terms tr').map(r => [...r.querySelectorAll('input')].map(i => i.value))});
function term(a, b) {
  const tr = el('tr', {}, ...[[a, 'daniel nunez'], [b, 'Daniel Nunes']].map(([v, p], i) => el('td', {}, el('input', {type: 'text', value: v, placeholder: p, 'aria-label': T(i ? 'Escrever' : 'Quando ouvir'), onchange: saveTerms}))));
  tr.append(el('td', {}, el('button', {textContent: T('Apagar'), onclick: () => { tr.remove(); saveTerms(); }})));
  return tr;
}
$('#addterm').onclick = () => { const r = term('', ''); $('#terms').append(r); r.querySelector('input').focus(); };

/* ---------- transcripts ---------- */
async function sessions() {
  const all = await (await fetch('/api/sessions')).json(), ul = $('#sessions');
  const when = s => new Date(s).toLocaleString(ui === 'pt' ? 'pt-PT' : 'en-GB', {day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit'});
  ul.replaceChildren(...all.map(s => el('li', {}, el('button', {onclick: e => {
    ul.querySelector('[aria-current]')?.removeAttribute('aria-current'); e.currentTarget.setAttribute('aria-current', 'true'); read(s.id);
  }}, s.event, el('span', {textContent: `${when(s.start)}, ${Math.max(1, Math.round(s.seconds / 60))} min, ${T(s.phrases === 1 ? '1 frase' : '{n} frases', {n: s.phrases})}`})))));
  if (all.length) ul.querySelector('button').click();
  else { ul.replaceChildren(el('li', {className: 'hint', textContent: T('Cada direto fica aqui guardado, com a hora, o original e a tradução.')})); $('#reader').replaceChildren(); }
}
async function read(id) {
  const d = await (await fetch('/api/sessions/' + encodeURIComponent(id))).json();
  $('#reader').replaceChildren(el('div', {className: 'export'}, el('span', {textContent: T('Guardar')}), ...exports(id)),
    d.rows.length ? el('ol', {}, ...d.rows.map(r => { const li = item(r); li.removeAttribute('id'); return li; })) : el('p', {className: 'hint', textContent: T('Ninguém falou neste direto.')}));
}

/* ---------- settings ---------- */
let settingsKey = '';
function settings(force) {
  if (!S || !$('#definicoes').classList.contains('on')) return;
  const box = $('#settings'), key = JSON.stringify([S.machine, S.event.id, S.event.mode, S.event.clearAfter, S.event.name, S.state, S.source, S.web.msg, S.events.length, S.engine.state, S.langs, S.voice.ready, S.pack.state, S.pack.id]);
  if (!force && (key === settingsKey || box.contains(document.activeElement) && document.activeElement.type === 'text')) return;
  settingsKey = key;
  const live = busy(), a = S.machine.audio, M = S.machine, top = box.scrollTop;
  const row = (t, ...k) => el('div', {className: 'row'}, el('label', {textContent: T(t)}), el('div', {}, ...k));
  const sel = (o, v, fn, off) => el('select', {disabled: !!off, onchange: e => { const x = e.target.value; e.target.blur(); fn(x); }}, ...opts(o, v));
  const text = (v, fn, off, cls = '') => el('input', {type: 'text', value: v, disabled: !!off, className: cls, onchange: e => { const x = e.target.value; e.target.blur(); fn(x); }});
  const dev = lists.devices.find(d => d.name === a.device);
  const names = Object.fromEntries([['', 'Escolher…'], ...lists.devices.map(d => [d.name, d.name + (d.dante && !/dante/i.test(d.name) ? ' (Dante)' : '')])]);
  if (a.device && !dev) names[a.device] = a.device + T(' (desligada)');
  const chans = dev ? Object.fromEntries([...Array(Math.min(dev.channels, 64)).keys()].map(i => [String(i), T('Canal {n}', {n: i + 1})])) : {};
  if (dev?.channels > 1) chans[dev.channels === 2 ? '0,1' : [...Array(dev.channels).keys()].join()] = 'Todos misturados';
  const mon = target();
  box.replaceChildren(el('h1', {textContent: T('Definições')}),
    el('section', {}, el('h2', {textContent: T('Idioma da app')}), row('Idioma', sel({pt: 'Português', en: 'English'}, ui, v => send('ui', {lang: v})))),
    el('section', {}, el('h2', {textContent: T('Entrada de áudio')}),
      live ? el('p', {className: 'locked', textContent: T('Bloqueada enquanto estás ao vivo. Termina o direto para mudar de placa ou de stream.')}) : null,
      row('Origem', sel({device: 'Placa de som ou Dante', stream: 'Stream'}, a.kind, v => send('audio', {kind: v}), live)),
      ...(a.kind === 'device' ? [
        row('Placa', sel(names, a.device, v => send('audio', {device: v}), live), el('button', {textContent: T('Procurar de novo'), disabled: live, onclick: () => loadLists(true)})),
        dev ? row('Canal', sel(chans, a.channels.join(), v => send('audio', {channels: v.split(',').map(Number)}), live)) : null,
      ] : [
        row('Endereço', text(a.url, v => send('audio', {url: v}), live), el('button', {textContent: T(S.source.testing ? 'Parar teste' : 'Testar ligação'), disabled: live || !a.url, onclick: () => send('audio', {test: !S.source.testing})})),
        el('p', {className: 'hint', textContent: T('Aceita srt://, rtmp://, rtsp://, udp:// e https://, incluindo páginas como o YouTube. Só é usado o som.')}),
      ]),
      S.source.msg ? el('p', {className: 'locked', textContent: S.source.msg}) : S.source.ok ? el('p', {className: 'hint', textContent: T('Ligada e a receber som.')}) : null),
    el('section', {}, el('h2', {textContent: T('Escuta')}),
      row('Ouvir em', sel(Object.fromEntries([['', 'Saída predefinida do Windows'], ...lists.outputs.map(d => [d.name, d.name])]), M.listen.device, v => send('listen', {device: v}))),
      el('p', {className: 'hint', textContent: T('Toca o som tal como o motor o recebe, só para ti. Usa auscultadores: em colunas, um microfone aberto pode apitar. Podes ligar e mudar isto ao vivo.')})),
    el('section', {}, el('h2', {textContent: T('Legendas')}),
      row('Atraso', sel({rapido: 'Rápido, cerca de 1 segundo', fiavel: 'Mais fiável, cerca de 1,5 segundos'}, S.event.mode, v => send('event', {mode: v}), live)),
      row('Limpar depois de', sel({3: '3 s de silêncio', 6: '6 s de silêncio', 10: '10 s de silêncio', 20: '20 s de silêncio', 0: 'Nunca'}, String(S.event.clearAfter), v => send('event', {clearAfter: +v})))),
    el('section', {id: 'packs'}, el('h2', {textContent: T('Línguas de tradução')}),
      el('p', {className: 'hint', textContent: T('Português e inglês já vêm incluídos. Cada língua que juntares serve para ouvir e para traduzir. Entre duas línguas sem inglês, a tradução passa pelo inglês.')}),
      el('div', {className: 'packs'}, ...S.langs.all.filter(c => c !== 'pt' && c !== 'en').map(c => packRow(c, LANG[c], SIZES[c], S.langs.installed.includes(c)))), ...packBox(c => c !== 'voz')),
    el('section', {id: 'voicebox'}, el('h2', {textContent: T('Voz')}),
      el('p', {className: 'hint', textContent: T('Uma voz artificial lê cada tradução numa saída de som à escolha. Lê português, inglês, francês e alemão. Usa uma saída que os microfones não apanhem, ou a app volta a traduzir a própria voz.')}),
      el('div', {className: 'packs'}, packRow('voz', 'Voz artificial', SIZES.voz, S.voice.ready)), ...packBox(c => c === 'voz'),
      row('Voz', sel({'pt-homem': 'Homem', 'en-mulher': 'Mulher'}, M.voice.name, v => send('voice', {name: v}), !S.voice.ready)),
      row('Sair em', sel(Object.fromEntries([['', 'Saída predefinida do Windows'], ...lists.outputs.map(d => [d.name, d.name])]), M.voice.device, v => send('voice', {device: v})))),
    el('section', {}, el('h2', {textContent: T('NDI')}), row('Nome na rede', text(M.ndi.name, v => send('ndi', {name: v}))), el('p', {className: 'hint', textContent: T('1920 × 1080, 25 imagens por segundo, com transparência.')})),
    el('section', {}, el('h2', {textContent: T('Página web')}),
      row('Placa de rede', sel(Object.fromEntries([['0.0.0.0', 'Todas'], ...lists.ips.map(i => [i, i === '127.0.0.1' ? 'Só neste computador' : i])]), M.web.ip, v => send('web', {ip: v}))),
      row('Porta', text(M.web.port, v => /^\d+$/.test(v) ? send('web', {port: +v}) : notice('A porta é um número.'), false, 's')),
      S.web.msg ? el('p', {className: 'locked', textContent: S.web.msg}) : null,
      ...Object.keys(NAMES).map(k => row(NAMES[k], ...webUrls().map(u => el('code', {textContent: u + k})))),
      el('p', {className: 'hint', textContent: T('No vMix: Add Input, Web Browser, cola o endereço e usa 1920 × 1080. Quem estiver na mesma rede consegue abrir esta página. Se o Windows perguntar, permite o acesso à rede.')})),
    el('section', {}, el('h2', {textContent: T('HDMI')}),
      row('Ecrã', monitors.length ? sel(Object.fromEntries(monitors.map(m => [m.id, label(m) + (m.primary ? T(' (principal)') : '')])), mon?.id || '', v => { S.machine.hdmi.monitor = v; send('hdmi', {monitor: v}); if (hdmiOn) hdmi(true); }) : el('span', {textContent: T('Nenhum ecrã extra ligado')})),
      row('Cor de fundo', el('input', {type: 'color', value: M.hdmi.key, 'aria-label': T('Cor de fundo'), onchange: e => { const v = e.target.value; S.machine.hdmi.key = v; send('hdmi', {key: v}); if (hdmiOn) hdmi(true); }}),
        ...[['#00B140', 'Verde'], ['#0047BB', 'Azul'], ['#000000', 'Preto']].map(([c, t]) => el('button', {textContent: T(t), onclick: () => { S.machine.hdmi.key = c; send('hdmi', {key: c}); if (hdmiOn) hdmi(true); }}))),
      el('p', {className: 'hint', textContent: T('Para sair do ecrã inteiro também podes carregar em Esc nesse ecrã.')})),
    el('section', {}, el('h2', {textContent: T('Evento')}), row('Nome', text(S.event.name, v => send('event', {name: v}))),
      row('', el('button', {textContent: T('Apagar este evento'), disabled: live || S.events.length < 2, onclick: () => confirm(T('Apagar “{x}” e o seu aspeto e termos? As transcrições ficam.', {x: S.event.name})) && send('delete')}))),
    el('section', {}, el('h2', {textContent: T('Espaço e versão')}), row('Motores e modelos', el('span', {id: 'disk', textContent: diskText})),
      el('p', {className: 'hint', textContent: T('Ao desinstalar, tudo isto é apagado. Ficam só as tuas transcrições e definições.')}),
      row('Transcrições', el('button', {textContent: T('Abrir pasta'), disabled: !host, onclick: () => tell('folder')}))));
  box.scrollTop = top; packLog();
}
const SIZES = {es: 470, fr: 465, it: 470, ro: 470, de: 600, nl: 635, sv: 590, uk: 610, ru: 615, pl: 1250, voz: 700};
const packBusy = () => /^a /.test(S.pack.state);
function packRow(id, name, size, has) {
  const mine = S.pack.id === id && packBusy(), off = busy() || packBusy();
  return el('div', {}, el('span', {className: has ? 'has' : '', textContent: T(name)}), el('small', {textContent: T(has ? 'Pronta a usar' : mine ? 'A descarregar…' : 'Cerca de {n} MB', {n: size})}),
    mine ? el('button', {textContent: T('Cancelar'), onclick: () => send('pack', {do: 'cancel', id})})
      : has ? el('button', {textContent: T('Apagar'), disabled: off, onclick: () => confirm(T('Apagar “{x}”? Podes voltar a descarregar quando quiseres.', {x: T(name)})) && send('pack', {do: 'remove', id})})
        : el('button', {textContent: T('Descarregar'), disabled: off, onclick: () => send('pack', {do: 'install', id})}));
}
const packBox = mine => S.pack.id && mine(S.pack.id) ? [el('progress', {id: 'packbar', max: 100, hidden: !packBusy()}), el('pre', {id: 'packlog', className: 'log', 'aria-label': T('Registo da transferência')})] : [];
function packLog() {
  const pre = $('#packlog'), bar = $('#packbar');
  if (!pre) return;
  const end = {pronta: 'Pronto.', apagada: 'Apagada.', cancelada: 'Cancelada.', falhou: 'Falhou. Verifica a internet e o espaço no disco e tenta de novo.'}[S.pack.state];
  const stick = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 40;
  pre.textContent = [...S.pack.log, ...(end ? [T(end)] : [])].join('\n');
  if (stick) pre.scrollTop = 1e9;
  if (S.pack.pct == null) bar.removeAttribute('value'); else bar.value = S.pack.pct;
}

/* ---------- about and updates ---------- */
function version() {
  const u = S.update, b = $('#newversion');
  b.hidden = busy() || !['nova', 'a descarregar', 'pronta'].includes(u.state);
  b.textContent = u.state === 'a descarregar' ? T('A descarregar… {n}%', {n: u.pct}) : T('Atualizar para a {v}', {v: u.latest});
  b.disabled = u.state === 'a descarregar';
  if (u.state === 'pronta' && version.asked && host) { version.asked = false; tell('update', u.path); }
  const line = $('#verline');
  if (line) line.textContent = {nova: T('Há uma versão nova: {v}.', {v: u.latest}), atual: T('Tens a versão mais recente.'), 'a descarregar': T('A descarregar… {n}%', {n: u.pct}), pronta: T('A instalar…'), 'sem ligação': T('Sem ligação ao GitHub. Tenta mais tarde.')}[u.state] || T('A procurar…');
  if (u.text) { notice(u.text); u.text = ''; }
}
function update() {
  if (!host) return notice('Só na janela da app');
  version.asked = true;
  S.update.state === 'pronta' ? version() : send('update');
}
$('#newversion').onclick = update;
const SHOWKIT = 'https://github.com/NunesDanielPT/launcher-catalog/releases/latest/download/ShowKit-Setup.exe';
const link = (text, url) => el('button', {textContent: T(text), onclick: () => host ? tell('open', url) : window.open(url)});
const STEPS = [
  ['Escolhe a entrada', 'Em Definições, escolhe a placa de som, o Dante ou cola o endereço de uma stream.'],
  ['Acerta o volume', 'No Direto, pede a alguém que fale ao microfone e ajusta o volume de entrada. Os VUs devem andar no amarelo nas partes mais altas, sem chegar ao vermelho. Com “Ouvir entrada” confirmas o som.'],
  ['Escolhe as línguas', 'Por cima da transcrição, escolhe a língua falada e a da tradução. As setas trocam uma pela outra, mesmo ao vivo.'],
  ['Prepara o aspeto e os nomes', 'Em Aspeto escolhes letra, cores e posição. Em Termos juntas os nomes dos oradores, para saírem bem escritos.'],
  ['Liga as saídas', 'NDI para o vMix ou a mesa, página web para um Web Browser, HDMI com cor de chroma, e Voz para ouvir a tradução. As saídas de imagem mostram o original, a tradução ou ambos.'],
  ['Entra ao vivo', 'A barra fica vermelha e a entrada de áudio bloqueada. Usa “Esconder legendas” (E) e “Limpar” (L) quando precisares.'],
  ['Guarda a transcrição', 'No fim, em Transcrições, guarda em TXT, Excel ou SRT.'],
];
let aboutKey = '';
function about() {
  if (!S) return;
  const key = JSON.stringify([S.version, S.update.state, S.update.latest]);
  if (key === aboutKey) return;
  aboutKey = key;
  const mark = $('header .mark').cloneNode(true), part = (t, ...k) => el('section', {}, el('h2', {textContent: T(t)}), ...k), p = t => el('p', {textContent: T(t)});
  $('#about').replaceChildren(
    el('div', {className: 'who'}, mark, el('div', {}, el('h1', {textContent: 'CAPSHOW'}), p('Legendas e tradução ao vivo para eventos. Criado por Daniel Nunes.'))),
    part('O que faz', p('O CAPSHOW ouve o que se diz em palco, escreve-o em legendas e traduz para outra língua, em texto e em voz. Tudo corre na placa gráfica deste computador: depois de preparado, funciona sem internet e o som do evento não sai daqui.'),
      p('É feito por inteligência artificial e comete erros, sobretudo com nomes, várias pessoas a falar ao mesmo tempo ou som fraco. Faz sempre um ensaio antes do evento.')),
    part('Como usar', el('ol', {className: 'steps'}, ...STEPS.map(([a, b]) => el('li', {}, el('div', {}, el('b', {textContent: T(a)}), T(b)))))),
    part('Versão e atualizações', el('dl', {}, el('dt', {textContent: T('Versão')}), el('dd', {textContent: S.version || '–'}), el('dt', {textContent: T('Estado')}), el('dd', {id: 'verline'}), el('dt', {textContent: T('Autor')}), el('dd', {textContent: 'Daniel Nunes'})),
      el('div', {className: 'export', style: 'border:0;padding:14px 0 0'}, S.update.state === 'nova' ? el('button', {className: 'main', textContent: T('Atualizar agora'), disabled: busy(), onclick: update}) : el('button', {textContent: T('Procurar atualizações'), onclick: () => send('update', {check: true})}),
        link('O que mudou', 'https://github.com/NunesDanielPT/Capshow/releases'), link('Daniel Nunes no GitHub', 'https://github.com/NunesDanielPT'))),
    el('section', {className: 'promo'}, el('h2', {textContent: T('Melhor ainda com o ShowKit'), style: 'margin:0'}), p('O ShowKit é o launcher gratuito das apps do Daniel Nunes para espetáculos e eventos. Instala e atualiza o CAPSHOW e as outras apps num só sítio: alinhamentos, vídeo, áudio, grafismo e mais.'),
      el('button', {className: 'main', textContent: T('Descarregar o ShowKit'), onclick: () => host ? tell('open', SHOWKIT) : window.open(SHOWKIT)})),
    part('Créditos', p('Transcrição: NVIDIA Nemotron 3.5 ASR. Tradução: OPUS-MT, Universidade de Helsínquia (CC BY 4.0 e Apache 2.0). Voz: Sopro V2, Samuel Vitorino (Apache 2.0), com vozes de referência sintéticas feitas a partir de gravações em domínio público (LJ Speech) e CC0 (Open Home Foundation). Letra: Atkinson Hyperlegible Next, Braille Institute (OFL). NDI® é uma marca registada da Vizrt NDI AB.')));
  version();
}
let diskText = '…';
async function disk() {
  const b = (await (await fetch('/api/disk')).json()).bytes;
  diskText = num(b / 1e9) + ' GB'; const d = $('#disk'); if (d) d.textContent = diskText;
}
window.addEventListener('beforeunload', () => tell('live', 0));
/* Static page text: translated once, by the Portuguese it already holds. */
function page() {
  document.documentElement.lang = ui;
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) { const n = walk.currentNode, t = n.data.trim(); if (t) n.data = n.data.replace(t, T(t)); }
  for (const a of ['title', 'aria-label']) $$(`[${a}]`).forEach(e => e.setAttribute(a, T(e.getAttribute(a))));
}
(async () => {
  table = await (await fetch('/ui/en.json')).json();
  ui = (await (await fetch('/api/ui')).json()).ui || (navigator.language.startsWith('pt') ? 'pt' : 'en');
  page(); $('#exportnow').append(...exports('atual'));
  tab('direto'); tell('monitors'); connect();
})();
