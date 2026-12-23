/**
 * NiCo frontend logic.
 *
 * Section markers in generated Nix:   `  # ── SectionName ──…`
 * Brick block markers in generated Nix: `# <brick: Section / #N name>` … `# </brick: name>`
 *
 * Both are detected and rendered specially in the right-panel preview.
 * Collapsible state is persisted in localStorage and stays in sync between
 * the left-panel sections and the right-panel code view.
 */

'use strict';

// ── Icon helper ───────────────────────────────────────────────────────────
/** Returns an HTML string for a Lucide icon span. Theme-swappable via icons.css. */
function niIcon(name) {
  return `<span class="ni-icon ni-icon-${name}" aria-hidden="true"></span>`;
}

// ── Elapsed-time spinner ──────────────────────────────────────────────────
// Rebuild and dry-run can sit for minutes without a new output line. A
// turning `| / - \` with the elapsed time shows that NiCo is still waiting,
// not stuck. Characters and digits only, so nothing to translate.
const ELAPSED_SPIN_FRAMES = ['|', '/', '-', '\\'];
const ELAPSED_SPIN_MS     = 120;

/** `m:ss` for a duration in milliseconds. */
function fmtElapsed(ms) {
  const s = Math.max(0, Math.floor(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

/**
 * Animate `el` as `| 1:23` until stop() is called.
 *
 * startMs is when the wait began (epoch ms), so a monitor reopened after a
 * reload can count from the job's real start; setStart() moves it later.
 * stop() leaves the element alone if the caller has written into it
 * meanwhile, and clears it otherwise.
 */
function startElapsedSpinner(el, startMs = Date.now()) {
  let frame = 0;
  let start = startMs;
  let shown = '';
  const render = () => {
    shown = `${ELAPSED_SPIN_FRAMES[frame % ELAPSED_SPIN_FRAMES.length]} ${fmtElapsed(Date.now() - start)}`;
    el.textContent = shown;
  };
  render();
  let timer = setInterval(() => { frame++; render(); }, ELAPSED_SPIN_MS);
  return {
    setStart(ms) { start = ms; if (timer) render(); },
    stop() {
      if (!timer) return;
      clearInterval(timer);
      timer = null;
      if (el.textContent === shown) el.textContent = '';
    },
  };
}

// ── CSRF ──────────────────────────────────────────────────────────────────
const CSRF_TOKEN = document.querySelector('meta[name="csrf-token"]')?.content ?? '';

/** Drop-in fetch replacement that adds the CSRF token to every request.
 *  GET needs it too: /api/file only persists its type stamp for requests
 *  that prove same-origin via the token. */
function csrfFetch(url, options = {}) {
  const headers = { ...(options.headers || {}), 'X-CSRF-Token': CSRF_TOKEN };
  return fetch(url, { ...options, headers });
}

// Reading this machine allowed once (hostread.py, Martin 2026-11-26): the
// kinds released with "Allow once" go along as X-NiCo-Read-Once with every
// request to NiCo until the page is reloaded. Nothing is stored.
const _readOnce = new Set();
// This page load's identity (two-tab bug, Martin 2026-12-06): NiCo's own
// last write to a file is "not from outside" only for the tab that made it,
// so a second tab with an older form gets the "changed meanwhile" question
// instead of silently overwriting the first one's save (outside.py).
// A reload is a new tab – it loads the form afresh anyway.
const NICO_TAB = (crypto.randomUUID ? crypto.randomUUID()
                  : String(Date.now()) + Math.random().toString(16).slice(2));
// Unsaved changes of this page, reported to NiCo (NiCo Tray, Martin
// 2026-12-20): quitting from the tray is refused while a page holds some,
// because it skips this page's "save first". Sent when the state changes
// (Sidebar.refreshUnsaved calls this) and every 5 s as a sign of life; a
// page silent for a minute no longer counts (server.py, PAGE_STALE).
//
// The sign of life also tells the page that NiCo is gone (VM test
// 2026-12-20: quit from NiCo Tray left the page looking alive). A quit is
// announced in the answer ("quitting", server.py) and shows the same notice
// as the quit button; two missed answers without it mean NiCo ended
// unexpectedly - another notice, so a crash does not look like a quit
// (Martin 2026-12-20). Once NiCo answers again (started anew, e.g. from
// NiCo Tray) the page reloads itself. Not while this page restarts NiCo itself
// (restartNico has its own wait).
let _pageDirtySent = null, _pageSentAt = 0, _pageMissed = 0, _nicoGone = false;
let nicoLeaving = false;
// Which NiCo this page belongs to (/api/status "instance", new on every
// start). While quitting, NiCo still answers for up to QUIT_WAIT seconds;
// "any answer" took that for a new start, reloaded, and the reload met no
// NiCo - the start of the page then fell into the setup wizard (laptop test
// 2026-12-21). Only another instance means NiCo runs again.
let _pageInstance = '';
// What this page waits for from the user (NiCo Tray shows it, Martin
// 2026-12-20): "sudo" while the password is asked, "question" while the
// build-from-source question is open. Set by rebuild.js, sent at once.
let _pageWaiting = '', _pageWaitingSent = '';
function setPageWaiting(kind) {
  _pageWaiting = kind || '';
  reportPageState();
}
function showNicoGone(key = 'quit.done') {
  if (_nicoGone) return;
  _nicoGone = true;
  document.body.innerHTML = `<p style="font-family:monospace;padding:2rem;color:#cdd6f4">${escHtml(t(key))}</p>`;
}
function reportPageState(closed = false) {
  if (_nicoGone) {
    // Waiting for NiCo to come back: an answer from another instance.
    fetch('/api/status', { cache: 'no-store' }).then(r => r.ok ? r.json() : null).then(s => {
      if (s?.instance && s.instance !== _pageInstance) location.reload();
    }).catch(() => {});
    return;
  }
  const dirty = typeof Sidebar !== 'undefined' && !!Sidebar.hasUnsaved?.();
  // 4 s, not 5: with the 5 s timer a hair early, 5 would skip every other beat.
  if (!closed && dirty === _pageDirtySent && _pageWaiting === _pageWaitingSent
      && Date.now() - _pageSentAt < 4000) return;
  _pageDirtySent = dirty; _pageWaitingSent = _pageWaiting; _pageSentAt = Date.now();
  csrfFetch('/api/page/state', {
    method: 'POST', keepalive: true,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ dirty, closed, waiting: _pageWaiting }),
  }).then(async r => {
    _pageMissed = 0;
    const d = await r.json().catch(() => null);
    if (d?.quitting && !closed && !nicoLeaving) showNicoGone();
  }).catch(() => {
    if (closed || nicoLeaving) return;
    if (++_pageMissed >= 2) showNicoGone('quit.lost');
  });
}
setInterval(() => reportPageState(), 5000);
window.addEventListener('pagehide', () => reportPageState(true));

const _plainFetch = window.fetch.bind(window);
window.fetch = (input, init = {}) => {
  const url = typeof input === 'string' ? input : (input?.url || '');
  if (url.startsWith('/api/') || url.startsWith(location.origin + '/api/')) {
    const headers = new Headers(init.headers || (typeof input === 'string' ? undefined : input.headers));
    headers.set('X-NiCo-Tab', NICO_TAB);
    if (_readOnce.size) headers.set('X-NiCo-Read-Once', [..._readOnce].join(','));
    init = { ...init, headers };
  }
  return _plainFetch(input, init).then(res => {
    _noteIndexMarked(res);
    _noteCheckpointSkipped(res);
    _noteCheckpointError(res);
    _noteLinkOut(res);
    return res;
  });
};

// A write went to disk, but its checkpoint failed (server.py, header
// X-NiCo-Checkpoint-Error; revision 2026-12-19, finding 02). Said once here
// for every write path: before, each caller dropped the result and the save
// passed as backed up - nothing was uploaded either. One dialog at a time;
// a save series that fails five times in a row is one message.
// A file linked in from outside the config, refused for reading or writing
// (server.py, header X-NiCo-Link-Out; revision 2026-12-19, finding 06).
// Each file is named once per page load - a form save touches it again and
// again, the user needs to hear it once.
const _linkOutNamed = new Set();
function _noteLinkOut(res) {
  const raw = res.headers?.get?.('X-NiCo-Link-Out');
  if (!raw) return;
  let file;
  try { file = decodeURIComponent(raw); } catch { file = raw; }
  if (_linkOutNamed.has(file)) return;
  _linkOutNamed.add(file);
  nicoAlert(t('errors.ERR_LINK_OUT', file));
}

let _checkpointAlertOpen = false;
function _noteCheckpointError(res) {
  const raw = res.headers?.get?.('X-NiCo-Checkpoint-Error');
  if (!raw || _checkpointAlertOpen) return;
  let reason;
  try { reason = decodeURIComponent(raw); } catch { reason = raw; }
  // Held back by changes marked outside NiCo: _noteIndexMarked asks.
  if (reason === 'ERR_INDEX_MARKED') return;
  _checkpointAlertOpen = true;
  Promise.resolve(nicoAlert(t('git.checkpointFailed', tErr(reason))))
    .finally(() => { _checkpointAlertOpen = false; });
}

// Files left out of a checkpoint for their size (header X-NiCo-Checkpoint-
// Skipped, Codex re-check 2026-12-19, rest of finding 02): named for every
// way of saving, text mode included; nothing was uploaded automatically.
let _skippedOpen = false;
function _noteCheckpointSkipped(res) {
  const raw = res.headers?.get?.('X-NiCo-Checkpoint-Skipped');
  if (!raw || _skippedOpen || typeof _showSkippedLargeModal !== 'function') return;
  let info;
  try { info = JSON.parse(decodeURIComponent(raw)); } catch { info = null; }
  // Unreadable: still warned, without names - never silently dropped.
  const files = Array.isArray(info?.files) ? [...info.files] : [];
  if (info?.more) files.push(t('git.skippedLarge.more', info.more));
  _skippedOpen = true;
  _showSkippedLargeModal(files, { incomplete: info?.pushed ? 'pushed' : true,
                                  onClose: () => { _skippedOpen = false; } });
}

// Any route that ran into changes marked outside NiCo (header X-NiCo-Index-
// Marked, finding 11): one question, one window at a time. "Go on" stages
// and notes the index as NiCo's own; a held-back checkpoint is made at once,
// any other action is to be started again.
let _indexAskOpen = false;
function _noteIndexMarked(res) {
  if (!res.headers?.get?.('X-NiCo-Index-Marked') || _indexAskOpen) return;
  const checkpoint = res.headers.get('X-NiCo-Checkpoint-Error') === 'ERR_INDEX_MARKED';
  _indexAskOpen = true;
  (async () => {
    if (!await _askIndexMarked()) return;
    const r = await csrfFetch('/api/git/index-accept', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ checkpoint }),
    }).catch(() => null);
    if (!r?.ok) { showToast(t('toast.error'), 'error'); return; }
    if (!checkpoint) showToast(t('git.indexMarkedAgain'), 'success');
  })().catch(() => {}).finally(() => { _indexAskOpen = false; });
}

