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
  strips = null; desk(); strips = null; desk(); settings(true); styleForm(true);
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
  if (name === 'som') desk();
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
$$('#earsrc button').forEach(b => b.onclick = () => send('listen', {src: b.dataset.v}));
$('#todesk').onclick = () => tab('som');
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
  paint(); category('linguas');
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
  $('#listen').setAttribute('aria-pressed', S.listen.on); $('#listen').textContent = T(S.listen.on ? 'A ouvir' : 'Ouvir');
  if (document.activeElement !== $('#volume')) $('#volume').value = S.machine.listen.volume;
  if (!S.listen.on && S.listen.msg && S.listen.msg !== earError) notice(S.listen.msg);
  $$('#earsrc button').forEach(b => b.setAttribute('aria-pressed', b.dataset.v === S.machine.listen.src));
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
  outputs(); desk(); settings(); styleForm(); terms(); version();
  if ($('#sobre').classList.contains('on')) about();
}
function clock() {
  if (!S) return;
  const E = S.engine, p = $('#engine');
  if (S.since) {
    const s = Math.max(0, Math.floor(Date.now() / 1000 - S.since)), z = x => String(x).padStart(2, '0');
    const engine = E.state !== 'ready' ? T('Motor a reiniciar') : lag == null ? T('Ao vivo') : T('Ao vivo, atraso {s} s', {s: num(lag)});
    p.replaceChildren(el('strong', {textContent: `${z(s / 3600 | 0)}:${z((s / 60 | 0) % 60)}:${z(s % 60)}`}), engine);
  } else p.textContent = E.state === 'ready' ? T('Pronto') + (E.gpu ? ', ' + T(E.gpu.replace(/^(NVIDIA GeForce |AMD |Intel\(R\) )/, '')) : '') : E.state === 'loading' ? T('Motor a carregar…') : E.state === 'error' ? T('O motor falhou: {x}', {x: E.text}) : '';
}
const num = (v, d = 1) => ui === 'pt' ? v.toFixed(d).replace('.', ',') : v.toFixed(d);
setInterval(clock, 500);
let lag = null, loud = 0, loudAt = 0;
const LOW = -60, place = v => v < 0.001 ? 0 : Math.max(0, Math.min(1, 1 - 20 * Math.log10(v) / LOW));
const bars = {};  // key -> [[level, hold], [level, hold]]
const fillVu = v => v.append(...[0, 1].map(() => el('div', {}, el('i'), el('b'))));
$$('.vu').forEach(fillVu);
const vu = (key, flat) => { const v = el('div', {className: 'vu' + (flat ? ' flat' : ''), 'data-vu': key}); fillVu(v); return v; };
$('.scale').append(...[-60, -48, -36, -24, -18, -12, -6, 0].map(d => el('span', {textContent: String(d).replace('-', '−'), style: `bottom:${100 * (1 - d / LOW)}%`})));
function meter(m) {
  lag = m.lag;
  for (const k of ['input', 'voice', 'master', 'card', 'ndi', 'hdmi', 'deck', 'web', 'room']) {
    const lv = m.lv[k] || [0, 0], now = bars[k] ||= [[0, 0], [0, 0]];
    // Quick up, slow down, like a real meter.
    now.forEach((c, i) => { const x = place(lv[i]); c[0] = Math.max(x, c[0] - 0.03); c[1] = Math.max(x, c[1] - 0.008); });
  }
  $$('[data-vu]').forEach(v => {
    const flat = v.classList.contains('flat');
    if (v.offsetParent) bars[v.dataset.vu].forEach(([level, hold], i) => {
      const [fill, peak] = v.children[i].children, gap = `${100 - level * 100}%`;
      fill.style.clipPath = flat ? `inset(0 ${gap} 0 0)` : `inset(${gap} 0 0 0)`;
      peak.style.bottom = `calc(${hold * 100}% - ${hold * 3}px)`;
    });
  });
  const peak = Math.max(...(m.lv.input || [0])), now = performance.now();
  if (peak >= loud || now - loudAt > 1500) { loud = peak; loudAt = now; }
  const d = $('#db');
  d.textContent = loud < 0.001 ? '−∞' : (20 * Math.log10(loud)).toFixed(0).replace('-', '−');
  d.className = loud >= 0.99 ? 'hot' : '';
}
const dbText = v => v <= -60 ? '−∞' : (v > 0 ? '+' : '') + num(+v).replace('-', '−') + ' dB';
const gainText = v => $$('#gaindb, .trim output').forEach(o => { o.textContent = dbText(v); });
let gainTimer;
const setGain = v => { gainText(v); S.machine.audio.gain = v; clearTimeout(gainTimer); gainTimer = setTimeout(() => send('gain', {db: v}), 40); };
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
  const D = S.deck, outs = D.cards.filter(x => x.out);
  card('deck', M.deck.on, M.deck.content, D.msg || (M.deck.on ? T('No ar: {x}', {x: T(WAYS[M.deck.way]) + ', ' + D.modes[M.deck.mode]}) : !D.driver ? T('Sem placa') : !outs.length ? T('Sem placa') : T('Pronto: {x}', {x: T(WAYS[M.deck.way])})), D.msg,
    D.msg || !M.deck.on ? [' ', el('button', {textContent: T('Configurar'), onclick: () => { category('saidas'); $('#blackmagic')?.scrollIntoView(); }})] : null);
  const R = S.room, B = $('#o-room'), ok = R.state === 'ligada';
  B.classList.toggle('on', M.room.on); B.querySelector('input').checked = M.room.on;
  B.querySelector('p').className = R.msg ? 'bad' : '';
  B.querySelector('p').textContent = R.msg || (!M.room.url ? T('Por configurar') : !M.room.on ? T('Desligada') : !ok ? T('A ligar…') : [R.name || T('Ligada'), R.people != null ? T('{n} pessoas', {n: R.people}) : ''].filter(Boolean).join(', '));
  const v = S.voice, A = $('#o-voice'), P = A.querySelector('p'), X = M.mix;
  A.classList.toggle('on', M.voice.on); A.querySelector('input').checked = M.voice.on;
  const goes = OUTS.filter(([k]) => X[k].on && X[k].src !== 'input' && (k !== 'ndi' || M.ndi.on) && (k !== 'web' || M.web.on) && (k !== 'hdmi' || X.hdmi.device) && (k !== 'deck' || M.deck.on) && (k !== 'room' || M.room.on)).map(([, t]) => T(t));
  P.className = v.msg || v.ready && M.voice.on && !goes.length ? 'bad' : '';
  P.textContent = v.msg || (!v.ready ? T('Por descarregar') : !M.voice.on ? T('Desligada') : v.state === 'loading' ? T('A carregar…') : !S.event.translate ? T('Liga a tradução para a ouvires')
    : !v.speaks.includes(S.event.target) ? T('Ainda não há voz para esta língua.') : goes.length ? T('Sai em: {x}', {x: goes.join(', ')}) : T('Não sai em lado nenhum. Escolhe na Mesa.'));
  $('#o-hdmi input').disabled = !host;
  carried();
}
function carried() {
  // Under the monitor, each version names the outputs that are showing it.
  const on = {original: [], traducao: [], ambos: []}, M = S.machine;
  if (M.ndi.on) on[M.ndi.content].push('NDI');
  if (hdmiOn) on[M.hdmi.content].push('HDMI');
  if (M.deck.on) on[M.deck.content].push('SDI');
  $$('#view button').forEach(b => { const o = on[b.dataset.v].join(', '); b.title = o; b.replaceChildren(T(NAMES[b.dataset.v]), ...(o ? [el('small', {textContent: ` (${o})`})] : [])); });
}
$('#o-voice input').onchange = e => {
  if (S.voice.ready) return send('voice', {on: e.target.checked});
  e.target.checked = false; category('voz'); notice('Descarrega primeiro a voz em Definições, Voz.');
};
$('#o-ndi input').onchange = e => send('ndi', {on: e.target.checked});
$('#o-ndi select').onchange = e => { send('ndi', {content: e.target.value}); e.target.blur(); };
$('#o-room input').onchange = e => {
  if (S.machine.room.url) return send('room', {on: e.target.checked});
  e.target.checked = false; toRoom(); notice('Escreve primeiro o endereço da sala.');
};
const toRoom = () => { category('saidas'); $('#plataforma')?.scrollIntoView(); };
$('#toroom').onclick = toRoom;
const WAYS = {two: 'Key e fill', external: 'Key e fill', chroma: 'Chroma', internal: 'Sobre o vídeo'};
$('#o-deck input').onchange = e => send('deck', {on: e.target.checked});
$('#o-deck select').onchange = e => { send('deck', {content: e.target.value}); e.target.blur(); };
$('#o-web input').onchange = e => send('web', {on: e.target.checked});

