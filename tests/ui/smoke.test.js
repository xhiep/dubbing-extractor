'use strict';
// Headless smoke test cho ui/app.js: kiểm chứng UI thật sự bấm/tương tác được.
// Chạy: cd tests/ui && npm install && npm test
const { test, after } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { JSDOM } = require('jsdom');

const ROOT = path.resolve(__dirname, '..', '..');
const LABEL_W = 96; // phải khớp hằng số trong ui/app.js
const sleep = ms => new Promise(r => setTimeout(r, ms));
const windows = [];
// app.js có setInterval(draw) → phải đóng window để tiến trình Node thoát được
after(() => { windows.forEach(w => { try { w.close(); } catch { /* ignore */ } }); });

function makeProject() {
  const clip = (id, start, raw, tStart, tEnd, extra = {}) => ({
    id, raw_audio: `seg_${id}.wav`, start_ms: start, raw_duration_ms: raw, speed: 1, volume: 1, mute: false,
    target: { start_ms: tStart, end_ms: tEnd }, text: `Câu ${id}`, ...extra,
  });
  return {
    version: 2, video: 'v.mp4', fps: 30, source_volume: 0, dub_volume: 1, ducking: false, scene_cuts: [], markers: [],
    tracks: [{ id: 'A2', type: 'dub', mute: false, solo: false, clips: [
      clip(1, 1000, 2000, 1000, 3500),
      clip(2, 4000, 3000, 4000, 6000),   // end 7000 > 6000  -> đỏ
      clip(3, 5500, 1000, 5500, 7500),   // chồng clip #2    -> vàng
    ] }],
  };
}