// Changes marked for the next commit outside NiCo (git add -p): NiCo's
// staging would replace that selection. Asked before it happens, the rest is
// the user's matter (revision 2026-12-19, finding 11, decision Martin).
function _askIndexMarked() {
  return nicoConfirm(t('git.indexMarked'), { okLabel: t('git.indexMarkedGo') });
}

/** Before a rebuild or dry run: true = go ahead. A failed check does not
 *  stop anything - the server refuses the staging itself then. */
async function indexGate() {
  const st = await fetch('/api/git/index-check').then(r => r.json()).catch(() => null);
  if (!st?.marked) return true;
  if (!await _askIndexMarked()) return false;
  const res = await csrfFetch('/api/git/index-accept', { method: 'POST' }).catch(() => null);
  return !!res?.ok;
}

// ── i18n ──────────────────────────────────────────────────────────────────────
let _lang        = {};
let currentLang  = 'de';

// Flag emoji per language code – extend when new lang files are added
const LANG_FLAGS = { de:'🇩🇪', en:'🇬🇧', es:'🇪🇸', fr:'🇫🇷', ja:'🇯🇵', ru:'🇷🇺', zh:'🇨🇳' };

// ── Section documentation links ────────────────────────────────────────────────
let _sectionLinks = {};

// ── Sections ───────────────────────────────────────────────────────────────────
// Code -> i18n key, loaded once from /api/sections. The table lives in brix.py;
// copying it here would create a second truth that drifts.
let _sections       = {};
let _sectionsLegacy = {};
let SECTION_HOST_PREFIX = 'HOST:';
let SECTION_HDR_SEP     = '·';

