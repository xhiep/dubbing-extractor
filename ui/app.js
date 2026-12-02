// ===== Core: helpers, state, canvas, voices, process (khôi phục phần bị mất ở commit 6d2c6a5) =====
const $ = id => document.getElementById(id);
const invoke = (...args) => {
  const api = window.__TAURI__?.core;
  if (!api) throw new Error('Tauri API chưa nạp. Hãy mở bằng Dubbing Extractor.exe.');
  return api.invoke(...args);
};
const listen = (...args) => {
  const api = window.__TAURI__?.event;
  if (!api) throw new Error('Tauri API chưa nạp. Hãy mở bằng Dubbing Extractor.exe.');
  return api.listen(...args);
};
const rpc = (method, params = {}) => invoke('sidecar_call', { method, params });
function handleEvent(name, handler) { return listen(name, e => handler(e.payload)); }

const A = {
  page: 'studio', config: {}, media: { port: 0, token: '' }, voices: [], audio: null,
  logs: [], level: 'all', preview: null, previewTimer: 0,
  timeline: null, duration: 0, undo: [], redo: [], selected: new Set(), saveTimer: 0,
  seek: 0, zoom: 0.09, scroll: 0, drag: null, running: false,
};

const LABEL_W = 96, RULER_H = 26, ROW_H = 52;
const canvas = $('timeline-canvas');
const ctx = canvas.getContext('2d');

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
}
function sec(ms) { return (Number(ms) || 0) / 1000; }
function time(ms) {
  ms = Math.max(0, Math.round(Number(ms) || 0));
  const m = Math.floor(ms / 60000), s = Math.floor(ms % 60000 / 1000), r = ms % 1000;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}.${String(r).padStart(3, '0')}`;
}
function mediaUrl(path) {
  return `http://127.0.0.1:${A.media.port}/media?token=${encodeURIComponent(A.media.token)}&path=${encodeURIComponent(path)}`;
}
function toast(message, type = 'info') {
  const host = $('toast-region'), el = document.createElement('div');
  el.className = `toast ${type}`;
  el.textContent = String(message);
  host.append(el);
  while (host.children.length > 4) host.firstChild.remove();
  setTimeout(() => { el.style.transition = 'opacity .25s'; el.style.opacity = '0'; setTimeout(() => el.remove(), 260); }, type === 'error' ? 6000 : 3200);
}
function status(message) { $('timeline-status').textContent = String(message); }
function addLog(message) { log(message); }

function page(name) {
  A.page = name;
  document.querySelectorAll('.nav-tab').forEach(b => b.classList.toggle('active', b.dataset.tab === name));
  document.querySelectorAll('.page').forEach(p => p.classList.toggle('active', p.dataset.page === name));
  if (name === 'timeline') requestAnimationFrame(draw);
}

// ----- timeline domain helpers (khớp src/timeline/model.py) -----
function dubTrack() { return A.timeline?.project?.tracks?.find(t => t.type === 'dub'); }
function allClips() { return dubTrack()?.clips || []; }
function selected() { return allClips().find(c => A.selected.has(c.id)); }
function end(c) {
  const raw = Math.max(1, (c.raw_duration_ms || 0) - (c.trim_in_ms || 0) - (c.trim_out_ms || 0));
  return c.start_ms + Math.max(40, Math.round(raw / (c.speed || 1)));
}
function issues() {
  const red = new Set(), yellow = new Set(), clips = allClips();
  for (const c of clips) {
    const t = c.target || {};
    if (end(c) > (t.end_ms ?? Infinity) || c.start_ms < (t.start_ms ?? 0)) red.add(c.id);
  }
  const ordered = clips.slice().sort((a, b) => a.start_ms - b.start_ms || a.id - b.id);
  for (let i = 0; i < ordered.length - 1; i++) {
    if (end(ordered[i]) > ordered[i + 1].start_ms) { yellow.add(ordered[i].id); yellow.add(ordered[i + 1].id); }
  }
  return { red, yellow };
}
function renderList() { listClips(); }

// ----- playhead / navigation -----
function seek(ms) {
  ms = Math.max(0, ms);
  A.seek = ms;
  const v = $('timeline-video');
  if (v.src && Number.isFinite(v.duration)) v.currentTime = Math.min(ms / 1000, v.duration);
  $('timeline-current-time').textContent = time(ms);
  draw();
}
function frame(dir) {
  const v = $('timeline-video'), fps = A.timeline?.project?.fps || 30;
  v.pause();
  seek(Math.round((v.currentTime || 0) * 1000 + dir * 1000 / fps));
}
function ensureVisible(ms) {
  const r = canvas.getBoundingClientRect(), vis = (r.width - LABEL_W) / A.zoom;
  if (ms < A.scroll || ms > A.scroll + vis) { A.scroll = Math.max(0, ms - vis * 0.28); draw(); }
}
const px = ms => LABEL_W + (ms - A.scroll) * A.zoom;
const msAt = x => Math.max(0, A.scroll + (x - LABEL_W) / A.zoom);

