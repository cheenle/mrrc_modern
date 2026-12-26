/**
 * MRRC Modern Web Control — UI Rendering & Event Handlers
 * ========================================================
 * All DOM manipulation, canvas drawing, button logic, and event wiring.
 * Depends on: ft710_main.js (radioState, bands, uiModes, sendCommand, etc.)
 */

// ── Tuning step ─────────────────────────────────────────────────────
let currentTuneStep = 1000;  // Hz
const tuneSteps = [10, 100, 1000, 5000, 10000, 25000];
const DEFAULT_BAND_CYCLE = [
    {name: '160m', start: 1_800_000, end: 2_000_000, default_freq: 1_845_500},
    {name: '80m', start: 3_500_000, end: 4_000_000, default_freq: 3_850_000},
    {name: '60m', start: 5_250_000, end: 5_450_000, default_freq: 5_350_000},
    {name: '40m', start: 7_000_000, end: 7_300_000, default_freq: 7_050_000},
    {name: '30m', start: 10_100_000, end: 10_150_000, default_freq: 10_140_000},
    {name: '20m', start: 14_000_000, end: 14_350_000, default_freq: 14_270_000},
    {name: '17m', start: 18_068_000, end: 18_168_000, default_freq: 18_132_500},
    {name: '15m', start: 21_000_000, end: 21_450_000, default_freq: 21_400_000},
    {name: '12m', start: 24_890_000, end: 24_990_000, default_freq: 24_952_500},
    {name: '10m', start: 28_000_000, end: 29_700_000, default_freq: 28_450_000},
    {name: '6m', start: 50_000_000, end: 54_000_000, default_freq: 50_150_000},
    {name: '4m', start: 70_000_000, end: 70_500_000, default_freq: 70_250_000},
];

// ── Per-radio capabilities (fullState.capabilities via ft710_main.js) ──
// null = legacy server / FT-710: every helper below then falls back to the
// exact pre-capabilities behavior.
function _caps() {
    return (typeof radioCapabilities !== 'undefined' && radioCapabilities) || null;
}

// ── Frequency window for *this* radio ───────────────────────────────
// Every tune step, waterfall click and typed entry used to be clamped to
// 30 kHz..75 MHz — the FT-710's range.  On a 2 m/70 cm model (FT-991A, FTX-1,
// IC-705) that made ▲/▼ and click-to-tune yank the radio to 75 MHz, and the
// header had no hundreds-of-MHz digit at all (2026-11-01 field, BG7MWR:
// "频率显示在100M以上不现实百M位").  The window now comes from the band table
// the server already pushes in fullState.bands, with the historical HF range
// as the fallback for a legacy server.
const FREQ_MIN_HZ = 30_000;
const FREQ_HF_MAX_HZ = 75_000_000;

function _freqBounds() {
    let max = FREQ_HF_MAX_HZ;
    if (typeof bands !== 'undefined' && Array.isArray(bands)) {
        for (const b of bands) {
            const end = Number(b && b.end);
            if (Number.isFinite(end) && end > max) max = end;
        }
    }
    return { min: FREQ_MIN_HZ, max };
}

function _clampFreq(hz) {
    const b = _freqBounds();
    return Math.max(b.min, Math.min(b.max, hz));
}

// IC-7300 filter model: FIL1/FIL2/FIL3 selection per mode instead of a
// width-index table.
function _isFil123() {
    const c = _caps();
    return !!(c && c.filter_model === 'fil123');
}

// ── Experimental-model badge (spec 2026-09-12 §6.1) ───────────────────
// A model whose profile has no hardware evidence is labelled in the UI and
// a transmit-disabled notice is surfaced, so an unverified radio never
// looks fully supported and a refused key-up is explained.
function applyCapabilityBadges() {
    const c = _caps();
    const existing = document.getElementById('ft710-exp-badge');
    if (!c || c.verified !== false) {
        if (existing) existing.remove();
        return;
    }
    let badge = existing;
    if (!badge) {
        badge = document.createElement('span');
        badge.id = 'ft710-exp-badge';
        badge.style.cssText =
            'margin-left:6px;padding:1px 6px;border-radius:8px;' +
            'background:var(--accent-dim);color:var(--accent-soft);font-size:11px;vertical-align:middle;';
        badge.textContent = '实验性';
        (document.getElementById('status-bar') || document.body).appendChild(badge);
    }
    badge.title = c.tx_gated
        ? '该机型未硬件实测 — 发射已禁用（设置 MRRC_ALLOW_UNVERIFIED_TX=1 后重启可启用）'
        : '该机型未硬件实测 — 发射已由环境变量放行';
    if (c.tx_gated && typeof showToast === 'function') {
        showToast('未实测机型：发射已禁用。设置 MRRC_ALLOW_UNVERIFIED_TX=1 并重启后可用。', 8000);
    }
}

// FT-710 (ft4222 scope) garbles its stream during TX — pause & banner.
// CI-V 0x27 scopes (IC-7300) keep streaming through TX; render normally.
function _scopePausesOnTx() {
    const c = _caps();
    return !c || c.scope_type !== 'civ27';
}

function tuneBy(delta) {
    const freq = radioState.active_vfo === 'A' ? radioState.vfo_a_freq : radioState.vfo_b_freq;
    const newFreq = _clampFreq(freq + delta);
    const field = radioState.active_vfo === 'A' ? 'freq' : 'vfo_b_freq';
    sendCommand(field, newFreq);
    // Optimistic update
    if (radioState.active_vfo === 'A') {
        radioState.vfo_a_freq = newFreq;
    } else {
        radioState.vfo_b_freq = newFreq;
    }
    renderFrequency();
}

// ── Frequency Display ───────────────────────────────────────────────
function formatFrequency(hz) {
    // Split 7.050.000 Hz into display digits:
    //   f100m f10m f1m . f100k f10k f1k . f100h f10h
    //   1     4    5   .  0     0    0   .  0     0   = 145.000.00 (2 m)
    //   0     7    0   .  5     0    0   .  0     0   = 070.500.00 (HF)
    //
    // The hundreds-of-MHz digit exists for the VHF/UHF models (FT-991A,
    // FTX-1, IC-705); on an HF+6 m radio it stays hidden (see renderFrequency
    // and the `.freq-lead` rule) so the familiar 7-digit layout is unchanged.
    const m100 = Math.floor(hz / 100_000_000) % 10;  // hundreds of MHz
    const m10 = Math.floor(hz / 10_000_000) % 10;   // tens of MHz
    const m1  = Math.floor(hz / 1_000_000) % 10;    // ones of MHz
    const k100 = Math.floor(hz / 100_000) % 10;     // 100s of kHz
    const k10  = Math.floor(hz / 10_000) % 10;      // 10s of kHz
    const k1   = Math.floor(hz / 1_000) % 10;       // 1s of kHz
    const h100 = Math.floor(hz / 100) % 10;         // 100s of Hz
    const h10  = Math.floor(hz / 10) % 10;          // 10s of Hz
    return { m100: String(m100), m10: String(m10), m1: String(m1), k100: String(k100), k10: String(k10), k1: String(k1), h100: String(h100), h10: String(h10) };
}

function renderFrequency() {
    const freq = radioState.active_vfo === 'A' ? radioState.vfo_a_freq : radioState.vfo_b_freq;
    const f = formatFrequency(freq);
    // A radio whose bands reach past 99.999 MHz shows the leading digit always
    // (a real FT-991A has a 9-digit readout); an HF-only model keeps 7 digits.
    const display = document.getElementById('freq-display');
    if (display) display.classList.toggle('wide', _freqBounds().max > 99_999_999);
    setText('f100m', f.m100);
    setText('f10m', f.m10);
    setText('f1m', f.m1);
    setText('f100k', f.k100);
    setText('f10k', f.k10);
    setText('f1k', f.k1);
    setText('f100h', f.h100);
    // Use f10h if available, otherwise add a trailing 0 span id
    const f10h = document.getElementById('f10h');
    if (f10h) f10h.textContent = f.h10;
}

function setText(id, text) {
    const el = document.getElementById(id);
    if (el) el.textContent = text;
}

// ── S-Meter Rendering ───────────────────────────────────────────────
const S_METER_SEGMENTS = [
    { raw: 0, s: 'S0', dbm: -54 },
    { raw: 12, s: 'S1', dbm: -48 },
    { raw: 27, s: 'S2', dbm: -42 },
    { raw: 40, s: 'S3', dbm: -36 },
    { raw: 55, s: 'S4', dbm: -30 },
    { raw: 65, s: 'S5', dbm: -24 },
    { raw: 80, s: 'S6', dbm: -18 },
    { raw: 95, s: 'S7', dbm: -12 },
    { raw: 112, s: 'S8', dbm: -6 },
    { raw: 130, s: 'S9', dbm: 0 },
    { raw: 150, s: '+10', dbm: 10 },
    { raw: 172, s: '+20', dbm: 20 },
    { raw: 190, s: '+30', dbm: 30 },
    { raw: 220, s: '+40', dbm: 40 },
    { raw: 240, s: '+50', dbm: 50 },
    { raw: 255, s: '+60', dbm: 60 },
];

function renderSMeter() {
    const canvas = document.getElementById('smeter-canvas');
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    const w = canvas.width;
    const h = canvas.height;

    ctx.clearRect(0, 0, w, h);

    const raw = radioState.s_meter;
    // Map raw value to position
    const pos = (raw / 255) * w;

    // Background gradient (follows the UI theme: blue S region + red dB region, or legacy amber)
    const pal = UI_THEME_PALETTES[uiTheme] || UI_THEME_PALETTES.blue;
    const bgGrad = ctx.createLinearGradient(0, 0, w, 0);
    pal.smeterStops.forEach((stop) => bgGrad.addColorStop(stop[0], stop[1]));
    ctx.fillStyle = bgGrad;
    ctx.fillRect(0, 2, pos, h - 4);

    // Unfilled portion
    ctx.fillStyle = 'rgba(255,255,255,0.05)';
    ctx.fillRect(pos, 2, w - pos, h - 4);

    // S-unit markers
    ctx.fillStyle = 'rgba(255,255,255,0.3)';
    const marks = [0, 12, 27, 40, 55, 65, 80, 95, 112, 130, 150, 172, 190, 220, 240, 255];
    for (const m of marks) {
        const x = (m / 255) * w;
        ctx.fillRect(x, 0, 1, h);
    }

    // Border
    ctx.strokeStyle = 'rgba(255,255,255,0.15)';
    ctx.lineWidth = 1;
    ctx.strokeRect(0.5, 0.5, w - 1, h - 1);

    // Update text values (dB relative to S9=0, not absolute dBm)
    setText('smeter-value', radioState.s_unit);
    setText('smeter-dbm', radioState.s_meter_dbm.toFixed(0) + ' dB');
}

// ── Meter Rendering ─────────────────────────────────────────────────
function renderMeters() {
    // Power meter — watts (calibrated in backend from RM5 raw 0-255).
    // FT-710 is a 100W radio (110W max on the scale).
    const pwrW = radioState.power_watts || 0;
    const pwrPct = Math.min(100, pwrW / 110 * 100);
    setMeterBar('meter-pwr-bar', pwrPct);
    setText('meter-pwr-val', pwrW.toFixed(1));

    // ALC meter — 0-100% deflection (RM4 raw 0-255).
    const alcPct = radioState.alc_pct || 0;
    setMeterBar('meter-alc-bar', alcPct);
    setText('meter-alc-val', alcPct.toFixed(0));

    // SWR meter — ratio 1.0..9.9 (calibrated in backend from RM6 raw).
    const swrVal = radioState.swr_ratio || 1.0;
    const swrPct = Math.min(100, (swrVal - 1) / 4 * 100);  // 1.0->0%, 5.0->100%
    setMeterBar('meter-swr-bar', swrPct);
    const swrBar = document.getElementById('meter-swr-bar');
    if (swrBar) {
        swrBar.style.background =
            swrVal > 3 ? 'var(--danger)' : swrVal >= 2 ? 'var(--warning)' : 'var(--success)';
    }
    setText('meter-swr-val', swrVal.toFixed(1));

    // Id (drain current) — amps (calibrated from RM7 raw).
    // FT-710 的 RM7 只在发射时响应; 接收时无电流遥测, 显示占位符 "—"
    // （避免 0.0A 误导为故障）。
    const idA = radioState.id_amps || 0;
    const hasId = radioState.id_amps > 0;
    const idPct = Math.min(100, idA / 26 * 100);
    setMeterBar('meter-id-bar', hasId ? idPct : 0);
    setText('meter-id-val', hasId ? idA.toFixed(1) : '—');

    // Vd (drain/supply voltage) — volts (calibrated from RM8 raw).
    const vdV = radioState.vd_volts || 0;
    const vdPct = Math.min(100, vdV / 16 * 100);
    setMeterBar('meter-vd-bar', vdPct);
    setText('meter-vd-val', vdV.toFixed(1));
}

function setMeter(barId, valId, pct, raw) {
    setMeterBar(barId, pct);
    setText(valId, raw);
}

function setMeterBar(barId, pct) {
    const bar = document.getElementById(barId);
    if (bar) {
        bar.style.width = Math.min(100, Math.max(0, pct)) + '%';
    }
}

// ── Instrument sliders: the accent fill tracks the thumb ────────────
// CSS draws the filled part with a gradient driven by --fill (%); these
// helpers keep it in step with the value (user drag *and* server echo).
function _syncRangeFill(el) {
    if (!el || el.type !== 'range') return;
    const min = parseFloat(el.min || '0');
    const max = parseFloat(el.max || '100');
    const val = parseFloat(el.value || '0');
    const pct = max > min ? ((val - min) / (max - min)) * 100 : 0;
    el.style.setProperty('--fill', Math.max(0, Math.min(100, pct)).toFixed(1) + '%');
}
function _bindRangeFill(el) {
    if (!el) return;
    _syncRangeFill(el);
    if (el.dataset.fillBound === '1') return;
    el.dataset.fillBound = '1';
    el.addEventListener('input', () => _syncRangeFill(el));
    el.addEventListener('change', () => _syncRangeFill(el));
}
function _syncAllRangeFills() {
    document.querySelectorAll('input[type="range"]').forEach(_bindRangeFill);
}

// ── Status Bar ──────────────────────────────────────────────────────
function renderStatusBar() {
    setText('status-band', radioState.band_name);
    setText('status-mode', radioState.mode_display);

    const txEl = document.getElementById('status-tx');
    if (txEl) {
        if (radioState.tx_status === 1) {
            txEl.textContent = 'TX';
            txEl.classList.add('tx');
        } else if (radioState.tx_status === 2) {
            txEl.textContent = 'TUNE';
            txEl.classList.add('tx');
        } else {
            txEl.textContent = 'RX';
            txEl.classList.remove('tx');
        }
    }

    const dot = document.querySelector('#status-serial .status-dot');
    if (dot) {
        if (radioState.serial_connected) {
            dot.classList.add('connected');
        } else {
            dot.classList.remove('connected');
        }
    }

    const audioWarn = document.getElementById('status-audio-warn');
    if (audioWarn) {
        audioWarn.style.display = radioState.rx_audio_silent ? '' : 'none';
    }
}

// ── Button Labels ───────────────────────────────────────────────────
const modeCycle = ['LSB', 'USB', 'CW-U', 'AM', 'FM', 'RTTY-L', 'DATA-L'];

function getModeCycle() {
    // Server ui_modes (fullState.modes) is authoritative; the hardcoded
    // FT-710 list is the pre-fullState fallback.  The wire value sent on
    // a mode change is the mode NAME string (server maps name -> number).
    return (uiModes && uiModes.length) ? uiModes : modeCycle;
}

function getNextMode(currentMode) {
    const cycle = getModeCycle();
    const idx = cycle.indexOf(currentMode);
    return cycle[(idx + 1) % cycle.length];
}

function getBandCycle() {
    // Server bands (fullState.bands) are authoritative — a radio without
    // a band simply omits it from the list.  Missing fields (e.g. bsr on
    // Icom) are filled from the FT-710 defaults by name; the hardcoded
    // table is only the pre-fullState fallback.
    if (bands && bands.length) {
        const defaultsByName = new Map(DEFAULT_BAND_CYCLE.map(b => [b.name, b]));
        return bands.map((serverBand) => Object.assign({}, defaultsByName.get(serverBand.name) || {}, serverBand));
    }
    return DEFAULT_BAND_CYCLE;
}

// Dead simple: find current band in the cycle, return the next one.
// Falls off the end → wraps to 160m.  Unknown band → starts at 160m.
function getNextBand(currentBand) {
    const bandList = getBandCycle();
    let idx = bandList.findIndex(b => b.name === currentBand);
    if (idx < 0) idx = 0;   // unknown → 160m is as good a guess as any
    const nextIdx = (idx + 1) % bandList.length;
    return bandList[nextIdx];
}