async function loadSections() {
  try {
    const data = await fetch('/api/sections').then(r => r.json());
    _sections = {};
    (data.sections || []).forEach(s => { _sections[s.code] = s.i18n; });
    _sectionsLegacy     = data.legacy || {};
    SECTION_HOST_PREFIX = data.host_prefix || SECTION_HOST_PREFIX;
    SECTION_HDR_SEP     = data.header_sep  || SECTION_HDR_SEP;
  } catch (_) { /* labels fall back to the code itself */ }
}

// ── Files from a newer NiCo version ────────────────────────────────────────────
// Nothing can be destroyed – unknown content is kept as a brick – but blocks
// may get reordered. So this warns and lets the user decide instead of locking
// them out, and makes a safety commit before the first write.
async function checkFileFormat() {
  let data;
  try {
    data = await fetch('/api/format/check').then(r => r.json());
  } catch (_) { return; }
  const tooNew = data.too_new || [];
  if (!tooNew.length) return;

  const list = document.getElementById('format-files');
  if (list) {
    list.textContent = tooNew
      .map(f => t('format.fileLine', f.file, f.format, data.known))
      .join('\n');
  }
  document.getElementById('format-overlay')?.classList.remove('hidden');
}

function _closeFormatDialog() {
  document.getElementById('format-overlay')?.classList.add('hidden');
}

async function formatProceed() {
  const res  = await csrfFetch('/api/format/safety-commit', { method: 'POST' });
  const data = await res.json().catch(() => ({}));
  if (!data.success && data.message) showToast(t('format.commitFailed', tErr(data.message)), 'error');
  await csrfFetch('/api/format/proceed', { method: 'POST' }).catch(() => {});
  _closeFormatDialog();
  showToast(t('format.proceeding'), 'success');
}

const _SECTION_CODE_RE = /^[A-Z0-9]{4}(:[A-Za-z0-9_.-]+)?$/;

/** Section code for any spelling – mirrors brix.normalize_section(). */
function normalizeSection(name) {
  name = String(name || '').trim();
  if (_SECTION_CODE_RE.test(name)) return name;
  const host = name.match(/^Host:\s*(\S+)$/);
  if (host) return SECTION_HOST_PREFIX + host[1];
  return _sectionsLegacy[name] || name;
}

/** Section code from the text captured out of a `# ── … ──` header line. */
function sectionOfHeader(text) {
  const head = String(text || '');
  const cut  = head.includes(SECTION_HDR_SEP) ? head.split(SECTION_HDR_SEP)[0] : head;
  return normalizeSection(cut);
}

/** Section name in the user's language; the code itself when unknown. */
function secLabel(code) {
  code = String(code || '').trim();
  if (code.startsWith(SECTION_HOST_PREFIX)) {
    return t('sec.host', code.slice(SECTION_HOST_PREFIX.length));
  }
  const key = _sections[code];
  if (!key) return code;
  const text = _lang[key];
  return (!text || text === '__TODO__') ? code : text;
}

/** Replace section codes inside a validator parameter with their names. */
function secParams(params) {
  return (params || []).map(p => {
    const parts = String(p).split(', ');
    if (!parts.every(x => x in _sections || x.startsWith(SECTION_HOST_PREFIX))) return p;
    return parts.map(x => `"${secLabel(x)}"`).join(', ');
  });
}

function t(key, ...args) {
  let str = _lang[key] ?? key;
  args.forEach((a, i) => { str = str.replaceAll(`{${i}}`, String(a)); });
  return str;
}

/** Like t(), but falls back to a server-provided text (e.g. German validator
 *  messages) when the key is missing or still a __TODO__ placeholder. */
function tOr(key, fallback, ...args) {
  const raw = key ? _lang[key] : undefined;
  if (!raw || raw === '__TODO__') return fallback;
  let str = raw;
  args.forEach((a, i) => { str = str.replaceAll(`{${i}}`, String(a)); });
  return str;
}

/**
 * Translate an API error code (e.g. "ERR_NO_DIR") to a localised string.
 * Falls back to the raw code if no translation is found.
 * Non-code strings (not starting with "ERR_") are returned as-is,
 * so callers don't need to distinguish between codes and free text.
 */
function tErr(codeOrText) {
  if (!codeOrText) return t('toast.error');
  if (!codeOrText.startsWith('ERR_')) return codeOrText;
  // A code may carry its data behind the unit separator:
  // "ERR_GIT_FAILED_OUT\x1fgit push\x1f<output>" fills {0} and {1} of the
  // translation. That separator appears in neither a file name nor git's
  // output, so nothing can be mistaken for one. Without data the split
  // yields a single element and this behaves exactly as before.
  const [code, ...params] = codeOrText.split('\x1f');
  return t(`errors.${code}`, ...params);
}

// ── Reading this machine: release (hostread.py) ─────────────────────────────
// Three releases, all off until the user switches them on (Martin,
// 2026-11-21): read_host_validator, read_host_hardware,
// read_host_generations. One way for every place that offers a release: a
// button with data-host-read="<kind>". The click switches the app setting
// on, replaces the button by a short confirmation and sends the event
// "host-read-released" (detail = kind) up the page, so the place can reload.

/** Switch one release on. Resolves true when stored. */
async function releaseHostRead(kind) {
  try {
    const r = await csrfFetch('/api/app/settings', {
      method:  'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify({ [kind]: true }),
    });
    return r.ok;
  } catch { return false; }
}

/** HTML of the release buttons for `kind`: once (until reload, not
 *  stored) and always (the app setting). */
function hostReadButton(kind) {
  return `<span class="host-read-btns" style="display:inline-flex;gap:6px;margin-top:6px">
    <button type="button" class="btn-surface btn-small" data-host-read-once="${escHtml(kind)}">${escHtml(t('hostRead.once'))}</button>
    <button type="button" class="btn-surface btn-small" data-host-read="${escHtml(kind)}">${escHtml(t('hostRead.release'))}</button>
  </span>`;
}