async function boot(overrides = {}) {
  const html = fs.readFileSync(path.join(ROOT, 'ui/index.html'), 'utf8').replace(/<script[^>]*><\/script>/g, '');
  const js = "'use strict';\n" + fs.readFileSync(path.join(ROOT, 'ui/app.js'), 'utf8'); // module = strict mode
  const dom = new JSDOM(html, { runScripts: 'outside-only', pretendToBeVisual: true });
  const w = dom.window;
  windows.push(w);
  const rpcCalls = [], invokeCalls = [], handlers = {}, errors = [], saves = [];
  const audio = { started: [], gains: [], stopped: 0 };

  const backend = {
    get_config: () => ({ source_input: '', cover_mode: 'blur', whisper_model: 'base', video_speed: 1, dub_preset_voice: 'Bích' }),
    machine_status: () => ({ cpu: 'CPU 10%', ram: 'RAM 8GB', gpu: 'GPU x', vram: 'VRAM', voicestudio_ok: true }),
    check_voicestudio: () => ({ ok: true, error: '', voices: ['Anh', 'Bích'] }),
    preview_voice: () => ({ wav_path: '/tmp/p.wav' }),
    start_process: () => ({ started: true }),
    open_output: () => ({ path: '/out' }),
    preview_load: () => ({ found: true, video_path: '/o/v.mp4', srt_path: '/o/s.srt', srt_text: '1\n00:00:00,000 --> 00:00:01,000\nHi', segments: [{ start: 0, end: 1, text: 'Hi' }, { start: 2, end: 3, text: 'Yo' }], meta: {}, duration: 10, width: 1280, height: 720 }),
    preview_render_frame: () => ({ frame_path: '/tmp/f.png' }),
    preview_save_srt: () => ({ segments: [{ start: 0, end: 1, text: 'Hi' }] }),
    timeline_load: () => ({ found: true, path: '/o/dub_timeline.json', output_dir: '/o', dub_dir: '/o/dub_segments', video_path: '/o/v.mp4', proxy_path: '', duration_ms: 10000, migrated: false, project: makeProject() }),
    timeline_save: p => { saves.push(JSON.parse(JSON.stringify(p.project))); return { saved: true }; },
    timeline_prepare_clip_audio: p => ({ audio_path: `/o/cache/${p.raw_audio}@${p.speed}` }),
    timeline_autofit: p => ({ project: p.project, fitted_count: 2, borrowed_count: 1, red_clip_ids: [] }),
    timeline_export: () => ({ started: true }),
    timeline_regen_voice: () => ({ clip_id: 1, raw_audio: 'new.wav', raw_duration_ms: 1500, peaks: [[-0.5, 0.5]] }),
    ...overrides,
  };
  w.__TAURI__ = {
    core: { invoke: async (cmd, args) => {
      invokeCalls.push(cmd);
      if (cmd === 'media_server_info') return { port: 1234, token: 'tok' };
      if (cmd === 'pick_video_file') return 'C:\\videos\\demo clip.mp4';
      if (cmd === 'pick_timeline_file') return null;
      if (cmd === 'sidecar_call') {
        rpcCalls.push({ method: args.method, params: args.params });
        const fn = backend[args.method];
        if (!fn) throw new Error(`Unknown sidecar method: ${args.method}`);
        return fn(args.params);
      }
      throw new Error(`unknown command ${cmd}`);
    } },
    event: { listen: async (name, cb) => { handlers[name] = cb; return () => {}; } },
  };
  const rect = { left: 0, top: 0, right: 1000, bottom: 238, width: 1000, height: 238, x: 0, y: 0 };
  w.HTMLCanvasElement.prototype.getBoundingClientRect = () => rect;
  w.HTMLCanvasElement.prototype.getContext = () => new Proxy({}, { get: () => () => {}, set: () => true });
  w.HTMLMediaElement.prototype.load = () => {};
  w.HTMLMediaElement.prototype.play = function () { Object.defineProperty(this, 'paused', { value: false, configurable: true }); return Promise.resolve(); };
  w.HTMLMediaElement.prototype.pause = function () { Object.defineProperty(this, 'paused', { value: true, configurable: true }); };
  w.structuredClone = structuredClone;
  // Web Audio giả: ghi lại các nguồn được lên lịch để kiểm chứng nghe thử A2
  w.AudioContext = class {
    constructor() { this.currentTime = 0; this.destination = {}; }
    resume() { return Promise.resolve(); }
    createGain() { const g = { gain: { value: 1 }, connect() {}, disconnect() {} }; audio.gains.push(g); return g; }
    createBufferSource() {
      const src = { buffer: null, connect() {}, disconnect() {}, stop() { audio.stopped++; },
        start(when, offset, dur) { audio.started.push({ when, offset, dur, src }); } };
      return src;
    }
    decodeAudioData(ab) { return Promise.resolve({ duration: ab.byteLength / 1000 }); }
  };
  w.fetch = async () => ({ ok: true, arrayBuffer: async () => new ArrayBuffer(5000) });
  Object.defineProperty(w.navigator, 'clipboard', { value: { writeText: async () => {} }, configurable: true });
  w.addEventListener('error', e => errors.push(String(e.error || e.message)));
  w.console.assert = (c, m) => { if (!c) errors.push(`assert: ${m}`); };

  w.eval(js);
  await sleep(260);   // boot + tự tải xem trước (200ms)

  const $ = id => w.document.getElementById(id);
  const fire = (el, type, init = {}) => el.dispatchEvent(new w.Event(type, { bubbles: true, ...init }));
  const click = el => el.click();
  const setVal = (id, v, type = 'change') => { $(id).value = v; fire($(id), type); };
  const setChecked = (id, v) => { $(id).checked = v; fire($(id), 'change'); };
  const pointer = (type, x, y, init = {}) => $('timeline-canvas').dispatchEvent(new w.MouseEvent(type, { clientX: x, clientY: y, bubbles: true, ...init }));
  const key = (k, init = {}) => w.document.dispatchEvent(new w.KeyboardEvent('keydown', { key: k, code: k === ' ' ? 'Space' : '', bubbles: true, cancelable: true, ...init }));
  const setTime = sec => Object.defineProperty($('timeline-video'), 'currentTime', { value: sec, writable: true, configurable: true });
  const goTimeline = async () => { w.document.querySelector('.nav-tab[data-tab="timeline"]').click(); $('timeline-load').click(); await sleep(30); };
  const emit = (name, payload) => handlers[name]({ payload });
  const activePage = () => [...w.document.querySelectorAll('.page.active')].map(p => p.id).join(',');
  const calls = m => rpcCalls.filter(c => c.method === m);
  return { w, $, fire, click, setVal, setChecked, pointer, key, setTime, goTimeline, emit, activePage, calls, rpcCalls, invokeCalls, errors, sleep, saves, audio };
}