// ----- canvas rendering -----
function rrect(x, y, w, h, r, fill, stroke) {
  const rr = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + rr, y); ctx.arcTo(x + w, y, x + w, y + h, rr); ctx.arcTo(x + w, y + h, x, y + h, rr);
  ctx.arcTo(x, y + h, x, y, rr); ctx.arcTo(x, y, x + w, y, rr);
  if (fill) ctx.fill();
  if (stroke) ctx.stroke();
}
function wave(peaks, i0, i1, x, y, w, h, color, W) {
  const n = i1 - i0;
  if (!Array.isArray(peaks) || !peaks.length || w < 3 || n <= 0) return;
  const mid = y + h / 2, amp = h * 0.42, from = Math.max(x, LABEL_W), to = Math.min(x + w, W);
  ctx.strokeStyle = color; ctx.lineWidth = 1; ctx.beginPath();
  for (let xx = from; xx < to; xx += 2) {
    const a = i0 + Math.floor((xx - x) / w * n), b = Math.max(a + 1, i0 + Math.floor((xx + 2 - x) / w * n));
    let lo = 1, hi = -1;
    for (let j = a; j < Math.min(b, i1); j++) { const p = peaks[j]; if (p) { lo = Math.min(lo, p[0]); hi = Math.max(hi, p[1]); } }
    if (hi < lo) continue;
    ctx.moveTo(xx, mid - hi * amp); ctx.lineTo(xx, mid - lo * amp);
  }
  ctx.stroke();
}
function draw() {
  const r = canvas.getBoundingClientRect();
  if (r.width < 2 || r.height < 2) return;
  const dpr = window.devicePixelRatio || 1, W = r.width, H = r.height;
  const cw = Math.round(W * dpr), ch = Math.round(H * dpr);
  if (canvas.width !== cw || canvas.height !== ch) { canvas.width = cw; canvas.height = ch; }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const v = $('timeline-video'), playMs = Math.round((v.currentTime || 0) * 1000);
  const vis = (W - LABEL_W) / A.zoom;
  if (A.timeline && !v.paused && !A.drag && (px(playMs) > W - 30 || px(playMs) < LABEL_W)) A.scroll = Math.max(0, playMs - vis * 0.1);

  ctx.clearRect(0, 0, W, H);
  ctx.fillStyle = '#0b1018'; ctx.fillRect(0, 0, W, H);
  const labels = [['V1', 'Video'], ['S1', 'Mục tiêu'], ['A1', 'Audio gốc'], ['A2', 'Lồng tiếng']];
  ctx.fillStyle = '#111a27'; ctx.fillRect(LABEL_W, 0, W - LABEL_W, RULER_H);
  for (let row = 0; row < 4; row++) {
    const y = RULER_H + row * ROW_H;
    ctx.fillStyle = row % 2 ? '#0f1722' : '#111925'; ctx.fillRect(LABEL_W, y, W - LABEL_W, ROW_H);
    ctx.fillStyle = '#101722'; ctx.fillRect(0, y, LABEL_W, ROW_H);
    ctx.strokeStyle = 'rgba(202,219,242,.07)'; ctx.beginPath(); ctx.moveTo(0, y + ROW_H); ctx.lineTo(W, y + ROW_H); ctx.stroke();
    ctx.textBaseline = 'alphabetic'; ctx.font = '10px "DM Sans"';
    ctx.fillStyle = row === 3 ? '#cad8eb' : '#8494aa'; ctx.fillText(labels[row][0], 12, y + 18);
    ctx.fillStyle = '#738198'; ctx.fillText(labels[row][1], 38, y + 18);
  }
  ctx.fillStyle = '#101722'; ctx.fillRect(0, 0, LABEL_W, RULER_H);

  const visible = [A.scroll, A.scroll + vis + 200], duration = A.duration || 60000;
  const tickSec = A.zoom < 0.035 ? 10 : A.zoom < 0.08 ? 5 : A.zoom < 0.17 ? 2 : 1, tickMs = tickSec * 1000;
  ctx.font = '9px "DM Mono"'; ctx.textBaseline = 'top';
  for (let t = Math.floor(visible[0] / tickMs) * tickMs; t < Math.min(duration + tickMs, visible[1]); t += tickMs) {
    const x = px(t);
    if (x < LABEL_W || x > W) continue;
    ctx.strokeStyle = 'rgba(153,177,210,.14)'; ctx.beginPath(); ctx.moveTo(x, RULER_H); ctx.lineTo(x, H); ctx.stroke();
    ctx.fillStyle = '#8b9cb4'; ctx.fillText(time(t).slice(0, 5), x + 4, 7);
  }
  if (!A.timeline) {
    ctx.fillStyle = '#748298'; ctx.font = '11px "DM Sans"';
    ctx.fillText('Tải timeline để bắt đầu chỉnh sửa.', LABEL_W + 18, RULER_H + 24);
    return;
  }

  const { red, yellow } = issues(), media = A.timeline.media || {};
  // V1 – thanh video + scene cuts
  ctx.fillStyle = '#18263a'; ctx.strokeStyle = 'rgba(116,151,199,.3)';
  rrect(px(0), RULER_H + 6, Math.max(2, duration * A.zoom), ROW_H - 12, 6, true, true);
  for (const cut of A.timeline.project.scene_cuts || []) {
    if (cut < visible[0] || cut > visible[1]) continue;
    const x = px(cut);
    ctx.strokeStyle = 'rgba(129,200,216,.48)'; ctx.setLineDash([3, 4]);
    ctx.beginPath(); ctx.moveTo(x, RULER_H); ctx.lineTo(x, H); ctx.stroke(); ctx.setLineDash([]);
  }
  // A1 – waveform audio gốc
  if (media.a1_peaks?.length) wave(media.a1_peaks, 0, media.a1_peaks.length, px(0), RULER_H + ROW_H * 2 + 4, duration * A.zoom, ROW_H - 8, '#5f86b3', W);
  // S1 – cửa sổ phụ đề mục tiêu
  for (const c of allClips()) {
    const t = c.target || {}, y = RULER_H + ROW_H + 5;
    if ((t.end_ms || 0) < visible[0] || (t.start_ms || 0) > visible[1]) continue;
    const s = t.start_ms ?? c.start_ms, x = px(s), width = Math.max(4, ((t.end_ms ?? end(c)) - s) * A.zoom);
    ctx.fillStyle = red.has(c.id) ? 'rgba(223,102,96,.16)' : 'rgba(108,144,193,.12)';
    ctx.strokeStyle = red.has(c.id) ? '#dc746d' : 'rgba(116,151,199,.44)';
    rrect(x, y, width, ROW_H - 10, 6, true, true);
    if (width > 40) {
      ctx.save(); ctx.beginPath(); ctx.rect(x + 3, y, width - 6, ROW_H - 10); ctx.clip();
      ctx.fillStyle = '#bccbe0'; ctx.font = '9px "DM Sans"'; ctx.textBaseline = 'top'; ctx.fillText(c.text || '', x + 6, y + 6); ctx.restore();
    }
  }
  // A2 – clip lồng tiếng
  const trackMuted = !!dubTrack()?.mute;
  for (const c of allClips()) {
    const y = RULER_H + ROW_H * 3 + 5, x = px(c.start_ms), e = end(c), width = Math.max(7, (e - c.start_ms) * A.zoom);
    if (e < visible[0] || c.start_ms > visible[1]) continue;
    const sel = A.selected.has(c.id);
    ctx.fillStyle = c.mute || trackMuted ? '#414047' : red.has(c.id) ? '#642c35' : yellow.has(c.id) ? '#5a4a27' : '#1b5270';
    ctx.strokeStyle = sel ? '#eef5ff' : red.has(c.id) ? '#e87570' : yellow.has(c.id) ? '#d6b65e' : '#4797c8';
    ctx.lineWidth = sel ? 1.6 : 1;
    rrect(x, y, width, ROW_H - 8, 7, true, true);
    ctx.lineWidth = 1;
    const pk = media.clip_peaks?.[c.raw_audio];
    if (pk?.length && c.raw_duration_ms) {
      const n = pk.length, i0 = Math.floor((c.trim_in_ms || 0) / c.raw_duration_ms * n), i1 = Math.ceil((c.raw_duration_ms - (c.trim_out_ms || 0)) / c.raw_duration_ms * n);
      wave(pk, i0, i1, x, y + 14, width, ROW_H - 26, 'rgba(210,235,255,.55)', W);
    }
    if (width > 28) {
      ctx.save(); ctx.beginPath(); ctx.rect(x + 4, y + 2, width - 8, ROW_H - 11); ctx.clip();
      ctx.fillStyle = '#eef4fc'; ctx.font = '9px "DM Sans"'; ctx.textBaseline = 'top';
      ctx.fillText(`#${c.id} · ${c.speed !== 1 ? Number(c.speed).toFixed(2) + 'x · ' : ''}${c.text || ''}`, x + 6, y + 4); ctx.restore();
    }
  }
  for (const m of A.timeline.project.markers || []) {
    const x = px(m.time_ms);
    if (x < LABEL_W || x > W) continue;
    ctx.strokeStyle = '#7ec4e5'; ctx.setLineDash([2, 4]); ctx.beginPath(); ctx.moveTo(x, RULER_H); ctx.lineTo(x, H); ctx.stroke(); ctx.setLineDash([]);
  }
  const hx = px(playMs);
  if (hx >= LABEL_W && hx <= W) {
    ctx.strokeStyle = '#ef766f'; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.moveTo(hx, RULER_H); ctx.lineTo(hx, H); ctx.stroke(); ctx.lineWidth = 1;
    ctx.fillStyle = '#ef766f'; ctx.beginPath(); ctx.moveTo(hx - 5, RULER_H); ctx.lineTo(hx + 5, RULER_H); ctx.lineTo(hx, RULER_H + 8); ctx.fill();
  }
}