function _filterTablesFor(modeName) {
    // Server-authoritative tables (fullState.filterTables, from config.py)
    // with the legacy hardcoded copies as fallback.
    const t = window.filterTables;
    let isNarrow;
    if (t && Array.isArray(t.narrowModes)) {
        isNarrow = t.narrowModes.includes(modeName);
    } else {
        isNarrow = ['CW-U','CW-L','RTTY-L','RTTY-U','DATA-L','DATA-U','PSK'].includes(modeName);
    }
    const widths = {};
    const list = t ? (isNarrow ? t.narrow : t.voice) : null;
    if (list) {
        for (const pair of list) widths[pair[0]] = pair[1];
    } else {
        const fullVoice = {1:300,2:400,3:600,4:850,5:1100,6:1200,7:1500,8:1650,9:1800,10:1950,11:2100,12:2250,13:2400,14:2450,15:2500,16:2600,17:2700,18:2800,19:2900,20:3000,21:3200,22:3500,23:4000};
        const fullNarrow = {1:50,2:100,3:150,4:200,5:250,6:300,7:350,8:400,9:450,10:500,11:600,12:800,13:1200,14:1400,15:1700,16:2000,17:2400,18:3000,19:3200,20:3500,21:4000};
        Object.assign(widths, isNarrow ? fullNarrow : fullVoice);
    }
    // A backend whose table is small (SunSDR) supplies its own rotation.
    // The FT-710/Yaesu tables do not, so they keep the curated cycle below.
    let cycle = null;
    if (t) {
        const c = isNarrow ? t.narrowCycle : t.voiceCycle;
        if (Array.isArray(c) && c.length) cycle = c.slice();
    }
    return { widths: widths, isNarrow: isNarrow, cycle: cycle };
}

function getNextFilter(currentIdx, modeName) {
    if (_isFil123()) {
        // FIL1 -> FIL2 -> FIL3 -> FIL1.  The wire value is the 1-based
        // FIL number — civ_controller.set_filter_width accepts 1-3 only.
        return (currentIdx >= 1 && currentIdx < 3) ? currentIdx + 1 : 1;
    }
    // A fixed-width mode has nothing to step through: pressing the button must
    // not invent an SH code the radio would answer with a different width.
    const fixedTables = window.filterTables;
    if (fixedTables && fixedTables.fixed && fixedTables.fixed[modeName]) {
        return currentIdx;
    }
    // Curated filter rotation for the FT-710/Yaesu tables; a backend that
    // supplies voiceCycle/narrowCycle (SunSDR) uses its own order.
    const tables = _filterTablesFor(modeName);
    const isNarrow = tables.isNarrow;
    // Voice: 1.8k / 2.4k / 2.7k / 3k / 4k (WIDE/"无")
    const voiceList = [9, 13, 17, 20, 23];   // → 1800, 2400, 2700, 3000, 4000 Hz
    // Narrow: 150 / 300 / 500 / 1200 / 2400 / 4000
    const narrowList = [3, 6, 10, 13, 17, 21]; // → 150, 300, 500, 1200, 2400, 4000 Hz
    const list = tables.cycle || (isNarrow ? narrowList : voiceList);
    var pos = list.indexOf(currentIdx);
    if (pos < 0 || pos >= list.length - 1) return list[0];
    return list[pos + 1];
}

function getFilterLabel(idx, modeName) {
    if (_isFil123()) {
        // "FIL2" plus the per-mode default width from the server tables
        // (filterTables.filDefaults[mode] = [fil1_hz, fil2_hz, fil3_hz]).
        let label = 'FIL' + idx;
        const t = window.filterTables;
        const defaults = t && t.filDefaults && t.filDefaults[modeName];
        const hz = defaults && defaults[idx - 1];
        if (hz) label += ' ' + (hz >= 1000 ? (hz / 1000).toFixed(1) + 'k' : hz + 'Hz');
        return label;
    }
    // Modes with a fixed IF bandwidth (AM 9 k, FM 16 k …) answer an SH step the
    // radio cannot change, so the step ladder would name a width nobody can
    // reach — the server sends these as filterTables.fixed[mode] (2026-11-16).
    const t = window.filterTables;
    const fixedHz = t && t.fixed && t.fixed[modeName];
    if (fixedHz) return fixedHz >= 1000 ? (fixedHz / 1000).toFixed(1) + 'k' : fixedHz + 'Hz';
    const hz = _filterTablesFor(modeName).widths[idx];
    if (!hz) return '--';
    if (hz === 4000) return '无';
    if (hz >= 1000) return (hz/1000).toFixed(1) + 'k';
    return hz + 'Hz';
}

// ATT/PRE cycle lengths come from capabilities (att_steps/preamp_steps)
// when present; the FT-710 4-step / 3-step cycles are the fallback.
function _attStepCount() {
    const c = _caps();
    return (c && Array.isArray(c.att_steps) && c.att_steps.length) || 4;
}

// Full current-step labels for the quick row, derived from capabilities
// so a tap renders the new value immediately (optimistic render); the
// Android client shows the same strings from the server's *_label.
function _attFullLabel(idx) {
    const c = _caps();
    if (c && Array.isArray(c.att_steps) && c.att_steps.length) {
        const db = c.att_steps[idx];
        return db ? db + 'dB' : 'OFF';
    }
    return {0:'OFF', 1:'6dB', 2:'12dB', 3:'18dB'}[idx] || 'OFF';
}

function _preStepCount() {
    const c = _caps();
    return (c && Array.isArray(c.preamp_steps) && c.preamp_steps.length) || 3;
}

function _preFullLabel(idx) {
    const c = _caps();
    if (c && Array.isArray(c.preamp_steps) && c.preamp_steps.length) {
        return String(c.preamp_steps[idx] || 'OFF');
    }
    return {0:'OFF', 1:'AMP1', 2:'AMP2'}[idx] || 'OFF';
}

const RX_SOURCE_CYCLE = ['both', 'main', 'sub'];
const RX_SOURCE_LABELS = { both: 'MIX', main: 'MAIN', sub: 'SUB' };

function renderRxButton() {
    // 双接收机型才有：服务端在 fullState / 推送里给 rxSource，空串表示这台
    // 后端没有第二路（声卡机型），按钮直接隐藏。
    const btn = document.getElementById('btn-rx');
    if (!btn) return;
    const supported = typeof rxSource === 'string' && rxSource !== '';
    btn.hidden = !supported;
    if (!supported) return;
    btn.textContent = RX_SOURCE_LABELS[rxSource] || rxSource.toUpperCase();
    btn.title = rxSource === 'both'
        ? '当前两路混在一起（滤波器只作用于 MAIN）——点击只听 MAIN'
        : (rxSource === 'main'
            ? '只听 MAIN —— 点击只听 SUB'
            : '只听 SUB —— 点击回到两路混合');
}

function nextRxSource() {
    const pos = RX_SOURCE_CYCLE.indexOf(rxSource);
    return RX_SOURCE_CYCLE[(pos < 0 ? 0 : pos + 1) % RX_SOURCE_CYCLE.length];
}

function renderButtonLabels() {
    // The quick row shows the radio's CURRENT state (a tap cycles to the
    // next step) — Android parity: the row answers "where am I now".
    const modeName = radioState.mode_name;
    setText('btn-mode', modeName);
    document.getElementById('btn-mode').dataset.current = modeName;

    const bandName = radioState.band_name;
    setText('btn-band', bandName);
    document.getElementById('btn-band').dataset.current = bandName;

    setText('btn-filter', getFilterLabel(radioState.filter_width, modeName));
    document.getElementById('btn-filter').dataset.current = radioState.filter_width;

    setText('btn-att', _attFullLabel(radioState.attenuator));
    renderRxButton();
    setText('btn-pre', _preFullLabel(radioState.preamp));
}

// ── Toggle States ───────────────────────────────────────────────────
function renderToggles() {
    setDspBtn('dsp-nr', radioState.noise_reduction);
    setDspBtn('dsp-nb', radioState.noise_blanker);
    setDspBtn('dsp-an', radioState.auto_notch);
    setDspBtn('dsp-comp', radioState.compressor);
    setDspBtn('dsp-atu', radioState.tuner_status > 0);
}

function setDspBtn(id, active) {
    const el = document.getElementById(id);
    if (el) el.classList.toggle('on', active);
}

// ── Sliders ─────────────────────────────────────────────────────────
function renderSliders() {
    // NOTE: the AF slider is browser-side playback volume (cookie),
    // NOT the radio's AF gain — it is intentionally not rendered from
    // radio state, or the CAT poll would fight the user's setting.
    setSlider('slider-rfpower', 'val-rfpower', radioState.rf_power);
    // Settings-panel slider: skip the echo while the user is dragging,
    // or the poll would snap the thumb back mid-drag.
    const pSlider = document.getElementById('slider-rfpower-p');
    if (pSlider && pSlider.dataset.dragging !== '1') {
        pSlider.value = radioState.rf_power;
        _syncRangeFill(pSlider);
        setText('val-rfpower-p', radioState.rf_power);
    }
    // RF Gain (RG 0-255) shown as 0-100% on the slider.
    setSlider('slider-rfgain', 'val-rfgain',
        Math.round((radioState.rf_gain ?? 255) / 255 * 100));
    // SQL：0 = 常开，它是合法值（SSB 就在这个位置）。FT-710 / Yaesu 自 v1.28.27
    // 起每 2 s 回读 `SQ0`、Icom 每 5 s 回读 —— 回读一到就把拇指推到真值（拖动中让路），
    // 并把同一个值记进 cookie，使下次打开弹窗从真值而不是历史值开始。
    const sqlSlider = document.getElementById('slider-sql');
    const sqlState = typeof radioState.squelch === 'number' ? radioState.squelch : null;
    if (sqlSlider && sqlState !== null && sqlSlider.dataset.dragging !== '1' &&
        Number(sqlSlider.value) !== sqlState) {
        setSlider('slider-sql', 'val-sql', sqlState);
        try {
            FT710Settings.setCookie('ft710_sql', String(sqlState));
        } catch (e) { /* cookie 写不进去不影响控制 */ }
    }
}

function setSlider(sliderId, valId, value) {
    const slider = document.getElementById(sliderId);
    const val = document.getElementById(valId);
    if (slider) slider.value = value;
    if (slider) _syncRangeFill(slider);
    if (val) val.textContent = value;
}

// ── VFO Buttons ─────────────────────────────────────────────────────
function renderVFOButtons() {
    const vfoa = document.getElementById('btn-vfoa');
    const vfob = document.getElementById('btn-vfob');
    if (vfoa) vfoa.classList.toggle('active', radioState.active_vfo === 'A');
    if (vfob) vfob.classList.toggle('active', radioState.active_vfo === 'B');

    const splitBtn = document.getElementById('btn-split');
    if (splitBtn) splitBtn.classList.toggle('split-on', radioState.split);

    const vfoInd = document.getElementById('vfo-indicator');
    if (vfoInd) vfoInd.textContent = 'VFO-' + radioState.active_vfo;
}

// ── Memory Channels ─────────────────────────────────────────────────
function renderMemoryChannels() {
    document.querySelectorAll('.mem-btn').forEach(btn => {
        const idx = parseInt(btn.dataset.mem);
        const ch = memChannels[idx];
        const freqEl = btn.querySelector('.mem-freq');
        if (freqEl) {
            if (ch && ch.freq) {
                freqEl.textContent = (ch.freq / 1e6).toFixed(3);
                btn.title = ch.label || '';
            } else {
                freqEl.textContent = '---';
                btn.title = '';
            }
        }
    });
}

// ── PTT Visual ──────────────────────────────────────────────────────
function renderPTTState() {
    const btn = document.getElementById('btn-ptt');
    if (btn) {
        btn.classList.toggle('tx-active', radioState.is_transmitting);
    }
    const tuneBtn = document.getElementById('btn-tune');
    if (tuneBtn) {
        tuneBtn.classList.toggle('tune-active', radioState.tx_status === 2);
    }
    // Re-apply RX gain: dim during TX/TUNE, restore on RX. This is the
    // single chokepoint reached by both the optimistic PTT handlers and
    // server-driven stateUpdate / the PTT watchdog's forced-RX path.
    if (typeof _applyAfGainToAudioNode === 'function') _applyAfGainToAudioNode();
    renderRecordingState();
    renderCqState();
}

// ── REC button: server-side session (spec 2026-09-12 §7) ─────────────
// The button mirrors the server's session state, which is broadcast to
// every client, so two browsers always agree; the caption and the elapsed
// time come from the server snapshot rather than a local timer.
function renderRecordingState() {
    const recordBtn = document.getElementById('btn-record');
    if (!recordBtn) return;
    const rec = (radioState && radioState.recording) || { recording: false };
    recordBtn.disabled = false;
    recordBtn.classList.toggle('record-active', !!rec.recording);
    recordBtn.textContent = rec.recording ? 'STOP' : 'REC';
    const dropped = Number(rec.dropped) || 0;
    recordBtn.title = rec.recording
        ? '服务端录制中（RX+TX，MP3 16 kHz）· 已录 ' + _formatDuration(rec.duration || 0)
            + (dropped ? ' · ⚠ 已丢 ' + dropped + ' 块（请检查磁盘/负载）' : '')
        : '服务端录制：点击开始，录音保存在服务端并可回放/下载';
}

// ── CQ button: server-side one-shot call (spec 2026-09-13 §5) ────────
// The server plays the recording and owns the carrier, so the button only
// mirrors `cqState` — every client sees the same call, and a page reload
// during a call resumes rendering it instead of inventing a local timer.
function renderCqState() {
    const cqBtn = document.getElementById('btn-cq');
    if (!cqBtn) return;
    const cq = (radioState && radioState.cq) || { state: 'idle' };
    const calling = cq.state === 'calling';
    const gated = !!(radioCapabilities && radioCapabilities.tx_gated);
    cqBtn.disabled = gated && !calling;
    cqBtn.classList.toggle('cq-active', calling);
    cqBtn.textContent = calling ? 'STOP' : 'CQ';
    let title;
    if (gated) {
        title = '此型号未经过发射验证，CQ 已禁用（服务端可用 MRRC_ALLOW_UNVERIFIED_TX=1 解除）';
    } else if (calling) {
        title = 'CQ 呼叫中 · 已播 ' + (cq.frames_sent || 0) + ' 帧'
            + (cq.started_by ? ' · 发起端 ' + cq.started_by : '')
            + ' · 点击停止（立即松开载波）';
    } else if (cq.state === 'complete') {
        title = 'CQ 呼叫已完成 · 点击再次呼叫';
    } else if (cq.state === 'aborted') {
        title = 'CQ 已中止（' + _cqReasonText(cq.reason) + '） · 点击再次呼叫';
    } else {
        title = '一键 CQ：服务端自动按 PTT、播送内置 CQ 录音并松开（再次点击可重复）';
    }
    cqBtn.title = title;
    // While the CQ player owns the carrier a manual key-up is refused by the
    // server (spec §6); the button reflects that instead of fighting it.
    const pttBtn = document.getElementById('btn-ptt');
    if (pttBtn) pttBtn.disabled = calling;
}

function _cqReasonText(reason) {
    switch (reason) {
        case 'aborted_by_user': return '手动停止';
        case 'client_gone': return '发起端已断开';
        case 'unkeyed': return '载波被外部释放';
        case 'shutdown': return '服务端退出';
        case 'watchdog': return '超过最大发射时长';
        default: return reason || '未知原因';
    }
}

function _formatDuration(seconds) {
    const total = Math.max(0, Math.floor(seconds || 0));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const sec = total % 60;
    const mm = String(m).padStart(2, '0');
    const ss = String(sec).padStart(2, '0');
    return h > 0 ? h + ':' + mm + ':' + ss : mm + ':' + ss;
}

function _formatBytes(bytes) {
    const n = Number(bytes) || 0;
    if (n < 1024) return n + ' B';
    if (n < 1048576) return (n / 1024).toFixed(1) + ' KB';
    if (n < 1073741824) return (n / 1048576).toFixed(1) + ' MB';
    return (n / 1073741824).toFixed(2) + ' GB';
}

function renderFFTPlot(wf1) {
    const canvas = document.getElementById('fft-canvas');
    if (!canvas) return;
    if (canvas.width < 100 || canvas.height < 5) return;

    const ctx = canvas.getContext('2d');
    const w = canvas.width;
    const h = canvas.height;

    // Clear
    ctx.clearRect(0, 0, w, h);

    // ── Grid lines ────────────────────────────────────────────────
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.08)';
    ctx.lineWidth = 0.5;
    ctx.shadowBlur = 0;
    // Horizontal reference lines at 25%, 50%, 75% amplitude
    for (let pct = 0.25; pct <= 0.75; pct += 0.25) {
        const gy = Math.round(h - pct * h) + 0.5;
        ctx.beginPath();
        ctx.moveTo(0, gy);
        ctx.lineTo(w, gy);
        ctx.stroke();
    }
    // Vertical lines at frequency tick positions
    const spanHz = _scopeSpanHz(radioState.scope_span);
    const vfoFreq = radioState.active_freq ||
        (radioState.active_vfo === 'B' ? radioState.vfo_b_freq : radioState.vfo_a_freq) ||
        14200000;
    const range = _computeFreqRange(vfoFreq, spanHz);
    const step = _freqStep(spanHz);
    const firstMark = Math.floor(range.leftEdge / step) * step;
    for (let f = firstMark; f <= range.rightEdge; f += step) {
        const vx = Math.round(((f - range.leftEdge) / spanHz) * w) + 0.5;
        if (vx < 0 || vx > w) continue;
        ctx.beginPath();
        ctx.moveTo(vx, 0);
        ctx.lineTo(vx, h);
        ctx.stroke();
    }

    // Shared floor/ceiling from scope display settings
    const floor = scopeFloor;
    const ceil = scopeCeil;
    const dynRange = Math.max(1, ceil - floor);

    // ── EMA smoothing: slow decay for stable FFT display ──────────
    const alpha = 0.30;  // blend 30% new data per frame
    const srcLen = wf1.length;
    if (!fftSmooth || fftSmooth.length !== srcLen) {
        // Initialize on first frame or size change
        fftSmooth = new Float32Array(wf1);
    } else {
        for (let i = 0; i < srcLen; i++) {
            fftSmooth[i] = fftSmooth[i] * (1 - alpha) + wf1[i] * alpha;
        }
    }

    // Build polyline path from smoothed data
    ctx.beginPath();
    let firstPoint = true;
    for (let x = 0; x < w; x++) {
        const srcPos = (x / w) * srcLen;
        const srcIdx = Math.floor(srcPos);
        const frac = srcPos - srcIdx;
        const v1 = fftSmooth[srcIdx] || 0;
        const v2 = (srcIdx + 1 < srcLen) ? fftSmooth[srcIdx + 1] : v1;
        const raw = v1 + (v2 - v1) * frac;

        const mapped = (raw - floor) / dynRange;
        const boost = 2.0;  // 2× amplitude boost for FFT plot
        const clamped = Math.max(0, Math.min(1, mapped * boost));
        // Invert Y: top = ceil (low y), bottom = floor (high y)
        const y = h - clamped * h;

        if (firstPoint) {
            ctx.moveTo(x + 0.5, y);
            firstPoint = false;
        } else {
            ctx.lineTo(x + 0.5, y);
        }
    }

    // Stroke with subtle glow
    const fftPal = UI_THEME_PALETTES[uiTheme] || UI_THEME_PALETTES.blue;
    ctx.strokeStyle = fftPal.fftTrace;
    ctx.lineWidth = 1.0;
    ctx.shadowColor = fftPal.fftGlow;
    ctx.shadowBlur = 2;
    ctx.stroke();

    // Reset shadow to avoid affecting other canvas draws
    ctx.shadowBlur = 0;
}