test('khởi động không lỗi và nạp cấu hình/máy/giọng', async () => {
  const t = await boot();
  assert.deepEqual(t.errors, []);
  for (const m of ['get_config', 'machine_status', 'check_voicestudio']) assert.equal(t.calls(m).length, 1, m);
  assert.match(t.$('machine-status').textContent, /CPU 10%/);
  assert.equal(t.$('voice-select').options.length, 2);
  assert.equal(t.$('voice-select').value, 'Bích', 'chọn lại giọng đã lưu');
  assert.equal(t.$('preview-voice').disabled, false);
  for (const h of ['process_log', 'process_done', 'timeline_media_ready', 'export_done']) assert.ok(t.emit, h);
});

test('5 tab chuyển trang và đánh dấu active', async () => {
  const t = await boot();
  for (const tab of ['preview', 'voice', 'timeline', 'activity', 'studio']) {
    t.click(t.w.document.querySelector(`.nav-tab[data-tab="${tab}"]`));
    assert.equal(t.activePage(), `page-${tab}`);
    assert.equal(t.w.document.querySelector('.nav-tab.active').dataset.tab, tab);
  }
  assert.deepEqual(t.errors, []);
});

test('Chọn tệp → bật nút xử lý → gửi start_process và chuyển sang Nhật ký', async () => {
  const t = await boot();
  assert.equal(t.$('start-process').disabled, true);
  t.click(t.$('pick-video')); await t.sleep(20);
  assert.equal(t.$('source-input').value, 'C:\\videos\\demo clip.mp4');
  assert.equal(t.$('summary-source').textContent, 'demo clip.mp4');
  assert.equal(t.$('start-process').disabled, false);
  t.setChecked('burn-sub', true);
  assert.equal(t.$('summary-subs').textContent, 'Ghi vào video');
  t.click(t.$('start-process')); await t.sleep(20);
  const [call] = t.calls('start_process');
  assert.ok(call);
  assert.equal(call.params.source, 'C:\\videos\\demo clip.mp4');
  assert.equal(call.params.burn_sub, true);
  assert.equal(t.activePage(), 'page-activity');
  assert.equal(t.$('start-process').disabled, true, 'khoá khi đang chạy');
  t.emit('process_log', '[ERROR] hỏng rồi');
  t.emit('process_done', { ok: true, output_dir: '/o' }); await t.sleep(10);
  assert.equal(t.$('start-process').disabled, false, 'mở lại sau khi xong');
  assert.deepEqual(t.errors, []);
});

test('bật lồng tiếng mà chưa có giọng thì không cho chạy', async () => {
  const t = await boot({ check_voicestudio: () => ({ ok: false, error: 'offline', voices: [] }) });
  t.$('source-input').value = 'x.mp4'; t.fire(t.$('source-input'), 'input');
  t.setChecked('enable-dub', true);
  assert.equal(t.$('start-process').disabled, true);
  assert.match(t.$('voice-message').textContent, /offline/);
  assert.equal(t.$('voice-select').disabled, true);
});

test('Voice Studio: nghe thử gọi preview_voice và có thể dừng', async () => {
  const t = await boot();
  t.w.HTMLMediaElement.prototype.play = function () { return Promise.resolve(); };
  t.click(t.$('preview-voice')); await t.sleep(30);
  assert.deepEqual(JSON.parse(JSON.stringify(t.calls('preview_voice')[0].params)), { text: t.$('voice-preview-text').value.trim(), voice: 'Bích' }); // JSON round-trip: object sinh ra trong realm jsdom
  assert.equal(t.$('stop-voice').disabled, false);
  t.click(t.$('stop-voice'));
  assert.equal(t.$('stop-voice').disabled, true);
  t.click(t.$('refresh-voices')); await t.sleep(20);
  assert.equal(t.calls('check_voicestudio').length, 2);
});

