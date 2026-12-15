'use strict';
const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const el = (tag, props = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props))
    k.startsWith('on') ? e.addEventListener(k.slice(2), v) : k in e && k !== 'list' ? e[k] = v : e.setAttribute(k, v);
  e.append(...kids.filter(k => k != null));
  return e;
};
const NAMES = {original: 'Original', traducao: 'Tradução', ambos: 'Ambos'}, LANG = {pt: 'Português', en: 'Inglês'};
const KINDS = [['txt', 'TXT'], ['csv', 'Excel (CSV)'], ['srt-original', 'SRT original'], ['srt-traducao', 'SRT tradução']];
let S = null, lists = {devices: [], outputs: [], ips: [], fonts: {}}, rows = [], ws, host = window.chrome?.webview, monitors = [], hdmiOn = false, version = '';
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
    if (m.t === 'state') { S = m; paint(); }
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
  $('#notice span').textContent = text; $('#notice').hidden = false;
  clearTimeout(noticeTimer);
  if (!stay) noticeTimer = setTimeout(() => { $('#notice').hidden = true; }, 7000);
}
$('#notice button').onclick = () => { $('#notice').hidden = true; if (S?.warn) send('dismiss'); };

/* ---------- native window (HDMI, folders) ---------- */
host?.addEventListener('message', e => {
  const d = e.data;
  if (d.monitors) monitors = d.monitors;
  if ('hdmi' in d) hdmiOn = d.hdmi;
  if (d.version) version = d.version;
  if (S) { outputs(); settings(true); }
});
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
  if (name === 'definicoes') { tell('monitors'); settings(true); disk(); }
}
$$('#tabs button').forEach(b => b.onclick = () => tab(b.dataset.tab));
const busy = () => S.state !== 'parado';
$('#go').onclick = () => {
  if (S.state === 'parado') return send('live');
  if (S.state === 'ao vivo' && confirm('Terminar o direto? A transcrição já está guardada.')) send('stop');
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
  const name = prompt('Nome do novo evento', '');
  e.target.value = S.event.id;
  if (name?.trim()) send('new', {name, copy: true});
};
$('#swap').onclick = () => send('event', {lang: S.event.lang === 'pt' ? 'en' : 'pt'});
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
  ev.replaceChildren(...S.events.map(x => el('option', {value: x.id, textContent: x.name})), el('option', {value: '+', textContent: 'Novo evento…'}));
  ev.value = S.event.id; ev.disabled = live;
  const go = $('#go');
  go.textContent = {parado: 'Entrar ao vivo', 'ao vivo': 'Terminar', 'a terminar': 'A terminar…'}[S.state];
  go.disabled = S.state === 'a terminar' || (!live && E.state !== 'ready');
  clock();
  $('#hide').setAttribute('aria-pressed', S.hidden);
  $('#hide').textContent = S.hidden ? 'Mostrar legendas' : 'Esconder legendas';
  $('#airnote').textContent = S.hidden ? 'Legendas escondidas' : live ? '' : 'Nada no ar';
  $('#from').textContent = LANG[S.event.lang]; $('#to').textContent = S.event.translate ? LANG[S.event.lang === 'pt' ? 'en' : 'pt'] : 'sem tradução';
  $('#translate').checked = S.event.translate;
  $('#listen').setAttribute('aria-pressed', S.listen.on); $('#listen').textContent = S.listen.on ? 'A ouvir' : 'Ouvir entrada';
  if (document.activeElement !== $('#volume')) $('#volume').value = S.machine.listen.volume;
  if (!S.listen.on && S.listen.msg && S.listen.msg !== earError) notice(S.listen.msg);
  earError = S.listen.on ? '' : S.listen.msg;
  const a = S.machine.audio, n = $('#soundnote');
  const bad = S.source.msg || (S.source.silent ? 'Sem som há mais de 8 segundos' : '');
  n.className = bad ? 'bad' : '';
  n.textContent = bad || (a.kind === 'stream' ? (a.url ? (S.source.ok ? 'Stream ligada' : live ? 'A ligar à stream…' : 'A stream liga quando entrares ao vivo') : 'Sem entrada de áudio')
    : a.device ? (S.source.ok ? a.device : 'A abrir ' + a.device + '…') : 'Escolhe a entrada de áudio nas Definições');
  if (S.warn) notice(S.warn, true);
  if (!rows.length) script();
  outputs(); settings(); styleForm(); terms();
}
function clock() {
  if (!S) return;
  const E = S.engine, p = $('#engine');
  if (S.since) {
    const s = Math.max(0, Math.floor(Date.now() / 1000 - S.since)), z = x => String(x).padStart(2, '0');
    const engine = E.state === 'ready' ? (lag == null ? 'Ao vivo' : `Ao vivo, atraso ${lag.toFixed(1).replace('.', ',')} s`) : 'Motor a reiniciar';
    p.replaceChildren(el('strong', {textContent: `${z(s / 3600 | 0)}:${z((s / 60 | 0) % 60)}:${z(s % 60)}`}), engine);
  } else p.textContent = {off: '', loading: 'Motor a carregar…', ready: 'Pronto' + (E.gpu ? ', ' + E.gpu.replace('NVIDIA GeForce ', '') : ''), error: 'O motor falhou: ' + E.text}[E.state];
}
setInterval(clock, 500);
let lag = null, hold = 0;
/* Last 12 seconds of sound, newest on the right. */
const past = new Float32Array(150);
let loud = 0, loudAt = 0;
function wave(peak) {
  past.copyWithin(0, 1); past[149] = peak;
  const now = performance.now();
  if (peak >= loud || now - loudAt > 1500) { loud = peak; loudAt = now; }
  const d = $('#db');
  d.textContent = loud < 0.001 ? '−∞ dB' : `${(20 * Math.log10(loud)).toFixed(0).replace('-', '−')} dB`;
  d.className = loud > 0.97 ? 'hot' : '';
  const c = $('#wave'), r = devicePixelRatio, w = Math.round(c.clientWidth * r), h = Math.round(c.clientHeight * r);
  if (!w) return;
  if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
  const g = c.getContext('2d'), step = w / 150;
  g.clearRect(0, 0, w, h);
  past.forEach((v, i) => {
    // Square root, so a quiet voice is still visible.
    const y = Math.max(r, Math.sqrt(v) * h);
    g.fillStyle = v > 0.97 ? '#ff6a58' : v > 0.002 ? '#e4e5e2' : '#5b6063';
    g.fillRect(i * step, (h - y) / 2, Math.max(1, step - r), y);
  });
}
function meter(m) {
  wave(m.peak);
  lag = m.lag;
  const pos = v => v < 0.001 ? 0 : Math.max(0, Math.min(1, 1 + 20 * Math.log10(v) / 60));
  hold = Math.max(pos(m.peak), hold - 0.012);
  $('.meter i').style.clipPath = `inset(0 ${100 - pos(m.rms * 1.4) * 100}% 0 0)`;
  $('.meter b').style.left = `calc(${hold * 100}% - 2px)`;
}