/** Release `kind` once: until the page is reloaded. */
function releaseHostReadOnce(kind) {
  _readOnce.add(kind);
}

document.addEventListener('click', async e => {
  const btn = e.target.closest?.('[data-host-read], [data-host-read-once]');
  if (!btn) return;
  const once = 'hostReadOnce' in btn.dataset;
  const kind = once ? btn.dataset.hostReadOnce : btn.dataset.hostRead;
  btn.disabled = true;
  if (once) {
    releaseHostReadOnce(kind);
  } else if (!await releaseHostRead(kind)) {
    btn.disabled = false;
    showToast(t('toast.error'), 'error');
    return;
  }
  const note = document.createElement('div');
  note.className = 'hint';
  note.style.marginTop = '6px';
  note.textContent = t(once ? 'hostRead.releasedOnce' : 'hostRead.released');
  (btn.closest('.host-read-btns') || btn).replaceWith(note);
  note.dispatchEvent(new CustomEvent('host-read-released', { bubbles: true, detail: kind }));
  if (!once) {
    document.querySelectorAll(`input[data-host-read-setting="${kind}"]`)
      .forEach(cb => { cb.checked = true; });
  }
});

/** A function needs a release that is off: ask - Cancel / Allow once /
 *  Always allow (Martin 2026-11-26). Resolves true when it may read now. */
async function askHostRead(kind, text) {
  const flow = openFlowDialog(t('hostRead.askTitle'));
  const v = await flow.step({ text, buttons: [
    { label: t('dialog.cancel'), value: 'cancel' },
    { label: t('hostRead.once'), value: 'once' },
    { label: t('hostRead.release'), value: 'always', primary: true }] });
  flow.close();
  if (v === 'once') { releaseHostReadOnce(kind); return true; }
  if (v !== 'always') return false;
  if (!await releaseHostRead(kind)) { showToast(t('toast.error'), 'error'); return false; }
  document.querySelectorAll(`input[data-host-read-setting="${kind}"]`)
    .forEach(cb => { cb.checked = true; });
  return true;
}

// ── NiCo dialogs instead of the browser's own ─────────────────────────────
// confirm(), alert() and prompt() look like the browser, not like NiCo, and
// differ per browser (VM test 2026-11-21). One small dialog for all of them,
// built like every other dynamic overlay (.overlay > .dialog). Closed by its
// buttons only, never by a click beside it; Enter confirms, Escape cancels.

/** Text with \n\n as paragraphs and \n as line breaks, escaped. */
function _dialogText(text) {
  return String(text ?? '').split(/\n{2,}/)
    .map(p => `<p class="dialog-info">${escHtml(p).replace(/\n/g, '<br>')}</p>`).join('');
}

/**
 * The one dialog behind nicoConfirm/nicoAlert/nicoPrompt. Resolves with
 * true/false (confirm, alert), the entered text or null (prompt).
 */
function _nicoDialog({ title = '', text = '', okLabel, cancel = true, danger = false,
                       input = null, altLabel = '' }) {
  return new Promise(resolve => {
    const overlay = document.createElement('div');
    overlay.className = 'overlay';
    overlay.innerHTML = `
      <div class="dialog">
        ${title ? `<h2 class="dialog-title">${escHtml(title)}</h2>` : ''}
        ${_dialogText(text)}
        ${input !== null ? `<input type="text" class="nico-dialog-input">` : ''}
        <div class="dialog-actions">
          ${cancel ? `<button type="button" class="btn-secondary" data-nd="cancel">${escHtml(t('dialog.cancel'))}</button>` : ''}
          ${altLabel ? `<button type="button" class="btn-secondary" data-nd="alt">${escHtml(altLabel)}</button>` : ''}
          <button type="button" class="${danger ? 'action-btn btn-red' : 'btn-primary'}" data-nd="ok">${escHtml(okLabel || t('dialog.ok'))}</button>
        </div>
      </div>`;
    document.body.appendChild(overlay);
    const field = overlay.querySelector('.nico-dialog-input');
    if (field) field.value = input;
    // r: 'ok' | 'cancel' | 'alt'
    const done = r => {
      document.removeEventListener('keydown', onKey, true);
      overlay.remove();
      const ok = r === 'ok';
      resolve(input !== null ? (ok ? field.value : null)
              : altLabel ? (r === 'cancel' ? false : r) : ok);
    };
    const onKey = e => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); done('cancel'); }
      else if (e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); done('ok'); }
    };
    document.addEventListener('keydown', onKey, true);
    overlay.querySelectorAll('[data-nd]').forEach(b =>
      b.addEventListener('click', () => done(b.dataset.nd)));
    (field || overlay.querySelector('[data-nd="ok"]')).focus();
    field?.select();
  });
}

/** Yes/no question. Resolves true on OK. `danger` paints OK red. */
function nicoConfirm(text, { title = '', okLabel = '', danger = false } = {}) {
  return _nicoDialog({ title, text, okLabel, danger });
}

/** Three ways out: Cancel, an alternative, OK (quit dialog: Restart / Quit,
 *  2026-11-25). Resolves 'ok', 'alt' or false. */
function nicoChoice(text, { title = '', okLabel = '', altLabel, danger = false } = {}) {
  return _nicoDialog({ title, text, okLabel, altLabel, danger });
}

/** One window for a process with several steps (Martin, 2026-11-25): each
 *  step replaces the previous one in the same window, instead of rows
 *  opening below a button in the admin panel. Same look as the dialogs
 *  above; closed by its buttons only, Escape = the 'cancel' button where a
 *  step has one.
 *
 *  flow.step({ text, node, error, buttons }) shows a step and resolves with
 *  the value of the clicked button. buttons: [{ label, value, primary,
 *  danger }]. Enter outside a button presses the primary/danger one.
 *  flow.busy(text) shows a waiting text without buttons, flow.close()
 *  removes the window. */