// ── Waterfall Rendering ─────────────────────────────────────────────
const WF_HISTORY = 120; // rows of waterfall history
let waterfallHistory = [];
let waterfallInitialized = false;

// ── Scope display settings (persisted in cookies) ──────────
let scopeFloor = parseInt(getStored('scopeFloor', '5'));
let scopeCeil = parseInt(getStored('scopeCeil', '220'));
let scopeTheme = getStored('scopeTheme', 'jet');
// Spectrum bandwidth tier: sent to the server as spectrumCaps on connect and
// re-sent on change (server-side gating, so no socket reopen is needed).
let scopeProfile = getStored('scopeProfile', 'high');
let fftSmooth = null;  // EMA-smoothed FFT buffer for slow decay

// ── UI themes (☰ menu → Theme; default Instrument Blue, legacy Amber) ──
// CSS tokens live in ft710.css (:root / :root[data-theme="amber"]); canvas
// renderers cannot read CSS variables at 30 fps, so their few colours are
// mirrored here (keep in sync with the CSS palette).
const UI_THEME_PALETTES = {
    blue: {
        smeterStops: [[0, '#3d8bff'], [0.5, '#6eaaff'], [0.51, '#e8392e'], [1, '#e8392e']],
        fftTrace: '#6eaaff',
        fftGlow: 'rgba(61, 139, 255, 0.55)',
    },
    amber: {
        smeterStops: [[0, '#22c55e'], [0.3, '#22c55e'], [0.5, '#eab308'], [0.7, '#f59e0b'], [1, '#ef4444']],
        fftTrace: '#06b6d4',
        fftGlow: 'rgba(6, 182, 212, 0.6)',
    },
};
let uiTheme = getStored('uiTheme', 'blue');
if (!UI_THEME_PALETTES[uiTheme]) uiTheme = 'blue';
const THEME_JS = {};
function readThemeColors() {
    const cs = getComputedStyle(document.documentElement);
    const r = (name, fallback) => (cs.getPropertyValue(name).trim() || fallback);
    THEME_JS.danger = r('--danger', '#e8392e');
    THEME_JS.success = r('--success', '#3fd07a');
    THEME_JS.warning = r('--warning', '#eab308');
    THEME_JS.accent = r('--accent', '#3d8bff');
    THEME_JS.accentHi = r('--accent-hi', '#6eaaff');
    THEME_JS.textSecondary = r('--text-secondary', '#9aa0aa');
    THEME_JS.border = r('--border', '#1d2026');
    THEME_JS.bgPrimary = r('--bg-primary', '#030304');
}
function applyUiTheme(theme) {
    uiTheme = UI_THEME_PALETTES[theme] ? theme : 'blue';
    document.documentElement.setAttribute('data-theme', uiTheme);
    readThemeColors();
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', THEME_JS.bgPrimary || '#030304');
}
applyUiTheme(uiTheme);

function getStored(key, fallback) {
    const v = FT710Settings.getCookie('ft710_' + key);
    return v !== null ? v : fallback;
}
function setStored(key, val) {
    FT710Settings.setCookie('ft710_' + key, String(val));
}

// Spectrum / waterfall canvas heights (pixels).  null means "use responsive
// default" (mobile vs desktop CSS).  Stored so a user-chosen height survives
// reloads; sliders in the off-canvas menu expose both values.
function _getFftHeight() {
    const v = getStored('fftHeight', null);
    if (v !== null) {
        const n = parseInt(v);
        if (!isNaN(n) && n >= 20) return n;
    }
    return _isDesktopLayout() ? 40 : 22;
}
function _getWfHeight() {
    const v = getStored('wfHeight', null);
    if (v !== null) {
        const n = parseInt(v);
        if (!isNaN(n) && n >= 30) return n;
    }
    return _isDesktopLayout() ? 80 : 45;
}
function applyScopeHeights() {
    const fftCanvas = document.getElementById('fft-canvas');
    const wfCanvas = document.getElementById('waterfall-canvas');
    if (!fftCanvas || !wfCanvas) return;
    const fftH = _getFftHeight();
    const wfH = _getWfHeight();
    const fftChanged = fftCanvas.height !== fftH;
    const wfChanged = wfCanvas.height !== wfH;
    fftCanvas.style.height = fftH + 'px';
    fftCanvas.height = fftH;
    wfCanvas.style.height = wfH + 'px';
    wfCanvas.height = wfH;
    if (fftChanged) {
        const ctx = fftCanvas.getContext('2d');
        ctx.clearRect(0, 0, fftCanvas.width, fftH);
    }
    if (wfChanged) {
        waterfallHistory = [];
        const ctx = wfCanvas.getContext('2d');
        ctx.clearRect(0, 0, wfCanvas.width, wfH);
    }
}

// ── Color palettes (matching wfview QCustomPlot themes) ───────────
const WF_PALETTES = {
    // Jet: black → dark blue → blue → cyan → green → yellow → red (classic)
    jet: (v) => {
        let r, g, b;
        if (v < 0.125) { const u = v / 0.125; r = 0; g = 0; b = Math.floor(128 + u * 127); }
        else if (v < 0.375) { const u = (v - 0.125) / 0.25; r = 0; g = Math.floor(u * 255); b = 255; }
        else if (v < 0.625) { const u = (v - 0.375) / 0.25; r = Math.floor(u * 255); g = 255; b = Math.floor(255 * (1 - u)); }
        else if (v < 0.875) { const u = (v - 0.625) / 0.25; r = 255; g = Math.floor(255 * (1 - u)); b = 0; }
        else { const u = (v - 0.875) / 0.125; r = Math.floor(255 * (1 - u * 0.5)); g = 0; b = 0; }
        return [r, g, b];
    },
    // Hot: black → red → orange → yellow → white
    hot: (v) => {
        let r, g, b;
        if (v < 0.33) { const u = v / 0.33; r = Math.floor(u * 255); g = 0; b = 0; }
        else if (v < 0.66) { const u = (v - 0.33) / 0.33; r = 255; g = Math.floor(u * 255); b = 0; }
        else { const u = (v - 0.66) / 0.34; r = 255; g = 255; b = Math.floor(u * 255); }
        return [r, g, b];
    },
    // Cold: black → dark blue → cyan → white
    cold: (v) => {
        let r, g, b;
        if (v < 0.5) { const u = v / 0.5; r = 0; g = Math.floor(u * 200); b = Math.floor(40 + u * 215); }
        else { const u = (v - 0.5) / 0.5; r = Math.floor(u * 255); g = Math.floor(200 + u * 55); b = 255; }
        return [r, g, b];
    },
    // Thermal: black → dark red → orange → yellow → white
    thermal: (v) => {
        let r, g, b;
        if (v < 0.25) { const u = v / 0.25; r = Math.floor(60 + u * 140); g = 0; b = 0; }
        else if (v < 0.5) { const u = (v - 0.25) / 0.25; r = Math.floor(200 + u * 55); g = Math.floor(u * 180); b = 0; }
        else if (v < 0.75) { const u = (v - 0.5) / 0.25; r = 255; g = Math.floor(180 + u * 75); b = Math.floor(u * 200); }
        else { const u = (v - 0.75) / 0.25; r = 255; g = 255; b = Math.floor(200 + u * 55); }
        return [r, g, b];
    },
    // Night: black → blue → purple → white (low-light friendly)
    night: (v) => {
        let r, g, b;
        if (v < 0.33) { const u = v / 0.33; r = 0; g = 0; b = Math.floor(u * 128); }
        else if (v < 0.66) { const u = (v - 0.33) / 0.33; r = Math.floor(u * 180); g = 0; b = Math.floor(128 + u * 127); }
        else { const u = (v - 0.66) / 0.34; r = Math.floor(180 + u * 75); g = Math.floor(u * 200); b = 255; }
        return [r, g, b];
    },
    // Gray: black → gray → white (monochrome)
    gray: (v) => {
        var val = Math.floor(v * 255);
        return [val, val, val];
    },
};

// Legacy palette (kept for reference — matches original hardcoded colors)
const WF_PALETTE_LEGACY = (v) => [
        Math.floor(v * v * 180),
        Math.floor(v * v * v * 255),
        Math.floor(5 + v * 250)
    ];

const SCOPE_SPAN_HZ = {
    0: 1000,
    1: 2000,
    2: 5000,
    3: 10000,
    4: 20000,
    5: 50000,
    6: 100000,
    7: 200000,
    8: 500000,
    9: 1000000,
};

// Span table (idx -> FULL-width Hz) rebuilt from capabilities.scope_spans
// on fullState; null = use the hardcoded FT-710 table above.  JSON keys
// arrive as strings and are normalized to ints.  CI-V (0x27) scopes send
// the HALF span ("±100 kHz" = 200 kHz total), so those entries double.
let _capSpanTable = null;

function _rebuildSpanTable(c) {
    _capSpanTable = null;
    if (!c || !c.scope_spans) return;
    // 有些后端发布的是**半宽**（±x），有些是全宽。civ27（Icom 0x27）和
    // lan_iq（SunSDR 的 IQ 流）都是半宽 = 采样率/2；Flex 的 pan 给的是全宽。
    const half = c.scope_type === 'civ27' || c.scope_type === 'lan_iq';
    const table = {};
    for (const k of Object.keys(c.scope_spans)) {
        const entry = c.scope_spans[k];
        const hz = (entry && typeof entry === 'object') ? entry.freq : entry;
        if (typeof hz === 'number' && hz > 0) {
            table[parseInt(k)] = half ? hz * 2 : hz;
        }
    }
    if (Object.keys(table).length) _capSpanTable = table;
}

function _scopeSpanHz(idx) {
    const table = _capSpanTable || SCOPE_SPAN_HZ;
    return table[idx] || 100000;
}

function _isDesktopLayout() {
    return !!(window.matchMedia && window.matchMedia('(min-width: 768px)').matches);
}

function initWaterfall() {
    const canvas = document.getElementById('waterfall-canvas');
    if (!canvas) return;
    const rect = canvas.parentElement.getBoundingClientRect();
    const w = Math.max(100, rect.width - 8); // Minimum 100px wide
    canvas.width = w;

    // Size FFT canvas to match width
    const fftCanvas = document.getElementById('fft-canvas');
    if (fftCanvas) fftCanvas.width = w;

    // Apply user-configured or responsive default heights
    applyScopeHeights();

    waterfallHistory = [];
    waterfallInitialized = true;
}

function ensureWaterfallInitialized() {
    if (!waterfallInitialized) {
        initWaterfall();
    }
    // Re-check canvas size — layout may have changed
    const canvas = document.getElementById('waterfall-canvas');
    if (canvas && canvas.width < 100) {
        const rect = canvas.parentElement.getBoundingClientRect();
        if (rect.width > 100) {
            initWaterfall();
        }
    }
}

// Re-init on viewport resize / rotation (debounced)
let _wfResizeTimer = null;
window.addEventListener('resize', () => {
    clearTimeout(_wfResizeTimer);
    _wfResizeTimer = setTimeout(() => {
        const canvas = document.getElementById('waterfall-canvas');
        if (!canvas || !waterfallInitialized) return;
        const rect = canvas.parentElement.getBoundingClientRect();
        const targetW = Math.max(100, rect.width - 8);
        const hasCustomHeight = getStored('fftHeight', null) !== null ||
                                getStored('wfHeight', null) !== null;
        const targetH = _getWfHeight();
        if (Math.abs(canvas.width - targetW) > 4 ||
            (!hasCustomHeight && canvas.height !== targetH)) {
            initWaterfall();
        }
    }, 250);
});

function renderWaterfallRow(wf1) {
    ensureWaterfallInitialized();

    // Draw FFT spectrum line plot above waterfall
    renderFFTPlot(wf1);

    const canvas = document.getElementById('waterfall-canvas');
    if (!canvas) return;
    if (canvas.width < 100 || canvas.height < 10) return;

    const ctx = canvas.getContext('2d');
    const w = canvas.width;
    const h = canvas.height;

    // Radio disconnected: the fallback spectrum is a flat ~zero floor which
    // renders as a black void that looks like a UI failure. Say so instead.
    // Only show the red banner once the radio WS is up and confirms the
    // radio is gone — during page load / WS reconnect the radio WS has not
    // delivered fullState yet and serial_connected is still its initial
    // false, which would otherwise flash a false "电台未连接" (2026-08-15
    // field report: banner flashed on channel switch / tune while healthy).
    if (radioState.ws_connected && !radioState.serial_connected) {
        console.warn('[spectrum] radio WS up but serial_connected=false',
            JSON.stringify({ ws: radioState.ws_connected, serial: radioState.serial_connected }));
        ctx.clearRect(0, 0, w, h);
        ctx.fillStyle = 'rgba(232, 57, 46, 0.85)';
        ctx.font = 'bold 13px monospace';
        ctx.textAlign = 'center';
        ctx.fillText('电台未连接 — 检查 USB / 电源', w / 2, h / 2 + 4);
        const fftCanvas = document.getElementById('fft-canvas');
        if (fftCanvas) {
            const fctx = fftCanvas.getContext('2d');
            fctx.clearRect(0, 0, fftCanvas.width, fftCanvas.height);
        }
        return;
    }
    // wsRadio not up yet (page load / reconnect): neutral placeholder, not
    // an error banner — the spectrum WS often connects before fullState.
    if (!radioState.ws_connected) {
        ctx.clearRect(0, 0, w, h);
        ctx.fillStyle = 'rgba(154, 160, 170, 0.7)';
        ctx.font = 'bold 13px monospace';
        ctx.textAlign = 'center';
        ctx.fillText('频谱连接中…', w / 2, h / 2 + 4);
        return;
    }

    // Transmitting: the FT-710 garbles its scope stream during TX (the
    // server pauses SPI reads). Show a notice instead of stale data.
    // CI-V 0x27 scopes (IC-7300) keep streaming through TX — no pause.
    if (radioState.tx_status !== 0 && _scopePausesOnTx()) {
        ctx.clearRect(0, 0, w, h);
        ctx.fillStyle = 'rgba(232, 57, 46, 0.85)';
        ctx.font = 'bold 13px monospace';
        ctx.textAlign = 'center';
        ctx.fillText('TX 发射中 — 频谱暂停', w / 2, h / 2 + 4);
        const fftCanvas = document.getElementById('fft-canvas');
        if (fftCanvas) {
            const fctx = fftCanvas.getContext('2d');
            fctx.clearRect(0, 0, fftCanvas.width, fftCanvas.height);
        }
        return;
    }

    // Scroll canvas content DOWN by 1px: the newest row is drawn at the top (y=0)
    // and history flows downwards, which is the 从上到下 direction operators here
    // expect. Same self-draw as before — the browser snapshots the source, so the
    // overlapping copy does not smear.
    ctx.drawImage(canvas, 0, 0, w, h - 1, 0, 1, w, h - 1);

    // ── Color palette & floor/ceiling ────────────────────────────
    const palette = WF_PALETTES[scopeTheme] || WF_PALETTES.jet;
    const floor = scopeFloor;
    const ceil = scopeCeil;
    const dynRange = Math.max(1, ceil - floor);

    // Draw new row at the top (1px high)
    const srcLen = wf1.length;
    for (let x = 0; x < w; x++) {
        // Linear interpolation from source data to canvas width
        const srcPos = (x / w) * srcLen;
        const srcIdx = Math.floor(srcPos);
        const frac = srcPos - srcIdx;
        const v1 = wf1[srcIdx] || 0;
        const v2 = (srcIdx + 1 < srcLen) ? wf1[srcIdx + 1] : v1;
        const raw = v1 + (v2 - v1) * frac;

        // Apply floor/ceiling mapping: remap [floor, ceil] → [0, 1]
        const mapped = (raw - floor) / dynRange;
        const v = Math.max(0, Math.min(1, mapped));

        // Apply color palette
        const [r, g, b] = palette(v);
        ctx.fillStyle = 'rgb(' + r + ',' + g + ',' + b + ')';
        ctx.fillRect(x, 0, 1, 1);
    }

    // VFO 红线的位置 = 它在这段跨度里的比例。CENTER 模式（FT-710/CI-V）下就是正中；
    // FlexRadio 的 pan 可以被点走/被别的客户端移动，那时红线**必须**跟着偏，否则
    // 用户看到的"信号在哪里"与声音对不上（2026-11-16）。
    const axis = _scopeAxis();
    const vfoX = axis.vfoRatio * w;
    if (vfoX >= 0 && vfoX <= w) {
        const vx = Math.round(vfoX) + 0.5;
        // 0.2 是亚像素：Retina 上也只画出 ~40% 透明度的发丝线，几乎看不见。
        // 1.0（CSS px）才是一条清晰的线；要更粗就继续往上加。
        ctx.strokeStyle = 'rgba(232, 57, 46, 0.6)';
        ctx.lineWidth = 1.0;
        ctx.beginPath();
        ctx.moveTo(vx, 0);
        ctx.lineTo(vx, h);
        ctx.stroke();
    }

    // Update frequency scale.  `range` 原本只在 renderFFTPlot 里算过，
    // 这里直接引用会抛 "range is not defined"（瀑布每帧都崩，2026-12-07）。
    const _spanHz = _scopeSpanHz(radioState.scope_span);
    const _vfoFreq = radioState.active_freq ||
        (radioState.active_vfo === 'B' ? radioState.vfo_b_freq : radioState.vfo_a_freq) ||
        14200000;
    renderFreqScale(w, _computeFreqRange(_vfoFreq, _spanHz));
}