test('Xem trước: tải, tua, lưu SRT', async () => {
  const t = await boot();
  t.click(t.$('load-preview')); await t.sleep(30);
  assert.equal(t.$('preview-seek').disabled, false);
  assert.equal(t.$('preview-segments').children.length, 2);
  assert.equal(t.$('preview-frame').hidden, false);
  const before = t.calls('preview_render_frame').length;
  t.click(t.$('preview-segments').children[1]); await t.sleep(20);
  assert.equal(t.calls('preview_render_frame').length, before + 1);
  assert.equal(t.calls('preview_render_frame').at(-1).params.timestamp, 2);
  t.setVal('font-scale', '1.5'); await t.sleep(20);
  assert.equal(t.calls('preview_render_frame').at(-1).params.subtitle_font_scale, 1.5);
  t.click(t.$('save-srt')); await t.sleep(20);
  assert.equal(t.calls('preview_save_srt').length, 1);
  assert.deepEqual(t.errors, []);
});

test('Timeline: tải, danh sách, cảnh báo đỏ/vàng, inspector', async () => {
  const t = await boot();
  t.click(t.$('timeline-load')); await t.sleep(30);
  assert.equal(t.$('clip-list').querySelectorAll('.clip-row').length, 3);
  assert.equal(t.$('issue-count').textContent, '1 đỏ · 2 chồng');
  assert.equal(t.$('timeline-save').disabled, false);
  assert.equal(t.$('timeline-play').disabled, false);
  t.setChecked('issues-only', true);
  assert.equal(t.$('clip-list').querySelectorAll('.clip-row').length, 2);
  t.setChecked('issues-only', false);
  t.click(t.$('clip-list').querySelectorAll('.clip-row')[1]);
  assert.equal(t.$('inspector-title').textContent, 'Clip #002');
  assert.equal(t.$('inspector-form').classList.contains('hidden'), false);
  assert.match(t.$('clip-warning').textContent, /Tràn cửa sổ phụ đề/);
  assert.equal(t.$('timeline-delete').disabled, false);
  assert.deepEqual(t.errors, []);
});

test('Timeline: sửa clip, undo/redo, tự lưu', async () => {
  const t = await boot();
  t.click(t.$('timeline-load')); await t.sleep(30);
  t.click(t.$('clip-list').querySelectorAll('.clip-row')[0]);
  t.setVal('clip-speed', '1.25');
  assert.equal(t.$('timeline-undo').disabled, false);
  assert.equal(t.$('clip-list').querySelectorAll('.clip-row')[0].classList.contains('selected'), true);
  t.click(t.$('timeline-undo'));
  assert.equal(t.$('clip-speed').value, '1.00');
  assert.equal(t.$('timeline-redo').disabled, false);
  t.click(t.$('timeline-redo'));
  assert.equal(t.$('clip-speed').value, '1.25');
  await t.sleep(520);
  assert.ok(t.calls('timeline_save').length >= 1, 'tự lưu sau khi sửa');
  assert.equal(t.calls('timeline_save').at(-1).params.path, '/o/dub_timeline.json');
  assert.deepEqual(t.errors, []);
});

test('Timeline: tách, xóa, marker, auto-fit, xuất, regenerate', async () => {
  const t = await boot();
  t.click(t.$('timeline-load')); await t.sleep(30);
  t.click(t.$('clip-list').querySelectorAll('.clip-row')[0]);   // clip #1: 1000..3000
  const video = t.$('timeline-video');
  Object.defineProperty(video, 'currentTime', { value: 2, writable: true, configurable: true });
  t.click(t.$('timeline-split'));
  assert.equal(t.$('clip-list').querySelectorAll('.clip-row').length, 4, 'tách thêm 1 clip');
  t.click(t.$('timeline-marker'));
  t.click(t.$('timeline-delete'));
  assert.equal(t.$('clip-list').querySelectorAll('.clip-row').length, 3);
  t.click(t.$('timeline-autofit')); await t.sleep(20);
  assert.equal(t.calls('timeline_autofit').length, 1);
  assert.match(t.$('timeline-status').textContent, /Auto-fit · 2 vừa, 1 mượn/);
  t.click(t.$('clip-list').querySelectorAll('.clip-row')[0]);
  t.$('clip-text').value = 'Lời mới'; t.click(t.$('clip-regenerate')); await t.sleep(20);
  assert.equal(t.calls('timeline_regen_voice')[0].params.text, 'Lời mới');
  t.click(t.$('timeline-export')); await t.sleep(20);
  assert.equal(t.calls('timeline_export').length, 1);
  assert.equal(t.$('timeline-export').disabled, true);
  t.emit('export_done', { ok: true }); await t.sleep(10);
  assert.equal(t.$('timeline-export').disabled, false);
  t.emit('timeline_media_ready', { path: '/o/dub_timeline.json', proxy_path: '', a1_peaks: [[-1, 1]], clip_peaks: {}, scene_cuts: [2000] });
  assert.deepEqual(t.errors, []);
});