function openFlowDialog(title) {
  const overlay = document.createElement('div');
  overlay.className = 'overlay';
  overlay.innerHTML = `
    <div class="dialog flow-dialog">
      <h2 class="dialog-title"></h2>
      <div class="flow-body"></div>
      <div class="dialog-actions"></div>
    </div>`;
  overlay.querySelector('.dialog-title').textContent = title;
  document.body.appendChild(overlay);
  const body    = overlay.querySelector('.flow-body');
  const actions = overlay.querySelector('.dialog-actions');
  let onKey = null;
  const dropKey = () => {
    if (onKey) document.removeEventListener('keydown', onKey, true);
    onKey = null;
  };
  return {
    el: overlay,
    step({ text = '', node = null, error = '', buttons = [], stacked = false } = {}) {
      dropKey();
      body.innerHTML = text ? _dialogText(text) : '';
      if (node) body.appendChild(node);
      if (error) {
        const p = document.createElement('p');
        p.className = 'dialog-info import-err flow-error';
        p.textContent = error;
        body.appendChild(p);
      }
      actions.innerHTML = '';
      // Long choices one below the other (edit mode, 2026-12-15).
      actions.classList.toggle('dialog-actions-stack', !!stacked);
      return new Promise(resolve => {
        const finish = v => { dropKey(); resolve(v); };
        for (const b of buttons) {
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.className = b.danger ? 'action-btn btn-red' : b.primary ? 'btn-primary' : 'btn-secondary';
          btn.textContent = b.label;
          btn.dataset.flow = b.value;
          btn.addEventListener('click', () => finish(b.value));
          actions.appendChild(btn);
        }
        const main = buttons.find(b => b.primary || b.danger);
        onKey = e => {
          // Only while this window has the focus: the directory browser
          // opens on top of it and handles its own keys.
          const a = document.activeElement;
          if (a && a !== document.body && !overlay.contains(a)) return;
          if (e.key === 'Escape' && buttons.some(b => b.value === 'cancel')) {
            e.preventDefault(); e.stopPropagation(); finish('cancel');
          } else if (e.key === 'Enter' && main && !(a && a.tagName === 'BUTTON')) {
            e.preventDefault(); e.stopPropagation(); finish(main.value);
          }
        };
        document.addEventListener('keydown', onKey, true);
        (body.querySelector('input') || actions.querySelector('.btn-primary, .btn-red'))?.focus();
      });
    },
    busy(text) {
      dropKey();
      body.innerHTML = _dialogText(text);
      actions.innerHTML = '';
    },
    close() {
      dropKey();
      overlay.remove();
    },
  };
}

// ── What an action does not cover (configfiles.py) ──────────────────────────
// Martin, 2026-11-26: a file linked in from outside the config, a hard link,
// a path in the Nix code pointing elsewhere - an action leaves them out,
// and saying nothing about it is what NiCo avoids everywhere else. So every
// action the user starts shows the list first, every time ("nicht jeder ist
// ein Computer"), and the user can fetch those files by hand.

const _LEFT_OUT_KINDS = ['link_out', 'link_breaks', 'nix_path', 'path_breaks', 'hardlink'];

/** The list from the server. all: every file (ZIP, export, move), else
 *  .nix only; move: also what points nowhere after moving. */
async function fetchLeftOut({ all = false, move = false } = {}) {
  return _fetchLeftList(`/api/config/left-out?all=${all ? 1 : 0}&move=${move ? 1 : 0}`);
}

/** Links out of an import source (Codex re-check 2026-11-26): the import
 *  neither reads nor copies them. Same contract as fetchLeftOut. */
async function fetchSourceLeftOut(dir) {
  return _fetchLeftList(`/api/import/source-left?path=${encodeURIComponent(dir)}`);
}

/** The list, or null when it could not be fetched. Until 2026-11-26 a
 *  failed request or an error answer counted as "nothing left out", and
 *  the action went ahead without the list (Codex re-check). Callers stop
 *  on null and offer to try again. */
async function _fetchLeftList(url) {
  try {
    const r = await fetch(url);
    if (!r.ok) return null;
    const d = await r.json();
    return Array.isArray(d?.left) ? d.left : null;
  } catch {
    return null;
  }
}

/** Fetch a list until it arrives or the user gives up: null = cancelled.
 *  `flow`: ask as a step of that window, otherwise in a window of its own. */
async function _leftListOrRetry(fetcher, flow = null) {
  for (;;) {
    const left = await fetcher();
    if (left !== null) return left;
    const own = !flow;
    const f = flow ?? openFlowDialog(t('leftOut.title'));
    const v = await f.step({ error: t('leftOut.fetchFailed'), buttons: [
      { label: t('dialog.cancel'), value: 'cancel' },
      { label: t('leftOut.retry'), value: 'retry', primary: true }] });
    if (own) f.close();
    if (v !== 'retry') return null;
  }
}

/** The list as a node: one box per kind, like the other file lists. */
function leftOutNode(left) {
  const node = document.createElement('div');
  node.className = 'left-out';
  let html = `<p>${escHtml(t('leftOut.intro'))}</p>`;
  for (const kind of _LEFT_OUT_KINDS) {
    const rows = left.filter(x => x.kind === kind);
    if (!rows.length) continue;
    html += `<p style="margin-top:10px">${escHtml(t(`leftOut.kind.${kind}`))}</p>
      <div class="gsi"><div class="gsi-block"><div class="gsi-block-body">
      ${rows.map(x => `<div style="margin:3px 0;overflow-wrap:anywhere">${escHtml(x.file)}${
        x.line ? ` <span style="color:var(--fg-muted)">· ${escHtml(t('leftOut.line', x.line))}</span>` : ''}${
        x.target ? ` <span style="color:var(--fg-muted)">→ ${escHtml(x.target)}</span>` : ''}</div>`).join('')}
      </div></div></div>`;
  }
  node.innerHTML = html;
  return node;
}

/** Show the list before an action; resolves true to go on. Nothing left
 *  out: true at once, no window. `flow`: a step of that window, otherwise
 *  a window of its own. */
async function confirmLeftOut(flow = null, opts = {}) {
  const left = await _leftListOrRetry(() => fetchLeftOut(opts), flow);
  if (left === null) return false;
  if (!left.length) return true;
  const own = !flow;
  flow ??= openFlowDialog(t('leftOut.title'));
  const v = await flow.step({ node: leftOutNode(left), buttons: [
    { label: t('dialog.cancel'), value: 'cancel' },
    { label: t('leftOut.proceed'), value: 'ok', primary: true }] });
  if (own) flow.close();
  return v === 'ok';
}