/* ---------- sound desk ---------- */
const OUTS = [['card', 'Placa de som'], ['ndi', 'NDI'], ['hdmi', 'HDMI'], ['deck', 'Blackmagic'], ['web', 'Página web'], ['room', 'Plataforma']];
const FROM = {master: 'Master', input: 'Entrada', voice: 'Tradutor'};
const held = new Set(), later = {};
const soon = (key, fn) => { clearTimeout(later[key]); later[key] = setTimeout(fn, 40); };
let strips = null;
function strip(cls, title, {value, set, min = -60, max = 10, step = 0.5, text = dbText, key}) {
  const input = el('input', {type: 'range', min, max, step, 'aria-label': T(title), title: T('Duplo clique para voltar a 0 dB')}), val = el('output', {className: 'val'});
  const put = v => { val.textContent = text(v); soon(cls, () => set(v)); };
  input.oninput = () => put(+input.value);
  input.onpointerdown = () => held.add(cls); input.onpointerup = input.onpointercancel = input.onblur = () => held.delete(cls);
  if (min < 0) input.ondblclick = () => { input.value = 0; put(0); };
  const top = el('div', {className: 'top'}), foot = el('div', {className: 'foot'});
  const root = el('div', {className: 'strip s-' + cls}, el('h3', {textContent: T(title)}), top, el('div', {className: 'fader'}, input, vu(key)), val, foot);
  return {root, top, foot, paint() { if (!held.has(cls)) { input.value = value(); val.textContent = text(value()); } }};
}
const pressed = (b, on) => b.setAttribute('aria-pressed', !!on);
const refill = (x, o, v) => { if (document.activeElement !== x) x.replaceChildren(...opts(o, v)); };
function desk() {
  if (!S || !$('#som').classList.contains('on')) return;
  const M = S.machine, X = () => S.machine.mix, mix = (ch, m) => send('mix', {ch, ...m});
  if (!strips) {
    const all = [], group = {a: [], b: []};
    for (const [k, t] of [['input', 'Entrada'], ['voice', 'Tradutor'], ['master', 'Master']]) {
      const x = strip(k, t, {key: k, value: () => X()[k].db, set: db => mix(k, {db})});
      const cut = el('button', {className: 'cut', textContent: T('Silenciar'), onclick: () => mix(k, {mute: !X()[k].mute})}), note = el('p');
      x.foot.append(cut, note);
      let extra = () => {};
      if (k === 'input') {
        const trim = el('input', {type: 'range', min: -30, max: 30, step: 0.5, 'aria-label': T('Volume de entrada'), oninput: e => setGain(+e.target.value), ondblclick: e => { e.target.value = 0; setGain(0); }});
        x.top.append(el('div', {className: 'knob trim'}, el('span', {textContent: T('Ganho')}), el('output'), trim));
        extra = () => { if (document.activeElement !== trim) trim.value = S.machine.audio.gain; gainText(S.machine.audio.gain); note.textContent = T('O ganho também conta para as legendas. O fader não.'); };
      }
      if (k === 'voice') {
        const on = el('button', {className: 'on', onclick: () => S.voice.ready ? send('voice', {on: !S.machine.voice.on}) : category('voz')});
        x.top.append(on);
        extra = () => { pressed(on, S.machine.voice.on); on.textContent = T(!S.voice.ready ? 'Descarregar' : S.machine.voice.on ? 'Voz ligada' : 'Ligar a voz'); note.className = S.voice.msg ? 'bad' : ''; note.textContent = S.voice.msg || ''; };
      }
      if (k === 'master') extra = () => { note.textContent = T('Entrada e tradutor juntos.'); };
      all.push(() => { x.paint(); pressed(cut, X()[k].mute); cut.textContent = T(X()[k].mute ? 'Silenciado' : 'Silenciar'); x.root.classList.toggle('off', X()[k].mute); extra(); });
      group.a.push(x.root);
    }
    for (const [k, t] of OUTS) {
      const x = strip(k, t, {key: k, value: () => X()[k].db, set: db => mix(k, {db})});
      const on = el('button', {className: 'on', onclick: () => mix(k, {on: !X()[k].on})}), src = el('select', {'aria-label': T('O que envia'), onchange: e => { const v = e.target.value; e.target.blur(); mix(k, {src: v}); }});
      const dev = 'device' in X()[k] ? el('select', {'aria-label': T('Placa'), onchange: e => { const v = e.target.value; e.target.blur(); mix(k, {device: v, ...(v ? {on: true} : {})}); }}) : null, note = el('p');
      x.top.append(src, T('O que envia')); x.foot.append(on, ...(dev ? [dev] : []), note);
      all.push(() => {
        const o = X()[k], m = S.machine;
        x.paint(); pressed(on, o.on); on.textContent = T(o.on ? 'Ligada' : 'Desligada'); refill(src, k === 'room' ? {both: 'Floor e tradutor', ...FROM} : FROM, o.src);
        if (dev) refill(dev, Object.fromEntries([['', k === 'card' ? 'Saída predefinida do Windows' : 'Escolher…'], ...lists.outputs.map(d => [d.name, d.name])]), o.device);
        const why = S.cards[k] || (!o.on ? '' : k === 'ndi' && !m.ndi.on ? 'Liga o NDI no Direto.' : k === 'web' && !m.web.on ? 'Liga a página web no Direto.' : k === 'room' && !m.room.on ? 'Liga a Plataforma no Direto.' : k === 'room' && S.room.why ? S.room.why : k === 'deck' && !m.deck.on ? 'Liga o Blackmagic no Direto.' : k === 'hdmi' && !o.device ? 'Escolhe a saída de som do ecrã.' : (o.src === 'voice' || o.src === 'both') && !m.voice.on ? 'A voz está desligada.' : '');
        note.className = why ? 'bad' : ''; note.textContent = T(why || (k === 'web' && o.on ? (S.web.hearers === 1 ? '1 a ouvir' : '{n} a ouvir') : ''), {n: S.web.hearers});
        x.root.classList.toggle('off', !o.on || !!why);
      });
      group.b.push(x.root);
    }
    const x = strip('ear', 'Escuta', {key: 'input', min: 0, max: 100, step: 1, text: v => v + '%', value: () => S.machine.listen.volume, set: volume => send('listen', {volume})});
    const meterOf = x.root.querySelector('.vu'), src = el('select', {'aria-label': T('O que ouves'), onchange: e => { const v = e.target.value; e.target.blur(); send('listen', {src: v}); }});
    const on = el('button', {className: 'on', onclick: () => send('listen', {on: !S.listen.on})}), dev = el('select', {'aria-label': T('Ouvir em'), onchange: e => { const v = e.target.value; e.target.blur(); send('listen', {device: v}); }});
    x.top.append(src, T('O que ouves')); x.foot.append(on, dev, el('p', {textContent: T('Só para ti. Não muda as saídas.')}));
    all.push(() => { x.paint(); meterOf.dataset.vu = S.machine.listen.src; refill(src, FROM, S.machine.listen.src); pressed(on, S.listen.on); on.textContent = T(S.listen.on ? 'A ouvir' : 'Ouvir');
      refill(dev, Object.fromEntries([['', 'Saída predefinida do Windows'], ...lists.outputs.map(d => [d.name, d.name])]), S.machine.listen.device); x.root.classList.toggle('off', !S.listen.on); });
    const duck = el('input', {type: 'checkbox', onchange: e => send('mix', {duck: e.target.checked})}), depth = el('input', {type: 'range', min: -40, max: -3, step: 1, 'aria-label': T('Quanto baixa'), oninput: e => { much.textContent = dbText(+e.target.value); soon('duck', () => send('mix', {duckDb: +e.target.value})); }}), much = el('output');
    all.push(() => { duck.checked = X().duck; if (document.activeElement !== depth) { depth.value = X().duckDb; much.textContent = dbText(X().duckDb); } depth.disabled = !X().duck; });
    const bank = k => el('div', {className: 'bank'}, ...k);
    $('#desk').replaceChildren(el('h2', {textContent: T('Canais')}), el('h2', {textContent: T('Saídas')}), el('h2', {textContent: T('Escuta')}), bank(group.a), bank(group.b), bank([x.root]),
      el('div', {className: 'deskfoot'}, el('label', {className: 'switch'}, duck, el('span', {textContent: T('Baixar a entrada quando o tradutor fala')})), depth, much,
        el('p', {className: 'hint', textContent: T('Em cada saída escolhes o Master, só a entrada ou só o tradutor, com volume próprio.')})));
    strips = all;
  }
  strips.forEach(f => f());
}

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
const ICON = {
  geral: 'M4 7h10M18 7h2M4 17h2M10 17h10M14 4v6M6 14v6', entrada: 'M12 3a3 3 0 0 0-3 3v5a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM6 11a6 6 0 0 0 12 0M12 17v4', legendas: 'M3 5h18v14H3zM7 12h5M14 12h3M7 15h3M12 15h5',
  saidas: 'M3 5h14v10H3zM10 15v4M6 19h8M19 8l3 2-3 2', linguas: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18', voz: 'M4 10v4h4l5 4V6L8 10zM16 9c1.500 2 1.500 4 0 6M19 7c3 3 3 7 0 10',
  evento: 'M4 6h16v14H4zM4 10h16M8 3v4M16 3v4', espaco: 'M4 6c0-4 16-4 16 0v12c0 4-16 4-16 0zM4 6c0 4 16 4 16 0M4 12c0 4 16 4 16 0'};