test('Timeline canvas: kéo clip, snap và ripple', async () => {
  const t = await boot();
  t.click(t.$('timeline-load')); await t.sleep(30);
  t.click(t.w.document.querySelector('.nav-tab[data-tab="timeline"]'));
  const zoom = Number(t.$('timeline-zoom').value) / 1000;            // px / ms
  const px = ms => LABEL_W + ms * zoom;
  const y = 26 + 52 * 3 + 20;                                          // hàng A2
  const dragMove = (fromMs, deltaPx) => { t.pointer('pointerdown', px(fromMs), y); t.pointer('pointermove', px(fromMs) + deltaPx, y); t.pointer('pointerup', px(fromMs) + deltaPx, y); };
  t.setChecked('snap-enabled', false);
  // kéo clip #1 (1000..3000) sang phải 90px = 1000ms (không snap)
  dragMove(1500, 90);
  t.click(t.$('clip-list').querySelectorAll('.clip-row')[0]);
  assert.equal(t.$('clip-start').value, '2.000');
  assert.equal(t.$('timeline-undo').disabled, false, 'kéo tạo 1 bước undo');
  t.click(t.$('timeline-undo'));
  t.click(t.$('clip-list').querySelectorAll('.clip-row')[0]);
  assert.equal(t.$('clip-start').value, '1.000');
  // snap: kéo gần mép (target start 1000) → dính vào 1000 hoặc cạnh clip khác
  t.setChecked('snap-enabled', true);
  dragMove(1500, 0.4);                                                 // dịch ~4ms → snap về 1000
  t.click(t.$('clip-list').querySelectorAll('.clip-row')[0]);
  assert.equal(t.$('clip-start').value, '1.000');
  // ripple trim phải: co clip #1 từ 3000 → 2000 và kéo các clip sau lùi 1000ms
  t.setChecked('snap-enabled', false); t.setChecked('ripple-enabled', true);
  t.pointer('pointerdown', px(3000) - 1, y); t.pointer('pointermove', px(3000) - 1 - 90, y); t.pointer('pointerup', px(2000), y);
  t.click(t.$('clip-list').querySelectorAll('.clip-row')[1]);
  assert.equal(t.$('clip-start').value, '3.000', 'clip #2 lùi 1s nhờ ripple');
  assert.deepEqual(t.errors, []);
});

test('Xem trước tự tải khi mở app và thông số máy được làm mới định kỳ', async () => {
  const t = await boot();
  assert.equal(t.calls('preview_load').length, 1, 'tự tải như bản Qt (sau 200ms)');
  assert.equal(t.$('preview-seek').disabled, false);
  assert.equal(t.calls('machine_status').length, 1);
  await t.sleep(1700);
  assert.ok(t.calls('machine_status').length >= 2, 'làm mới mỗi 1.5s');
});

test('Thông số render: khôi phục từ config, gửi đủ khi xử lý, tham số vùng che đi vào khung xem trước', async () => {
  const t = await boot({ get_config: () => ({ source_input: 'a.mp4', cover_mode: 'blur', whisper_model: 'base', video_speed: 1,
    subtitle_font_scale: 1.5, subtitle_font_size: 30, srt_max_chars_per_line: 38, subtitle_margin_px: -12, blur_padding_px: 20,
    cover_offset_px: 8, blur_power: 6, subtitle_offset_sec: 0.4, subtitle_timing_scale: 1.1 }) });
  const want = { 'font-scale': '1.5', 'font-size': '30', 'chars-per-line': '38', 'subtitle-margin': '-12', 'blur-padding': '20',
    'cover-offset': '8', 'blur-power': '6', 'sub-offset': '0.4', 'timing-scale': '1.1' };
  for (const [id, v] of Object.entries(want)) assert.equal(t.$(id).value, v, id);
  t.click(t.$('start-process')); await t.sleep(20);
  const params = JSON.parse(JSON.stringify(t.calls('start_process')[0].params));
  assert.deepEqual({ a: params.subtitle_font_scale, b: params.subtitle_font_size, c: params.srt_max_chars_per_line, d: params.subtitle_margin_px,
    e: params.blur_padding_px, f: params.cover_offset_px, g: params.blur_power, h: params.subtitle_offset_sec, i: params.subtitle_timing_scale },
    { a: 1.5, b: 30, c: 38, d: -12, e: 20, f: 8, g: 6, h: 0.4, i: 1.1 });
  t.setVal('cover-offset', '15'); await t.sleep(20);
  assert.equal(t.calls('preview_render_frame').at(-1).params.cover_offset_px, 15);
});