// ----- canvas interaction: select / move / trim, có Snap & Ripple -----
function hit(x, y) {
  if (y < RULER_H + ROW_H * 3 || !A.timeline) return null;
  return allClips().slice().reverse().find(c => x >= px(c.start_ms) && x <= px(end(c))) || null;
}
function snapMs(ms, selfId) {
  if (!$('snap-enabled').checked || !A.timeline) return ms;
  const tol = 8 / A.zoom, v = $('timeline-video');
  const pts = [Math.round((v.currentTime || 0) * 1000), ...(A.timeline.project.scene_cuts || []), ...(A.timeline.project.markers || []).map(m => m.time_ms)];
  for (const c of allClips()) {
    if (c.id !== selfId && !A.drag?.group?.some(k => k.id === c.id)) pts.push(c.start_ms, end(c));
    if (c.target && c.id === selfId) pts.push(c.target.start_ms, c.target.end_ms);
  }
  let best = ms, d = tol;
  for (const p of pts) { const k = Math.abs(p - ms); if (k <= d) { d = k; best = p; } }
  return best;
}
function canvasDown(e) {
  if (!A.timeline) return;
  const r = canvas.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
  if (x < LABEL_W) return;
  if (y < RULER_H) { seek(msAt(x)); return; }
  const c = hit(x, y);
  if (!c) { seek(msAt(x)); return; }
  const l = px(c.start_ms), rt = px(end(c)), edge = Math.abs(x - l) < 7 ? 'left' : Math.abs(x - rt) < 7 ? 'right' : 'move';
  if (edge !== 'move') selectClip(c.id, true);
  else if (e.ctrlKey || e.metaKey) {      // Ctrl/Cmd+click: thêm/bớt khỏi vùng chọn (như bản Qt)
    if (A.selected.has(c.id)) A.selected.delete(c.id); else A.selected.add(c.id);
    renderList(); draw(); inspector();
    if (!A.selected.has(c.id)) return;
  } else if (!A.selected.has(c.id)) selectClip(c.id, true);
  A.drag = {
    id: c.id, edge, x0: x, group: allClips().filter(k => A.selected.has(k.id)).map(k => ({ id: k.id, start: k.start_ms })), before: structuredClone(A.timeline.project),
    start: c.start_ms, end: end(c), len: end(c) - c.start_ms, trimIn: c.trim_in_ms || 0, trimOut: c.trim_out_ms || 0,
    others: allClips().filter(k => k.id !== c.id && k.start_ms >= end(c) - 1).map(k => ({ id: k.id, start: k.start_ms })),
  };
  try { canvas.setPointerCapture(e.pointerId); } catch { /* môi trường không hỗ trợ */ }
}
function canvasMove(e) {
  const d = A.drag, r = canvas.getBoundingClientRect(), x = e.clientX - r.left;
  if (!d) {
    if (!A.timeline) { canvas.style.cursor = ''; return; }
    const c = hit(x, e.clientY - r.top);
    canvas.style.cursor = c ? (Math.abs(x - px(c.start_ms)) < 7 || Math.abs(x - px(end(c))) < 7 ? 'ew-resize' : 'grab') : '';
    return;
  }
  const delta = (x - d.x0) / A.zoom, c = allClips().find(k => k.id === d.id);
  if (!c) return;
  if (d.edge === 'move') {
    // snap cả mép trái lẫn mép phải; chỉ xét ứng viên thật sự bắt dính (khác s), chọn cái dịch ít nhất
    const s = Math.max(0, Math.round(d.start + delta)), a = snapMs(s, c.id), b = snapMs(s + d.len, c.id) - d.len;
    const da = a !== s ? Math.abs(a - s) : Infinity, db = b !== s ? Math.abs(b - s) : Infinity;
    const ns = Math.max(0, Math.round(da === Infinity && db === Infinity ? s : da <= db ? a : b));
    const g = d.group?.length ? d.group : [{ id: c.id, start: d.start }];
    const shift = Math.max(ns - d.start, -Math.min(...g.map(k => k.start)));   // kéo cả nhóm, không âm
    for (const k of g) { const z = allClips().find(q => q.id === k.id); if (z) z.start_ms = Math.round(k.start + shift); }
  } else if (d.edge === 'right') {
    const newEnd = snapMs(d.end + delta, c.id), raw = Math.max(40, Math.min(c.raw_duration_ms - d.trimIn, (newEnd - d.start) * c.speed));
    c.trim_out_ms = Math.max(0, Math.round(c.raw_duration_ms - d.trimIn - raw));
    if ($('ripple-enabled').checked) {
      const shift = end(c) - d.end;
      for (const o of d.others) { const k = allClips().find(z => z.id === o.id); if (k) k.start_ms = Math.max(0, o.start + shift); }
    }
  } else {
    const ns = snapMs(d.start + delta, c.id), rawDelta = Math.round((ns - d.start) * c.speed), maxIn = Math.max(0, c.raw_duration_ms - d.trimOut - 40);
    c.trim_in_ms = Math.max(0, Math.min(maxIn, d.trimIn + rawDelta));
    c.start_ms = Math.max(0, d.start + Math.round((c.trim_in_ms - d.trimIn) / c.speed));
  }
  draw(); inspector();
}
function canvasUp(e) {
  const d = A.drag;
  if (!d) return;
  A.drag = null;
  try { canvas.releasePointerCapture(e.pointerId); } catch { /* ignore */ }
  if (JSON.stringify(d.before) !== JSON.stringify(A.timeline.project)) commitProject(d.edge === 'move' ? 'move' : 'trim', d.before);
}