function renderFreqScale(canvasWidth, range) {
    const scaleCanvas = document.getElementById('freq-scale-canvas');
    if (!scaleCanvas) return;
    scaleCanvas.width = canvasWidth;
    const ctx = scaleCanvas.getContext('2d');
    const w = scaleCanvas.width;
    ctx.fillStyle = THEME_JS.bgPrimary || '#030304';
    ctx.fillRect(0, 0, w, 20);

    const spanHz = range.rightEdge - range.leftEdge;
    const vfoFreq = range.centerFreq;
    const startFreq = range.leftEdge;

    // Adaptive step size — roughly 8-12 marks across the canvas width.
    const step = _freqStep(spanHz);
    const firstMark = Math.floor(startFreq / step) * step;

    // Tick marks and labels
    ctx.font = '9px monospace';
    for (let f = firstMark; f <= startFreq + spanHz; f += step) {
        const x = ((f - startFreq) / spanHz) * w;
        if (x < 0 || x > w) continue;

        // Tick line
        ctx.strokeStyle = THEME_JS.border;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(Math.round(x) + 0.5, 0);
        ctx.lineTo(Math.round(x) + 0.5, 4);
        ctx.stroke();

        // Label
        ctx.fillStyle = THEME_JS.textSecondary;
        ctx.textAlign = 'center';
        ctx.fillText(_formatFreqLabel(f, step), Math.round(x), 15);
    }

    // VFO marker on the scale (red triangle + label)
    const vfoX = ((vfoFreq - startFreq) / spanHz) * w;
    if (vfoX >= 0 && vfoX <= w) {
        const vx = Math.round(vfoX);
        // Red marker triangle
        ctx.fillStyle = THEME_JS.danger;
        ctx.beginPath();
        ctx.moveTo(vx, 0);
        ctx.lineTo(vx - 4, 6);
        ctx.lineTo(vx + 4, 6);
        ctx.closePath();
        ctx.fill();
        // Label above scale
        ctx.fillStyle = THEME_JS.danger;
        ctx.font = 'bold 9px monospace';
        ctx.textAlign = 'center';
        ctx.fillText((vfoFreq / 1e6).toFixed(3), vx, 20);
    }
}

// ── Frequency scale helpers ──────────────────────────────────────────

function _freqStep(spanHz) {
    if (spanHz <= 2000)       return 200;
    else if (spanHz <= 5000)  return 500;
    else if (spanHz <= 10000)  return 1000;
    else if (spanHz <= 25000)  return 2500;
    else if (spanHz <= 50000)  return 5000;
    else if (spanHz <= 100000) return 10000;
    else if (spanHz <= 200000) return 25000;
    else if (spanHz <= 500000) return 50000;
    else                       return 100000;
}

function _formatFreqLabel(freqHz, step) {
    if (step < 1000) {
        // 200/500 Hz steps — kHz with one decimal
        return (freqHz / 1000).toFixed(1) + 'k';
    } else if (step <= 5000) {
        // 1–5 kHz steps — integer kHz
        return (freqHz / 1000).toFixed(0) + 'k';
    } else if (step <= 25000) {
        // 10–25 kHz steps — MHz with two decimals
        return (freqHz / 1e6).toFixed(2);
    } else {
        // 50–100 kHz steps — MHz with three decimals
        return (freqHz / 1e6).toFixed(3);
    }
}

// ── Frequency range helper (VFO‑centred) ─────────────────────────
//
// The server always initialises the scope to CENTER mode (EX040200).
// In CENTER mode the scope display is centred on VFO‑A, so the VFO
// frequency *is* the scope centre.  Computing everything from the VFO
// and span alone is simpler and more accurate than relying on the
// scope frame's scope_start_freq, which arrives on a different async
// path and lags behind the CAT‑polled VFO after tuning.
// 频谱/瀑布的横轴：**以后端给的实际起点为准**。
// FT-710/IC-7300 的 scope 是 CENTER 模式（永远以 VFO 居中），所以从 VFO 推是对的；
// 但 FlexRadio 的 panadapter 是电台侧的独立对象：点瀑布里的信号（autopan=0）时 VFO
// 会离开中心，另一个客户端也能移动 pan，电台还可能把带宽夹住 —— 这时按"VFO 居中"
// 画，刻度、VFO 红线、点击调谐全部会整条错位（2026-11-16 现场）。
// 能力位 `scope_axis_from_pan` 由后端给出，`scope_start_freq` 每帧随状态推送。
function _scopeAxis() {
    const spanHz = _scopeSpanHz(radioState.scope_span) || 1;
    const vfoFreq = radioState.active_freq ||
        (radioState.active_vfo === 'B' ? radioState.vfo_b_freq : radioState.vfo_a_freq) ||
        14200000;
    const caps = _caps();
    const panStart = Number(radioState.scope_start_freq);
    const fromPan = !!(caps && caps.scope_axis_from_pan) &&
        Number.isFinite(panStart) && panStart > 0;
    const leftEdge = fromPan ? panStart : vfoFreq - spanHz / 2;
    return {
        spanHz: spanHz,
        vfoFreq: vfoFreq,
        leftEdge: leftEdge,
        centerFreq: leftEdge + spanHz / 2,
        rightEdge: leftEdge + spanHz,
        // VFO 在画布上的位置，0..1；CENTER 模式下就是 0.5。
        vfoRatio: (vfoFreq - leftEdge) / spanHz,
        fromPan: fromPan,
    };
}

function _computeFreqRange(vfoFreq, spanHz) {
    // 参数保留是为了不惊动调用点；真实起点由 _scopeAxis() 决定（见上）。
    void vfoFreq; void spanHz;
    const axis = _scopeAxis();
    return {
        leftEdge: axis.leftEdge,
        centerFreq: axis.centerFreq,
        rightEdge: axis.rightEdge,
    };
}

function renderScopeSettings() {
    const spanSelect = document.getElementById('scope-span-select');
    if (spanSelect) spanSelect.value = String(radioState.scope_span);
    const speedSelect = document.getElementById('scope-speed-select');
    if (speedSelect) speedSelect.value = String(radioState.scope_speed);
    const themeSelect = document.getElementById('scope-theme-select');
    if (themeSelect) themeSelect.value = scopeTheme;
    const tierSelect = document.getElementById('scope-profile-select');
    if (tierSelect) tierSelect.value = scopeProfile;
    const floorSlider = document.getElementById('slider-floor');
    const floorVal = document.getElementById('val-floor');
    if (floorSlider) floorSlider.value = scopeFloor;
    if (floorVal) floorVal.textContent = scopeFloor;
    const ceilSlider = document.getElementById('slider-ceil');
    const ceilVal = document.getElementById('val-ceil');
    if (ceilSlider) ceilSlider.value = scopeCeil;
    if (ceilVal) ceilVal.textContent = scopeCeil;
    const fftHeightSlider = document.getElementById('slider-fftheight');
    const fftHeightVal = document.getElementById('val-fftheight');
    const fftH = _getFftHeight();
    if (fftHeightSlider) fftHeightSlider.value = fftH;
    if (fftHeightVal) fftHeightVal.textContent = fftH;
    const wfHeightSlider = document.getElementById('slider-wfheight');
    const wfHeightVal = document.getElementById('val-wfheight');
    const wfH = _getWfHeight();
    if (wfHeightSlider) wfHeightSlider.value = wfH;
    if (wfHeightVal) wfHeightVal.textContent = wfH;
    const canvas = document.getElementById('waterfall-canvas');
    if (canvas && canvas.width > 0) {
        // Rebuild the axis from the live pan (not from a VFO-centred guess —
        // on FlexRadio the pan can sit anywhere inside/outside the VFO).
        renderFreqScale(canvas.width, _computeFreqRange());
    }
    _syncAllRangeFills();
}

// ── Box-level audio levels (AD-032) ────────────────────────────────
// Two gains owned by the box, not by this browser: the menu renders what the
// server reports, and a push from another device moves the sliders here.  No
// cookie, no local copy — one value per box, so two phones cannot disagree.
function _formatDb(value) {
    const v = Math.round(Number(value) || 0);
    return (v > 0 ? '+' : '') + v + ' dB';
}

function renderAudioLevels() {
    const levels = radioState.audioLevels;
    if (!levels) return;
    const txSlider = document.getElementById('slider-txdb');
    if (txSlider) txSlider.value = levels.tx_mic_db;
    setText('val-txdb', _formatDb(levels.tx_mic_db));
    const rxSlider = document.getElementById('slider-rxdb');
    if (rxSlider) rxSlider.value = levels.rx_db;
    setText('val-rxdb', _formatDb(levels.rx_db));
    _syncRangeFill(txSlider);
    _syncRangeFill(rxSlider);
}

function initAudioLevelSliders() {
    const pairs = [
        ['slider-txdb', 'val-txdb', 'tx_mic_db'],
        ['slider-rxdb', 'val-rxdb', 'rx_db'],
    ];
    pairs.forEach(function(pair) {
        const slider = document.getElementById(pair[0]);
        if (!slider) return;
        slider.addEventListener('input', function() {
            setText(pair[1], _formatDb(this.value));
        });
        // 'change', not 'input': one request per drag, and the server's refusal
        // (out of range) can be shown without fighting the thumb.
        slider.addEventListener('change', function() {
            const patch = {};
            patch[pair[2]] = parseInt(this.value, 10);
            if (typeof postAudioLevels === 'function') postAudioLevels(patch);
        });
    });
    renderAudioLevels();
}

// ── Capability-driven layout ────────────────────────────────────────
// Called from ft710_main.js on every fullState.  Hides controls the
// connected radio lacks and swaps in model-specific scope span choices.
// With capabilities null this is a deliberate no-op: legacy servers get
// exactly the FT-710 layout.
function applyRadioCapabilities() {
    const c = _caps();
    _rebuildSpanTable(c);
    const swrItem = document.getElementById('menu-swr-scan-item');
    if (swrItem) swrItem.hidden = !(c && c.has_swr_scan === true);
    if (!c) return;

    // DSP toggles: hide every control the backend says it cannot act on.
    // Symmetric so a model swap can re-show them.  A missing flag (older
    // server) means "keep the historical UI", not "unsupported".
    const anBtn = document.getElementById('dsp-an');
    if (anBtn) anBtn.style.display = c.has_auto_notch === false ? 'none' : '';
    const nrBtn = document.getElementById('dsp-nr');
    if (nrBtn) nrBtn.style.display = c.has_noise_reduction === false ? 'none' : '';
    const nbBtn = document.getElementById('dsp-nb');
    if (nbBtn) nbBtn.style.display = c.has_noise_blanker === false ? 'none' : '';
    const compBtn = document.getElementById('dsp-comp');
    if (compBtn) compBtn.style.display = c.has_compressor === false ? 'none' : '';
    const atuBtn = document.getElementById('dsp-atu');
    if (atuBtn) atuBtn.style.display = c.has_atu === false ? 'none' : '';

    // Single-VFO radios (SunSDR2 DX) must not offer VFO-B / A=B / SPLIT.
    // They were previously live buttons whose set_vfo("B")/set_split()
    // returned False while the local state flipped anyway.
    ['btn-vfob', 'btn-ab'].forEach((id) => {
        const el = document.getElementById(id);
        if (el) el.style.display = c.has_vfo_b === false ? 'none' : '';
    });
    const splitBtn = document.getElementById('btn-split');
    if (splitBtn) splitBtn.style.display = c.has_split === false ? 'none' : '';

    // Radio power commands do not exist in the SunSDR UDP protocol; hide
    // the two ☰ menu entries instead of letting them fail on click.
    document.querySelectorAll(
        '[data-action="power-restart"], [data-action="power-off"]'
    ).forEach((el) => {
        const item = el.closest('li') || el;
        item.style.display = c.has_radio_power === false ? 'none' : '';
    });

    // Vd/Id meters exist only on radios with drain telemetry (FT-710).
    ['meter-id-bar', 'meter-vd-bar'].forEach((id) => {
        const bar = document.getElementById(id);
        const item = bar && bar.closest('.meter-item');
        if (item) item.style.display = c.has_vd_id_meters === false ? 'none' : '';
    });

    _rebuildSpanSelect(c);
}

// The static span selector carries the FT-710 choices; CI-V and LAN-IQ
// radios get their actual index table and sample-rate-derived labels.
function _rebuildSpanSelect(c) {
    if ((c.scope_type !== 'civ27' && c.scope_type !== 'lan_iq') || !c.scope_spans) return;
    const sel = document.getElementById('scope-span-select');
    if (!sel) return;
    sel.replaceChildren();
    Object.keys(c.scope_spans).map(Number).sort((a, b) => a - b)
        .forEach((idx) => {
            const entry = c.scope_spans[idx];
            const opt = document.createElement('option');
            opt.value = String(idx);
            const freq = (entry && typeof entry === 'object') ? entry.freq : entry;
            if (entry && entry.name) {
                opt.textContent = entry.name;
            } else if (typeof freq === 'number' && freq > 0) {
                const fullHz = c.scope_type === 'lan_iq' ? freq * 2 : freq;
                opt.textContent = fullHz >= 1000000 ?
                    (fullHz / 1000000).toFixed(fullHz % 1000000 ? 1 : 0) + 'M' :
                    Math.round(fullHz / 1000) + 'k';
            } else {
                opt.textContent = String(idx);
            }
            sel.appendChild(opt);
        });
    sel.value = String(radioState.scope_span);

    // Icom CI-V defines exactly FAST/MID/SLOW (00/01/02). Replace the
    // five FT-710 fallback choices so invalid values cannot be sent.
    const speedSel = document.getElementById('scope-speed-select');
    if (speedSel && Array.isArray(c.scope_speeds) && c.scope_speeds.length) {
        speedSel.replaceChildren();
        c.scope_speeds.forEach((name, idx) => {
            const opt = document.createElement('option');
            opt.value = String(idx);
            opt.textContent = name;
            speedSel.appendChild(opt);
        });
        speedSel.value = String(radioState.scope_speed);
    }
}

// ── Remote SWR SCAN panel (Mod V3.1 SWR SCAN window, server-side) ────
let swrBwChoice = 100000;
let swrPowerChoice = 5;
let swrTunerChoice = 'thru';
const SWR_BW_CYCLE = [50000, 100000, 500000, 1000000, 'band'];

function _swrBwLabel(bw) {
    if (bw === 'band') return 'BW BAND';
    return 'BW ' + (bw >= 1000000 ? (bw / 1000000) + 'M' : (bw / 1000) + 'k');
}

function openSwrScanPanel() {
    const panel = document.getElementById('swr-scan-panel');
    if (panel) panel.hidden = false;
    renderSwrScan();
}

function renderSwrScan() {
    const bwBtn = document.getElementById('swr-bw-btn');
    if (bwBtn) bwBtn.textContent = _swrBwLabel(swrBwChoice);
    const pwrBtn = document.getElementById('swr-pwr-btn');
    if (pwrBtn) pwrBtn.textContent = 'PWR ' + swrPowerChoice + 'W';
    const tunerBtn = document.getElementById('swr-tuner-btn');
    if (tunerBtn) tunerBtn.textContent = 'TUNER ' + (swrTunerChoice === 'on' ? 'ON' : 'THRU');
    const s = (typeof radioState !== 'undefined' && radioState.swrScan) || null;
    const scanning = !!(s && s.status === 'scanning');
    const startBtn = document.getElementById('swr-start-btn');
    if (startBtn) startBtn.textContent = scanning ? 'STOP' : 'START';
    const statusEl = document.getElementById('swr-scan-status');
    if (statusEl) {
        if (!s) {
            statusEl.textContent = '';
        } else if (scanning) {
            const total = s.total || 101;
            statusEl.textContent = 'SCAN ' + Math.round(((s.progress || 0) / total) * 100) + '%';
        } else if (s.status === 'done') {
            const mn = s.min
                ? ('MIN SWR ' + Number(s.min.swr).toFixed(2) + ' @ ' + Math.round(s.min.freq / 1000) + ' kHz')
                : '无有效点';
            statusEl.textContent = (s.message ? s.message + ' · ' : '') + mn;
        } else {
            statusEl.textContent = (s.message ? s.message + ' · ' : '') + s.status;
        }
    }
    renderSwrScanGraph(s);
    renderSwrScanReadout(s);
}