/* ---------- transcript beside the monitor ---------- */
const item = r => {
  const li = el('li', {id: 'r' + r.id}, el('time', {textContent: r.hora}), el('span', {textContent: r.text}));
  if (r.tr) li.append(el('span', {className: 'tr', textContent: r.tr}));
  return li;
};
const atEnd = fn => { const b = $('#script'), stick = b.scrollHeight - b.scrollTop - b.clientHeight < 60; fn(b); if (stick) b.scrollTop = b.scrollHeight; };
function script() {
  $('#script').replaceChildren(...(rows.length ? rows.map(item) : [el('li', {className: 'empty', textContent: S && busy() ? 'À espera de alguém falar.' : 'O que for dito aparece aqui, com a hora e a tradução. Fica tudo guardado em ficheiro.'})]));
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
const exports = id => KINDS.map(([k, t]) => el('a', {href: `/api/export/${encodeURIComponent(id)}/${k}`, textContent: t, onclick: e => { if (id === 'atual' && !rows.length) { e.preventDefault(); notice('Ainda não há nada para guardar.'); } }}));
$('#exportnow').append(...exports('atual'));

/* ---------- outputs ---------- */
const opts = (o, v) => Object.entries(o).map(([k, t]) => el('option', {value: k, textContent: t, selected: k === v}));
function webUrls() {
  const w = S.machine.web, ips = w.ip === '0.0.0.0' ? lists.ips.filter(i => i !== '127.0.0.1') : [w.ip];
  return (ips.length ? ips : ['127.0.0.1']).map(ip => `http://${ip}:${w.port}/legendas/`);
}
function copy(text) { navigator.clipboard.writeText(text).then(() => notice('Endereço copiado: ' + text), () => notice(text)); }
function outputs() {
  const M = S.machine;
  const card = (id, on, value, text, bad, extra) => {
    const a = $('#o-' + id), sel = a.querySelector('select'), p = a.querySelector('p');
    a.classList.toggle('on', on); a.querySelector('input').checked = on;
    if (document.activeElement !== sel) sel.replaceChildren(...opts(NAMES, value));
    p.className = bad ? 'bad' : ''; p.replaceChildren(text, ...(extra || []));
  };
  card('ndi', M.ndi.on, M.ndi.content, S.ndi.msg || (M.ndi.on ? `A enviar como “${M.ndi.name}”` : 'Desligado'), S.ndi.msg);
  const c = view.get('copiar', 'original'), url = webUrls()[0] + c;
  card('web', M.web.on, c, S.web.msg || (M.web.on ? `${S.web.viewers} ${S.web.viewers === 1 ? 'ligação' : 'ligações'}` : 'Desligada'), S.web.msg,
    M.web.on && !S.web.msg ? [' ', el('button', {textContent: 'Copiar', title: 'Copiar o endereço para o vMix ou OBS', onclick: () => copy(url)})] : null);
  const m = target();
  card('hdmi', hdmiOn, M.hdmi.content, !host ? 'Só na janela da app' : hdmiOn ? 'No ar: ' + (m?.label || 'ecrã') : m ? 'Pronto: ' + m.label : 'Sem segundo ecrã');
  $('#o-hdmi input').disabled = !host;
  carried();
}
function carried() {
  // Under the monitor, each version names the outputs that are showing it.
  const on = {original: [], traducao: [], ambos: []}, M = S.machine;
  if (M.ndi.on) on[M.ndi.content].push('NDI');
  if (hdmiOn) on[M.hdmi.content].push('HDMI');
  $$('#view button').forEach(b => { b.textContent = NAMES[b.dataset.v] + (on[b.dataset.v].length ? ` (${on[b.dataset.v].join(', ')})` : ''); });
}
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
  const range = k => { const [t, a, b] = RANGES[k], o = el('output', {textContent: s[k]}); return el('div', {className: 'f'}, el('label', {textContent: t}), el('input', {type: 'range', min: a, max: b, value: s[k], 'aria-label': t, oninput: e => { o.textContent = e.target.value; setStyle(k, +e.target.value); }}), o); };
  const color = (k, t) => el('div', {className: 'f'}, el('label', {textContent: t}), el('input', {type: 'color', value: s[k], 'aria-label': t, oninput: e => setStyle(k, e.target.value)}));
  const pick = (k, t, o) => el('div', {className: 'f'}, el('label', {textContent: t}), el('select', {className: 'wide', 'aria-label': t, onchange: e => setStyle(k, k === 'lines' ? +e.target.value : e.target.value)}, ...opts(o, String(s[k]))));
  const onoff = (k, t) => el('label', {className: 'switch'}, el('input', {type: 'checkbox', checked: s[k], onchange: e => setStyle(k, e.target.checked)}), el('span', {textContent: t}));
  const set = (t, ...k) => el('fieldset', {}, el('legend', {textContent: t}), ...k);
  const same = a => Object.fromEntries(a.map(x => [x, x]));
  $('#style').replaceChildren(
    set('Letra', pick('font', 'Tipo de letra', same(Object.keys(lists.fonts).length ? Object.keys(lists.fonts) : [s.font])), pick('variant', 'Peso', same(lists.fonts[s.font] || [s.variant])), range('size'), range('spacing'), color('color', 'Original'), color('color2', 'Tradução')),
    set('Posição', pick('lines', 'Linhas', {1: '1 linha', 2: '2 linhas'}), pick('place', 'Onde', {baixo: 'Em baixo', cima: 'Em cima'}), pick('align', 'Alinhar', {esquerda: 'À esquerda', centro: 'Ao centro', direita: 'À direita'}), range('margin'), range('width')),
    set('Contorno', range('outline'), color('outlineColor', 'Cor')),
    set('Sombra', onoff('shadow', 'Com sombra'), ...(s.shadow ? [color('shadowColor', 'Cor'), range('shadowOpacity'), range('shadowBlur'), range('shadowX'), range('shadowY')] : [])),
    set('Caixa de fundo', onoff('box', 'Com caixa'), ...(s.box ? [color('boxColor', 'Cor'), range('boxOpacity'), range('boxPad')] : [])),
    el('p', {className: 'hint', textContent: 'No HDMI com chroma usa contorno sólido, sem sombra e com a caixa a 100%: transparências deixam restos da cor.'}));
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
  const tr = el('tr', {}, ...[[a, 'daniel nunez'], [b, 'Daniel Nunes']].map(([v, p], i) => el('td', {}, el('input', {type: 'text', value: v, placeholder: p, 'aria-label': i ? 'Escrever' : 'Quando ouvir', onchange: saveTerms}))));
  tr.append(el('td', {}, el('button', {textContent: 'Apagar', onclick: () => { tr.remove(); saveTerms(); }})));
  return tr;
}
$('#addterm').onclick = () => { const r = term('', ''); $('#terms').append(r); r.querySelector('input').focus(); };