// ----- tóm tắt & chạy quy trình -----
function updateSummary() {
  const source = $('source-input').value.trim(), dub = $('enable-dub').checked, voice = $('voice-select').value;
  $('summary-source').textContent = source ? source.split(/[\\/]/).pop().slice(-34) : 'Chưa chọn video';
  $('summary-subs').textContent = $('burn-sub').checked ? 'Ghi vào video' : 'Xuất SRT';
  $('summary-dub').textContent = dub ? (voice || 'VoiceStudio') : 'Tắt';
  $('start-process').disabled = A.running || !source || (dub && !voice);
}
async function start() {
  const source = $('source-input').value.trim();
  if (!source) return toast('Chọn video hoặc dán đường dẫn trước.', 'error');
  if ($('enable-dub').checked && !$('voice-select').value) return toast('Chọn giọng VoiceStudio trước.', 'error');
  const params = {
    source, cover_mode: $('cover-mode').value, whisper_model: $('whisper-model').value, video_speed: Number($('video-speed').value),
    burn_sub: $('burn-sub').checked, enable_dub: $('enable-dub').checked, voice: $('voice-select').value,
    ai_translation_enabled: $('ai-enabled').checked, ai_translation_base_url: $('ai-base-url').value,
    ai_translation_api_key: $('ai-api-key').value, ai_translation_model: $('ai-model').value,
    ...renderParams(),
  };
  try {
    A.running = true; updateSummary();
    $('start-label').textContent = 'Đang xử lý…';
    page('activity');
    await rpc('start_process', params);
  } catch (e) {
    A.running = false; $('start-label').textContent = 'Xử lý video'; updateSummary();
    toast(String(e), 'error');
  }
}

// ----- VoiceStudio -----
async function refreshVoices() {
  const sel = $('voice-select');
  $('vs-health').textContent = 'Đang kiểm tra…';
  try {
    const r = await rpc('check_voicestudio'), keep = sel.value || A.config?.dub_preset_voice || '';
    A.voices = r.voices || [];
    sel.replaceChildren();
    if (!A.voices.length) sel.append(new Option(r.ok ? 'Chưa có giọng nào' : 'VoiceStudio chưa sẵn sàng', ''));
    else for (const name of A.voices) sel.append(new Option(name, name));
    if (A.voices.includes(keep)) sel.value = keep;
    const ok = !!r.ok;
    sel.disabled = !A.voices.length;
    $('preview-voice').disabled = !A.voices.length;
    $('vs-dot').style.background = ok ? '' : '#e0746d';
    $('vs-health').textContent = ok ? `Sẵn sàng · ${A.voices.length} giọng` : 'Ngoại tuyến';
    $('voice-status').textContent = ok ? 'VoiceStudio · sẵn sàng' : 'VoiceStudio · ngoại tuyến';
    $('voice-message').textContent = ok ? 'Đã kết nối VoiceStudio cục bộ.' : (r.error || 'Không kết nối được VoiceStudio.');
  } catch (e) {
    A.voices = [];
    $('vs-health').textContent = 'Lỗi kết nối';
    $('voice-message').textContent = String(e);
  }
  updateSummary();
}
function stopVoice() {
  if (A.audio) { A.audio.pause(); A.audio = null; }
  $('stop-voice').disabled = true;
}
async function previewVoice() {
  const text = $('voice-preview-text').value.trim(), voice = $('voice-select').value;
  if (!text || !voice) return toast('Nhập nội dung và chọn giọng trước.', 'error');
  stopVoice();
  const btn = $('preview-voice');
  btn.disabled = true;
  $('voice-message').textContent = 'Đang tổng hợp giọng…';
  try {
    const r = await rpc('preview_voice', { text, voice });
    const audio = new Audio(mediaUrl(r.wav_path));
    A.audio = audio;
    audio.onended = () => { if (A.audio === audio) A.audio = null; $('stop-voice').disabled = true; $('voice-message').textContent = 'Đã phát xong.'; };
    await audio.play();
    $('stop-voice').disabled = false;
    $('voice-message').textContent = 'Đang phát…';
  } catch (e) {
    toast(String(e), 'error'); $('voice-message').textContent = String(e);
  } finally {
    btn.disabled = !A.voices.length;
  }
}
// ----- Thông số render (khớp form Xem trước của bản Qt) -----
const RENDER_FIELDS = {
  'font-scale': ['subtitle_font_scale', 1, Number], 'font-size': ['subtitle_font_size', 0, Number],
  'chars-per-line': ['srt_max_chars_per_line', 45, Number], 'subtitle-margin': ['subtitle_margin_px', 0, Number],
  'blur-padding': ['blur_padding_px', 12, Number], 'cover-offset': ['cover_offset_px', 0, Number],
  'blur-power': ['blur_power', 4, Number], 'sub-offset': ['subtitle_offset_sec', 0, Number],
  'timing-scale': ['subtitle_timing_scale', 1, Number],
};
function renderParams() {
  const out = {};
  for (const [id, [key, def]] of Object.entries(RENDER_FIELDS)) {
    const n = Number($(id).value);
    out[key] = Number.isFinite(n) && $(id).value !== '' ? n : def;
  }
  return out;
}
function restoreRenderParams(cfg) {
  for (const [id, [key]] of Object.entries(RENDER_FIELDS)) if (cfg[key] !== undefined && cfg[key] !== null) $(id).value = cfg[key];
}