function renderSwrScanReadout(s) {
    const el = document.getElementById('swr-scan-readout');
    if (!el) return;
    if (!s || s.status === 'scanning' || !Array.isArray(s.points) || s.points.length < 2) {
        el.textContent = 'SWR -.-';
        return;
    }
    const freq = (radioState.active_vfo === 'B' ? radioState.vfo_b_freq : radioState.vfo_a_freq);
    const pts = s.points;
    const step = Math.abs(pts[1].freq - pts[0].freq) || 1;
    let best = null;
    for (const p of pts) {
        if (p.swr == null) continue;
        if (Math.abs(p.freq - freq) <= step * 0.75) {
            if (!best || Math.abs(p.freq - freq) < Math.abs(best.freq - freq)) best = p;
        }
    }
    if (!best) {
        el.textContent = 'SWR -.- · ' + Math.round(freq / 1000) + ' kHz';
    } else {
        el.textContent = 'SWR ' + Number(best.swr).toFixed(2) + ' @ ' + Math.round(best.freq / 1000) + ' kHz';
    }
}

function renderSwrScanGraph(s) {
    const canvas = document.getElementById('swr-scan-canvas');
    if (!canvas) return;
    const w = canvas.clientWidth || 320;
    const h = 140;
    if (canvas.width !== w) canvas.width = w;
    if (canvas.height !== h) canvas.height = h;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.clearRect(0, 0, w, h);
    const padL = 26, padR = 8, padT = 8, padB = 16;
    const plotW = w - padL - padR;
    const plotH = h - padT - padB;
    const SWR_TOP = 5;
    const yOf = (swr) => {
        const v = Math.max(1, Math.min(SWR_TOP, swr));
        return padT + (1 - (v - 1) / (SWR_TOP - 1)) * plotH;
    };
    ctx.strokeStyle = 'rgba(148,163,184,0.18)';
    ctx.fillStyle = THEME_JS.textSecondary;
    ctx.font = '10px monospace';
    [1, 1.5, 2, 3, 5].forEach((v) => {
        const y = yOf(v);
        ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(w - padR, y); ctx.stroke();
        ctx.fillText(v === 5 ? '5+' : String(v), 4, y + 3);
    });
    if (!s || !Array.isArray(s.points) || !s.points.length) return;
    const pts = s.points;
    const freqs = pts.map((p) => p.freq);
    const lo = Math.min.apply(null, freqs), hi = Math.max.apply(null, freqs);
    const span = Math.max(1, hi - lo);
    const xOf = (f) => padL + ((f - lo) / span) * plotW;
    ctx.lineWidth = 1.5;
    let prev = null;
    pts.forEach((p) => {
        if (p.swr == null) { prev = null; return; }
        const x = xOf(p.freq), y = yOf(Number(p.swr));
        if (prev) {
            const color = p.swr > 3 ? THEME_JS.danger : (p.swr >= 2 ? THEME_JS.warning : THEME_JS.success);
            ctx.strokeStyle = color;
            ctx.beginPath(); ctx.moveTo(prev.x, prev.y); ctx.lineTo(x, y); ctx.stroke();
        }
        prev = { x: x, y: y };
    });
    const freq = (radioState.active_vfo === 'B' ? radioState.vfo_b_freq : radioState.vfo_a_freq);
    if (freq >= lo && freq <= hi) {
        const cx = xOf(freq);
        ctx.strokeStyle = THEME_JS.accentHi;
        ctx.setLineDash([3, 3]);
        ctx.beginPath(); ctx.moveTo(cx, padT); ctx.lineTo(cx, padT + plotH); ctx.stroke();
        ctx.setLineDash([]);
    }
    ctx.fillStyle = THEME_JS.textSecondary;
    ctx.fillText(Math.round(lo / 1000) + ' kHz', padL, h - 4);
    const hiLabel = Math.round(hi / 1000) + ' kHz';
    ctx.fillText(hiLabel, w - padR - ctx.measureText(hiLabel).width, h - 4);
}

// ── CW decoder panel (server-side, on the RX audio bus) ──────────────
function _cwModeIsCw() {
    return String(radioState.mode_name || '').toUpperCase().startsWith('CW');
}

function openCwPanel() {
    const panel = document.getElementById('cw-panel');
    if (!panel) return;
    panel.hidden = false;
    const st = radioState.cwDecode;
    if (!_cwModeIsCw()) {
        if (typeof showToast === 'function') showToast('CW 解码只在 CW 模式（CW-U/CW-L）可用', 3000);
    } else if (!st || !st.enabled) {
        sendCwDecode('on');
    }
    renderCwDecode();
}

function renderCwDecode() {
    const panel = document.getElementById('cw-panel');
    if (!panel || panel.hidden) return;
    const st = radioState.cwDecode || null;
    const enabled = !!(st && st.enabled);
    const toneEl = document.getElementById('cw-tone');
    if (toneEl) {
        toneEl.textContent = enabled ? ('TONE ' + Math.round(st.toneHz || 0) + ' Hz') : 'TONE —';
        toneEl.style.opacity = (enabled && (st.text || '').length) ? '1' : '0.6';
    }
    const wpmEl = document.getElementById('cw-wpm');
    if (wpmEl) wpmEl.textContent = enabled ? (Math.round(st.wpm || 0) + ' WPM') : '— WPM';
    const levelSel = document.getElementById('cw-level-select');
    if (levelSel && st && typeof st.level === 'number') levelSel.value = String(st.level);
    const textEl = document.getElementById('cw-text');
    if (textEl) {
        const text = (st && st.text) || '';
        if (textEl.textContent !== text) {
            textEl.textContent = text;
            textEl.scrollTop = textEl.scrollHeight;
        }
    }
}

// ── Render All ──────────────────────────────────────────────────────
function renderAll() {
    initWaterfall();
    renderFrequency();
    renderSMeter();
    renderMeters();
    renderStatusBar();
    renderButtonLabels();
    renderToggles();
    renderSliders();
    renderScopeSettings();
    renderVFOButtons();
    renderMemoryChannels();
    renderPTTState();
    renderSwrScan();
    renderCwDecode();
}

// ── Render Updates (partial, from dirty field list) ─────────────────
function renderUpdates(dirtyFields) {
    const freqFields = ['vfo_a_freq', 'vfo_b_freq', 'active_vfo'];
    const meterFields = ['s_meter', 's_meter_dbm', 's_unit'];
    const txMeters = ['power_meter', 'alc_meter', 'swr_meter', 'id_meter', 'vd_meter'];
    const settingsFields = [
        'mode', 'mode_name', 'mode_display', 'band_name', 'tx_status',
        'is_transmitting', 'filter_width', 'filter_hz', 'preamp', 'preamp_label',
        'attenuator', 'attenuator_label', 'noise_blanker', 'noise_reduction',
        'auto_notch', 'compressor', 'tuner_status', 'rf_power', 'squelch',
        'split', 'serial_connected', 'rx_audio_silent', 'scope_span', 'scope_speed', 'scope_mode',
        'scope_start_freq', 'antenna_name', 'antenna_list', 'antennas',
        'agc_threshold', 'rf_gain_raw',
    ];

    let needFreq = false, needSMeter = false, needMeters = false;
    let needStatus = false, needButtons = false, needToggles = false;
    let needSliders = false, needVFO = false, needPTT = false, needScope = false;

    for (const f of dirtyFields) {
        if (freqFields.includes(f)) needFreq = true;
        if (meterFields.includes(f)) needSMeter = true;
        if (txMeters.includes(f)) needMeters = true;
        if (settingsFields.includes(f)) {
            if (['mode','mode_name','mode_display'].includes(f)) needButtons = true;
            if (['band_name'].includes(f)) needButtons = needStatus = true;
            if (['tx_status','is_transmitting'].includes(f)) needStatus = needPTT = true;
            if (['filter_width','filter_hz','preamp','preamp_label','attenuator','attenuator_label'].includes(f)) needButtons = true;
            if (['noise_blanker','noise_reduction','auto_notch','compressor','tuner_status'].includes(f)) needToggles = true;
            if (['rf_power', 'rf_gain', 'squelch'].includes(f)) needSliders = true;
            if (['scope_span','scope_speed','scope_mode','scope_start_freq'].includes(f)) needScope = true;
            if (['split'].includes(f)) needVFO = true;
            if (['serial_connected'].includes(f)) needStatus = true;
            if (['antenna_name', 'antenna_list', 'antennas'].includes(f)) refreshAntennaSection();
            if (['agc_threshold', 'rf_gain_raw'].includes(f)) refreshGainSection();
            needStatus = true; // Most settings affect status bar
            needButtons = true; // Most settings affect button labels
        }
    }

    if (needFreq) renderFrequency();
    if (needFreq) renderSwrScan();
    if (needSMeter) renderSMeter();
    if (needMeters) renderMeters();
    if (needStatus) renderStatusBar();
    if (needButtons) renderButtonLabels();
    if (needToggles) renderToggles();
    if (needButtons) renderCwDecode();
    if (needSliders) renderSliders();
    if (needScope || needFreq) renderScopeSettings();
    if (needVFO || needFreq) renderVFOButtons();
    if (needPTT) renderPTTState();
}

function renderField(field) {
    renderUpdates([field]);
}

// ── PTT Handlers (called from ptt_manager.js) ───────────────────────
function handlePTTStart() {
    sendCommand('ptt', true);
    radioState.tx_status = 1;
    radioState.is_transmitting = true;
    renderPTTState();
    renderStatusBar();
    // Start TX audio capture
    if (typeof startTXAudio === 'function') startTXAudio();
}

function handlePTTEnd() {
    sendCommand('ptt', false);
    radioState.tx_status = 0;
    radioState.is_transmitting = false;
    renderPTTState();
    renderStatusBar();
    // Stop TX audio capture
    if (typeof stopTXAudio === 'function') stopTXAudio();
}

function handleTuneStart() {
    sendCommand('tune', true);
    radioState.tx_status = 2;
    renderPTTState();
    renderStatusBar();
}

function handleTuneEnd() {
    sendCommand('tune', false);
    radioState.tx_status = 0;
    renderPTTState();
    renderStatusBar();
}

// ── Event Wiring ────────────────────────────────────────────────────
// ── FT8 engine switch (menu → Settings) ─────────────────────────────
// The engine runs in the background from boot so the FT8 page has data before
// anyone switches modes; on a small box that costs a core of DSP, so the menu
// can stop it.  State comes from /api/ft8/state (snapshot.engine.enabled), not
// from work_mode: the station can be on SSB while the engine decodes.
function applyFt8EngineState(enabled) {
    const btn = document.getElementById('menu-ft8-engine');
    if (!btn) return;
    const on = !!enabled;
    btn.dataset.enabled = on ? 'true' : 'false';
    btn.textContent = on ? 'ON' : 'OFF';
    btn.setAttribute('aria-pressed', on ? 'true' : 'false');
    btn.classList.toggle('is-off', !on);
}

function refreshFt8EngineState() {
    fetch(basePath() + '/api/ft8/station', {credentials: 'same-origin'})
        .then((response) => (response.ok ? response.json() : null))
        .then((payload) => {
            const settings = payload && payload.settings ? payload.settings : payload;
            if (settings && typeof settings.engine_always_on === 'boolean') {
                applyFt8EngineState(settings.engine_always_on);
            }
        })
        .catch(() => {});      // the switch just keeps its last known state
}

function initFt8EngineSwitch() {
    const btn = document.getElementById('menu-ft8-engine');
    if (!btn || btn.dataset.bound === '1') return;
    btn.dataset.bound = '1';
    btn.addEventListener('click', () => {
        const next = btn.dataset.enabled !== 'true';
        btn.disabled = true;
        // Existing settings path: it persists engine_always_on and starts or
        // stops the runtime in the same call, so the switch survives a reboot.
        fetch(basePath() + '/api/ft8/station', {
            method: 'PUT',
            credentials: 'same-origin',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({engine_always_on: next}),
        }).then((response) => {
            if (!response.ok) throw new Error('engine switch failed');
            applyFt8EngineState(next);
            showToast(next ? 'FT8 引擎已启动' : 'FT8 引擎已停止（DSP 已释放）', 2500);
        }).catch(() => {
            showToast('FT8 引擎切换失败', 3000);
            refreshFt8EngineState();
        }).finally(() => {
            btn.disabled = false;
        });
    });
    refreshFt8EngineState();
}