/** For the fixed setup windows: put the list below `el` (replacing an
 *  earlier one). Resolves false when the list could not be fetched - the
 *  message stands there instead, and the caller hides the button that
 *  would go on (Codex re-check 2026-11-26). `fetcher`: another list than
 *  the config's, e.g. fetchSourceLeftOut. */
async function showLeftOutAfter(el, opts = {}, fetcher = null) {
  el?.parentNode?.querySelectorAll(':scope > .left-out').forEach(n => n.remove());
  const left = await (fetcher ? fetcher() : fetchLeftOut(opts));
  if (left === null) {
    const p = document.createElement('p');
    p.className = 'dialog-info import-err flow-error left-out';
    p.textContent = t('leftOut.fetchFailed');
    el?.after(p);
    return false;
  }
  if (left.length && el) el.after(leftOutNode(left));
  return true;
}

/** A message with one OK button. */
function nicoAlert(text, { title = '' } = {}) {
  return _nicoDialog({ title, text, cancel: false });
}

/** One line of text. Resolves with it, or null when cancelled. */
function nicoPrompt(text, value = '', { title = '' } = {}) {
  return _nicoDialog({ title, text, input: String(value ?? '') });
}

async function loadLang(code) {
  try {
    const res = await fetch(`/static/lang/${code}.json`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    _lang       = await res.json();
    currentLang = code;
    localStorage.setItem('nico_lang', code);
  } catch (e) {
    console.error('loadLang:', e);
    if (code !== 'en') await loadLang('en');
    return;
  }
  applyTranslations();
  const btn = document.getElementById('lang-current-btn');
  if (btn) btn.textContent = LANG_FLAGS[code] || code.toUpperCase();
  document.getElementById('lang-dropdown')?.classList.add('hidden');
}

/** Start language without a stored choice: the first browser language we
 *  ship (de-AT → de), otherwise English. */
function browserLang(langs) {
  for (const tag of (navigator.languages || [navigator.language || ''])) {
    const code = String(tag).toLowerCase().split('-')[0];
    if (langs.includes(code)) return code;
  }
  return 'en';
}

/** A language the user picked: shown at once and kept in the app settings
 *  (settings.json), so it survives another browser or cleared site data. */
async function chooseLang(code) {
  await loadLang(code);
  await csrfFetch('/api/app/settings', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ language: currentLang }),
  }).catch(() => {});
}

/** Start language. The app settings decide; empty there means nothing was
 *  chosen, then the browser language applies. Up to 0.23.0 the choice lived
 *  only in localStorage, while settings.json held the old default "de" – so
 *  a choice found in this browser wins once and moves into the settings.
 *  The marker keeps a stale value from overriding a later choice made in
 *  another browser. */
async function startLang(langs) {
  const app = await fetch('/api/app/settings').then(r => r.json()).catch(() => ({}));
  const saved = langs.includes(app.language) ? app.language : '';
  let stored = null, moved = false;
  try {
    stored = localStorage.getItem('nico_lang');
    moved  = localStorage.getItem('nico_lang_moved') === '1';
  } catch {}
  if (stored && !moved && langs.includes(stored)) {
    await chooseLang(stored);
  } else {
    await loadLang(saved || browserLang(langs));
  }
  try { localStorage.setItem('nico_lang_moved', '1'); } catch {}
}

function initLangSwitcher(langs) {
  // EN first, then remaining sorted alphabetically
  const sorted = ['en', ...langs.filter(c => c !== 'en').sort()];

  // ── Header dropdown ───────────────────────────────────────────────────────
  const dropdown = document.getElementById('lang-dropdown');
  if (dropdown) {
    dropdown.innerHTML = '';
    sorted.forEach(code => {
      const b = document.createElement('button');
      b.className      = 'lang-btn';
      b.dataset.lang   = code;
      b.title          = code.toUpperCase();
      b.textContent    = (LANG_FLAGS[code] || '') + ' ' + code.toUpperCase();
      b.classList.toggle('active', code === currentLang);
      b.addEventListener('click', () => chooseLang(code));
      dropdown.appendChild(b);
    });
  }

  // ── Setup-Overlay Flags ───────────────────────────────────────────────────
  const flagBar = document.getElementById('setup-lang-flags');
  if (flagBar) {
    flagBar.innerHTML = '';
    sorted.forEach(code => {
      const b = document.createElement('button');
      b.className      = 'setup-flag-btn lang-btn';
      b.dataset.lang   = code;
      b.title          = code.toUpperCase();
      b.textContent    = LANG_FLAGS[code] || code.toUpperCase();
      b.classList.toggle('active', code === currentLang);
      b.addEventListener('click', () => chooseLang(code));
      flagBar.appendChild(b);
    });
  }
}

function applyTranslations() {
  document.querySelectorAll('[data-i18n]').forEach(el => {
    el.textContent = t(el.dataset.i18n);
  });
  document.querySelectorAll('[data-i18n-html]').forEach(el => {
    el.innerHTML = t(el.dataset.i18nHtml);
  });
  document.querySelectorAll('[data-i18n-placeholder]').forEach(el => {
    el.placeholder = t(el.dataset.i18nPlaceholder);
  });
  document.querySelectorAll('[data-i18n-title]').forEach(el => {
    el.title = t(el.dataset.i18nTitle);
  });
  document.querySelectorAll('[data-i18n-label]').forEach(el => {
    el.label = t(el.dataset.i18nLabel);
  });
  document.querySelectorAll('[data-i18n-aria-label]').forEach(el => {
    el.setAttribute('aria-label', t(el.dataset.i18nAriaLabel));
  });
  // CSS pseudo-elements cannot call t(), so hand the label over as a variable
  document.documentElement.style.setProperty(
    '--ni-collapsed-label', JSON.stringify('  ' + t('preview.collapsedHint')));
  document.querySelector('html').lang = currentLang;
  document.querySelectorAll('.lang-btn').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.lang === currentLang);
  });
}