const CATS = [['geral', 'Geral'], ['entrada', 'Entrada de áudio'], ['legendas', 'Legendas'], ['saidas', 'Saídas'], ['linguas', 'Línguas'], ['voz', 'Voz'], ['evento', 'Evento'], ['espaco', 'Espaço no disco']];
let settingsKey = '', cat = 'entrada';
function category(name) { cat = name; if (!$('#definicoes').classList.contains('on')) tab('definicoes'); else settings(true); $('#settings').scrollTop = 0; }
const svg = d => { const x = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), q = document.createElementNS('http://www.w3.org/2000/svg', 'path'); x.setAttribute('viewBox', '0 0 24 24'); x.setAttribute('aria-hidden', 'true'); q.setAttribute('d', d); x.append(q); return x; };
function settings(force) {
  if (!S || !$('#definicoes').classList.contains('on')) return;
  const box = $('#settings'), M = S.machine, key = JSON.stringify([cat, {...M, mix: 0, listen: 0}, S.event.id, S.event.mode, S.event.clearAfter, S.event.name, S.state, S.source, S.web.msg, S.ndi.msg, {...S.deck, up: {...S.deck.up, late: 0}}, {...S.room, people: 0}, S.events.length, S.engine.state, S.langs, S.voice.ready, S.pack.state, S.pack.id, hdmiOn]);
  if (!force && (key === settingsKey || box.contains(document.activeElement) && document.activeElement.type === 'text')) return;
  settingsKey = key;
  $('#cats').replaceChildren(...CATS.map(([id, t]) => { const b = el('button', {onclick: () => category(id)}, svg(ICON[id]), el('span', {textContent: T(t)})); if (id === cat) b.setAttribute('aria-current', 'page'); return b; }));
  const live = busy(), a = M.audio, top = box.scrollTop;
  const hint = t => el('p', {className: 'hint', textContent: T(t)}), h = t => el('h2', {textContent: T(t)}), part = (...k) => el('section', {}, ...k);
  const row = (t, ...k) => el('div', {className: 'row'}, el('label', {textContent: T(t)}), el('div', {}, ...k));
  const sel = (o, v, fn, off) => el('select', {disabled: !!off, onchange: e => { const x = e.target.value; e.target.blur(); fn(x); }}, ...opts(o, v));
  const text = (v, fn, off, cls = '') => el('input', {type: 'text', value: v, disabled: !!off, className: cls, onchange: e => { const x = e.target.value; e.target.blur(); fn(x); }});
  const tile = (on, t, sub, fn, off) => el('button', {className: 'tile', 'aria-pressed': !!on, disabled: !!off, onclick: fn}, el('b', {textContent: T(t)}), sub ? el('small', {textContent: T(sub)}) : null);
  const tiles = (...k) => el('div', {className: 'tiles'}, ...k);
  const status = (cls, t) => el('p', {className: 'status ' + cls, textContent: T(t)});
  const P = {
    geral: () => [part(h('Idioma da app'), tiles(tile(ui === 'pt', 'Português', '', () => send('ui', {lang: 'pt'})), tile(ui === 'en', 'English', '', () => send('ui', {lang: 'en'})))),
      part(h('Atualizações'), el('p', {id: 'verline'}), el('div', {className: 'status', style: 'all:unset;display:flex;gap:8px'}, el('button', {textContent: T('Procurar atualizações'), onclick: () => send('update', {check: true})}), el('button', {textContent: T('Como usar'), onclick: () => tab('sobre')})))],
    entrada: () => {
      const pickCard = d => {
        const on = a.kind === 'device' && a.device === d.name, all = d.channels === 2 ? [0, 1] : [...Array(d.channels).keys()], cur = a.channels.join();
        const ch = (t, v) => el('button', {textContent: T(t), 'aria-pressed': cur === v.join(), disabled: live, onclick: () => send('audio', {channels: v})});
        // Numbered channels add up: press several to mix them.
        const one = i => el('button', {textContent: i + 1, 'aria-pressed': cur !== all.join() && a.channels.includes(i), disabled: live, onclick: () => {
          const now = cur === all.join() ? [] : a.channels, v = now.includes(i) ? now.filter(x => x !== i) : [...now, i];
          if (v.length) send('audio', {channels: v});
        }});
        return el('div', {className: on ? 'on' : ''}, el('button', {disabled: live, onclick: () => send('audio', {kind: 'device', device: d.name, channels: d.channels === 2 ? [0, 1] : [0]})}, el('span', {textContent: d.name}), d.dante ? el('mark', {textContent: 'Dante'}) : el('span'), el('small', {textContent: d.off ? T('Desligada') : T(d.channels === 1 ? '1 canal' : '{n} canais', {n: d.channels})})),
          on && !d.off ? el('div', {className: 'more'}, vu('input', true), d.channels > 1 ? el('div', {className: 'chans'}, ch(d.channels === 2 ? 'Esquerdo e direito' : 'Todos misturados', all), ...[...Array(Math.min(d.channels, 64)).keys()].map(one)) : null) : null);
      };
      const cards = [...lists.devices];
      if (a.device && !cards.some(d => d.name === a.device)) cards.unshift({name: a.device, channels: 1, off: true});
      return [part(live ? el('p', {className: 'locked', textContent: T('Bloqueada enquanto estás ao vivo. Termina o direto para mudar de placa ou de stream.')}) : null,
        tiles(tile(a.kind === 'device', 'Placa de som ou Dante', 'Microfones e mesa de som', () => send('audio', {kind: 'device'}), live), tile(a.kind === 'stream', 'Stream', 'YouTube, SRT, RTMP e outras', () => send('audio', {kind: 'stream'}), live))),
      a.kind === 'device' ? part(h('Escolhe a placa'), cards.length ? el('div', {className: 'cards'}, ...cards.map(pickCard)) : hint('Nenhuma placa com entrada de som. Liga uma e procura de novo.'),
        S.source.msg ? status('bad', S.source.msg) : S.source.ok ? status('ok', 'Ligada e a receber som.') : null, el('div', {}, el('button', {textContent: T('Procurar de novo'), disabled: live, onclick: () => loadLists(true)})))
        : part(h('Endereço da stream'), el('div', {className: 'addr', style: 'grid-template-columns:1fr auto'}, text(a.url, v => send('audio', {url: v}), live), el('button', {textContent: T(S.source.testing ? 'Parar teste' : 'Testar ligação'), disabled: live || !a.url, onclick: () => send('audio', {test: !S.source.testing})})),
          S.source.ok ? vu('input', true) : null, S.source.msg ? status('bad', S.source.msg) : S.source.ok ? status('ok', 'Ligada e a receber som.') : null, hint('Aceita srt://, rtmp://, rtsp://, udp:// e https://, incluindo páginas como o YouTube. Só é usado o som.'))];
    },
    legendas: () => [part(h('Atraso'), tiles(tile(S.event.mode === 'rapido', 'Rápido', 'Cerca de 1 segundo', () => send('event', {mode: 'rapido'}), live), tile(S.event.mode === 'fiavel', 'Mais fiável', 'Cerca de 1,5 segundos e menos erros', () => send('event', {mode: 'fiavel'}), live)), live ? hint('O atraso só se muda fora do direto.') : null),
      part(h('Limpar depois de um silêncio'), el('div', {className: 'chans'}, ...[[3, '3 s'], [6, '6 s'], [10, '10 s'], [20, '20 s'], [0, 'Nunca']].map(([v, t]) => el('button', {textContent: T(t), 'aria-pressed': S.event.clearAfter === v, onclick: () => send('event', {clearAfter: v})}))), hint('O tempo que a última legenda fica no ecrã depois de a pessoa se calar.'))],
    saidas: () => {
      const mon = target(), addr = (t, u) => el('div', {className: 'addr'}, el('span', {textContent: T(t)}), el('code', {textContent: u}), el('button', {textContent: T('Copiar'), onclick: () => copy(u)})), base = webUrls()[0], setKey = c => { M.hdmi.key = c; document.documentElement.style.setProperty('--key', c); send('hdmi', {key: c}); if (hdmiOn) hdmi(true); };
      const D = S.deck, d = M.deck, go = m => send('deck', m), outs = D.cards.filter(c => c.out && c.active), again = el('div', {}, el('button', {textContent: T('Procurar de novo'), onclick: () => go({refresh: true})}));
      const way = (id, t, sub, can) => tile(d.way === id, t, sub, () => go({way: id}), !can && d.way !== id);
      const blackmagic = () => {
        if (!D.cards.length) return el('section', {id: 'blackmagic'}, h('Blackmagic'), hint(D.driver ? 'Nenhuma placa encontrada. Liga a DeckLink ou UltraStudio e procura de novo.' : 'Para usar uma DeckLink ou UltraStudio, instala o Desktop Video da Blackmagic e procura de novo.'), again);
        const can = c => c.out && c.active && (d.way !== 'external' || c.external) && (d.way !== 'internal' || c.internal);
        const pick = (c, role, t) => el('button', {textContent: T(t), 'aria-pressed': d[role] === c.id, disabled: !can(c), onclick: () => go({[role]: c.id})});
        const at = D.cards.find(c => c.id === d.fill), colour = c => go({color: c});
        return el('section', {id: 'blackmagic'}, h('Blackmagic'),
          tiles(way('two', 'Key e fill em duas saídas', 'Escolhes qual é o fill e qual é o key', outs.length > 1), way('external', 'Key e fill da placa', 'A placa separa os dois sozinha', outs.some(c => c.external)),
            way('chroma', 'Chroma numa saída', 'Um só cabo, com cor de fundo', outs.length), way('internal', 'Sobre o vídeo que entra', 'Um só cabo, com as legendas já no programa', outs.some(c => c.internal))),
          el('div', {className: 'ports'}, ...D.cards.map(c => el('div', {className: (can(c) && (d.fill === c.id || d.way === 'two' && d.key === c.id) ? 'on' : '') + (can(c) ? '' : ' no')}, el('span', {}, el('b', {textContent: c.name}), el('small', {textContent: T(!c.active ? 'Desativada no Desktop Video Setup' : c.in && c.out ? 'Entrada e saída' : c.out ? 'Só saída' : 'Só entrada')})),
            c.out ? el('div', {className: 'chans'}, ...(d.way === 'two' ? [pick(c, 'fill', 'Fill'), pick(c, 'key', 'Key')] : [pick(c, 'fill', 'Usar')])) : null))),
          row('Formato', sel(Object.fromEntries(Object.entries(D.modes).filter(([k]) => k === d.mode || !at || at.modes.includes(k))), d.mode, v => go({mode: v}))),
          d.way === 'chroma' ? row('Cor de fundo', el('div', {className: 'swatches'}, ...[['#00B140', 'Verde'], ['#0047BB', 'Azul'], ['#000000', 'Preto']].map(([c, t]) => el('button', {style: 'background:' + c, title: T(t), 'aria-label': T(t), 'aria-pressed': d.color.toUpperCase() === c, onclick: () => colour(c)})), el('input', {type: 'color', value: d.color, 'aria-label': T('Cor de fundo'), onchange: e => colour(e.target.value)}))) : null,
          D.msg ? status('bad', D.msg) : d.on && 'together' in D.up ? status('ok', D.up.reference ? 'No ar, com referência (genlock).' : 'No ar, sem referência (genlock).') : null,
          d.on && D.up.together === false ? hint('Estas duas saídas não arrancam em conjunto: o key pode ficar uma imagem ao lado do fill. Usa duas saídas da mesma placa, se puderes.') : null,
          hint('O formato tem de ser igual ao da mesa de mistura.'),
          hint({two: 'Na ATEM, usa as duas entradas como Fill e Key num Linear Key ou num Downstream Key e liga “Pre Multiplied Key”.', external: 'O fill e o key saem em dois conectores do mesmo par. Na Duo 2 e na Quad 2, junta antes esses conectores no Desktop Video Setup. Na ATEM, liga “Pre Multiplied Key”.',
            chroma: 'Usa contorno sólido, sem sombra e com a caixa a 100%: transparências deixam restos da cor.', internal: 'Liga o programa à entrada da placa. Na saída sai o mesmo vídeo com as legendas por cima.'}[d.way] || ''), again);
      };
      return [part(h('HDMI'), monitors.length ? el('div', {className: 'screens'}, ...monitors.map(m => { const [w, t] = m.size.split(' × ').map(Number); return el('button', {className: 'screen', 'aria-pressed': m.id === mon?.id, style: `aspect-ratio:${w}/${t}`, onclick: () => { M.hdmi.monitor = m.id; send('hdmi', {monitor: m.id}); if (hdmiOn) hdmi(true); }}, el('b', {textContent: m.number}), el('small', {textContent: m.size}), m.primary ? el('small', {textContent: T('Principal')}) : null); })) : hint('Nenhum ecrã extra ligado'),
          row('Cor de fundo', el('div', {className: 'swatches'}, ...[['#00B140', 'Verde'], ['#0047BB', 'Azul'], ['#000000', 'Preto']].map(([c, t]) => el('button', {style: 'background:' + c, title: T(t), 'aria-label': T(t), 'aria-pressed': M.hdmi.key.toUpperCase() === c, onclick: () => setKey(c)})), el('input', {type: 'color', value: M.hdmi.key, 'aria-label': T('Cor de fundo'), onchange: e => setKey(e.target.value)}))), hint('Para sair do ecrã inteiro também podes carregar em Esc nesse ecrã.')),
        blackmagic(),
        (() => {
          const r = M.room, R = S.room;
          return el('section', {id: 'plataforma'}, h('Plataforma de eventos'), hint('Envia as legendas, a tradução e o som para a sala do evento na internet, para cada pessoa acompanhar no telemóvel.'),
            row('Endereço da sala', text(r.url, v => send('room', {url: v}))),
            row('Chave', el('input', {type: 'password', autocomplete: 'off', placeholder: T(R.key ? 'Guardada neste computador' : 'Cola aqui a chave da sala'), onchange: e => { const x = e.target.value; e.target.blur(); if (x.trim()) send('room', {key: x}); }})),
            R.msg ? status('bad', R.msg) : R.state === 'ligada' ? status('ok', !M.mix.room.on ? 'Ligada, só com legendas.' : R.why ? 'Ligada, com legendas. ' + R.why : R.sound === 'ligado' ? 'Ligada, com legendas e som.' : 'Ligada. O som está a ligar…') : R.state ? status('', 'A ligar…') : null,
            el('div', {}, el('button', {textContent: T(r.on ? 'Desligar' : 'Ligar'), disabled: !r.url, onclick: () => send('room', {on: !r.on})}), ' ', el('button', {textContent: T('Abrir a Mesa'), onclick: () => tab('som')})),
            hint('O endereço e a chave vêm do painel da plataforma. De origem envia dois sons separados, o floor (a entrada) e o tradutor, e cada pessoa escolhe o que ouve. Podes mudar na Mesa. Se a internet falhar, volta a ligar sozinho e envia as frases que faltaram.'));
        })(),
        part(h('NDI'), row('Nome na rede', text(M.ndi.name, v => send('ndi', {name: v}))), S.ndi.msg ? status('bad', S.ndi.msg) : null, hint('1920 × 1080, 25 imagens por segundo, com transparência e com o som que escolheres na Mesa.')),
        part(h('Página web'), row('Placa de rede', sel(Object.fromEntries([['0.0.0.0', 'Todas'], ...lists.ips.map(i => [i, i === '127.0.0.1' ? 'Só neste computador' : i])]), M.web.ip, v => send('web', {ip: v}))), row('Porta', text(M.web.port, v => /^\d+$/.test(v) ? send('web', {port: +v}) : notice('A porta é um número.'), false, 's')),
          S.web.msg ? status('bad', S.web.msg) : null, ...Object.keys(NAMES).map(k => addr(NAMES[k], base + k)), addr('Legendas com som', base + 'original?som'), addr('Só o som, para telemóveis', base.replace('legendas/', 'som')),
          hint('No vMix: Add Input, Web Browser, cola o endereço e usa 1920 × 1080. Quem estiver na mesma rede consegue abrir esta página. Se o Windows perguntar, permite o acesso à rede.'), hint('Num telemóvel, a página do som tem um botão para ouvir. Serve para quem está na sala ouvir a tradução com os próprios auscultadores.'))];
    },
    linguas: () => [part(hint('Português e inglês já vêm incluídos. Cada língua que juntares serve para ouvir e para traduzir. Entre duas línguas sem inglês, a tradução passa pelo inglês.'), el('div', {className: 'langsgrid'}, ...S.langs.all.filter(c => c !== 'pt' && c !== 'en').map(c => packRow(c, LANG[c], SIZES[c], S.langs.installed.includes(c)))), ...packBox(c => c !== 'voz'))],
    voz: () => [part(hint('Uma voz artificial lê cada tradução em português, inglês, francês ou alemão. Na Mesa escolhes para onde vai e com que volume.'), el('div', {className: 'langsgrid'}, packRow('voz', 'Voz artificial', SIZES.voz, S.voice.ready)), ...packBox(c => c === 'voz')),
      part(h('Quem fala'), tiles(tile(M.voice.name === 'pt-homem', 'Homem', '', () => send('voice', {name: 'pt-homem'}), !S.voice.ready), tile(M.voice.name === 'en-mulher', 'Mulher', '', () => send('voice', {name: 'en-mulher'}), !S.voice.ready)), el('div', {}, el('button', {textContent: T('Abrir a Mesa'), onclick: () => tab('som')})), hint('Usa uma saída que os microfones não apanhem, ou a app volta a traduzir a própria voz.'))],
    evento: () => [part(row('Nome', text(S.event.name, v => send('event', {name: v}))), hint('Cada evento guarda as línguas, o aspeto, os termos e o atraso. Para criar outro, usa o menu no canto superior esquerdo.')),
      part(h('Apagar'), el('div', {}, el('button', {textContent: T('Apagar este evento'), disabled: live || S.events.length < 2, onclick: () => confirm(T('Apagar “{x}” e o seu aspeto e termos? As transcrições ficam.', {x: S.event.name})) && send('delete')})))],
    espaco: () => [part(el('p', {className: 'big', id: 'disk', textContent: diskText}), el('p', {textContent: T('Motores e modelos')}), hint('Ao desinstalar, tudo isto é apagado. Ficam só as tuas transcrições e definições.')), part(h('Transcrições'), el('div', {}, el('button', {textContent: T('Abrir pasta'), disabled: !host, onclick: () => tell('folder')})))],
  };
  box.replaceChildren(el('h1', {textContent: T(CATS.find(c => c[0] === cat)[1])}), ...P[cat]());
  box.scrollTop = top; packLog(); version();
}
const SIZES = {es: 470, fr: 465, it: 470, ro: 470, de: 600, nl: 635, sv: 590, uk: 610, ru: 615, pl: 1250, voz: 700};
const packBusy = () => /^a /.test(S.pack.state);
function packRow(id, name, size, has) {
  const mine = S.pack.id === id && packBusy(), off = busy() || packBusy();
  return el('div', {className: has ? 'has' : ''}, el('span', {textContent: T(name)}), el('small', {textContent: T(has ? 'Pronta a usar' : mine ? 'A descarregar…' : 'Cerca de {n} MB', {n: size})}),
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
  ['Acerta o volume', 'No Direto, pede a alguém que fale ao microfone e ajusta o volume de entrada. Os VUs devem andar no amarelo nas partes mais altas, sem chegar ao vermelho. Com “Ouvir” confirmas o som.'],
  ['Escolhe as línguas', 'Por cima da transcrição, escolhe a língua falada e a da tradução. As setas trocam uma pela outra, mesmo ao vivo.'],
  ['Prepara o aspeto e os nomes', 'Em Aspeto escolhes letra, cores e posição. Em Termos juntas os nomes dos oradores, para saírem bem escritos.'],
  ['Liga as saídas', 'NDI para o vMix ou a mesa, página web para um Web Browser, HDMI com cor de chroma, Blackmagic com key e fill, e Voz para ouvir a tradução. As saídas de imagem mostram o original, a tradução ou ambos.'],
  ['Acerta a mesa de som', 'Na Mesa misturas a entrada e o tradutor, e escolhes o que vai para cada saída e com que volume. A escuta é só para ti.'],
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
    part('O que faz', p('O CAPSHOW ouve o que se diz em palco, escreve-o em legendas e traduz para outra língua, em texto e em voz. Tudo corre neste computador, na placa gráfica (NVIDIA, AMD ou Intel) ou no processador: depois de preparado, funciona sem internet e o som do evento não sai daqui.'),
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