function initUI() {
    // Mode button: cycles to next mode
    document.getElementById('btn-mode').addEventListener('click', () => {
        const nextMode = getNextMode(radioState.mode_name);
        sendCommand('mode', nextMode);
        radioState.mode_name = nextMode;
        renderButtonLabels();
        renderStatusBar();
    });

    // Band button: cycles to next band
    document.getElementById('btn-band').addEventListener('click', () => {
        const nextBand = getNextBand(radioState.band_name);
        if (nextBand) {
            console.log('[Band] click', {
                current: radioState.band_name,
                next: nextBand.name,
                bsr: nextBand.bsr,
                default_freq: nextBand.default_freq,
                bands: bands.map(b => b.name),
            });
            sendCommand('band', nextBand.name);
            radioState.band_name = nextBand.name;
            radioState.active_vfo = 'A';
            radioState.vfo_a_freq = nextBand.default_freq;
            renderFrequency();
            renderButtonLabels();
            renderStatusBar();
        }
    });

    // Filter button: cycles filter width
    document.getElementById('btn-filter').addEventListener('click', () => {
        const nextIdx = getNextFilter(radioState.filter_width, radioState.mode_name);
        sendCommand('filter', nextIdx);
        radioState.filter_width = nextIdx;
        renderButtonLabels();
    });

    // RX 源轮转：两路混在一起 → 只听 MAIN → 只听 SUB → 回去。
    const rxBtn = document.getElementById('btn-rx');
    if (rxBtn) {
        rxBtn.addEventListener('click', () => {
            const next = nextRxSource();
            sendCommand('rxSource', next);
            rxSource = next;
            renderRxButton();
        });
    }

    // ATT button: cycles attenuator
    document.getElementById('btn-att').addEventListener('click', () => {
        const nextAtt = (radioState.attenuator + 1) % _attStepCount();
        sendCommand('att', nextAtt);
        radioState.attenuator = nextAtt;
        renderButtonLabels();
    });

    // PRE button: cycles preamp
    document.getElementById('btn-pre').addEventListener('click', () => {
        const nextPre = (radioState.preamp + 1) % _preStepCount();
        sendCommand('preamp', nextPre);
        radioState.preamp = nextPre;
        renderButtonLabels();
    });

    // Tuning buttons — resolve step dynamically from currentTuneStep
    document.querySelectorAll('.tune-btn').forEach(btn => {
        btn.addEventListener('click', function() {
            const action = this.dataset.action;
            let delta = 0;
            if (action === 'slow-left')  delta = -currentTuneStep;
            if (action === 'slow-right') delta = currentTuneStep;
            if (action === 'fast-left')  delta = -(currentTuneStep * 5);
            if (action === 'fast-right') delta = currentTuneStep * 5;
            if (delta !== 0) tuneBy(delta);
        });
    });

    // Step button — cycle through preset step sizes
    document.getElementById('btn-step').addEventListener('click', function() {
        const idx = tuneSteps.indexOf(currentTuneStep);
        const nextIdx = (idx + 1) % tuneSteps.length;
        currentTuneStep = tuneSteps[nextIdx];
        const labels = {10:'10Hz', 100:'100Hz', 1000:'1kHz', 5000:'5kHz', 10000:'10kHz', 25000:'25kHz'};
        const stepLabel = labels[currentTuneStep] || currentTuneStep + 'Hz';
        this.textContent = stepLabel;
        // Update tune button tooltips so the user knows what each does
        document.querySelectorAll('.tune-btn').forEach(btn => {
            const action = btn.dataset.action;
            if (action === 'slow-left' || action === 'slow-right') {
                btn.title = 'Step ' + stepLabel;
            } else if (action === 'fast-left' || action === 'fast-right') {
                btn.title = 'Step ' + (currentTuneStep * 5 / 1000) + 'kHz';
            }
        });
    });

    // DSP toggle buttons — click to toggle on/off
function wireDspBtn(id, field, cmd, onVal, offVal) {
        const btn = document.getElementById(id);
        if (!btn) return;
        btn.addEventListener('click', () => {
            const cur = radioState[field];
            const next = !cur;
            const val = next ? (onVal !== undefined ? onVal : true) : (offVal !== undefined ? offVal : false);
            sendCommand(cmd, val);
            radioState[field] = next ? (onVal !== undefined ? onVal : true) : (offVal !== undefined ? offVal : false);
            btn.classList.toggle('on', next);
        });
    }
    wireDspBtn('dsp-nr',  'noise_reduction', 'nr',    true, false);
    wireDspBtn('dsp-nb',  'noise_blanker',   'nb',    true, false);
    wireDspBtn('dsp-an',  'auto_notch',      'an',    true, false);
    wireDspBtn('dsp-comp','compressor',       'comp',  true, false);
    wireDspBtn('dsp-atu', 'tuner_status',     'tuner', 1,    0);

    // Scope span selector
    document.getElementById('scope-span-select').addEventListener('change', function() {
        const v = parseInt(this.value);
        sendCommand('scope_span', v);
        radioState.scope_span = v;
        renderScopeSettings();
    });
    // Scope speed selector
    document.getElementById('scope-speed-select').addEventListener('change', function() {
        const v = parseInt(this.value);
        sendCommand('scope_speed', v);
        radioState.scope_speed = v;
        renderScopeSettings();
    });

    // Scope color theme selector
    const themeSelect = document.getElementById('scope-theme-select');
    themeSelect.value = scopeTheme;  // restore stored preference
    themeSelect.addEventListener('change', function() {
        scopeTheme = this.value;
        setStored('scopeTheme', scopeTheme);
    });

    // UI theme selector (Instrument Blue / legacy Amber)
    const uiThemeSelect = document.getElementById('theme-select');
    if (uiThemeSelect) {
        uiThemeSelect.value = uiTheme;
        uiThemeSelect.addEventListener('change', function() {
            applyUiTheme(this.value);
            setStored('uiTheme', uiTheme);
        });
    }

    // Spectrum bandwidth tier (SDD AD-025): shape x frame-rate divider, applied
    // server-side.  Full = 1701 B every frame (identical to what every client
    // before AD-025 got), Half = 851 B every 2nd frame, Quarter = 851 B every 4th.
    const netSelect = document.getElementById('scope-profile-select');
    if (netSelect) {
        netSelect.value = scopeProfile;
        netSelect.addEventListener('change', function() {
            scopeProfile = this.value;
            setStored('scopeProfile', scopeProfile);
            renderScopeSettings();
            // Live switch: the server re-gates this socket from the next tick.
            if (typeof sendSpectrumCaps === 'function') sendSpectrumCaps();
        });
    }

    // Floor slider: adjusts the noise-floor cutoff for the waterfall
    const floorSlider = document.getElementById('slider-floor');
    const floorVal = document.getElementById('val-floor');
    floorSlider.value = scopeFloor;
    floorVal.textContent = scopeFloor;
    floorSlider.addEventListener('input', function() {
        floorVal.textContent = this.value;
    });
    floorSlider.addEventListener('change', function() {
        scopeFloor = parseInt(this.value);
        setStored('scopeFloor', scopeFloor);
    });

    // Ceil slider: adjusts the signal ceiling for the waterfall
    const ceilSlider = document.getElementById('slider-ceil');
    const ceilVal = document.getElementById('val-ceil');
    ceilSlider.value = scopeCeil;
    ceilVal.textContent = scopeCeil;
    ceilSlider.addEventListener('input', function() {
        ceilVal.textContent = this.value;
    });
    ceilSlider.addEventListener('change', function() {
        scopeCeil = parseInt(this.value);
        setStored('scopeCeil', scopeCeil);
    });

    // Spectrum height slider: adjusts FFT plot canvas height
    const fftHeightSlider = document.getElementById('slider-fftheight');
    const fftHeightVal = document.getElementById('val-fftheight');
    if (fftHeightSlider && fftHeightVal) {
        const fftH = _getFftHeight();
        fftHeightSlider.value = fftH;
        fftHeightVal.textContent = fftH;
        fftHeightSlider.addEventListener('input', function() {
            fftHeightVal.textContent = this.value;
        });
        fftHeightSlider.addEventListener('change', function() {
            setStored('fftHeight', parseInt(this.value));
            applyScopeHeights();
        });
    }

    // Waterfall height slider: adjusts waterfall canvas height
    const wfHeightSlider = document.getElementById('slider-wfheight');
    const wfHeightVal = document.getElementById('val-wfheight');
    if (wfHeightSlider && wfHeightVal) {
        const wfH = _getWfHeight();
        wfHeightSlider.value = wfH;
        wfHeightVal.textContent = wfH;
        wfHeightSlider.addEventListener('input', function() {
            wfHeightVal.textContent = this.value;
        });
        wfHeightSlider.addEventListener('change', function() {
            setStored('wfHeight', parseInt(this.value));
            applyScopeHeights();
        });
    }

    // Box-level audio levels (AD-032) — the menu's two sliders
    initAudioLevelSliders();

    // NR/NB level sliders
    const nrSlider = document.getElementById('slider-nrlevel');
    if (nrSlider) {
        nrSlider.addEventListener('input', function() { setText('val-nrlevel', this.value); });
        nrSlider.addEventListener('change', function() { sendCommand('nr_level', parseInt(this.value)); });
    }
    const nbSlider = document.getElementById('slider-nblevel');
    if (nbSlider) {
        nbSlider.addEventListener('input', function() { setText('val-nblevel', this.value); });
        nbSlider.addEventListener('change', function() { sendCommand('nb_level', parseInt(this.value)); });
    }

    // Sliders. RF PWR 从主界面搬进了「电台高级设置」弹窗（它在手机上一直是隐藏行），
    // 所以这里可能找不到那个元素 —— 找不到就跳过，弹窗自己接。
    const rfPwrSlider = document.getElementById('slider-rfpower');
    if (rfPwrSlider) rfPwrSlider.addEventListener('input', function() {
        setText('val-rfpower', this.value);
    });
    if (rfPwrSlider) rfPwrSlider.addEventListener('change', function() {
        const v = parseInt(this.value);
        sendCommand('rf_power', v);
        radioState.rf_power = v;
    });

    // RF Gain slider (0-100% <-> RG 0-255)
    const rgSlider = document.getElementById('slider-rfgain');
    if (rgSlider) {
        rgSlider.addEventListener('input', function() { setText('val-rfgain', this.value); });
        rgSlider.addEventListener('change', function() {
            const pct = parseInt(this.value);
            const raw = Math.round(pct * 255 / 100);
            sendCommand('rf_gain', raw);
            radioState.rf_gain = raw;
        });
    }
    // Restore persisted browser volume before wiring
    (() => {
        var v = 128;
        var s;
        try { s = FT710Settings.getCookie('ft710_afVol'); if (s !== null) v = parseInt(s); } catch(e) {}
        if (isNaN(v)) v = 128;
        var sl = document.getElementById('slider-afgain');
        if (sl) sl.value = v;
        setText('val-afgain', v);
    })();
    document.getElementById('slider-afgain').addEventListener('input', function() {
        setText('val-afgain', this.value);
        FT710Settings.setCookie('ft710_afVol', this.value);
        // Route through the shared helper so the TX dim factor is respected
        // even if the operator nudges volume while keyed.
        if (typeof _applyAfGainToAudioNode === 'function') _applyAfGainToAudioNode();
    });
    const micSlider = document.getElementById('slider-micgain');
    if (micSlider) {
        micSlider.addEventListener('input', function() { setText('val-micgain', this.value); });
        micSlider.addEventListener('change', function() {
            const v = parseInt(this.value);
            sendCommand('mic_gain', v);
            radioState.mic_gain = v;
            // Persist locally; re-applied to the radio on every fullState
            FT710Settings.setCookie('ft710_micGain', String(v));
        });
    }
    // 🎙 Vol: device-side software mic gain (browser-local, like 🔊 Vol).
    // −20…+25 dB, 0 dB = unity. Persisted in a cookie.
    (() => {
        var v = 0;
        var s;
        try { s = FT710Settings.getCookie('ft710_micVolDb'); if (s !== null) v = parseFloat(s); } catch(e) {}
        if (isNaN(v)) v = 0;
        v = Math.max(-20, Math.min(25, Math.round(v)));
        var sl = document.getElementById('slider-micvol');
        if (sl) { sl.value = v; setText('val-micvol', _formatDb(v)); }
    })();
    const micVolSlider = document.getElementById('slider-micvol');
    if (micVolSlider) {
        micVolSlider.addEventListener('input', function() {
            setText('val-micvol', _formatDb(this.value));
            FT710Settings.setCookie('ft710_micVolDb', this.value);
            if (typeof _setDeviceMicGain === 'function') _setDeviceMicGain(Math.pow(10, parseInt(this.value, 10) / 20));
        });
    }

    // VFO buttons
    document.getElementById('btn-vfoa').addEventListener('click', () => {
        if (radioState.active_vfo !== 'A') {
            sendCommand('vfo', 'A');
            radioState.active_vfo = 'A';
            renderVFOButtons();
            renderFrequency();
        }
    });
    document.getElementById('btn-vfob').addEventListener('click', () => {
        if (radioState.active_vfo !== 'B') {
            sendCommand('vfo', 'B');
            radioState.active_vfo = 'B';
            renderVFOButtons();
            renderFrequency();
        }
    });
    document.getElementById('btn-ab').addEventListener('click', () => {
        sendCommand('vfo_equal', true);
        radioState.vfo_a_freq = radioState.vfo_b_freq;
        renderFrequency();
    });
    document.getElementById('btn-split').addEventListener('click', () => {
        const newSplit = !radioState.split;
        sendCommand('split', newSplit);
        radioState.split = newSplit;
        renderVFOButtons();
    });

    // PTT button — routed through PTTManager so the safety watchdog and
    // pagehide force-RX stay armed (previously bypassed = dead watchdog).
    const pttBtn = document.getElementById('btn-ptt');
    const pttStart = () => { if (window.PTTManager) PTTManager.pttStart(); else handlePTTStart(); };
    const pttEnd = () => { if (window.PTTManager) PTTManager.pttEnd(); else handlePTTEnd(); };
    pttBtn.addEventListener('mousedown', pttStart);
    pttBtn.addEventListener('touchstart', (e) => { e.preventDefault(); pttStart(); });
    pttBtn.addEventListener('mouseup', pttEnd);
    pttBtn.addEventListener('touchend', (e) => { e.preventDefault(); pttEnd(); });
    pttBtn.addEventListener('mouseleave', pttEnd);
    pttBtn.addEventListener('touchcancel', pttEnd);

    // TUNE button — press-and-HOLD (carrier only while held). The previous
    // latch-on-click design could key the radio from a single accidental tap.
    const tuneBtn = document.getElementById('btn-tune');
    const tuneStart = () => { if (window.PTTManager) PTTManager.tuneStart(); else handleTuneStart(); };
    const tuneEnd = () => { if (window.PTTManager) PTTManager.tuneEnd(); else handleTuneEnd(); };
    tuneBtn.title = '按住发射调谐载波，松开即停';
    tuneBtn.addEventListener('mousedown', tuneStart);
    tuneBtn.addEventListener('touchstart', (e) => { e.preventDefault(); tuneStart(); });
    tuneBtn.addEventListener('mouseup', tuneEnd);
    tuneBtn.addEventListener('touchend', (e) => { e.preventDefault(); tuneEnd(); });
    tuneBtn.addEventListener('mouseleave', tuneEnd);
    tuneBtn.addEventListener('touchcancel', tuneEnd);

    // CQ button (one-shot call)
    const cqBtn = document.getElementById('btn-cq');
    if (cqBtn) {
        cqBtn.addEventListener('click', function() {
            const cq = (radioState && radioState.cq) || { state: 'idle' };
            sendCommand('cq', cq.state !== 'calling');
        });
        renderCqState();
    }

    // RX recording button
    const recordBtn = document.getElementById('btn-record');
    if (recordBtn) {
        recordBtn.addEventListener('click', function() {
            const rec = (radioState && radioState.recording) || { recording: false };
            sendCommand('recording', !rec.recording);
        });
        renderRecordingState();
    }

    // Memory buttons
    document.querySelectorAll('.mem-btn').forEach(btn => {
        let pressTimer;
        let longPressHandled = false;
        const idx = parseInt(btn.dataset.mem);

        btn.addEventListener('click', () => {
            if (longPressHandled) {
                longPressHandled = false;
                return;
            }
            // Tap: recall
            const ch = memChannels[idx];
            if (ch && ch.freq) {
                sendMsg({
                    type: 'memRecall',
                    freq: ch.freq,
                    mode: ch.mode || undefined,
                });
                if (radioState.active_vfo === 'B') {
                    radioState.vfo_b_freq = ch.freq;
                } else {
                    radioState.vfo_a_freq = ch.freq;
                }
                if (ch.mode) {
                    radioState.mode_name = ch.mode;
                }
                renderFrequency();
                renderVFOButtons();
            }
        });

        function saveMemoryChannel() {
            longPressHandled = true;
            var saveFreq = radioState.active_vfo === 'A' ? radioState.vfo_a_freq : radioState.vfo_b_freq;
            const ch = {
                freq: saveFreq,
                mode: radioState.mode_name,
                label: radioState.band_name + ' ' + (saveFreq / 1e6).toFixed(3),
            };
            memChannels[idx] = ch;
            // Persist locally so channels survive page refresh
            FT710Settings.setCookie('ft710_memChannels', JSON.stringify(memChannels));
            sendMsg({
                type: 'memSave',
                channels: memChannels,
            });
            renderMemoryChannels();
        }

        // Long press: save (uses active VFO)
        btn.addEventListener('touchstart', () => {
            pressTimer = setTimeout(() => {
                saveMemoryChannel();
                hapticFeedback('medium');
            }, 800);
        });
        btn.addEventListener('touchend', () => { clearTimeout(pressTimer); });
        btn.addEventListener('touchcancel', () => { clearTimeout(pressTimer); });
        // Desktop long press (uses active VFO)
        btn.addEventListener('mousedown', () => {
            pressTimer = setTimeout(() => {
                saveMemoryChannel();
            }, 800);
        });
        btn.addEventListener('mouseup', () => { clearTimeout(pressTimer); });
        btn.addEventListener('mouseleave', () => { clearTimeout(pressTimer); });
    });

    // Waterfall / FFT click-to-tune (QSY). Click maps the x position to a
    // frequency inside the current span; sub-8px movement counts as a click,
    // larger drags are treated as scroll gestures and ignored.
    function wireScopeQSY(canvasId) {
        const cv = document.getElementById(canvasId);
        if (!cv) return;
        let downX = null;
        function qsy(clientX) {
            const rect = cv.getBoundingClientRect();
            const x = clientX - rect.left;
            const axis = _scopeAxis();
            const f = _clampFreq(Math.round(axis.leftEdge + (x / rect.width) * axis.spanHz));
            const field = radioState.active_vfo === 'A' ? 'freq' : 'vfo_b_freq';
            sendCommand(field, f);
            if (radioState.active_vfo === 'A') radioState.vfo_a_freq = f;
            else radioState.vfo_b_freq = f;
            renderFrequency();
        }
        cv.addEventListener('mousedown', (e) => { downX = e.clientX; });
        cv.addEventListener('mouseup', (e) => {
            if (downX === null) return;
            const dx = Math.abs(e.clientX - downX);
            downX = null;
            if (dx <= 8) qsy(e.clientX);
        });
        cv.addEventListener('touchstart', (e) => { downX = e.touches[0].clientX; }, {passive: true});
        cv.addEventListener('touchend', (e) => {
            if (downX === null) return;
            const x = e.changedTouches[0].clientX;
            const dx = Math.abs(x - downX);
            downX = null;
            if (dx <= 8) qsy(x);
        });
        cv.title = '点击频谱直接 QSY 到对应频率';
        cv.style.cursor = 'crosshair';
    }
    wireScopeQSY('waterfall-canvas');
    wireScopeQSY('fft-canvas');

    // Remote SWR SCAN panel buttons (Mod V3.1 SWR SCAN, server-side sweep)
    (function wireSwrScanPanel() {
        const bwBtn = document.getElementById('swr-bw-btn');
        if (bwBtn) bwBtn.addEventListener('click', () => {
            const i = SWR_BW_CYCLE.indexOf(swrBwChoice);
            swrBwChoice = SWR_BW_CYCLE[(i + 1) % SWR_BW_CYCLE.length];
            renderSwrScan();
        });
        const pwrBtn = document.getElementById('swr-pwr-btn');
        if (pwrBtn) pwrBtn.addEventListener('click', () => {
            swrPowerChoice = swrPowerChoice === 5 ? 10 : (swrPowerChoice === 10 ? 20 : 5);
            renderSwrScan();
        });
        const tunerBtn = document.getElementById('swr-tuner-btn');
        if (tunerBtn) tunerBtn.addEventListener('click', () => {
            swrTunerChoice = swrTunerChoice === 'on' ? 'thru' : 'on';
            renderSwrScan();
        });
        const startBtn = document.getElementById('swr-start-btn');
        if (startBtn) startBtn.addEventListener('click', () => {
            const st = radioState.swrScan;
            if (st && st.status === 'scanning') {
                sendSwrScan('stop');
            } else {
                sendSwrScan('start', {
                    bw: swrBwChoice, power: swrPowerChoice, tuner: swrTunerChoice,
                });
            }
        });
        const exitBtn = document.getElementById('swr-exit-btn');
        if (exitBtn) exitBtn.addEventListener('click', () => {
            const st = radioState.swrScan;
            if (st && st.status === 'scanning') sendSwrScan('stop');
            const panel = document.getElementById('swr-scan-panel');
            if (panel) panel.hidden = true;
        });
    })();

    // CW decoder panel buttons
    (function wireCwPanel() {
        const clearBtn = document.getElementById('cw-clear-btn');
        if (clearBtn) clearBtn.addEventListener('click', () => sendCwDecode('clear'));
        const offBtn = document.getElementById('cw-off-btn');
        if (offBtn) offBtn.addEventListener('click', () => {
            sendCwDecode('off');
            const panel = document.getElementById('cw-panel');
            if (panel) panel.hidden = true;
        });
        const levelSel = document.getElementById('cw-level-select');
        if (levelSel) levelSel.addEventListener('change', () => {
            const lvl = parseInt(levelSel.value, 10) || 5;
            sendCwDecode('level', { level: lvl });
        });
    })();

    // Menu
    document.getElementById('menu-toggle').addEventListener('click', () => {
        document.getElementById('main-menu').classList.add('open');
        document.getElementById('menu-overlay').classList.add('open');
    });
    document.getElementById('menu-close').addEventListener('click', closeMenu);
    document.getElementById('menu-overlay').addEventListener('click', closeMenu);
    document.querySelectorAll('.menu-item[data-action]').forEach(item => {
        item.addEventListener('click', function(e) {
            e.preventDefault();
            const action = this.dataset.action;
            handleMenuAction(action);
            closeMenu();
        });
    });
}