/* ---------- transcripts ---------- */
async function sessions() {
  const all = await (await fetch('/api/sessions')).json(), ul = $('#sessions');
  const when = s => new Date(s).toLocaleString('pt-PT', {day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit'});
  ul.replaceChildren(...all.map(s => el('li', {}, el('button', {onclick: e => {
    ul.querySelector('[aria-current]')?.removeAttribute('aria-current'); e.currentTarget.setAttribute('aria-current', 'true'); read(s.id);
  }}, s.event, el('span', {textContent: `${when(s.start)}, ${Math.max(1, Math.round(s.seconds / 60))} min, ${s.phrases} ${s.phrases === 1 ? 'frase' : 'frases'}`})))));
  if (all.length) ul.querySelector('button').click();
  else { ul.replaceChildren(el('li', {className: 'hint', textContent: 'Cada direto fica aqui guardado, com a hora, o original e a tradução.'})); $('#reader').replaceChildren(); }
}
async function read(id) {
  const d = await (await fetch('/api/sessions/' + encodeURIComponent(id))).json();
  $('#reader').replaceChildren(el('div', {className: 'export'}, el('span', {textContent: 'Guardar'}), ...exports(id)),
    d.rows.length ? el('ol', {}, ...d.rows.map(r => { const li = item(r); li.removeAttribute('id'); return li; })) : el('p', {className: 'hint', textContent: 'Ninguém falou neste direto.'}));
}

/* ---------- settings ---------- */
let settingsKey = '';
function settings(force) {
  if (!S || !$('#definicoes').classList.contains('on')) return;
  const box = $('#settings'), key = JSON.stringify([S.machine, S.event.id, S.event.mode, S.event.clearAfter, S.event.name, S.state, S.source, S.web.msg, S.events.length, S.engine.state]);
  if (!force && (key === settingsKey || box.contains(document.activeElement) && document.activeElement.type === 'text')) return;
  settingsKey = key;
  const live = busy(), a = S.machine.audio, M = S.machine, top = box.scrollTop;
  const row = (t, ...k) => el('div', {className: 'row'}, el('label', {textContent: t}), el('div', {}, ...k));
  const sel = (o, v, fn, off) => el('select', {disabled: !!off, onchange: e => { const x = e.target.value; e.target.blur(); fn(x); }}, ...opts(o, v));
  const text = (v, fn, off, cls = '') => el('input', {type: 'text', value: v, disabled: !!off, className: cls, onchange: e => { const x = e.target.value; e.target.blur(); fn(x); }});
  const dev = lists.devices.find(d => d.name === a.device);
  const names = Object.fromEntries([['', 'Escolher…'], ...lists.devices.map(d => [d.name, d.name + (d.dante ? ' (Dante)' : '')])]);
  if (a.device && !dev) names[a.device] = a.device + ' (desligada)';
  const chans = dev ? Object.fromEntries([...Array(Math.min(dev.channels, 64)).keys()].map(i => [String(i), 'Canal ' + (i + 1)])) : {};
  if (dev?.channels > 1) chans[dev.channels === 2 ? '0,1' : [...Array(dev.channels).keys()].join()] = 'Todos misturados';
  const mon = target();
  box.replaceChildren(el('h1', {textContent: 'Definições'}),
    el('section', {}, el('h2', {textContent: 'Entrada de áudio'}),
      live ? el('p', {className: 'locked', textContent: 'Bloqueada enquanto estás ao vivo. Termina o direto para mudar de placa ou de stream.'}) : null,
      row('Origem', sel({device: 'Placa de som ou Dante', stream: 'Stream'}, a.kind, v => send('audio', {kind: v}), live)),
      ...(a.kind === 'device' ? [
        row('Placa', sel(names, a.device, v => send('audio', {device: v}), live), el('button', {textContent: 'Procurar de novo', disabled: live, onclick: () => loadLists(true)})),
        dev ? row('Canal', sel(chans, a.channels.join(), v => send('audio', {channels: v.split(',').map(Number)}), live)) : null,
      ] : [
        row('Endereço', text(a.url, v => send('audio', {url: v}), live), el('button', {textContent: S.source.testing ? 'Parar teste' : 'Testar ligação', disabled: live || !a.url, onclick: () => send('audio', {test: !S.source.testing})})),
        el('p', {className: 'hint', textContent: 'Aceita srt://, rtmp://, rtsp://, udp:// e https://, incluindo páginas como o YouTube. Só é usado o som.'}),
      ]),
      S.source.msg ? el('p', {className: 'locked', textContent: S.source.msg}) : S.source.ok ? el('p', {className: 'hint', textContent: 'Ligada e a receber som.'}) : null),
    el('section', {}, el('h2', {textContent: 'Escuta'}),
      row('Ouvir em', sel(Object.fromEntries([['', 'Saída predefinida do Windows'], ...lists.outputs.map(d => [d.name, d.name])]), M.listen.device, v => send('listen', {device: v}))),
      el('p', {className: 'hint', textContent: 'Toca o som tal como o motor o recebe, só para ti. Usa auscultadores: em colunas, um microfone aberto pode apitar. Podes ligar e mudar isto ao vivo.'})),
    el('section', {}, el('h2', {textContent: 'Legendas'}),
      row('Atraso', sel({rapido: 'Rápido, cerca de 1 segundo', fiavel: 'Mais fiável, cerca de 1,5 segundos'}, S.event.mode, v => send('event', {mode: v}), live)),
      row('Limpar depois de', sel({3: '3 s de silêncio', 6: '6 s de silêncio', 10: '10 s de silêncio', 20: '20 s de silêncio', 0: 'Nunca'}, String(S.event.clearAfter), v => send('event', {clearAfter: +v})))),
    el('section', {}, el('h2', {textContent: 'NDI'}), row('Nome na rede', text(M.ndi.name, v => send('ndi', {name: v}))), el('p', {className: 'hint', textContent: '1920 × 1080, 25 imagens por segundo, com transparência.'})),
    el('section', {}, el('h2', {textContent: 'Página web'}),
      row('Placa de rede', sel(Object.fromEntries([['0.0.0.0', 'Todas'], ...lists.ips.map(i => [i, i === '127.0.0.1' ? 'Só neste computador' : i])]), M.web.ip, v => send('web', {ip: v}))),
      row('Porta', text(M.web.port, v => /^\d+$/.test(v) ? send('web', {port: +v}) : notice('A porta é um número.'), false, 's')),
      S.web.msg ? el('p', {className: 'locked', textContent: S.web.msg}) : null,
      ...Object.keys(NAMES).map(k => row(NAMES[k], ...webUrls().map(u => el('code', {textContent: u + k})))),
      el('p', {className: 'hint', textContent: 'No vMix: Add Input, Web Browser, cola o endereço e usa 1920 × 1080. Quem estiver na mesma rede consegue abrir esta página. Se o Windows perguntar, permite o acesso à rede.'})),
    el('section', {}, el('h2', {textContent: 'HDMI'}),
      row('Ecrã', monitors.length ? sel(Object.fromEntries(monitors.map(m => [m.id, m.label + (m.primary ? ' (principal)' : '')])), mon?.id || '', v => { S.machine.hdmi.monitor = v; send('hdmi', {monitor: v}); if (hdmiOn) hdmi(true); }) : el('span', {textContent: 'Nenhum ecrã extra ligado'})),
      row('Cor de fundo', el('input', {type: 'color', value: M.hdmi.key, 'aria-label': 'Cor de fundo', onchange: e => { const v = e.target.value; S.machine.hdmi.key = v; send('hdmi', {key: v}); if (hdmiOn) hdmi(true); }}),
        ...[['#00B140', 'Verde'], ['#0047BB', 'Azul'], ['#000000', 'Preto']].map(([c, t]) => el('button', {textContent: t, onclick: () => { S.machine.hdmi.key = c; send('hdmi', {key: c}); if (hdmiOn) hdmi(true); }}))),
      el('p', {className: 'hint', textContent: 'Para sair do ecrã inteiro também podes carregar em Esc nesse ecrã.'})),
    el('section', {}, el('h2', {textContent: 'Evento'}), row('Nome', text(S.event.name, v => send('event', {name: v}))),
      row('', el('button', {textContent: 'Apagar este evento', disabled: live || S.events.length < 2, onclick: () => confirm(`Apagar “${S.event.name}” e o seu aspeto e termos? As transcrições ficam.`) && send('delete')}))),
    el('section', {}, el('h2', {textContent: 'Espaço e versão'}), row('Motores e modelos', el('span', {id: 'disk', textContent: diskText})),
      el('p', {className: 'hint', textContent: 'Ao desinstalar, tudo isto é apagado. Ficam só as tuas transcrições e definições.'}),
      row('Transcrições', el('button', {textContent: 'Abrir pasta', disabled: !host, onclick: () => tell('folder')})),
      el('p', {className: 'hint', textContent: `CAPSHOW ${version}, por Daniel Nunes. Transcrição: NVIDIA Nemotron 3.5 ASR. Tradução: OPUS-MT, Universidade de Helsínquia (CC BY 4.0 e Apache 2.0). Letra: Atkinson Hyperlegible Next, Braille Institute (OFL). NDI® é uma marca registada da Vizrt NDI AB.`})));
  box.scrollTop = top;
}
let diskText = 'A calcular…';
async function disk() {
  const b = (await (await fetch('/api/disk')).json()).bytes;
  diskText = (b / 1e9).toFixed(1).replace('.', ',') + ' GB'; const d = $('#disk'); if (d) d.textContent = diskText;
}
window.addEventListener('beforeunload', () => tell('live', 0));
tab('direto'); tell('monitors'); connect();