// ── State ──────────────────────────────────────────────────────────────────
let activeTab       = 'configuration';
let previewDebounce = null;
let plainCodeView   = false;   // true = Brix-/Sektions-Marker aus Code ausgeblendet
let _startGuardApproved = '';
let _gitSync       = true;   // false = skip remote sync (pull on start, auto-push)
let _gitStatusOnly = false;  // true = show local git status even when _gitSync=false

// Section filter: 'all' | 'non-empty' | 'settings'
let sectionFilter  = localStorage.getItem('nico-section-filter') || 'all';
let hiddenSections = [];   // section names to hide when filter = 'settings'
let _coFormReady   = false;
let _coLoadedPath  = 'configuration.nix';
// Digest of the content the CO form was filled from (outside.py). Sent back
// with every save: a change on disk since then is asked about, also when
// another tab has loaded the newer file in the meantime.
let _coBase        = null;

// ── Brix target file – tracks which .nix file brix operations affect ────────
let _brixTargetFile  = 'configuration.nix';   // changes when flake panel opens
let _brixContextFile = 'configuration.nix';   // set when a dialog opens from context menu
let _brixTargetFtype = 'co';                  // ftype of current brix target ('co','fl','hm')
let _brixContextFtype = 'co';                 // ftype of context file

// ── Multi-Host State ───────────────────────────────────────────────────────
let _activeHost     = '';          // '' = defaults, 'nix-desktop' etc.
let _hostsDir       = 'hosts';     // config.json hosts_dir – refreshed in loadConfig()

async function refreshHostsDir() {
  try {
    const res  = await csrfFetch('/api/config/settings');
    const data = await res.json();
    _hostsDir = (data.hosts_dir || 'hosts').trim() || 'hosts';
  } catch { /* keep current value */ }
}

function hostCoPath(hostName) {
  return `${_hostsDir}/${hostName}/default.nix`;
}

function matchHostCoPath(path) {
  const esc = _hostsDir.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  return path.match(new RegExp(`(?:^|/)${esc}/([^/]+)/default\\.nix$`));
}

let pkgDebounce     = null;
// ASCII spinner state for the package search (see startPkgSpinner in preview.js)
let pkgSpinTimer    = null;
let pkgSpinFrame    = 0;
let pkgSpinStart    = 0;
let pkgSpinQuery    = '';
let pkgSearchSeq    = 0;    // guards against a slow earlier search overwriting a newer one
let _treeContextMenu = null;

// Section names that are currently collapsed – always start fully collapsed
const collapsedSections = new Set();

// Brix block names that are individually collapsed (persisted in localStorage)
const collapsedBrix = (() => { try { return new Set(JSON.parse(localStorage.getItem('nico-collapsed-brix') || '[]')); } catch { return new Set(); } })();

// ── Init ───────────────────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', async () => {
  // Available languages first: they decide the start language and build the
  // lang switcher
  const langs = await fetch('/api/langs').then(r => r.json()).catch(() => ['de', 'en']);
  await startLang(langs);
  await loadSections();
  initLangSwitcher(langs);
  // Load section documentation links in parallel with the rest of the startup
  fetch('/static/data/section_links.json')
    .then(r => r.ok ? r.json() : {})
    .then(data => { _sectionLinks = data; initNixosLinks(); })  // re-run for sections that need _sectionLinks (e.g. flake)
    .catch(() => { /* section links optional, fallback to options URL */ });
  // Load app settings (code view default, hidden sections)
  try {
    const appCfg = await fetch('/api/app/settings').then(r => r.json());
    plainCodeView = !!(appCfg.code_view_plain);
    if (Array.isArray(appCfg.hidden_sections)) hiddenSections = appCfg.hidden_sections;
    if (typeof appCfg.section_filter === 'string') {
      sectionFilter = appCfg.section_filter;
      localStorage.setItem('nico-section-filter', sectionFilter);
    }
  } catch { /* Fallback */ }
  applyPlainCodeViewBtn();
  updateSectionVisibility();
  bindUI();
  checkStatus();
  checkFileFormat();
  updateFsHint();
  restoreRebuildMonitor();
});