function closeMenu() {
    document.getElementById('main-menu').classList.remove('open');
    document.getElementById('menu-overlay').classList.remove('open');
}

// ── Recordings panel: list / play / download / delete ────────────────
// Server-side recordings (spec 2026-09-12 §7).  One audio element is reused
// as the player; Starlette serves Range, so seeking inside a long QSO works.
var _recordingsAudio = null;

function showRecordingsPanel() {
    const overlay = document.createElement('div');
    overlay.className = 'modal-overlay';
    const content = document.createElement('div');
    content.className = 'modal-content';
    content.id = 'recordings-content';

    const title = document.createElement('div');
    title.className = 'modal-title';
    title.textContent = '录音 Recordings';
    content.appendChild(title);

    const summary = document.createElement('div');
    summary.id = 'recordings-summary';
    summary.style.cssText = 'font-size:12px;color:var(--text-secondary);padding:0 4px 8px;';
    summary.textContent = '加载中…';
    content.appendChild(summary);

    const list = document.createElement('div');
    list.id = 'recordings-list';
    content.appendChild(list);

    if (!_recordingsAudio) {
        _recordingsAudio = document.createElement('audio');
        _recordingsAudio.controls = true;
        _recordingsAudio.preload = 'none';
        _recordingsAudio.id = 'recordings-player';
        _recordingsAudio.style.cssText = 'width:100%;margin:8px 0;';
    }
    content.appendChild(_recordingsAudio);

    const refresh = document.createElement('button');
    refresh.className = 'modal-close';
    refresh.textContent = '刷新 Refresh';
    refresh.style.marginRight = '8px';
    refresh.addEventListener('click', refreshRecordingsPanel);
    const close = document.createElement('button');
    close.className = 'modal-close';
    close.textContent = '关闭 Close';
    close.addEventListener('click', function() { overlay.remove(); });
    content.append(refresh, close);

    overlay.appendChild(content);
    document.body.appendChild(overlay);
    refreshRecordingsPanel();
}

function refreshRecordingsPanel() {
    const list = document.getElementById('recordings-list');
    if (!list) return;
    const summary = document.getElementById('recordings-summary');
    fetch('/api/recordings')
        .then(function(r) { return r.ok ? r.json() : null; })
        .then(function(data) {
            if (!data) return;
            if (summary) {
                summary.textContent = data.count + ' 条 · 共 ' +
                    _formatBytes(data.total_bytes);
            }
            list.replaceChildren();
            if (!data.recordings.length) {
                const empty = document.createElement('div');
                empty.style.cssText = 'font-size:12px;color:var(--text-secondary);padding:8px 4px;';
                empty.textContent = '暂无录音';
                list.appendChild(empty);
                return;
            }
            data.recordings.forEach(function(rec) {
                list.appendChild(_recordingsRow(rec));
            });
        })
        .catch(function() {});
}

function _recordingsRow(rec) {
    const row = document.createElement('div');
    row.style.cssText = 'display:flex;flex-wrap:wrap;gap:6px;align-items:center;' +
        'justify-content:space-between;padding:8px;border-bottom:1px solid var(--border);';

    const info = document.createElement('div');
    info.style.cssText = 'font-size:12px;line-height:1.5;flex:1 1 55%;';
    const head = document.createElement('div');
    const khz = Math.round((rec.freq_hz || 0) / 1000);
    head.textContent = (khz > 0 ? khz + ' kHz' : '—') + ' · ' +
        String(rec.started_at || '').replace('T', ' ') +
        (rec.recording ? ' · 录制中' : '');
    head.style.color = rec.recording ? 'var(--danger)' : 'var(--accent-hi)';
    const meta = document.createElement('div');
    meta.style.color = 'var(--text-secondary)';
    meta.textContent = _formatDuration(rec.duration) + ' · ' + _formatBytes(rec.bytes)
        + (Number(rec.dropped) > 0 ? ' · ⚠ 丢失 ' + rec.dropped + ' 块' : '');
    info.append(head, meta);

    const actions = document.createElement('div');
    actions.style.cssText = 'display:flex;gap:6px;align-items:center;';
    const play = document.createElement('button');
    play.textContent = '播放';
    play.style.cssText = 'background:var(--accent);color:var(--on-accent);border:none;border-radius:4px;padding:4px 8px;';
    play.addEventListener('click', function() {
        if (_recordingsAudio) {
            _recordingsAudio.src = '/api/recordings/' + encodeURIComponent(rec.name);
            _recordingsAudio.play().catch(function() {});
        }
    });
    const dl = document.createElement('a');
    dl.textContent = '下载';
    dl.href = '/api/recordings/' + encodeURIComponent(rec.name);
    dl.setAttribute('download', rec.name);
    dl.style.cssText = 'color:var(--accent);font-size:12px;';
    const del = document.createElement('button');
    del.textContent = '删除';
    del.style.cssText = 'background:var(--danger);color:#fff;border:none;border-radius:4px;padding:4px 8px;';
    if (rec.recording) {
        del.disabled = true;
        del.style.opacity = '0.4';
    } else {
        del.addEventListener('click', function() {
            if (!window.confirm('删除录音 ' + rec.name + ' ?')) return;
            fetch('/api/recordings/' + encodeURIComponent(rec.name),
                  {method: 'DELETE'})
                .then(function(r) {
                    if (!r.ok && typeof showToast === 'function') {
                        showToast(r.status === 409 ? '该录音正在录制中' : '删除失败');
                    }
                    refreshRecordingsPanel();
                })
                .catch(function() {});
        });
    }
    actions.append(play, dl, del);
    row.append(info, actions);
    return row;
}

function handleMenuAction(action) {
    switch (action) {
        case 'band-select':
            showBandSelector();
            break;
        case 'mode-select':
            showModeSelector();
            break;
        case 'memory-manage':
            showMemoryManager();
            break;
        case 'swr-scan':
            openSwrScanPanel();
            break;
        case 'cw-decode':
            openCwPanel();
            break;
        case 'recordings':
            showRecordingsPanel();
            break;
        case 'settings':
            showSettingsPanel();
            break;
        case 'ft8-mode':
            // Global mode switch: the server moves the radio (DATA-U + 3 kHz),
            // hands TX to the FT8 engine and broadcasts work_mode=ft8.
            fetch('/api/ft8/mode', {
                method: 'POST',
                credentials: 'same-origin',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({mode: 'ft8'}),
            }).then((response) => {
                if (response.ok) {
                    window.location.href = '/ft8.html';
                    return null;
                }
                return response.json().catch(() => ({}))
                    .then((payload) => ({payload, status: response.status}));
            }).then((result) => {
                if (!result) return;
                const payload = result.payload || {};
                const reason = payload.reason || ('HTTP ' + result.status);
                const detail = payload.detail ? ' — ' + payload.detail : '';
                showToast('FT8 切换失败：' + reason + detail, 8000);
            }).catch(() => showToast('FT8 切换失败', 4000));
            break;
        case 'logout':
            fetch('/api/auth/logout', {method:'POST'}).then(() => {
                window.location.replace('/login');
            });
            break;
    }
}

// ── Modal Dialogs ───────────────────────────────────────────────────
function showModal(title, items, onSelect, currentValue) {
    // Remove any existing modal
    const existing = document.querySelector('.modal-overlay');
    if (existing) existing.remove();

    const overlay = document.createElement('div');
    overlay.className = 'modal-overlay';

    const content = document.createElement('div');
    content.className = 'modal-content';

    const titleEl = document.createElement('div');
    titleEl.className = 'modal-title';
    titleEl.textContent = title;

    const grid = document.createElement('div');
    grid.className = 'modal-grid';

    items.forEach((item) => {
        const btn = document.createElement('button');
        btn.className = 'modal-btn';
        btn.textContent = item.label || item.name || item;
        if (item === currentValue || item.name === currentValue) {
            btn.classList.add('selected');
        }
        btn.addEventListener('click', () => {
            onSelect(item);
            overlay.remove();
        });
        grid.appendChild(btn);
    });

    const closeBtn = document.createElement('button');
    closeBtn.className = 'modal-close';
    closeBtn.textContent = 'Cancel';
    closeBtn.addEventListener('click', () => { overlay.remove(); });

    content.appendChild(titleEl);
    content.appendChild(grid);
    content.appendChild(closeBtn);
    overlay.appendChild(content);
    document.body.appendChild(overlay);

    overlay.addEventListener('click', (e) => {
        if (e.target === overlay) overlay.remove();
    });
}

function showBandSelector() {
    const items = bands.map((b) => ({name: b.name, label: b.name + ' (' + (b.start/1e6).toFixed(1) + '-' + (b.end/1e6).toFixed(1) + ' MHz)'}));
    showModal('Select Band', items, (band) => {
        sendCommand('band', band.name);
        radioState.band_name = band.name;
        if (band.default_freq) {
            radioState.vfo_a_freq = band.default_freq;
            renderFrequency();
        }
        renderButtonLabels();
        renderStatusBar();
    }, radioState.band_name);
}

function showModeSelector() {
    const items = getModeCycle().map((m) => ({name: m, label: m}));
    showModal('Select Mode', items, (mode) => {
        sendCommand('mode', mode.name);
        radioState.mode_name = mode.name;
        radioState.mode = (mode.name === 'LSB' ? 1 : mode.name === 'USB' ? 2 : mode.name === 'CW-U' ? 3 : mode.name === 'AM' ? 5 : mode.name === 'FM' ? 4 : mode.name === 'RTTY-L' ? 6 : mode.name === 'DATA-L' ? 8 : 1);
        renderButtonLabels();
        renderStatusBar();
    }, radioState.mode_name);
}

function showMemoryManager() {
    const overlay = document.createElement('div');
    overlay.className = 'modal-overlay';
    const content = document.createElement('div');
    content.className = 'modal-content';

    const title = document.createElement('div');
    title.className = 'modal-title';
    title.textContent = 'Memory Manager';
    content.appendChild(title);

    for (let i = 0; i < 6; i++) {
        const ch = memChannels[i];
        const row = document.createElement('div');
        row.style.cssText = 'display:flex;justify-content:space-between;align-items:center;padding:8px;border-bottom:1px solid var(--border);';
        const id = document.createElement('span');
        id.style.fontWeight = '700';
        id.style.color = 'var(--accent-hi)';
        id.textContent = 'M' + (i + 1);
        const freq = document.createElement('span');
        freq.textContent = ch ? (ch.freq / 1e6).toFixed(3) + ' MHz' : 'Empty';
        const lbl = document.createElement('span');
        lbl.style.fontSize = '11px';
        lbl.style.color = '#999';
        lbl.textContent = (ch && ch.label) ? ch.label : '';
        const clear = document.createElement('button');
        clear.dataset.clear = String(i);
        clear.textContent = 'Clear';
        clear.style.cssText = 'background:var(--danger);color:#fff;border:none;border-radius:4px;padding:4px 8px;font-size:11px;';
        row.append(id, freq, lbl, clear);
        content.appendChild(row);
    }
    const close = document.createElement('button');
    close.className = 'modal-close';
    close.id = 'mem-close';
    close.textContent = 'Close';
    content.appendChild(close);

    overlay.appendChild(content);
    document.body.appendChild(overlay);

    content.querySelectorAll('[data-clear]').forEach(btn => {
        btn.addEventListener('click', function() {
            const idx = parseInt(this.dataset.clear);
            memChannels[idx] = null;
            // Persist locally so channels survive page refresh
            FT710Settings.setCookie('ft710_memChannels', JSON.stringify(memChannels));
            sendMsg({type: 'memSave', channels: memChannels});
            renderMemoryChannels();
            overlay.remove();
        });
    });
    document.getElementById('mem-close').addEventListener('click', () => { overlay.remove(); });
    overlay.addEventListener('click', (e) => { if (e.target === overlay) overlay.remove(); });
}

// ── Radio Settings Panel ────────────────────────────────────
// ── 天线（接收按 panadapter，发射按 slice）───────────────────────────
// 电台的规则（SmartSDR 用户指南 §27）：同一块 panadapter 上的所有 slice 共用接收
// 天线，改一条等于改整块；发射天线才是每条 slice 自己的。所以这里**按 pan 分组**，
// RX 是每组一个下拉，TX 是每条 slice 一个下拉。候选全部来自电台自己上报的
// ant_list / tx_ant_list —— 接入之后才知道，写死机型必然在某个型号上撒谎。
function buildSimpleAntennaSection(snap) {
    const wrap = document.createElement('div');
    wrap.id = 'antenna-section';
    wrap.style.cssText = 'margin:0 2px 12px;';
    const head = document.createElement('div');
    head.style.cssText = 'font-size:13px;font-weight:600;color:var(--accent);margin-bottom:6px;';
    head.textContent = '天线';
    wrap.appendChild(head);

    function row(label, options, current, cmd) {
        const div = document.createElement('div');
        div.style.cssText = 'display:flex;align-items:center;gap:8px;font-size:12px;margin-bottom:6px;';
        const name = document.createElement('span');
        name.textContent = label;
        name.style.cssText = 'color:var(--text-secondary);min-width:2.5em;';
        const sel = document.createElement('select');
        sel.className = 'scope-select';
        sel.style.cssText = 'font-size:12px;padding:2px 4px;';
        (options || []).forEach((opt) => {
            const o = document.createElement('option');
            o.value = opt;
            o.textContent = opt;
            if (opt === current) o.selected = true;
            sel.appendChild(o);
        });
        sel.addEventListener('change', () => {
            sendCommand(cmd, sel.value);
            sel.disabled = true;      // 等电台回推，失败会在错误提示里看到
        });
        div.append(name, sel);
        return div;
    }

    const cur = (snap && snap.current) || {};
    wrap.appendChild(row('接收', snap.rx, cur.rx, 'antenna'));
    wrap.appendChild(row('发射', snap.tx, cur.tx, 'tx_antenna'));
    return wrap;
}

function buildAntennaSection() {
    const snap = radioState.antennas;
    // 非 Flex 的机型（SunSDR2 DX 等）只有「接收/发射两个天线口」，没有
    // panadapter/slice 的概念，后端给 `simple: true` 的快照，这里单独渲染。
    if (snap && snap.simple) return buildSimpleAntennaSection(snap);
    if (!snap || !Array.isArray(snap.pans) || !snap.pans.length) return null;
    const rxOptions = Array.isArray(snap.rx) ? snap.rx : [];
    const txOptions = Array.isArray(snap.tx) ? snap.tx : [];
    const caps = _caps();

    const wrap = document.createElement('div');
    wrap.id = 'antenna-section';
    wrap.style.cssText = 'margin:0 2px 12px;';

    const head = document.createElement('div');
    head.style.cssText = 'font-size:13px;font-weight:600;color:var(--accent);margin-bottom:6px;';
    head.textContent = '天线';
    wrap.appendChild(head);

    function makeSelect(options, current, disabled, title, onPick) {
        const sel = document.createElement('select');
        sel.className = 'scope-select';
        sel.style.cssText = 'font-size:12px;padding:2px 4px;';
        options.forEach((name) => {
            const opt = document.createElement('option');
            opt.value = name;
            opt.textContent = name;
            if (name === current) opt.selected = true;
            sel.appendChild(opt);
        });
        sel.disabled = !!disabled;
        sel.title = title || '';
        sel.addEventListener('change', () => {
            sendCommand(onPick.cmd, sel.value);
            sel.disabled = true;          // 等电台回推；失败会在错误提示里看到
        });
        return sel;
    }

    snap.pans.forEach((pan) => {
        const group = document.createElement('div');
        group.style.cssText = 'border:1px solid var(--border);border-radius:6px;padding:6px 8px;margin-bottom:8px;';

        const row = document.createElement('div');
        row.style.cssText = 'display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:12px;';
        const title = document.createElement('span');
        title.textContent = 'Panadapter ' + pan.id + (pan.ours ? '（本机）' : '（其他客户端）');
        title.style.cssText = pan.ours ? 'color:var(--text-primary);' : 'color:var(--text-muted);';
        const rxLabel = document.createElement('span');
        rxLabel.textContent = '接收';
        rxLabel.style.cssText = 'color:var(--text-secondary);';
        row.append(title, rxLabel, makeSelect(
            rxOptions, pan.rxant, !pan.ours || !rxOptions.length,
            pan.ours
                ? '接收天线：按 Panadapter 生效，同一块瀑布上的 slice 共用'
                : '这块 panadapter 属于其他客户端，不在这里改',
            { cmd: 'antenna' }));
        group.appendChild(row);

        (pan.slices || []).forEach((sl) => {
            const line = document.createElement('div');
            line.style.cssText = 'display:flex;align-items:center;gap:8px;flex-wrap:wrap;'
                + 'font-size:12px;margin-top:5px;padding-left:10px;';
            const info = document.createElement('span');
            const mhz = sl.freq_hz ? (sl.freq_hz / 1e6).toFixed(3) : '—';
            info.textContent = 'slice ' + sl.index + ' · ' + mhz + ' MHz · ' + (sl.mode || '—');
            info.style.cssText = sl.ours ? 'color:var(--text-primary);' : 'color:var(--text-muted);';
            const marks = [];
            if (sl.active) marks.push('在解调');
            if (sl.ours) marks.push('本机');
            const flags = document.createElement('span');
            flags.textContent = marks.join(' · ');
            flags.style.cssText = 'color:var(--text-secondary);';
            line.append(info, flags);
            if (txOptions.length) {
                const txLabel = document.createElement('span');
                txLabel.textContent = '发射';
                txLabel.style.cssText = 'color:var(--text-secondary);';
                line.append(txLabel, makeSelect(
                    txOptions, sl.txant, !sl.ours,
                    sl.ours ? '发射天线：每条 slice 各自设置'
                            : '这条 slice 属于其他客户端',
                    { cmd: 'tx_antenna' }));
            }
            group.appendChild(line);
        });
        wrap.appendChild(group);
    });

    const note = document.createElement('div');
    note.style.cssText = 'font-size:11px;color:var(--text-secondary);line-height:1.5;';
    note.textContent = '接收天线按 Panadapter 生效（同一块瀑布上的 slice 共用），发射天线按 slice；'
        + '候选由电台自己上报。别的客户端占着的 pan 只读。';
    wrap.appendChild(note);
    if (caps && caps.tx_gated) {
        const gated = document.createElement('div');
        gated.style.cssText = 'font-size:11px;color:var(--warning);margin-top:4px;';
        gated.textContent = '当前机型发射被门禁禁用（实验机型），发射天线的选择会保存到电台，但不会真正发射。';
        wrap.appendChild(gated);
    }
    return wrap;
}