// ----- Nghe thử A2 (lồng tiếng) trong timeline: Web Audio, clip đã atempo ở sidecar nên giữ cao độ -----
const DUB = { ctx: null, nodes: [], bufs: new Map(), scheduled: new Set(), token: 0, base: null, ahead: 30000 };
function dubAudible() { const t = dubTrack(); return !!t && !t.mute; }   // khớp Project.audible_dub_tracks (1 track A2: Mute thắng Solo)
function stopDub() {
  DUB.token++;
  for (const n of DUB.nodes) { try { n.src.stop(); } catch { /* đã dừng */ } try { n.src.disconnect(); n.gain.disconnect(); } catch { /* ignore */ } }
  DUB.nodes = []; DUB.scheduled = new Set();
}
function clipBuffer(c) {
  const key = `${c.raw_audio}|${(Number(c.speed) || 1).toFixed(2)}`;
  if (!DUB.bufs.has(key)) {
    DUB.bufs.set(key, (async () => {
      const r = await rpc('timeline_prepare_clip_audio', { dub_dir: A.timeline.dubDir, raw_audio: c.raw_audio, speed: c.speed || 1 });
      const res = await fetch(mediaUrl(r.audio_path));
      if (!res.ok) throw new Error(`Không đọc được audio clip #${c.id}`);
      return DUB.ctx.decodeAudioData(await res.arrayBuffer());
    })().catch(e => { DUB.bufs.delete(key); throw e; }));
  }
  return DUB.bufs.get(key);
}
async function scheduleDub(token) {
  if (token !== DUB.token || !A.timeline || !DUB.base) return;
  const p = A.timeline.project, base = DUB.base, nowMs = base.videoMs + (DUB.ctx.currentTime - base.ctxTime) * 1000;
  const todo = allClips().filter(c => !DUB.scheduled.has(c.id) && !c.mute && (c.volume ?? 1) > 0
    && end(c) > nowMs && c.start_ms < nowMs + DUB.ahead);
  for (const c of todo) DUB.scheduled.add(c.id);
  await Promise.all(todo.map(async c => {
    try {
      const buf = await clipBuffer(c);
      if (token !== DUB.token) return;
      const speed = Number(c.speed) || 1, trimIn = (c.trim_in_ms || 0) / speed / 1000;
      const span = Math.max(0.04, ((c.raw_duration_ms || 0) - (c.trim_in_ms || 0) - (c.trim_out_ms || 0)) / speed / 1000);
      let when = base.ctxTime + (c.start_ms - base.videoMs) / 1000, offset = trimIn, dur = Math.min(span, Math.max(0.01, buf.duration - trimIn));
      const now = DUB.ctx.currentTime;
      if (when < now) { const skip = now - when; offset += skip; dur -= skip; when = now; }
      if (dur <= 0.005 || offset >= buf.duration) return;
      const src = DUB.ctx.createBufferSource(), gain = DUB.ctx.createGain();
      src.buffer = buf; gain.gain.value = (c.volume ?? 1) * (p.dub_volume ?? 1);
      src.connect(gain); gain.connect(DUB.ctx.destination);
      src.start(when, offset, dur);
      DUB.nodes.push({ src, gain, id: c.id });
    } catch (e) { DUB.scheduled.delete(c.id); status(`Nghe thử A2 lỗi: ${e.message || e}`); }
  }));
}
function applyMix() {
  const v = $('timeline-video'), p = A.timeline?.project;
  if (!p) return;
  const ms = (v.currentTime || 0) * 1000;
  const duck = !!p.ducking && dubAudible() && allClips().some(c => !c.mute && ms >= c.start_ms && ms < end(c));
  v.volume = Math.max(0, Math.min(1, (p.source_volume ?? 0) * (duck ? 0.25 : 1)));
}
async function startDub() {
  const v = $('timeline-video');
  stopDub();
  applyMix();
  const Ctx = window.AudioContext || window.webkitAudioContext;
  if (!Ctx || !A.timeline || v.paused || !dubAudible()) return;
  if (!DUB.ctx) DUB.ctx = new Ctx();
  try { await DUB.ctx.resume(); } catch { /* cần tương tác người dùng; nút Phát đã là tương tác */ }
  const token = DUB.token;
  DUB.base = { ctxTime: DUB.ctx.currentTime, videoMs: v.currentTime * 1000 };
  await scheduleDub(token);
}
let dubTimer = 0;
function dubRefresh() { clearTimeout(dubTimer); dubTimer = setTimeout(() => { if (!$('timeline-video').paused) startDub(); else applyMix(); }, 120); }
let machineBusy = false;
async function refreshMachine() {
  if (machineBusy) return;
  machineBusy = true;
  try { const m = await rpc('machine_status'); $('machine-status').textContent = [m.cpu, m.ram, m.gpu, m.vram].filter(Boolean).join(' · '); }
  catch { $('machine-status').textContent = 'Máy cục bộ'; }
  finally { machineBusy = false; }
}
setInterval(() => {
  const v = $('timeline-video');
  if (A.timeline && !v.paused) { applyMix(); if (DUB.base && DUB.ctx) scheduleDub(DUB.token); }
}, 400);

// ===== Hết phần core; phía dưới là logic timeline/preview/log/boot =====

