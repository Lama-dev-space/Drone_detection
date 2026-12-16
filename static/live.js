/* Shared live-audio code: stream, FFT, spectrogram, scope, meters. */
'use strict';

const $ = s => document.querySelector(s);
const $$ = s => Array.prototype.slice.call(document.querySelectorAll(s));
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmtTime = s => { s = Math.max(0, Math.round(s)); const h = Math.floor(s/3600), m = Math.floor(s%3600/60), x = s%60;
  return (h ? h + ':' + String(m).padStart(2,'0') : String(m).padStart(2,'0')) + ':' + String(x).padStart(2,'0'); };
const fmtHz = f => f >= 1000 ? (+(f/1000).toFixed(f % 1000 ? 1 : 0)) + 'k' : String(Math.round(f));
const clock = d => d.toLocaleTimeString([], {hour12:false});

function toast(msg){ const t = $('#toast'); if (!t) return; t.textContent = msg; t.classList.add('show'); clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove('show'), 2600); }
async function api(path, body){
  const r = await fetch(path, body === undefined ? {cache:'no-store'} : {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
  let j = {}; try { j = await r.json(); } catch(e) {}
  if (!r.ok || j.ok === false) throw new Error(j.message || ('HTTP ' + r.status));
  return j;
}

/* Call fn when the element changes size */
function onResize(el, fn){
  if (window.ResizeObserver) new ResizeObserver(fn).observe(el);
  else { window.addEventListener('resize', fn); setTimeout(fn, 0); }
}
function query(obj){ return Object.keys(obj).map(k => encodeURIComponent(k) + '=' + encodeURIComponent(obj[k])).join('&'); }
/* fetch with a time limit */
function fetchTimeout(url, opts, ms){
  return Promise.race([fetch(url, opts), new Promise((_, rej) => setTimeout(() => rej(new Error('timeout')), ms))]);
}

/* ---------- top-bar clock (time of the recording computer) ---------- */
const srvClock = {text: '', t: 0, got: 0};
function startClock(){
  const el = $('#clock'); if (!el) return;
  el.title = 'Time on the recording computer (used in file names)';
  const f = () => {
    if (!srvClock.got || Date.now() - srvClock.got > 5000){ el.textContent = '--:--:--'; return; }
    const skew = srvClock.t - srvClock.got / 1000;
    const bad = Math.abs(skew) > 120;
    el.className = 'chip clock' + (bad ? ' bad' : '');
    el.innerHTML = (bad ? '<b>CHECK CLOCK</b> ' : '') + esc(srvClock.text);
    el.title = bad ? 'Clock of the recording computer is ' + fmtSkew(skew) + ' this computer. File names will have the wrong date/time. On the Pi: connect to the internet, or run  sudo date -s "YYYY-MM-DD HH:MM:SS"'
                   : 'Time on the recording computer (used in file names)';
  };
  f(); setInterval(f, 1000);
}
function fmtSkew(s){ const a = Math.abs(s), w = a >= 86400 ? (a/86400).toFixed(1) + ' days' : a >= 3600 ? (a/3600).toFixed(1) + ' hours' : Math.round(a/60) + ' min';
  return w + (s < 0 ? ' behind' : ' ahead of'); }

/* ---------- DRONE ALERT chip on the Recorder ---------- */
function showAlertChip(d){
  const el = $('#chipAlert'); if (!el || !d) return;
  el.hidden = !d.active;
  if (d.active) $('#chipAlertText').textContent = 'DRONE ALERT · ' + d.drone_name + (d.ack ? ' (ACK)' : '');
}
/* Open the other page in its own window */
async function openOtherWindow(url, name){
  let feat = 'popup,width=1400,height=900';
  try {
    if (window.getScreenDetails){
      const sd = await window.getScreenDetails();
      const other = sd.screens.filter(s => s !== sd.currentScreen)[0];
      if (other) feat = 'popup,left=' + other.availLeft + ',top=' + other.availTop +
                        ',width=' + other.availWidth + ',height=' + other.availHeight;
    }
  } catch(e){ console.warn('Cannot place the window on the other screen:', e.message); }
  const w = window.open(url, name, feat);
  if (!w) toast('Pop-up blocked - allow pop-ups for this site, or open ' + url + ' in a new window');
  else { w.focus(); toast('Opened in a new window - drag it to the other screen if needed'); }
}
document.addEventListener('DOMContentLoaded', () => {
  const b = $('#btnNewWin');
  if (b) b.onclick = () => openOtherWindow(b.dataset.url, b.dataset.name);
});

/* ---------- red problem bar ---------- */
let errShown = null;
function showProblem(p){
  const el = $('#srvErr'); if (!el) return;
  const fresh = p && (srvClock.t - p.ts) < 30;
  const key = p ? p.id + ':' + p.count : null;
  if (!fresh || localStorage.getItem('errHidden') === String(p.id)){ el.hidden = true; return; }
  if (key === errShown && !el.hidden) return;
  errShown = key; el.hidden = false;
  $('#srvErrText').textContent = p.time + '  ' + p.msg + (p.count > 1 ? '  (x' + p.count + ')' : '');
  $('#srvErrX').onclick = () => { try { localStorage.setItem('errHidden', String(p.id)); } catch(e) {} el.hidden = true; };
}

/* ---------- live stream (Server-Sent Events) ---------- */
function openStream(params, onMsg, onState){
  let es = null, last = 0, ok = null;
  const set = v => { if (v !== ok){ ok = v; onState && onState(v); } };
  const connect = () => {
    es = new EventSource('/api/stream?' + query(params));
    es.onmessage = e => {
      last = Date.now(); set(true);
      const m = JSON.parse(e.data);
      if (m.clock){ srvClock.text = m.clock; srvClock.t = m.t; srvClock.got = Date.now(); }
      showProblem(m.err);
      showAlertChip(m.det);
      try { onMsg(m); } catch(err){ console.error(err); toast('Page error: ' + err.message); }
    };
    es.onerror = () => set(false);
  };
  connect();
  setInterval(() => { if (Date.now() - last > 3000) set(false); }, 1000);
  return { reopen(p){ params = p; es.close(); connect(); } };
}

function decodePCM(b64){
  if (!b64) return new Float32Array(0);
  const bin = atob(b64), n = bin.length >> 1, out = new Float32Array(n);
  for (let i = 0, j = 0; i < n; i++, j += 2){ let v = bin.charCodeAt(j) | (bin.charCodeAt(j+1) << 8); if (v >= 32768) v -= 65536; out[i] = v / 32768; }
  return out;
}

/* ---------- FFT ---------- */
const fftCache = {};
function fftPlan(n){
  if (fftCache[n]) return fftCache[n];
  const rev = new Uint32Array(n), bits = Math.log2(n);
  for (let i = 0; i < n; i++){ let r = 0; for (let b = 0; b < bits; b++) r |= ((i >> b) & 1) << (bits - 1 - b); rev[i] = r; }
  const cos = new Float64Array(n/2), sin = new Float64Array(n/2);
  for (let i = 0; i < n/2; i++){ cos[i] = Math.cos(2*Math.PI*i/n); sin[i] = -Math.sin(2*Math.PI*i/n); }
  const win = new Float64Array(n); let w2 = 0, ws = 0;
  for (let i = 0; i < n; i++){ win[i] = 0.5 - 0.5*Math.cos(2*Math.PI*i/(n-1)); w2 += win[i]*win[i]; ws += win[i]; }
  return fftCache[n] = {rev, cos, sin, win, w2, ws};
}
function fft(re, im, p){
  const n = re.length;
  for (let i = 0; i < n; i++){ const j = p.rev[i]; if (j > i){ let t = re[i]; re[i] = re[j]; re[j] = t; t = im[i]; im[i] = im[j]; im[j] = t; } }
  for (let size = 2; size <= n; size <<= 1){
    const half = size >> 1, step = n / size;
    for (let i = 0; i < n; i += size) for (let j = 0, k = 0; j < half; j++, k += step){
      const a = i + j, b = a + half, tr = re[b]*p.cos[k] - im[b]*p.sin[k], ti = re[b]*p.sin[k] + im[b]*p.cos[k];
      re[b] = re[a] - tr; im[b] = im[a] - ti; re[a] += tr; im[a] += ti;
    }
  }
}

/* ---------- colour map: black → navy → blue → cyan → white ---------- */
const ICE_LUT = (() => {
  const stops = [[2,5,10],[4,14,34],[6,32,84],[10,70,170],[22,130,240],[51,200,255],[150,236,255],[255,255,255]];
  const out = new Uint8ClampedArray(256 * 3);
  for (let i = 0; i < 256; i++){ const t = i / 255 * (stops.length - 1), k = Math.min(stops.length - 2, Math.floor(t)), f = t - k;
    for (let c = 0; c < 3; c++) out[i*3 + c] = stops[k][c] + (stops[k+1][c] - stops[k][c]) * f; }
  return out;
})();

/* ---------- scrolling spectrogram (waterfall) ---------- */
class Waterfall {
  constructor(canvas, axis, timeEl){
    this.c = canvas; this.ctx = canvas.getContext('2d', {alpha:false});
    this.ax = axis; this.timeEl = timeEl;
    this.rate = 48000; this.fmax = 8000; this.range = 72; this.top = -40;
    this.pending = new Float32Array(0);
    this.setRate(48000);
    onResize(canvas, () => this.resize());
  }
  setRate(rate){
    if (rate === this.rate && this.n) return;
    this.rate = rate; this.n = rate >= 32000 ? 2048 : 1024; this.hop = this.n / 2;
    this.re = new Float64Array(this.n); this.im = new Float64Array(this.n); this.plan = fftPlan(this.n);
    this.pending = new Float32Array(0); this.resize();
  }
  setFmax(f){ this.fmax = f; this.resize(); }
  resize(){
    const dpr = window.devicePixelRatio || 1, w = Math.max(10, this.c.clientWidth), h = Math.max(10, this.c.clientHeight);
    const W = Math.round(w * dpr), H = Math.round(h * dpr);
    const old = (this.c.width > 10 && this.c.height > 10) ? this.ctx.getImageData(0, 0, this.c.width, this.c.height) : null;
    this.c.width = W; this.c.height = H; this.dpr = dpr;
    this.ctx.fillStyle = '#02050a'; this.ctx.fillRect(0, 0, W, H);
    if (old && old.height === H) this.ctx.putImageData(old, W - old.width, 0);
    this.col = this.ctx.createImageData(1, H);
    const fmax = Math.min(this.fmax, this.rate / 2), df = this.rate / this.n, bins = this.n / 2 + 1;
    this.lo = new Int32Array(H); this.hi = new Int32Array(H);
    for (let y = 0; y < H; y++){
      const f1 = (1 - (y + 1) / H) * fmax, f2 = (1 - y / H) * fmax;
      this.lo[y] = Math.min(bins - 1, Math.floor(f1 / df)); this.hi[y] = Math.min(bins - 1, Math.max(this.lo[y], Math.ceil(f2 / df)));
    }
    this.drawAxis(); this.drawTime();
  }
  drawAxis(){
    if (!this.ax) return;
    const dpr = this.dpr, w = this.ax.clientWidth, h = this.c.clientHeight, ctx = this.ax.getContext('2d');
    this.ax.style.height = h + 'px';
    this.ax.width = w * dpr; this.ax.height = h * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, w, h);
    const fmax = Math.min(this.fmax, this.rate / 2);
    const step = [250, 500, 1000, 2000, 4000, 8000, 16000].find(s => h / (fmax / s) >= 24) || 16000;
    ctx.font = '10px ' + getComputedStyle(document.body).getPropertyValue('--mono'); ctx.fillStyle = '#7a8fad'; ctx.textAlign = 'right';
    for (let f = 0; f <= fmax + 1; f += step){
      const y = Math.round(h - f / fmax * h) + .5;
      ctx.fillRect(w - 5, y, 5, 1);
      ctx.fillText(fmtHz(f), w - 8, Math.min(h - 2, Math.max(9, y + 3.5)));
    }
  }
  drawTime(){
    if (!this.timeEl) return;
    const secs = this.c.width / (this.rate / this.hop), n = 5;
    this.timeEl.innerHTML = Array.from({length: n + 1}, (_, i) => `<span>${i === n ? 'now' : '−' + Math.round(secs * (1 - i / n)) + 's'}</span>`).join('');
  }
  push(x){
    if (!x.length) return;
    const buf = new Float32Array(this.pending.length + x.length); buf.set(this.pending); buf.set(x, this.pending.length);
    let o = 0; const n = this.n, p = this.plan, re = this.re, im = this.im, bins = n / 2 + 1;
    const norm = 10 * Math.log10(p.ws * p.ws / 4);
    const cols = [];
    while (o + n <= buf.length){
      for (let i = 0; i < n; i++){ re[i] = buf[o + i] * p.win[i]; im[i] = 0; }
      fft(re, im, p);
      const db = new Float32Array(bins); let mx = -200;
      for (let k = 0; k < bins; k++){ const v = 10 * Math.log10(re[k]*re[k] + im[k]*im[k] + 1e-20) - norm; db[k] = v; if (v > mx) mx = v; }
      cols.push(db); this.top = Math.max(mx, this.top - 0.04, -95);
      o += this.hop;
    }
    this.pending = buf.slice(o);
    if (cols.length) this.draw(cols);
  }
  draw(cols){
    const ctx = this.ctx, W = this.c.width, H = this.c.height, k = cols.length;
    ctx.drawImage(this.c, -k, 0);
    const d = this.col.data, bottom = this.top - this.range;
    cols.forEach((db, i) => {
      for (let y = 0; y < H; y++){
        let v = -200; for (let b = this.lo[y]; b <= this.hi[y]; b++) if (db[b] > v) v = db[b];
        const t = Math.max(0, Math.min(1, (v - bottom) / this.range));
        const c = Math.round(Math.pow(t, 1.35) * 255) * 3, o = y * 4;
        d[o] = ICE_LUT[c]; d[o+1] = ICE_LUT[c+1]; d[o+2] = ICE_LUT[c+2]; d[o+3] = 255;
      }
      ctx.putImageData(this.col, W - k + i, 0);
    });
  }
}

/* ---------- oscilloscope (scrolling min/max envelope) ---------- */
class Scope {
  constructor(canvas, seconds = 4){
    this.c = canvas; this.seconds = seconds; this.env = []; this.acc = null; this.rate = 48000;
    onResize(canvas, () => this.draw());
  }
  push(x, rate){
    this.rate = rate; const block = Math.max(1, Math.round(rate * 0.01));
    for (let i = 0; i < x.length; i++){
      if (!this.acc) this.acc = {lo: 1, hi: -1, n: 0};
      const v = x[i]; if (v < this.acc.lo) this.acc.lo = v; if (v > this.acc.hi) this.acc.hi = v;
      if (++this.acc.n >= block){ this.env.push([this.acc.lo, this.acc.hi]); this.acc = null; }
    }
    const max = this.seconds * 100; if (this.env.length > max) this.env.splice(0, this.env.length - max);
  }
  draw(color = '#33d6ff'){
    const dpr = window.devicePixelRatio || 1, w = this.c.clientWidth, h = this.c.clientHeight;
    if (!w || !h) return;
    if (this.c.width !== Math.round(w * dpr) || this.c.height !== Math.round(h * dpr)){ this.c.width = Math.round(w * dpr); this.c.height = Math.round(h * dpr); }
    const ctx = this.c.getContext('2d'); ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, w, h);
    const mid = h / 2;
    ctx.strokeStyle = 'rgba(31,155,255,.10)'; ctx.lineWidth = 1;
    for (const f of [.25, .5, .75]){ ctx.beginPath(); ctx.moveTo(0, Math.round(h * f) + .5); ctx.lineTo(w, Math.round(h * f) + .5); ctx.stroke(); }
    const max = this.seconds * 100, n = this.env.length, dx = w / max;
    let peak = 0.02; for (const [lo, hi] of this.env) peak = Math.max(peak, -lo, hi);
    const g = Math.min(40, 0.9 / peak);
    const grad = ctx.createLinearGradient(0, 0, 0, h); grad.addColorStop(0, color); grad.addColorStop(.5, '#1f9bff'); grad.addColorStop(1, color);
    ctx.fillStyle = grad;
    for (let i = 0; i < n; i++){
      const [lo, hi] = this.env[i], x = w - (n - i) * dx;
      const y1 = mid - Math.min(1, hi * g) * mid, y2 = mid - Math.max(-1, lo * g) * mid;
      ctx.fillRect(x, y1, Math.max(1, dx), Math.max(1, y2 - y1));
    }
    return g;
  }
}

/* ---------- level meter (dBFS) ---------- */
const dbPos = db => Math.max(0, Math.min(100, (db + 80) / 80 * 100));
function meterHTML(id){ return `<div class="meter" id="${id}"><div class="fill"></div><div class="hold"></div><div class="ticks"></div></div>`; }
const holds = {};
function setMeter(id, rms, peak){
  const el = document.getElementById(id); if (!el) return;
  const now = performance.now(), h = holds[id] || (holds[id] = {v: -120, t: 0});
  if (peak >= h.v || now - h.t > 1500){ h.v = peak; h.t = now; }
  el.style.setProperty('--mw', el.clientWidth + 'px');
  el.querySelector('.fill').style.width = dbPos(rms) + '%';
  el.querySelector('.hold').style.left = 'calc(' + dbPos(h.v) + '% - 2px)';
}