// ── 接收增益（AGC-T / RF Gain）────────────────────────────────────
// 厂商的调法（FlexRadio: How Does the AGC Function in SmartSDR）：先设 RF 预放 →
// 再定 AGC 速度 → 最后调 AGC-T；AGC-T 是**能施加的最大增益**，调法是从最右往回收，
// 收到"噪底刚开始变小"为止。AGC-T 太低 = 弱信号永远弱（现场 2026-11-16：LSB 下
// 信号微弱，而此前 App 里根本没有这个旋钮）。
function buildGainSection() {
    // AGC-T is a FlexRadio control.  ``RadioState.agc_threshold`` defaults to
    // 65 and is serialized for every backend, so merely being defined here is
    // not evidence the radio has one — dragging it on an IC-705 raised
    // ``'CivController' object has no attribute 'set_agc_threshold'``.
    // The capability bit is the only authority.
    const caps = _caps();
    if (!radioState || !caps || !caps.has_agc_threshold) return null;
    if (typeof radioState.agc_threshold !== 'number') return null;
    const wrap = document.createElement('div');
    wrap.id = 'gain-section';
    wrap.style.cssText = 'margin:0 2px 12px;';

    const head = document.createElement('div');
    head.style.cssText = 'font-size:13px;font-weight:600;color:var(--accent);margin-bottom:6px;';
    head.textContent = '接收增益';
    wrap.appendChild(head);

    function slider(label, id, value, min, max, onCommit) {
        const row = document.createElement('div');
        row.className = 'slider-row';
        const lbl = document.createElement('span');
        lbl.className = 'slider-label';
        lbl.textContent = label;
        const input = document.createElement('input');
        input.type = 'range';
        input.id = id;
        input.className = 'ft-slider';
        input.min = String(min);
        input.max = String(max);
        input.value = String(value);
        const out = document.createElement('span');
        out.className = 'slider-val';
        out.id = id + '-val';
        out.textContent = String(value);
        input.addEventListener('input', () => { out.textContent = input.value; });
        input.addEventListener('change', () => onCommit(parseInt(input.value, 10)));
        row.append(lbl, input, out);
        wrap.appendChild(row);
        return input;
    }

    if (typeof radioState.agc_threshold === 'number') {
        slider('AGC-T', 'slider-agct', Math.round(radioState.agc_threshold), 0, 100,
               (v) => sendCommand('agc_threshold', v));
    }

    const note = document.createElement('div');
    note.style.cssText = 'font-size:11px;color:var(--text-secondary);line-height:1.5;';
    note.textContent = 'AGC-T 是「能施加的最大增益」：调法是先把它推到最右，再慢慢往回收，'
        + '收到频段噪底刚开始变小为止。太低 → 弱信号永远弱；太高 → 噪底吵。';
    wrap.appendChild(note);
    return wrap;
}

function refreshGainSection() {
    const old = document.getElementById('gain-section');
    if (!old) return;
    const fresh = buildGainSection();
    if (fresh) old.replaceWith(fresh);
}

function refreshAntennaSection() {
    const old = document.getElementById('antenna-section');
    if (!old) return;
    const fresh = buildAntennaSection();
    if (fresh) old.replaceWith(fresh);
}

function showSettingsPanel() {
    const existing = document.querySelector('.modal-overlay');
    if (existing) existing.remove();

    const overlay = document.createElement('div');
    overlay.className = 'modal-overlay';
    const content = document.createElement('div');
    content.className = 'modal-content';

    const title = document.createElement('div');
    title.className = 'modal-title';
    title.textContent = '电台高级设置';
    content.appendChild(title);

    const blurb = document.createElement('div');
    blurb.style.cssText = 'font-size:12px;color:var(--text-secondary);margin:0 2px 10px;';
    blurb.textContent = '日常操作之外的东西都在这里：降噪/消噪电平、发射功率、增益、静噪。';
    content.appendChild(blurb);
    // 天线在最上面：它决定了"有没有信号"，比任何一个滑块都靠前。
    const antennaSection = buildAntennaSection();
    if (antennaSection) content.appendChild(antennaSection);
    const gainSection = buildGainSection();
    if (gainSection) content.appendChild(gainSection);

    // 一行滑块：id 沿用主界面那一套，这样 radioState 的同步（setSlider / setText）
    // 在弹窗打开时照样生效。
    function addSlider(id, valId, label, min, max, value, hint, onCommit, fmt) {
        // Capability gate: do not create a control the backend cannot act
        // on.  The SunSDR page would otherwise show RF Gain / SQL / NR
        // sliders whose commands the server now correctly refuses.
        const capKey = {
            'slider-rfgain': 'has_rf_gain',
            'slider-nrlevel': 'has_nr_level',
            'slider-nblevel': 'has_nb_level',
            'slider-sql': 'has_squelch',
            'slider-micgain': 'has_mic_gain',
        }[id];
        const caps = _caps();
        if (capKey && caps && caps[capKey] === false) return null;
        const row = document.createElement('div');
        row.className = 'slider-row';
        const lbl = document.createElement('span');
        lbl.className = 'slider-label';
        lbl.textContent = label;
        const slider = document.createElement('input');
        slider.type = 'range';
        slider.id = id;
        slider.className = 'ft-slider';
        slider.min = String(min);
        slider.max = String(max);
        slider.value = String(value);
        _bindRangeFill(slider);
        const val = document.createElement('span');
        val.className = 'slider-val';
        val.id = valId;
        val.textContent = fmt ? fmt(value) : String(value);
        row.append(lbl, slider, val);
        content.appendChild(row);
        if (hint) {
            const note = document.createElement('div');
            note.style.cssText = 'font-size:11px;color:var(--text-secondary);margin:-2px 2px 8px;';
            note.textContent = hint;
            content.appendChild(note);
        }
        slider.addEventListener('input', function() {
            // 拖动中：让 renderSliders() 的回显让路。这个判据以前只被读、
            // 从来没人置位，于是轮询随时能把正在拖的拇指弹回去。
            slider.dataset.dragging = '1';
            setText(valId, fmt ? fmt(parseInt(this.value, 10)) : this.value);
        });
        slider.addEventListener('change', function() {
            delete slider.dataset.dragging;
            onCommit(parseInt(this.value, 10));
        });
        return slider;
    }

    const rfGainPct = Math.round((radioState.rf_gain == null ? 255 : radioState.rf_gain) / 255 * 100);
    let micVolDb = 0;
    try {
        const stored = FT710Settings.getCookie('ft710_micVolDb');
        if (stored !== null && !isNaN(parseFloat(stored))) {
            micVolDb = parseFloat(stored);
        } else {
            // One-time migration from the old linear 0-200 (100 = unity).
            const legacy = parseInt(FT710Settings.getCookie('ft710_micVol'), 10);
            if (!isNaN(legacy) && legacy > 0) micVolDb = 20 * Math.log10(legacy / 100);
        }
    } catch (e) { /* cookie 坏掉就用 0 dB */ }
    micVolDb = Math.max(-20, Math.min(25, Math.round(micVolDb)));

    addSlider('slider-rfpower-p', 'val-rfpower-p', 'RF PWR', 5, 100,
              radioState.rf_power || 100,
              radioState.power_meter !== undefined ? 'FT-710: 瓦特（5-100 W）· IC-7300: 百分比' : '',
              function(v) {
                  sendCommand('rf_power', v);
                  radioState.rf_power = v;   // optimistic; next poll corrects if needed
              });

    // 标签就叫 NR Level：FT-710 这条 CAT 命令是 `RL`（NR 等级，1-15），而 Yaesu 的
    // "DNR" 是 FTDX10/101 那代面板上的叫法 —— 在 FT-710 上 `DN` 根本不查降噪，
    // 它是"当前 VFO 往下走一步"，发出去会把频率挪走（cat_controller 里明令禁止）。
    addSlider('slider-nrlevel', 'val-nrlevel', 'NR Level', 1, 15,
              radioState.nr_level || 8,
              '数字降噪强度（NR 打开后生效）。有些 Yaesu 机型面板上叫 DNR，是同一个东西',
              function(v) { sendCommand('nr_level', v); radioState.nr_level = v; });

    addSlider('slider-nblevel', 'val-nblevel', 'NB Level', 0, 10,
              radioState.nb_level || 5, '噪声消除的强度（NB 打开后生效）',
              function(v) { sendCommand('nb_level', v); radioState.nb_level = v; });

    addSlider('slider-rfgain', 'val-rfgain', 'RF Gain', 0, 100, rfGainPct,
              '接收前端增益（100% = 电台最大值）',
              function(pct) {
                  const raw = Math.round(pct * 255 / 100);
                  sendCommand('rf_gain', raw);
                  radioState.rf_gain = raw;
              });

    // SQL（静噪）：0 = 常开，100 = 最强门限。服务端统一按 0-100 收
    // （FT-710/Yaesu 发 `SQ0xxx`，Icom 在此之上映射到 CI-V 0-255）。
    // 真值只有一个来源：radioState.squelch。自 v1.28.27 起 FT-710 / Yaesu 也回读
    // `SQ0`（2 s 档，Icom 5 s 档），所以 **0 是合法值**（静噪常开，SSB 就是这个位置），
    // 不能当成「还没有状态」。旧写法用 falsy 判据（将 0 视作空值）正是这么干的，两处后果实测过：
    //   ① 0 一律退到 cookie，于是 cookie 里留着的 100 冒充电台真值 —— 滑杆显示 100，
    //      电台其实在 0（2026-11-19 现场，盒子 .217：CAT 回 `SQ0000;`、服务端
    //      `squelch=0`，弹窗里是 100）；
    //   ② 它还把 `radioState.squelch` 一起改成 cookie 值，之后 renderSliders 看到
    //      「拇指 == 状态」就再也不纠正 —— 于是重启、重开页、重开弹窗都还是 100。
    // 所以 cookie 只作「后端确实没有回读时」的种子，且绝不回写状态。
    const sqlKnown = typeof radioState.squelch === 'number' && Number.isFinite(radioState.squelch);
    let sqlValue = sqlKnown ? radioState.squelch : 0;
    if (!sqlKnown) {
        try {
            const storedSql = FT710Settings.getCookie('ft710_sql');
            const parsedSql = storedSql === null ? NaN : parseInt(storedSql, 10);
            if (!isNaN(parsedSql)) sqlValue = parsedSql;
        } catch (e) { /* cookie 坏了就用 0 */ }
    }
    sqlValue = Math.max(0, Math.min(100, sqlValue));
    // 真值在手时顺手把 cookie 也校正过来：旧版本留下的 100 会一直活在浏览器里，
    // 只有真值能把它们冲掉（不依赖操作员下一次拖动）。
    if (sqlKnown) {
        try { FT710Settings.setCookie('ft710_sql', String(sqlValue)); } catch (e) { /* 只影响下次初值 */ }
    }

    addSlider('slider-sql', 'val-sql', 'SQL', 0, 100, sqlValue,
              '静噪门限：0 = 常开，越大越静。仅在电台 RF/SQL VR 设为 "SQL" 时生效'
              + '（设为 RF 时旋钮管增益，静噪不参与）',
              function(v) {
                  sendCommand('squelch', v);
                  radioState.squelch = v;   // 乐观更新；Icom 的 5 s 回读会纠正
                  FT710Settings.setCookie('ft710_sql', String(v));
              });

    addSlider('slider-micgain', 'val-micgain', 'Mic Gain', 0, 100,
              radioState.mic_gain || 50, '电台侧话筒增益',
              function(v) {
                  sendCommand('mic_gain', v);
                  radioState.mic_gain = v;
                  FT710Settings.setCookie('ft710_micGain', String(v));
              });

    // 上限从 2×（+6 dB）提到 +25 dB：现场一支偏轻的耳机麦克风，6 dB 不够，
    // 而盒子的 TX 麦克风增益是另一层（它作用于所有设备、在 ☰ 菜单里）。
    addSlider('slider-micvol', 'val-micvol', 'Mic Vol', -20, 25, micVolDb,
              '这台设备上的软件增益（dB，只影响本浏览器发出的音频；盒子级 TX 增益在 ☰ 菜单里）',
              function(v) {
                  FT710Settings.setCookie('ft710_micVolDb', String(v));
                  if (typeof _setDeviceMicGain === 'function') _setDeviceMicGain(Math.pow(10, v / 20));
              },
              _formatDb);

    const close = document.createElement('button');
    close.className = 'modal-close';
    close.id = 'rsp-close';
    close.textContent = 'Close';
    content.appendChild(close);

    overlay.appendChild(content);
    document.body.appendChild(overlay);

    document.getElementById('rsp-close').addEventListener('click', () => { overlay.remove(); });
    overlay.addEventListener('click', (e) => { if (e.target === overlay) overlay.remove(); });
}

// ── Haptic Feedback ─────────────────────────────────────────────────
function hapticFeedback(pattern) {
    if ('vibrate' in navigator) {
        if (pattern === 'medium') navigator.vibrate(15);
        else navigator.vibrate(8);
    }
}

// ── Error toast ─────────────────────────────────────────────────────
// Server 'error' messages (e.g. "Radio not connected", "Band change
// failed") used to go to the console only — surface them to the operator.
function showToast(message, durationMs) {
    let toast = document.getElementById('ft710-toast');
    if (!toast) {
        toast = document.createElement('div');
        toast.id = 'ft710-toast';
        document.body.appendChild(toast);
    }
    toast.textContent = message;
    toast.classList.add('show');
    clearTimeout(toast._hideTimer);
    toast._hideTimer = setTimeout(() => { toast.classList.remove('show'); }, durationMs || 3500);
}

// ── Frequency input (click-to-edit) ─────────────────────────────────
function initFreqInput() {
    const display = document.getElementById('freq-display');
    const input = document.getElementById('freq-input');
    if (!display || !input) return;

    display.addEventListener('click', () => {
        const freq = radioState.active_vfo === 'A' ? radioState.vfo_a_freq : radioState.vfo_b_freq;
        // Show MHz with kHz precision
        input.value = (freq / 1e6).toFixed(3);
        display.querySelectorAll('span').forEach(s => { s.style.display = 'none'; });
        input.style.display = '';
        input.focus();
        input.select();
    });

    function hideInput() {
        input.style.display = 'none';
        display.querySelectorAll('span').forEach(s => { s.style.display = ''; });
    }

    input.addEventListener('blur', () => { commitFreq(); });
    input.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') { e.preventDefault(); commitFreq(); input.blur(); }
        if (e.key === 'Escape') { hideInput(); }
    });

    function commitFreq() {
        const raw = input.value.trim();
        if (!raw) { hideInput(); return; }
        let hz = parseFloat(raw);
        if (isNaN(hz)) { hideInput(); return; }
        // If entered as kHz (< 100,000), convert to Hz
        if (hz < 100000 && !raw.includes('.')) hz *= 1000;
        // If entered as MHz (has decimal or < 1000), convert to Hz
        if (hz < 1000) hz *= 1e6;
        hz = Math.round(hz);
        hz = _clampFreq(hz);
        const field = radioState.active_vfo === 'A' ? 'freq' : 'vfo_b_freq';
        sendCommand(field, hz);
        if (radioState.active_vfo === 'A') radioState.vfo_a_freq = hz;
        else radioState.vfo_b_freq = hz;
        renderFrequency();
        hideInput();
    }
}

// ── Initialize ──────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
    initFt8EngineSwitch();
    initUI();
    initFreqInput();
    _syncAllRangeFills();
});