test('Phím tắt timeline: M, Ctrl+Z, Ctrl+Shift+Z, S; Ctrl+S không tách; chỉ hoạt động ở tab Timeline', async () => {
  const t = await boot();
  t.key('m'); assert.equal(t.$('timeline-undo').disabled, true, 'đang ở tab Studio -> bỏ qua');
  await t.goTimeline();
  t.click(t.$('clip-list').querySelectorAll('.clip-row')[0]);
  t.setTime(2);
  t.key('s', { ctrlKey: true });
  assert.equal(t.$('clip-list').querySelectorAll('.clip-row').length, 3, 'Ctrl+S không tách clip');
  t.key('m');
  assert.equal(t.$('timeline-undo').disabled, false, 'M thêm marker');
  t.key('z', { ctrlKey: true });
  assert.equal(t.$('timeline-undo').disabled, true);
  assert.equal(t.$('timeline-redo').disabled, false);
  t.key('z', { ctrlKey: true, shiftKey: true });
  assert.equal(t.$('timeline-redo').disabled, true, 'Ctrl+Shift+Z là redo');
  assert.equal(t.$('timeline-undo').disabled, false);
  t.key('s');
  assert.equal(t.$('clip-list').querySelectorAll('.clip-row').length, 4, 'S tách tại playhead');
  assert.deepEqual(t.errors, []);
});

test('Timeline canvas: Ctrl+click chọn nhiều clip và kéo cả nhóm (không âm)', async () => {
  const t = await boot();
  await t.goTimeline();
  t.setChecked('snap-enabled', false);
  const zoom = Number(t.$('timeline-zoom').value) / 1000, px = ms => LABEL_W + ms * zoom, y = 26 + 52 * 3 + 20;
  t.pointer('pointerdown', px(2000), y); t.pointer('pointerup', px(2000), y);                       // chọn #1
  t.pointer('pointerdown', px(4500), y, { ctrlKey: true }); t.pointer('pointerup', px(4500), y);     // thêm #2
  assert.equal(t.$('clip-list').querySelectorAll('.clip-row.selected').length, 2);
  t.pointer('pointerdown', px(4500), y); t.pointer('pointermove', px(4500) + 45, y); t.pointer('pointerup', px(4500) + 45, y);
  await t.sleep(520);
  let clips = t.saves.at(-1).tracks[0].clips;
  assert.deepEqual(clips.map(c => c.start_ms), [1500, 4500, 5500], 'cả #1 và #2 dịch +500ms, #3 giữ nguyên');
  t.pointer('pointerdown', px(5000), y); t.pointer('pointermove', px(5000) - 900, y); t.pointer('pointerup', px(5000) - 900, y);
  await t.sleep(520);
  clips = t.saves.at(-1).tracks[0].clips;
  assert.equal(clips[0].start_ms, 0, 'clamp ở 0');
  assert.equal(clips[1].start_ms, 3000, 'giữ nguyên khoảng cách giữa các clip trong nhóm');
  t.pointer('pointerdown', px(4500), y, { ctrlKey: true }); t.pointer('pointerup', px(4500), y);   // bỏ #2 khỏi vùng chọn
  assert.equal(t.$('clip-list').querySelectorAll('.clip-row.selected').length, 1);
  assert.deepEqual(t.errors, []);
});

