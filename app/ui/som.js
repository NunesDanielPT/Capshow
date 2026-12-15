'use strict';
/* Plays the desk's web output. Works on plain http, where AudioWorklet is not available. */
function capshowSound({light = false, volume = 1, onstate = () => {}} = {}) {
  const ctx = new (window.AudioContext || window.webkitAudioContext)(), out = ctx.createGain();
  out.gain.value = volume; out.connect(ctx.destination);
  const rate = light ? 24000 : 48000, chans = light ? 1 : 2, AHEAD = light ? 0.25 : 0.15;
  let next = 0, ws, dead = false;
  const play = data => {
    if (ctx.state !== 'running') { ctx.resume(); return; }
    const pcm = new Int16Array(data), n = pcm.length / chans, buf = ctx.createBuffer(chans, n, rate);
    for (let c = 0; c < chans; c++) { const d = buf.getChannelData(c); for (let i = 0; i < n; i++) d[i] = pcm[i * chans + c] / 32768; }
    const now = ctx.currentTime;
    // Too late: leave a small cushion. Too early: the clock drifted, drop this packet.
    if (next < now + 0.01) next = now + AHEAD; else if (next > now + AHEAD + 0.5) return;
    const src = ctx.createBufferSource(); src.buffer = buf; src.connect(out); src.start(next); next += buf.duration;
  };
  (function open() {
    if (dead) return;
    ws = new WebSocket(`ws://${location.host}/ws/som${light ? '?leve' : ''}`); ws.binaryType = 'arraybuffer';
    ws.onopen = () => onstate(true); ws.onmessage = e => play(e.data);
    ws.onclose = () => { onstate(false); if (!dead) setTimeout(open, 1000); };
  })();
  ctx.resume();
  return {stop() { dead = true; ws.close(); ctx.close(); }, volume(v) { out.gain.value = v; }};
}