function setVideo(path,pos=0){const v=$('timeline-video');if(!path){v.removeAttribute('src');v.load();$('timeline-video-placeholder').classList.remove('hidden');return}if(v.dataset.path!==path){v.src=mediaUrl(path);v.dataset.path=path;v.load()}else if(Number.isFinite(v.duration))v.currentTime=Math.min(pos/1000,v.duration);A.seek=pos;if(!v.dataset.bound){v.dataset.bound=1;v.addEventListener('loadedmetadata',()=>{v.currentTime=Math.min(A.seek/1000,v.duration||0);$('timeline-video-placeholder').classList.add('hidden');$('timeline-duration').textContent=time(v.duration*1000)});v.addEventListener('timeupdate',()=>{$('timeline-current-time').textContent=time(v.currentTime*1000);draw()});v.addEventListener('play',()=> $('timeline-play').textContent='Ⅱ');v.addEventListener('pause',()=> $('timeline-play').textContent='▶')}}
function renderMedia(d){if(!A.timeline||d.path!==A.timeline.path)return;if(d.proxy_path)setVideo(d.proxy_path,selected()?.start_ms||0);A.timeline.project.scene_cuts=d.scene_cuts||A.timeline.project.scene_cuts;A.timeline.media={a1_peaks:d.a1_peaks||[],clip_peaks:d.clip_peaks||{}};draw()}
function log(message){const text=String(message??''),m=text.match(/\[(ERROR|WARN(?:ING)?|INFO|SUCCESS)\]/i);A.logs.push({time:new Date(),message:text,level:(m?.[1]||'info').toLowerCase().replace(/^warn$/,'warning').replace(/^success$/,'info')});if(A.logs.length>4000)A.logs.shift();renderLogs()}
function renderLogs(){const host=$('log-lines'),q=$('log-search').value.toLowerCase(),list=A.logs.filter(x=>(A.level==='all'||x.level===A.level)&&(!q||x.message.toLowerCase().includes(q)));host.replaceChildren();$('log-count').textContent=`${list.length} dòng`;if(!list.length){host.innerHTML='<div class="empty-log"><span>⌁</span><b>Chưa có hoạt động</b><small>Nhật ký sẽ xuất hiện khi bắt đầu xử lý video.</small></div>';return}for(const x of list){const row=document.createElement('div');row.className=`log-line ${x.level}`;row.innerHTML=`<span class="log-time">${x.time.toLocaleTimeString('vi-VN')}</span><span>${esc(x.message)}</span>`;host.append(row)}host.scrollTop=host.scrollHeight}
async function loadPreview(){try{const d=await rpc('preview_load');A.preview=d.found?d:null;if(!d.found){$('preview-status').textContent='Chưa có video đã render.';return}$('preview-srt').value=d.srt_text;$('preview-seek').disabled=false;$('preview-seek').max=Math.round(d.duration*1000);$('save-srt').disabled=$('refresh-preview').disabled=false;$('preview-status').textContent=`${d.width}×${d.height} · ${d.duration.toFixed(1)}s`;renderSegments(d.segments||[]);await previewFrame(0)}catch(e){$('preview-status').textContent=String(e)}}
function renderSegments(xs){const host=$('preview-segments');host.replaceChildren();for(const x of xs){const b=document.createElement('button');b.className='segment-marker';b.title=`${time(x.start*1000)} · ${x.text}`;b.style.flex=`${Math.max(.08,x.end-x.start)} 1 0`;b.onclick=()=>{ $('preview-seek').value=x.start*1000;previewFrame(x.start)};host.append(b)}}
async function previewFrame(t){if(!A.preview)return;try{const d=await rpc('preview_render_frame',{video_path:A.preview.video_path,srt_path:A.preview.srt_path,srt_text:$('preview-srt').value,timestamp:t,meta:A.preview.meta,cover_mode:$('cover-mode').value,blur_padding_px:+$('blur-padding').value,cover_offset_px:+$('cover-offset').value,blur_power:+$('blur-power').value,subtitle_font_scale:+$('font-scale').value,subtitle_font_size:+$('font-size').value,subtitle_margin_px:+$('subtitle-margin').value,srt_max_chars_per_line:+$('chars-per-line').value});$('preview-frame').src=mediaUrl(d.frame_path);$('preview-frame').hidden=false;$('preview-empty').classList.add('hidden');$('preview-seek').value=t*1000;$('preview-timecode').textContent=`${time(t*1000)} / ${time(A.preview.duration*1000)}`}catch(e){$('preview-status').textContent=String(e)}}
async function saveSrt(){try{const d=await rpc('preview_save_srt',{srt_path:A.preview.srt_path,srt_text:$('preview-srt').value});A.preview.segments=d.segments;renderSegments(d.segments);toast('Đã lưu SRT','success')}catch(e){toast(String(e),'error')}}
async function loadTimeline(path=''){status('Đang tải timeline…');try{const d=await rpc('timeline_load',path?{path}:{});if(!d.found){status(d.error||'Chưa có timeline');toast(d.error||'Chưa có timeline','error');return}A.timeline={path:d.path,outputDir:d.output_dir,dubDir:d.dub_dir,videoPath:d.video_path,project:d.project};A.duration=d.duration_ms||0;A.undo=[];A.redo=[];A.selected.clear();for(const id of ['timeline-save','timeline-autofit','timeline-export','timeline-play','timeline-prev-frame','timeline-next-frame','timeline-marker'])$(id).disabled=false;$('source-volume').value=Math.round((d.project.source_volume||0)*100);$('dub-volume').value=Math.round((d.project.dub_volume||1)*100);$('ducking').checked=!!d.project.ducking;$('track-mute').checked=!!(d.project.tracks?.find(t=>t.type==='dub')?.mute);$('track-solo').checked=!!(d.project.tracks?.find(t=>t.type==='dub')?.solo);DUB.bufs.clear();stopDub();renderList();draw();inspector();updateUndo();applyMix();if(d.video_path)setVideo(d.proxy_path||d.video_path,allClips()[0]?.start_ms||0);status(`Đã tải ${allClips().length} clip${d.migrated?' · đã migrate v1 → v2':''}`);toast('Timeline sẵn sàng','success')}catch(e){status(`Tải lỗi: ${e}`);toast(String(e),'error')}}
function selectClip(id,seekIt=true){A.selected.clear();A.selected.add(id);renderList();draw();inspector();const c=allClips().find(x=>x.id===id);if(c&&seekIt){seek(c.start_ms);ensureVisible(c.start_ms)}}
function inspector(){const c=selected(),form=$('inspector-form');$('inspector-empty').classList.toggle('hidden',!!c);form.classList.toggle('hidden',!c);for(const id of ['timeline-delete','timeline-split','clip-regenerate'])$(id).disabled=!c;if(!c){$('inspector-title').textContent='Chọn một clip';return}$('inspector-title').textContent=`Clip #${String(c.id).padStart(3,'0')}`;$('clip-text').value=c.text||'';$('clip-start').value=(c.start_ms/1000).toFixed(3);$('clip-speed').value=Number(c.speed||1).toFixed(2);$('clip-volume').value=Math.round((c.volume??1)*100);$('clip-muted').checked=!!c.mute;const t=c.target||{};$('clip-target').textContent=`${time(t.start_ms||0)} → ${time(t.end_ms||0)} (${(((t.end_ms||0)-(t.start_ms||0))/1000).toFixed(2)}s)`;const{red}=issues(),w=[];if(red.has(c.id))w.push('Tràn cửa sổ phụ đề');if(c.speed<.85||c.speed>1.3)w.push(`Tốc độ ${c.speed.toFixed(2)}x ngoài khoảng 0.85–1.30x`);$('clip-warning').textContent=w.join(' · ');$('clip-warning').classList.toggle('hidden',!w.length)}
function listClips(){const host=$('clip-list');host.replaceChildren();if(!A.timeline){host.innerHTML='<div class="empty-small">Tải timeline để xem clip.</div>';return}const ordered=allClips().slice().sort((a,b)=>a.start_ms-b.start_ms),{red,yellow}=issues();$('issue-count').textContent=`${red.size} đỏ · ${yellow.size} chồng`;const shown=ordered.filter(c=>!$('issues-only').checked||red.has(c.id)||yellow.has(c.id)||c.speed<.85||c.speed>1.3);if(!shown.length){host.innerHTML='<div class="empty-small">Không có cụm lệch.</div>';return}for(const c of shown){const b=document.createElement('button'),t=c.target||{};b.className=`clip-row${A.selected.has(c.id)?' selected':''}${red.has(c.id)?' error':yellow.has(c.id)?' warning':''}`;b.innerHTML=`<span>#${String(c.id).padStart(3,'0')}</span><span class="clip-preview-time">${time(c.start_ms)}</span><span class="clip-preview-text">${esc(c.text||'')}</span>`;b.title=`#${c.id} · ${sec(t.start_ms||0).toFixed(2)}–${sec(t.end_ms||0).toFixed(2)}s`;b.onclick=()=>selectClip(c.id,true);host.append(b)}}
function commitProject(label,before){A.undo.push({label,before});if(A.undo.length>150)A.undo.shift();A.redo.length=0;updateUndo();listClips();draw();inspector();scheduleSave()}
function undo(){if(!A.undo.length)return;const c=A.undo.pop();A.redo.push({label:c.label,before:structuredClone(A.timeline.project)});restore(c.before);updateUndo()}
function redo(){if(!A.redo.length)return;const c=A.redo.pop();A.undo.push({label:c.label,before:structuredClone(A.timeline.project)});restore(c.before);updateUndo()}
function restore(p){A.timeline.project=p;listClips();draw();inspector();scheduleSave()}
function updateUndo(){ $('timeline-undo').disabled=!A.undo.length;$('timeline-redo').disabled=!A.redo.length;}
function scheduleSave(){if(!A.timeline)return;dubRefresh();clearTimeout(A.saveTimer);A.saveTimer=setTimeout(()=>rpc('timeline_save',{path:A.timeline.path,project:A.timeline.project}).then(()=>status('Đã lưu tự động')).catch(e=>status(`Lưu lỗi: ${e}`)),450)}
function timelineExport(){if(!A.timeline)return;rpc('timeline_export',{path:A.timeline.path,project:A.timeline.project}).then(()=>{status('Đang xuất video & SRT…');$('timeline-export').disabled=true}).catch(e=>toast(String(e),'error'))}
function split(){const c=selected(),v=$('timeline-video');if(!c)return;const ms=Math.round((v.currentTime||0)*1000);if(ms<=c.start_ms+40||ms>=end(c)-40)return toast('Playhead cần nằm giữa clip để tách','error');const before=structuredClone(A.timeline.project),offset=Math.round((ms-c.start_ms)*c.speed),remaining=c.raw_duration_ms-(c.trim_in_ms||0)-(c.trim_out_ms||0),oldEnd=end(c),right={...structuredClone(c),id:Math.max(0,...allClips().map(x=>x.id))+1,start_ms:ms,trim_in_ms:(c.trim_in_ms||0)+offset,target:{start_ms:Math.max(c.target?.start_ms||0,ms),end_ms:c.target?.end_ms||oldEnd}};c.trim_out_ms=(c.trim_out_ms||0)+(remaining-offset);c.target={...(c.target||{}),end_ms:Math.min(c.target?.end_ms||oldEnd,ms)};allClips().push(right);commitProject('split',before);selectClip(c.id,false)}
async function regenerate(){const c=selected();if(!c||!A.timeline)return;try{$('clip-regenerate').disabled=true;const r=await rpc('timeline_regen_voice',{clip_id:c.id,text:$('clip-text').value,dub_dir:A.timeline.dubDir,voice:$('voice-select').value}),before=structuredClone(A.timeline.project);c.raw_audio=r.raw_audio;c.raw_duration_ms=r.raw_duration_ms;c.trim_in_ms=0;c.trim_out_ms=0;c.text=$('clip-text').value;A.timeline.media??={clip_peaks:{}};A.timeline.media.clip_peaks[r.raw_audio]=r.peaks;commitProject('regenerate',before);toast('Đã tạo lại giọng','success')}catch(e){toast(String(e),'error')}finally{$('clip-regenerate').disabled=false}}
function marker(){if(!A.timeline)return;const before=structuredClone(A.timeline.project);A.timeline.project.markers??=[];A.timeline.project.markers.push({time_ms:Math.round(($('timeline-video').currentTime||0)*1000),label:'M'});commitProject('marker',before)}
async function autofit(){if(!A.timeline)return;const before=structuredClone(A.timeline.project);try{const r=await rpc('timeline_autofit',{project:A.timeline.project,max_speed:1.3});A.timeline.project=r.project;commitProject('autofit',before);status(`Auto-fit · ${r.fitted_count} vừa, ${r.borrowed_count} mượn${r.red_clip_ids.length?`, còn đỏ: ${r.red_clip_ids.map(id=>'#'+id).join(', ')}`:''}`)}catch(e){toast(String(e),'error')}}
function del(){if(!A.timeline||!A.selected.size)return;const before=structuredClone(A.timeline.project);if($('ripple-enabled').checked){const gone=allClips().filter(c=>A.selected.has(c.id)).sort((a,b)=>b.start_ms-a.start_ms);for(const g of gone){const d=end(g)-g.start_ms,e=end(g);allClips().forEach(x=>{if(!A.selected.has(x.id)&&x.start_ms>=e-1)x.start_ms=Math.max(0,x.start_ms-d)})}}A.timeline.project.tracks.forEach(t=>t.clips=t.clips.filter(c=>!A.selected.has(c.id)));A.selected.clear();commitProject('delete',before)}
function bindEvents(){
 document.querySelectorAll('.nav-tab').forEach(b=>b.onclick=()=>page(b.dataset.tab));$('ai-enabled').onchange=()=> $('ai-fields').classList.toggle('collapsed',!$('ai-enabled').checked);$('source-input').oninput=updateSummary;$('burn-sub').onchange=updateSummary;$('enable-dub').onchange=updateSummary;$('voice-select').onchange=updateSummary;
 $('pick-video').onclick=async()=>{try{const p=await invoke('pick_video_file');if(p){$('source-input').value=p;updateSummary()}}catch(e){toast(String(e),'error')}};$('open-output').onclick=()=>rpc('open_output').catch(e=>toast(String(e),'error'));$('start-process').onclick=start;$('refresh-voices').onclick=refreshVoices;$('preview-voice').onclick=previewVoice;$('stop-voice').onclick=stopVoice;
 $('load-preview').onclick=loadPreview;$('preview-seek').oninput=()=>{clearTimeout(A.previewTimer);A.previewTimer=setTimeout(()=>previewFrame(Number($('preview-seek').value)/1000),130)};$('preview-back').onclick=()=>previewFrame(Math.max(0,Number($('preview-seek').value)/1000-1));$('preview-forward').onclick=()=>previewFrame(Math.min(A.preview?.duration||0,Number($('preview-seek').value)/1000+1));$('save-srt').onclick=saveSrt;$('refresh-preview').onclick=()=>previewFrame(Number($('preview-seek').value)/1000);for(const id of ['font-scale','font-size','chars-per-line','subtitle-margin','blur-padding','blur-power','cover-offset','sub-offset','timing-scale'])$(id).onchange=()=>previewFrame(Number($('preview-seek').value)/1000);
 $('timeline-load').onclick=async()=>{try{const p=await invoke('pick_timeline_file');if(p)await loadTimeline(p);else await loadTimeline()}catch(e){toast(String(e),'error')}};$('timeline-save').onclick=()=>rpc('timeline_save',{path:A.timeline.path,project:A.timeline.project}).then(()=>status('Đã lưu')).catch(e=>toast(String(e),'error'));$('timeline-export').onclick=timelineExport;$('timeline-play').onclick=()=>{const v=$('timeline-video');if(v.paused)v.play().catch(e=>toast(String(e),'error'));else v.pause()};$('timeline-prev-frame').onclick=()=>frame(-1);$('timeline-next-frame').onclick=()=>frame(1);$('timeline-split').onclick=split;$('timeline-delete').onclick=del;$('timeline-undo').onclick=undo;$('timeline-redo').onclick=redo;$('timeline-marker').onclick=marker;$('timeline-autofit').onclick=autofit;$('issues-only').onchange=renderList;
 for(const id of ['clip-text','clip-start','clip-speed','clip-volume','clip-muted'])$(id).onchange=()=>{const c=selected();if(!c)return;const before=structuredClone(A.timeline.project);c.text=$('clip-text').value;c.start_ms=Math.max(0,Math.round(+$('clip-start').value*1000));c.speed=Math.min(4,Math.max(.25,+$('clip-speed').value));c.volume=Math.min(3,Math.max(0,+$('clip-volume').value/100));c.mute=$('clip-muted').checked;commitProject('edit',before)};$('clip-regenerate').onclick=regenerate;
 for(const id of ['source-volume','dub-volume'])$(id).oninput=()=>{if(A.timeline){A.timeline.project[id==='source-volume'?'source_volume':'dub_volume']=+$(id).value/100;scheduleSave()}};$('ducking').onchange=()=>{if(A.timeline){A.timeline.project.ducking=$('ducking').checked;scheduleSave()}};$('track-mute').onchange=()=>{const t=dubTrack();if(t){t.mute=$('track-mute').checked;scheduleSave();draw()}};$('track-solo').onchange=()=>{const t=dubTrack();if(t){t.solo=$('track-solo').checked;scheduleSave();draw()}};
 $('timeline-zoom').oninput=()=>{const r=canvas.getBoundingClientRect(),anchor=A.scroll+(r.width-LABEL_W)/2/A.zoom;A.zoom=+$('timeline-zoom').value/1000;A.scroll=Math.max(0,anchor-(r.width-LABEL_W)/2/A.zoom);draw()};canvas.addEventListener('pointerdown',canvasDown);canvas.addEventListener('pointermove',canvasMove);canvas.addEventListener('pointerup',canvasUp);canvas.addEventListener('pointercancel',canvasUp);canvas.addEventListener('wheel',e=>{e.preventDefault();if(e.ctrlKey){A.zoom=Math.max(.008,Math.min(.8,A.zoom*(e.deltaY<0?1.15:.87)));$('timeline-zoom').value=Math.round(A.zoom*1000)}else A.scroll=Math.max(0,A.scroll+e.deltaY/A.zoom);draw()},{passive:false});
 $('timeline-video').addEventListener('loadedmetadata',()=>{const v=$('timeline-video');$('timeline-video-placeholder').classList.add('hidden');$('timeline-duration').textContent=time(v.duration*1000)});$('timeline-video').addEventListener('play',()=>{$('timeline-play').textContent='Ⅱ';startDub()});$('timeline-video').addEventListener('pause',()=>{$('timeline-play').textContent='▶';stopDub();applyMix()});$('timeline-video').addEventListener('seeked',()=>{if(!$('timeline-video').paused)startDub()});$('timeline-video').addEventListener('ended',()=>{stopDub();applyMix()});$('copy-log').onclick=async()=>{try{await navigator.clipboard.writeText(A.logs.map(x=>x.message).join('\n'));toast('Đã sao chép nhật ký','success')}catch(e){toast(String(e),'error')}};$('clear-log').onclick=()=>{A.logs=[];renderLogs()};$('log-search').oninput=renderLogs;document.querySelectorAll('#log-filter button').forEach(b=>b.onclick=()=>{document.querySelectorAll('#log-filter button').forEach(x=>x.classList.remove('selected'));b.classList.add('selected');A.level=b.dataset.level;renderLogs()});
 document.addEventListener('keydown',e=>{
  if(['INPUT','TEXTAREA','SELECT'].includes(document.activeElement.tagName)||A.page!=='timeline')return;
  const k=e.key.toLowerCase(),mod=e.ctrlKey||e.metaKey;
  if(e.code==='Space'){e.preventDefault();document.activeElement?.blur?.();$('timeline-play').click();return}
  if(mod&&k==='z'){e.preventDefault();if(e.shiftKey)redo();else undo();return}
  if(mod&&k==='y'){e.preventDefault();redo();return}
  if(mod||e.altKey)return;
  if(e.key==='Delete')del();else if(k==='s')split();else if(k==='m')marker();
  else if(e.key==='ArrowLeft'){e.preventDefault();frame(-1)}else if(e.key==='ArrowRight'){e.preventDefault();frame(1)}
 });
}
async function boot(){try{if(!invoke||!listen)throw Error('Tauri API chưa nạp. Hãy mở bằng Dubbing Extractor.exe.');A.media=await invoke('media_server_info');A.config=await rpc('get_config');$('source-input').value=A.config.source_input||'';$('cover-mode').value=A.config.cover_mode||'blur';$('whisper-model').value=A.config.whisper_model||'base';$('video-speed').value=A.config.video_speed||1;$('burn-sub').checked=!!A.config.burn_sub;$('ai-enabled').checked=!!A.config.ai_translation_enabled;$('ai-fields').classList.toggle('collapsed',!$('ai-enabled').checked);$('ai-base-url').value=A.config.ai_translation_base_url||'';$('ai-model').value=A.config.ai_translation_model||'';$('ai-api-key').value=A.config.ai_translation_api_key||'';$('enable-dub').checked=!!A.config.enable_dub;$('voice-preview-text').value=A.config.tts_preview_text||$('voice-preview-text').value;restoreRenderParams(A.config);bindEvents();updateSummary();await Promise.all([refreshVoices(),refreshMachine()]);handleEvent('process_log',addLog);handleEvent('process_done',r=>{A.running=false;$('start-label').textContent='Xử lý video';updateSummary();if(r.ok){toast('Xử lý hoàn tất','success');A.config.last_render_dir=r.output_dir}else toast(r.error||'Xử lý thất bại','error')});handleEvent('sidecar_stderr',m=>addLog(`[WARNING] ${m}`));handleEvent('timeline_media_ready',renderMedia);handleEvent('timeline_media_error',r=>toast(r.error,'error'));handleEvent('export_log',addLog);handleEvent('export_done',r=>{$('timeline-export').disabled=false;if(r.ok){toast('Đã xuất video, audio và SRT','success');status('Xuất timeline hoàn tất')}else{toast(r.error||'Xuất lỗi','error');status(`Xuất lỗi: ${r.error}`)}});setInterval(()=>{if(A.page==='timeline')draw()},80);setInterval(refreshMachine,1500);setTimeout(loadPreview,200)}catch(e){toast(`Không khởi động được sidecar: ${e}`,'error');log(`[ERROR] Sidecar: ${e}`)}}

// Startup invariants: fail loudly rather than presenting inert controls.
console.assert(document.querySelectorAll('.nav-tab[data-tab]').length===5,'Five tabs required');
console.assert(['start-process','pick-video','timeline-load','timeline-export','save-srt','preview-voice'].every(id=>$(id)),'Primary UI controls missing');
boot();