test('Nghe thử A2: lên lịch clip đúng thời điểm/offset, dừng khi tạm dừng, tôn trọng Mute', async () => {
  const t = await boot();
  await t.goTimeline();
  t.setTime(0);
  t.click(t.$('timeline-play')); t.$('timeline-video').dispatchEvent(new t.w.Event('play')); await t.sleep(60);
  assert.equal(t.calls('timeline_prepare_clip_audio').length, 3);
  assert.equal(t.calls('timeline_prepare_clip_audio')[0].params.dub_dir, '/o/dub_segments');
  const starts = t.audio.started.map(s => [s.when, s.offset, s.dur]).sort((a, b) => a[0] - b[0]);
  assert.deepEqual(starts, [[1, 0, 2], [4, 0, 3], [5.5, 0, 1]], 'when = start_ms/1000, dur = độ dài clip');
  t.click(t.$('timeline-play')); t.$('timeline-video').dispatchEvent(new t.w.Event('pause'));
  assert.equal(t.audio.stopped, 3, 'tạm dừng -> dừng mọi nguồn');
  // phát giữa clip #1 (giây 2): bỏ qua 1s đầu
  t.audio.started.length = 0; t.setTime(2);
  t.click(t.$('timeline-play')); t.$('timeline-video').dispatchEvent(new t.w.Event('play')); await t.sleep(60);
  const first = t.audio.started.map(s => [s.when, s.offset, s.dur]).sort((a, b) => a[0] - b[0])[0];
  assert.deepEqual(first, [0, 1, 1], 'đang giữa clip -> start ngay, offset 1s, còn 1s');
  t.click(t.$('timeline-play')); t.$('timeline-video').dispatchEvent(new t.w.Event('pause'));
  // Mute A2 -> im lặng
  t.audio.started.length = 0; t.setChecked('track-mute', true);
  t.click(t.$('timeline-play')); t.$('timeline-video').dispatchEvent(new t.w.Event('play')); await t.sleep(60);
  assert.equal(t.audio.started.length, 0);
  assert.deepEqual(t.errors, []);
});

test('Nghe thử A2: âm lượng clip/track và ducking audio gốc', async () => {
  const t = await boot();
  await t.goTimeline();
  const v = t.$('timeline-video');
  t.setVal('dub-volume', '150', 'input');
  t.$('source-volume').value = '80'; t.fire(t.$('source-volume'), 'input');
  t.setChecked('ducking', true);
  t.setTime(2);
  t.click(t.$('timeline-play')); v.dispatchEvent(new t.w.Event('play')); await t.sleep(200);
  assert.ok(Math.abs(v.volume - 0.2) < 1e-9, `ducking: 0.8 × 0.25, thực tế ${v.volume}`);
  assert.ok(t.audio.gains.some(g => Math.abs(g.gain.value - 1.5) < 1e-9), 'gain = volume clip × dub_volume');
  t.setTime(3.5);
  await t.sleep(450);
  assert.ok(Math.abs(v.volume - 0.8) < 1e-9, `ngoài clip trả về 0.8, thực tế ${v.volume}`);
  assert.deepEqual(t.errors, []);
});

test('Nhật ký: lọc theo mức, tìm kiếm, xóa, sao chép', async () => {
  const t = await boot();
  t.emit('process_log', '[INFO] bắt đầu');
  t.emit('process_log', '[WARN] chậm');
  t.emit('process_log', '[ERROR] hỏng');
  assert.equal(t.$('log-count').textContent, '3 dòng');
  t.click(t.w.document.querySelector('#log-filter button[data-level="warning"]'));
  assert.equal(t.$('log-count').textContent, '1 dòng', '[WARN] được tính là cảnh báo');
  t.click(t.w.document.querySelector('#log-filter button[data-level="all"]'));
  t.setVal('log-search', 'hỏng', 'input');
  assert.equal(t.$('log-count').textContent, '1 dòng');
  t.click(t.$('copy-log')); await t.sleep(10);
  t.click(t.$('clear-log'));
  assert.equal(t.$('log-count').textContent, '0 dòng');
  assert.deepEqual(t.errors, []);
});

test('mọi id được app.js dùng đều tồn tại trong index.html', () => {
  const html = fs.readFileSync(path.join(ROOT, 'ui/index.html'), 'utf8');
  const js = fs.readFileSync(path.join(ROOT, 'ui/app.js'), 'utf8');
  const ids = new Set([...html.matchAll(/\bid="([^"]+)"/g)].map(m => m[1]));
  const used = new Set([...js.matchAll(/\$\('([^']+)'\)/g)].map(m => m[1]));
  const missing = [...used].filter(id => !ids.has(id));
  assert.deepEqual(missing, []);
});