// ── Info tips (ⓘ) ──────────────────────────────────────────────────────────
// Explanations behind a small ⓘ instead of text under every option (Martin,
// 2026-11-25): one line per option, the details where you look for them.
// <button class="info-tip" data-tip="lang.key"> anywhere; the text is read
// from the language file when shown, so a language switch needs nothing.
// Hover or keyboard focus shows it, a click keeps it until a click elsewhere
// or Escape. One implementation for all of NiCo.
(function initInfoTips() {
  let pop = null, owner = null, pinned = false;
  let leaveTimer = null;
  const cancelLeave = () => { clearTimeout(leaveTimer); leaveTimer = null; };

  const hide = () => {
    pop?.remove();
    pop = null; owner = null; pinned = false;
  };
  // Below the ⓘ, kept inside the window.
  const place = btn => {
    const r = btn.getBoundingClientRect(), w = pop.offsetWidth, h = pop.offsetHeight;
    let left = Math.min(r.left, window.innerWidth - w - 8);
    let top  = r.bottom + 6;
    if (top + h > window.innerHeight - 8) top = Math.max(8, r.top - h - 6);
    pop.style.left = `${Math.max(8, left)}px`;
    pop.style.top  = `${top}px`;
  };
  const show = btn => {
    cancelLeave();
    if (owner === btn && pop) return;
    pop?.remove();
    owner = btn;
    pop = document.createElement('div');
    pop.className = 'info-tip-popup';
    pop.setAttribute('role', 'tooltip');
    if (btn.dataset.field && typeof OptionInfo !== 'undefined') {
      // A panel field: NiCo's own text (if any), then the NixOS option -
      // the window of the text mode (optioninfo.js, Martin 2026-12-19).
      pop.classList.add('opt-info');
      if (btn.dataset.tip) {
        const own = document.createElement('p');
        own.className = 'info-tip-own';
        own.textContent = t(btn.dataset.tip);
        pop.appendChild(own);
      }
      const box = document.createElement('div');
      pop.appendChild(box);
      const mine = pop;
      // Placed again once filled, and when the list arrives later.
      new MutationObserver(() => { if (pop === mine) place(btn); }).observe(box, { childList: true });
      OptionInfo.fillField(box, btn.dataset.field);
    } else {
      pop.textContent = t(btn.dataset.tip);
    }
    // data-help="<anchor>": a link into the help at that place (Martin,
    // 2026-12-22), for every ⓘ that has one.
    if (btn.dataset.help) {
      const a = document.createElement('a');
      a.className = 'info-tip-help';
      a.href = `/help#${btn.dataset.help}`;
      a.target = '_blank';
      a.rel = 'noopener';
      a.textContent = t('info.helpLink');
      pop.appendChild(a);
    }
    document.body.appendChild(pop);
    place(btn);
  };
  const tipOf = e => e.target instanceof Element ? e.target.closest('.info-tip') : null;

  document.addEventListener('mouseover', e => { const b = tipOf(e); if (b && !pinned) show(b); });
  // Moving from the ⓘ onto its window keeps it open, so a link in it can
  // be reached with the mouse: closing waits a moment (the window sits a few
  // pixels below the ⓘ) and is called off when the mouse arrives there.
  document.addEventListener('mouseout', e => {
    if (pinned || !pop) return;
    const b = tipOf(e);
    const fromPop = e.target instanceof Node && pop.contains(e.target);
    if (!b && !fromPop) return;
    const to = e.relatedTarget;
    if (to instanceof Node && (pop.contains(to) || owner?.contains(to))) return;
    cancelLeave();
    leaveTimer = setTimeout(() => { leaveTimer = null; if (!pinned) hide(); }, 250);
  });
  document.addEventListener('mouseover', e => {
    if (pop && e.target instanceof Node && (pop.contains(e.target) || owner?.contains(e.target))) cancelLeave();
  });
  document.addEventListener('focusin',  e => { const b = tipOf(e); if (b && !pinned) show(b); });
  document.addEventListener('focusout', e => { if (tipOf(e) && !pinned) hide(); });
  // Capture: the ⓘ sits inside labels and fold headers – its click must
  // neither flip the switch nor fold the group.
  document.addEventListener('click', e => {
    const b = tipOf(e);
    if (b) {
      e.preventDefault();
      e.stopPropagation();
      if (pinned && owner === b) { hide(); return; }
      show(b);
      pinned = true;
      return;
    }
    if (pinned && !pop?.contains(e.target)) hide();
  }, true);
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && pop) { e.stopPropagation(); hide(); }
  }, true);
  // Not for scrolling inside the window (a long NixOS description).
  window.addEventListener('scroll', e => {
    if (pop && !(e.target instanceof Node && pop.contains(e.target))) hide();
  }, true);

  // A <label> without `for` labels its first labelable descendant - the ⓘ
  // button, which stands before the hidden checkbox of a switch. A click on
  // the switch then opened the text instead of flipping it (Martin,
  // 2026-12-21: 50 switches since the panel ⓘ). Fixed once for every label,
  // static or built later (panel ⓘ, admin): it names its own field.
  let seq = 0;
  const link = root => {
    const labels = root.matches?.('label') ? [root] : [...(root.querySelectorAll?.('label') || [])];
    for (const label of labels) {
      if (label.htmlFor || !label.querySelector('.info-tip')) continue;
      const field = label.querySelector('input:not([type=hidden]), select, textarea');
      if (!field) continue;
      field.id ||= `nico-field-${++seq}`;
      label.htmlFor = field.id;
    }
  };
  const watch = () => {
    link(document.body);
    new MutationObserver(list => {
      for (const m of list) {
        if (m.type === 'childList') m.addedNodes.forEach(n => n.nodeType === 1 && link(n));
        // An ⓘ added inside a label (panel ⓘ): the label itself.
        const label = m.target.closest?.('label');
        if (label) link(label);
      }
    }).observe(document.body, { childList: true, subtree: true });
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', watch);
  else watch();
})();

// ── Window order: the one opened last lies on top ───────────────────────────
// Every .overlay had the same z-index, so which one covered the other
// depended on its place in the HTML: asking about a file changed outside
// NiCo while the checkpoint window was open put the question *behind* it
// (Martin, VM test 2026-11-26). Fixed for every window at once: an overlay
// that opens goes above all open ones. Counted from the open ones, not up
// forever - toasts (200) and menus stay above a normal stack of windows.
(() => {
  const BASE = 130;
  const visible = el => el.classList?.contains('overlay') && !el.classList.contains('hidden');
  const raise = el => {
    let top = BASE - 1;
    document.querySelectorAll('.overlay:not(.hidden)').forEach(o => {
      if (o !== el) top = Math.max(top, parseInt(getComputedStyle(o).zIndex, 10) || 0);
    });
    el.style.zIndex = String(Math.max(BASE, top + 1));
  };
  new MutationObserver(muts => {
    for (const m of muts) {
      if (m.type === 'attributes') {
        if (visible(m.target) && (m.oldValue || '').split(/\s+/).includes('hidden')) raise(m.target);
      } else {
        m.addedNodes.forEach(n => { if (n.nodeType === 1 && visible(n)) raise(n); });
      }
    }
  }).observe(document.body, { subtree: true, childList: true, attributes: true,
                              attributeFilter: ['class'], attributeOldValue: true });
})();

// ── Menus: one open at a time ───────────────────────────────────────────────
// Every menu stops its click from reaching the document - otherwise the
// document handler would close it again at once - and so the click never
// closed the others: NixOS, help and language menu stayed open side by side
// (Martin, VM test 2026-11-26). Every menu opens through here instead.
const MENU_IDS = ['nixos-dropdown', 'help-dropdown', 'lang-dropdown', 'tools-dropdown', 'misc-dropdown'];

/** Close every menu except `keepId` (and the context menu of the tree). */
function closeMenusExcept(keepId = null) {
  for (const id of MENU_IDS) {
    if (id !== keepId) document.getElementById(id)?.classList.add('hidden');
  }
  if (typeof Sidebar !== 'undefined') Sidebar.closeTreeContextMenu?.();
}

/** Open or close the menu `id`; opening closes the others. True when it
 *  is open afterwards. */
function toggleMenu(id) {
  const el = document.getElementById(id);
  if (!el) return false;
  const opening = el.classList.contains('hidden');
  if (opening) closeMenusExcept(id);
  el.classList.toggle('hidden', !opening);
  return opening;
}
