/** NiCo frontend — config load/save/write, autosave, ZIP export/import, settings import, detach, files changed outside NiCo. Split from app.js; classic script sharing the global scope. */
'use strict';

// ── Config load / save ─────────────────────────────────────────────────────
async function loadConfig() {
  await refreshHostsDir();
  _activeHost = '';
  _brixTargetFile  = 'configuration.nix';
  _brixContextFile = 'configuration.nix';
  _brixTargetFtype = 'co';
  _brixContextFtype = 'co';
  // Changed outside NiCo (Fall A): ask before the form takes the file. After
  // "open as raw" – or when restructuring failed – the file view takes over,
  // and asks again if it still has to.
  // The config default first: it decides which files open in text mode.
  try {
    const s = await csrfFetch('/api/config/settings').then(r => r.json());
    Sidebar.setPanelDefault(s.panel_default);
  } catch { /* stays panel */ }
  try {
    const f = await csrfFetch('/api/file?path=configuration.nix').then(r => r.json());
    if (f.panel_mode === 'r' && !f.error) {
      // Text mode: the file view, not the form (2026-11-22). Filling the form
      // showed a panel for a file that belongs to the editor.
      if (f.outside) await showOutsideNotice('configuration.nix');
      await Sidebar.selectFile('configuration.nix', 'configuration.nix', { force: true });
      loadHmFileList();
      return;
    } else if (f.outside && await resolveOutside('configuration.nix') !== 'restructured') {
      await Sidebar.selectFile('configuration.nix', 'configuration.nix', { force: true });
      loadHmFileList();
      return;
    }
  } catch { /* the form load below reports its own errors */ }
  await _populateCoFormFromFile('configuration.nix');
  // A configuration.nix NiCo cannot represent: the form stays empty and
  // locked (_coFormReady is false after the call above), the raw editor
  // takes its place. No preview either – it would show a config generated
  // from defaults, which is not what is on disk.
  if (await Sidebar.showIfUnmappable('configuration.nix')) {
    loadHmFileList();
    return;
  }
  Sidebar.refreshPanelToggle('configuration.nix', 'co');

  // Collapse everything on (re)load
  document.querySelectorAll('section.collapsible[data-section]').forEach(s =>
    collapsedSections.add(s.dataset.section));
  // Also add code-only sections (Home Manager) that have no left-panel element
  BRICK_SECTIONS.forEach(s => collapsedSections.add(s));
  collapsedSections.add('__header__');
  applySectionCollapse();
  await updatePreview();
  loadHmFileList();
}

// ── flake.nix anlegen ─────────────────────────────────────────────────────
// Flake mode is "a flake.nix exists" (revision 2026-11-10, B34). The switch
// above the button only allows the flake commands; turning a classic config
// into a flake config is this explicit step.

/** Show the button only for the root configuration.nix of a config without flake.nix. */
async function refreshFlakeCreateRow(path = _brixTargetFile) {
  const row = document.getElementById('flake-create-row');
  if (!row) return;
  let show = false;
  if (path === 'configuration.nix') {
    try {
      const info = await csrfFetch('/api/flake/hosts').then(r => r.json());
      show = info.flake_mode === false;
    } catch { /* unknown state: offer nothing */ }
  }
  row.classList.toggle('hidden', !show);
}

// The name of the host is asked for here. Until 2026-11-15 the dialog only
// showed it: it came from the Hostname field in the System section, and
// nothing said so (Martin, VM run: "nowhere to enter anything"). Host and
// hostname stay one name on purpose – nixos-rebuild looks up the flake host
// named like the machine – so what is entered here goes into that field.
// The pattern is the one /api/flake/create checks.
const _FLAKE_HOST_RE = /^[a-zA-Z][a-zA-Z0-9_-]*$/;

/** Resolves to the chosen host name, or null when cancelled. */
function _confirmFlakeCreate() {
  const start = (document.getElementById('hostname')?.value || '').trim() || 'nixos';
  return new Promise(resolve => {
    const overlay = document.createElement('div');
    overlay.className = 'overlay';
    overlay.innerHTML = `
      <div class="dialog-box" style="min-width:380px;max-width:560px">
        <h2 class="dialog-title">${escHtml(t('flake.createTitle'))}</h2>
        <label for="_fc-host" style="display:block;margin:10px 0 4px">${escHtml(t('flake.createHostLabel'))}</label>
        <input type="text" id="_fc-host" value="${escHtml(start)}" autocomplete="off" spellcheck="false" style="width:100%">
        <div class="setup-hint" style="margin:4px 0 0">${escHtml(t('flake.createHostHint'))}</div>
        <div id="_fc-error" class="hidden" style="margin:4px 0 0;color:var(--red)">${escHtml(tErr('ERR_INVALID_NAME'))}</div>
        <p id="_fc-body" style="margin:14px 0 16px;white-space:pre-line"></p>
        <div class="dialog-actions">
          <button id="_fc-ok"     class="btn-primary">${escHtml(t('flake.createOk'))}</button>
          <button id="_fc-cancel" class="btn-secondary">${escHtml(t('unsaved.cancel'))}</button>
        </div>
      </div>`;
    document.body.appendChild(overlay);
    const input = overlay.querySelector('#_fc-host');
    const okBtn = overlay.querySelector('#_fc-ok');
    const sync  = () => {
      const host  = input.value.trim();
      const valid = _FLAKE_HOST_RE.test(host);
      // The steps name directory and host, so they follow what is typed.
      overlay.querySelector('#_fc-body').textContent =
        t('flake.createBody', `${_hostsDir}/${host || '…'}`, host || '…');
      overlay.querySelector('#_fc-error').classList.toggle('hidden', valid || !host);
      okBtn.disabled = !valid;
    };
    input.addEventListener('input', sync);
    sync();
    input.focus();
    input.select();
    // Closes by button only (no background click).
    const done = val => { overlay.remove(); resolve(val); };
    okBtn.addEventListener('click', () => done(input.value.trim()));
    overlay.querySelector('#_fc-cancel').addEventListener('click', () => done(null));
  });
}

async function createFlake() {
  const host = await _confirmFlakeCreate();
  if (!host) return;
  // The route takes the host from the saved config, so the name goes into
  // the form first and is written with it below.
  const field = document.getElementById('hostname');
  if (field && field.value.trim() !== host) {
    field.value = host;
    field.dispatchEvent(new Event('input', { bubbles: true }));
  }
  // The route reads the files, so what is in the form has to be on disk
  // first – otherwise the reload afterwards would drop it.
  if (!await _autoSave({ required: true })) return;
  if (!await _writeNix()) return;

  const res  = await csrfFetch('/api/flake/create', {
    method:  'POST',
    headers: { 'Content-Type': 'application/json' },
    body:    '{}',
  }).catch(() => null);
  const data = res ? await res.json().catch(() => null) : null;
  if (!data?.success) {
    showToast(tErr(data?.error) || t('toast.error'), 'error');
    return;
  }
  showToast(t('flake.createDone'), 'success');
  if (data.hardware === 'kept')    showToast(t('flake.createHwKept', data.host_dir), 'warning');
  if (data.hardware === 'missing') showToast(t('flake.createHwMissing'), 'warning');
  await loadConfig();
  Sidebar.loadTree();
}

document.addEventListener('DOMContentLoaded', () => {
  document.getElementById('flake-create-btn')?.addEventListener('click', createFlake);
});

/** Re-read everything an import changed on disk.
 *
 * Deliberately not location.reload(), although the settings import and detach
 * do that: an import writes its files *after* the safety commit, so they are
 * still uncommitted when this runs. A reload would start checkStatus() →
 * ensureGitStartGuard(), the start check would report `dirty`, and the guard
 * would offer to discard exactly the files just imported.
 *
 * One implementation for all five import paths (admin directory, admin ZIP,
 * /etc/nixos from the setup overlay, and the two manual ones) – each of them
 * used to forget something else.
 */
async function refreshAfterImport() {
  // The answer to askImportEditMode() is the config default from now on;
  // the sidebar decides by it which files open in text mode.
  if (_importEditMode) Sidebar.setPanelDefault(_importEditMode);
  await categorizeFiles();
  await loadConfig();
  await Sidebar.loadTree();
  // The tree highlight may still point at a file the import removed.
  Sidebar.setActiveFile('configuration.nix', 'configuration.nix');
  updateFsHint();
  checkFileFormat();
  // The import commits before writing and may have created the repository,
  // so the git buttons are stale either way.
  if (_gitSync || _gitStatusOnly) checkGitStatus();
  if (_gitSync) checkGitRemoteStatus();
}

// ── How to edit an imported config (Martin, 2026-11-22) ──────────────────
// Asked once per import, on every import path, before anything is written.
// Text mode: NiCo works like an editor, the import only copies. Panel:
// configuration.nix and flake.nix are rebuilt for the form, as before. The
// answer is sent as `edit_mode` and becomes `panel_default` in config.json.
// A second request of the same import (after the backup question) sends the
// remembered answer instead of asking again.

let _importEditMode = null;

// Three answers since 2026-12-15 (Martin): panel mode, text mode with the
// panel optional, text mode without panel (stored as "x", "pro" in the
// code). Preselected is text mode / panel optional – as safe as without
// panel, the import only copies, but the panel stays visible and can be
// found. One below the other, from most help to none; the labels are long.

/** Resolves 'r', 'p', 'x', or null for cancel. Closed by its buttons only.
 *  With `flow` (openFlowDialog) the question is a step in that window
 *  instead of a second window on top (admin imports, 2026-11-25). */
async function askImportEditMode(flow = null) {
  if (flow) {
    const v = await flow.step({
      text: `${t('importMode.title')}\n\n${t('importMode.info')}`,
      stacked: true,
      buttons: [
        { label: t('importMode.panel'),  value: 'p' },
        { label: t('importMode.raw'),    value: 'r', primary: true },
        { label: t('importMode.pro'),    value: 'x' },
        { label: t('unsaved.cancel'),    value: 'cancel' },
      ],
    });
    _importEditMode = v === 'cancel' ? null : v;
    return _importEditMode;
  }
  return new Promise(resolve => {
    const overlay = document.createElement('div');
    overlay.className = 'overlay';
    overlay.innerHTML = `
      <div class="dialog">
        <h2 class="dialog-title">${escHtml(t('importMode.title'))}</h2>
        <p class="dialog-info" style="white-space:pre-line">${escHtml(t('importMode.info'))}</p>
        <div class="dialog-actions dialog-actions-stack">
          <button type="button" class="btn-secondary" data-mode="p">${escHtml(t('importMode.panel'))}</button>
          <button type="button" class="btn-primary" data-mode="r">${escHtml(t('importMode.raw'))}</button>
          <button type="button" class="btn-secondary" data-mode="x">${escHtml(t('importMode.pro'))}</button>
          <button type="button" class="btn-secondary" data-mode="">${escHtml(t('unsaved.cancel'))}</button>
        </div>
      </div>`;
    document.body.appendChild(overlay);
    overlay.querySelectorAll('[data-mode]').forEach(b => b.addEventListener('click', () => {
      overlay.remove();
      _importEditMode = b.dataset.mode || null;
      resolve(_importEditMode);
    }));
  });
}

// ── Before the panel restructures a file (Fall A) ────────────────────────
// Two ways in (Martin, 2026-11-18):
//  * opening a file whose hash is wrong or missing (/api/file `outside`):
//    NiCo did not write what is on disk;
//  * switching from raw mode to the panel when the panel would write the
//    file differently (/api/file/panel-check) – raw save recomputes the
//    hash, so only the comparison sees edits from the raw editor.
// The panel would turn settings the form does not know into Nix-Bricks,
// comments into imported-notes, and drop what it cannot place at all.
// Nothing is written before the user answers. In raw mode a changed hash
// is only a notice: the raw editor shows the file as it is.

const _restructurePending = {};

/** Ask once per file, also when two places open it at the same time.
 *  opts.switching: called from the raw → panel switch ("stay in raw mode").
 *  opts.outside:   the hash says it was changed outside NiCo.
 *  Resolves 'restructured', 'raw', or null when the step failed. */
function resolveOutside(rel, opts = {}) {
  _restructurePending[rel] ??= _askRestructure(rel, opts)
    .finally(() => { delete _restructurePending[rel]; });
  return _restructurePending[rel];
}

async function _askRestructure(rel, { switching = false, outside = true } = {}) {
  const overlay = document.getElementById('restructure-overlay');
  const diffEl  = document.getElementById('restructure-diff');
  const rawBtn  = document.getElementById('restructure-raw-btn');
  document.getElementById('restructure-file').textContent = rel;
  document.getElementById('restructure-outside-note').classList.toggle('hidden', !outside);
  rawBtn.textContent = t(switching ? 'restructure.rawStayBtn' : 'restructure.rawBtn');
  diffEl.innerHTML = '';
  diffEl.classList.add('hidden');
  overlay.classList.remove('hidden');
  // No closing by a click on the background and no cancel: until there is
  // an answer, the panel must not write the file.
  const choice = await new Promise(resolve => {
    const okBtn   = document.getElementById('restructure-ok-btn');
    const diffBtn = document.getElementById('restructure-diff-btn');
    const done = c => {
      okBtn.onclick = rawBtn.onclick = diffBtn.onclick = null;
      overlay.classList.add('hidden');
      resolve(c);
    };
    okBtn.onclick  = () => done('restructure');
    rawBtn.onclick = () => done('raw');
    diffBtn.onclick = async () => {
      if (!diffEl.classList.contains('hidden')) { diffEl.classList.add('hidden'); return; }
      try {
        const data = await fetch(`/api/file/restructure-diff?path=${encodeURIComponent(rel)}`)
          .then(r => r.json());
        diffEl.innerHTML = data.error ? escHtml(tErr(data.error))
                                      : _renderDiff(data, t('diff.restructureNone'));
      } catch {
        diffEl.textContent = t('toast.error');
      }
      diffEl.classList.remove('hidden');
    };
    okBtn.focus();
  });
  const post = (url, body) => csrfFetch(url, {
    method:  'POST',
    headers: { 'Content-Type': 'application/json' },
    body:    JSON.stringify(body),
  }).then(r => r.json()).catch(() => null);
  const fail = d => { showToast(tErr(d?.error) || t('toast.error'), 'error'); return null; };

  if (choice === 'raw') {
    if (switching) return 'raw';            // already raw: nothing to write
    const d = await post('/api/file/panel-mode', { path: rel, mode: 'r' });
    return d?.ok ? 'raw' : fail(d);
  }
  if (switching) {
    // Into panel mode first: the route checks the brick markers and that a
    // panel fits the file at all, and its write is the checkpoint of the
    // raw state.
    const m = await post('/api/file/panel-mode', { path: rel, mode: 'p' });
    if (!m?.ok) {
      if (m?.error === 'ERR_BRIX_INCOMPLETE') { showToast(t('panelToggle.brixError'), 'error'); return null; }
      return fail(m);
    }
  }
  const d = await post('/api/file/restructure', { path: rel });
  if (!d?.success) return fail(d);
  if (d.backup === 'zip')      showToast(t('restructure.doneZip', d.zip), 'success');
  else if (d.backup === 'git') showToast(t('restructure.doneGit'), 'success');
  return 'restructured';
}

/** Raw mode, hash wrong: say so, nothing else to decide. Button only. */
function showOutsideNotice(rel) {
  return new Promise(resolve => {
    const overlay = document.createElement('div');
    overlay.className = 'overlay';
    overlay.id = 'outside-notice-overlay';
    overlay.innerHTML = `
      <div class="modal">
        <div class="modal-logo">${escHtml(t('outside.title'))}</div>
        <p class="raw-panel-hint">${escHtml(rel)}</p>
        <p>${escHtml(t('restructure.rawNotice'))}</p>
        <div class="confirm-buttons">
          <button type="button" id="outside-notice-ok" class="btn-primary">OK</button>
        </div>
      </div>`;
    document.body.appendChild(overlay);
    const ok = overlay.querySelector('#outside-notice-ok');
    ok.addEventListener('click', () => { overlay.remove(); resolve(); });
    ok.focus();
  });
}

// ── File changed outside NiCo (outside.py) ───────────────────────────────
// The form still holds the values from when it was loaded; saving would write
// them back over the newer file. The user decides (Martin, 2026-11-17).

/** Ask what to do. Resolves 'reload' or 'overwrite' – in text mode
 *  'cancel' or 'overwrite' (revision 2026-11-25, F3: the editor keeps the
 *  user's text, the disk stays). "Show differences" opens the diff inside
 *  the dialog and keeps it open. No closing by a click on the background –
 *  only the buttons decide. `base`: the state the form or editor was
 *  filled from. */
function askChangedOutside(rel, { base = _coBase, textMode = false } = {}) {
  const overlay = document.getElementById('outside-overlay');
  const diffEl  = document.getElementById('outside-diff');
  const info    = document.getElementById('outside-info');
  document.getElementById('outside-file').textContent = rel;
  info.dataset.i18n = textMode ? 'outside.infoText' : 'outside.info';
  info.textContent  = t(info.dataset.i18n);
  diffEl.innerHTML = '';
  diffEl.classList.add('hidden');
  overlay.classList.remove('hidden');
  return new Promise(resolve => {
    const reloadBtn = document.getElementById('outside-reload-btn');
    const cancelBtn = document.getElementById('outside-cancel-btn');
    const overBtn   = document.getElementById('outside-overwrite-btn');
    const diffBtn   = document.getElementById('outside-diff-btn');
    const discardBtn = document.getElementById('outside-discard-btn');
    reloadBtn.classList.toggle('hidden', textMode);
    cancelBtn.classList.toggle('hidden', !textMode);
    discardBtn?.classList.toggle('hidden', !textMode);
    const done = choice => {
      reloadBtn.onclick = cancelBtn.onclick = overBtn.onclick = diffBtn.onclick = null;
      if (discardBtn) discardBtn.onclick = null;
      overlay.classList.add('hidden');
      resolve(choice);
    };
    reloadBtn.onclick = () => done('reload');
    cancelBtn.onclick = () => done('cancel');
    overBtn.onclick   = () => done('overwrite');
    if (discardBtn) discardBtn.onclick = async () => {
      // The question lies above this window (window order, core.js).
      if (await nicoConfirm(t('outside.discardConfirm'),
                            { okLabel: t('outside.discardBtn'), danger: true })) done('discard');
    };
    diffBtn.onclick   = async () => {
      if (!diffEl.classList.contains('hidden')) { diffEl.classList.add('hidden'); return; }
      try {
        const data = await fetch(`/api/file/outside-diff?path=${encodeURIComponent(rel)}&base=${encodeURIComponent(base || '')}`)
          .then(r => r.json());
        diffEl.innerHTML = data.error ? escHtml(tErr(data.error))
                                      : _renderDiff(data, t('diff.outsideNone'));
      } catch {
        diffEl.textContent = t('toast.error');
      }
      diffEl.classList.remove('hidden');
    };
    (textMode ? cancelBtn : reloadBtn).focus();
  });
}

/** POST the CO form; on ERR_CHANGED_OUTSIDE ask and act. Returns the
 *  response data, `{reloaded: true}` after "reload", or null on a network
 *  error. After "reload" the calling action stops: carrying on with values
 *  the user has not seen yet would surprise more than starting it again. */
async function _postCoForm(url, payload) {
  const send = async body => {
    const res = await csrfFetch(url, {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify({ ...body, _base: _coBase }),
    }).catch(() => null);
    const data = res ? await res.json().catch(() => null) : null;
    // The file as this save left it is the form's new base.
    if (data?.success && data._base) _coBase = data._base;
    return data;
  };
  const data = await send(payload);
  if (data?.error !== 'ERR_CHANGED_OUTSIDE') return data;
  const choice = await askChangedOutside(data.file);
  if (choice === 'overwrite') return await send({ ...payload, _overwrite: true });
  await _populateCoFormFromFile(data.file);
  document.dispatchEvent(new CustomEvent('nico:config-clean'));
  schedulePreviewUpdate();
  showToast(t('outside.reloaded'), 'success');
  return { reloaded: true };
}

async function saveConfig() {
  if (!_canSaveCurrentCoForm()) {
    showToast(t('toast.error'), 'error');
    return false;
  }
  await flushPasswordHashes();               // users.js: never plain text by accident
  const payload = getFormData();
  const isHostMode = !!_activeHost;
  if (isHostMode) delete payload._host;
  const url = isHostMode
    ? `/api/host/${encodeURIComponent(_activeHost)}/config`
    : '/api/config';

  const data = await _postCoForm(url, payload);
  if (!data) { showToast(t('toast.error'), 'error'); return false; }
  if (data.reloaded) return false;
  showToast(data.success ? t('toast.saved') : (tErr(data.error) || t('toast.error')),
            data.success ? 'success' : 'error');
  if (data.success) {
    document.dispatchEvent(new CustomEvent('nico:config-saved'));
  }
  return data.success ?? false;
}

// Silent auto-save: saves to JSON, no success toast, only error toast.
//
// No form loaded (configuration.nix opened in the text mode, VM test Martin
// 2026-12-20): nothing in it to save - true, the file on disk is what
// counts. It used to answer false without a word, and every chain behind it
// stopped silently: rebuild, flake update, dry run, validator. `required`:
// the caller needs the form itself (createFlake writes the host name into
// it) - then, and when the form holds changes it cannot save, it says why.
async function _autoSave({ required = false } = {}) {
  if (!_canSaveCurrentCoForm()) {
    if (!required && !Sidebar.formDirty?.()) return true;
    showToast(tErr('ERR_FORM_NOT_LOADED'), 'error');
    return false;
  }
  await flushPasswordHashes();
  const payload = getFormData();
  const isHostMode = !!_activeHost;
  if (isHostMode) delete payload._host;
  const url = isHostMode
    ? `/api/host/${encodeURIComponent(_activeHost)}/config`
    : '/api/config';

  const data = await _postCoForm(url, payload);
  if (!data || data.reloaded) return false;
  if (data?.success) {
    document.dispatchEvent(new CustomEvent('nico:config-saved'));
    return true;
  }
  if (data && !data.success) showToast(tErr(data.error) || t('toast.error'), 'error');
  return false;
}

// Silent write to .nix files; shows error toast on failure, returns success bool
async function _writeNix() {
  const url = _activeHost
    ? `/api/host/${encodeURIComponent(_activeHost)}/write`
    : '/api/write';

  const res = await csrfFetch(url, {
    method:  'POST',
    headers: { 'Content-Type': 'application/json' },
    body:    JSON.stringify({ commit: false }),
  }).catch(() => null);
  if (!res) { showToast(t('toast.error'), 'error'); return false; }
  const data = await res.json().catch(() => null);
  if (!data?.success) { showToast(tErr(data?.error) || t('toast.error'), 'error'); return false; }
  return true;
}

// ── Write Nix files ────────────────────────────────────────────────────────
function openWriteConfirm() {
  document.getElementById('write-label-input').value = '';
  const dryResult = document.getElementById('write-dryrun-result');
  if (dryResult) { dryResult.textContent = ''; dryResult.classList.add('hidden'); }
  document.getElementById('write-overlay').classList.remove('hidden');
  setTimeout(() => document.getElementById('write-label-input').focus(), 50);
  _syncWritePushBtn();
}

/** "… & upload" only where it adds something: a remote, the remote switch
 *  of this machine on, and no automatic upload after saving (that one
 *  uploads with the plain button already). Asked fresh on every opening. */
async function _syncWritePushBtn() {
  const btn = document.getElementById('write-push-btn');
  if (!btn) return;
  btn.classList.add('hidden');
  const [git, cfg] = await Promise.all([
    _gitCapabilities(),
    csrfFetch('/api/config/settings').then(r => r.json()).catch(() => ({})),
  ]);
  btn.classList.toggle('hidden', !(_gitSync && git.canPush && !cfg.push_after_save));
}

function closeWriteConfirm() {
  document.getElementById('write-overlay').classList.add('hidden');
}

/** While a checkpoint is being made (with its dry run) the button and Enter
 *  do nothing: after the first click nothing showed that the dry run ran,
 *  and the second one only reported it as busy (Martin, VM test 2026-11-26). */
let _writeRunning = false;

async function writeFiles(push = false) {
  if (_writeRunning) return;
  _writeRunning = true;
  const btns = ['write-confirm-btn', 'write-push-btn'].map(id => document.getElementById(id));
  btns.forEach(b => { if (b) b.disabled = true; });
  try {
    await _writeFilesRun(push === true);
  } finally {
    _writeRunning = false;
    btns.forEach(b => { if (b) b.disabled = false; });
  }
}

async function _writeFilesRun(push = false) {
  const label      = document.getElementById('write-label-input')?.value.trim() ?? '';
  const doDryrun   = document.getElementById('write-dryrun-check')?.checked;
  const dryResultEl = document.getElementById('write-dryrun-result');

  // Foreign-file guard: pending foreign files need a decision before the commit
  if (!await checkForeignFilesBeforeCommit()) return;

  if (doDryrun) {
    if (!await Sidebar.saveActive({ toast: false })) return;
    if (!await Sidebar.flakeSave()) return;
    if (!await _autoSave()) return;
    if (!await _writeNix()) return;

    dryResultEl.style.color = '';
    dryResultEl.classList.remove('hidden');
    // The same spinner with elapsed time as the dry-run window.
    const spinner = startElapsedSpinner(dryResultEl);

    // A job since 2026-11-26 (requestDryRun, rebuild.js).
    let dd;
    try {
      dd = await requestDryRun({ _host: _activeHost });
    } finally {
      spinner.stop();
    }

    if (!dd) {
      dryResultEl.textContent = t('dryrun.networkError');
      dryResultEl.style.color = 'var(--red)';
      return;
    }
    dryResultEl.textContent = (dd.output ? tErr(dd.output) : (dd.ok ? '✓ OK' : t('dryrun.failed')))  // '✓' kept intentionally (text output)
      + (dd.changed_during ? '\n' + t('dryrun.changedDuring') : '');
    dryResultEl.style.color = dd.ok ? 'var(--green)' : 'var(--red)';
    if (!dd.ok) return;  // stop – show error, let user decide
  }

  closeWriteConfirm();
  if (!await Sidebar.saveActive({ toast: false })) return;
  await Sidebar.flakeSave();
  // Without a loaded form (text mode) there is nothing of it to save.
  if (_canSaveCurrentCoForm() ? !await saveConfig() : !await _autoSave()) return;
  const writeUrl = _activeHost
    ? `/api/host/${encodeURIComponent(_activeHost)}/write`
    : '/api/write';
  const res  = await csrfFetch(writeUrl, {
    method:  'POST',
    headers: { 'Content-Type': 'application/json' },
    body:    JSON.stringify({ label }),
  });
  const data = await res.json();
  if (data.success) {
    if (data.unchanged) {
      // Nothing new since the last checkpoint – say so instead of a success
      // that left no trace in the time machine (Martin's VM test 2026-12-06).
      const when = String(data.unchanged.date || '').slice(0, 16);
      await nicoAlert(t('write.unchanged', data.unchanged.hash, when, data.unchanged.message || ''));
      // Nothing new to record, but earlier checkpoints may still be local.
      if (push) await gitPushManual();
    } else if (data.pushed) {
      showToast(t('git.pushAutoSuccess'), 'success');
    } else if (data.push_error) {
      showToast(t('write.success', data.written.join(', ')));
      _showGitPushErrorModal(data.push_error, data.push_error_code);
    } else if (push) {
      // The checkpoint is there; the upload as from the menu (Hochladen).
      showToast(t('write.success', data.written.join(', ')));
      await gitPushManual();
    } else {
      showToast(t('write.success', data.written.join(', ')));
    }
    reportNestedBricks(data.nested);
  } else {
    showToast(tErr(data.error) || t('toast.error'), 'error');
  }
}

// ── Export ZIP ─────────────────────────────────────────────────────────────
/** The export's list of files beside the config: a box per file, none
 *  ticked, "All" and "None" to switch quickly. Resolves with the ticked
 *  paths, or null on cancel. */
async function _chooseExportExtras(files) {
  const flow = openFlowDialog(t('export.extrasTitle'));
  const node = document.createElement('div');
  node.innerHTML = `
    <div style="display:flex;gap:8px;margin:4px 0 8px">
      <button type="button" class="btn-secondary" data-pick="all">${escHtml(t('export.extrasAll'))}</button>
      <button type="button" class="btn-secondary" data-pick="none">${escHtml(t('export.extrasNone'))}</button>
    </div>
    <div class="gsi"><div class="gsi-block"><div class="gsi-block-body" style="max-height:40vh;overflow:auto">
      ${files.map((f, i) => `
        <div style="display:flex;gap:10px;align-items:center;margin:3px 0">
          <input type="checkbox" id="exx-${i}" data-path="${escHtml(f)}" style="margin:0">
          <label for="exx-${i}" style="flex:1;margin:0;cursor:pointer;overflow-wrap:anywhere">${escHtml(f)}</label>
        </div>`).join('')}
    </div></div></div>`;
  const boxes = () => [...node.querySelectorAll('input[type=checkbox]')];
  node.querySelector('[data-pick="all"]').onclick  = () => boxes().forEach(b => { b.checked = true; });
  node.querySelector('[data-pick="none"]').onclick = () => boxes().forEach(b => { b.checked = false; });
  const choice = await flow.step({
    text: t('export.extrasText'), node,
    buttons: [{ label: t('export.extrasCancel'), value: 'cancel' },
              { label: t('export.extrasGo'), value: 'ok', primary: true }],
  });
  const picked = boxes().filter(b => b.checked).map(b => b.dataset.path);
  flow.close();
  return choice === 'ok' ? picked : null;
}

async function exportZip() {
  // Fetched rather than navigated to: links out of the config directory are
  // left out of the archive (revision 2026-11-18, finding 6), and the
  // response header is the only place that says which. Before that, the
  // list of what will be missing (configfiles.py, Martin 2026-11-26).
  if (!(await confirmLeftOut(null, { all: true }))) return;
  // Files beside the config (logs, notes, ignored files): chosen one by
  // one, nothing ticked at first - an export to pass on must not carry
  // them by accident, a backup can take them all with one click (revision
  // 2026-12-19, finding 10, decision Martin). ZIP files never go in.
  const ex = await fetch('/api/export/extras').then(r => r.json()).catch(() => null);
  let include = [];
  if (ex?.extras?.length) {
    include = await _chooseExportExtras(ex.extras);
    if (include === null) return;
  }
  const qs  = include.map(p => 'include=' + encodeURIComponent(p)).join('&');
  const res = await fetch('/api/export' + (qs ? '?' + qs : '')).catch(() => null);
  if (!res || !res.ok) { showToast(t('toast.error'), 'error'); return; }
  let skipped = [];
  try { skipped = JSON.parse(res.headers.get('X-NiCo-Skipped-Links') || '[]'); } catch { /* none */ }
  const name = (res.headers.get('Content-Disposition') || '')
    .match(/filename="?([^";]+)"?/)?.[1] || 'nico-export.zip';
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  if (skipped.length) showToast(t('export.skippedLinks', skipped.join(', ')), 'warning');
}

// ── ZIP-Import ──────────────────────────────────────────────────────────────
// The file picker opens on the click itself (browsers allow it only there).
// Everything after the choice runs in one window (openFlowDialog, Martin
// 2026-11-25): checking, confirming, the edit-mode question, the backup
// question, the result. Until then each step opened as a row below the
// button.

function initZipImport() {
  on('admin-zip-import-btn', 'click', () => {
    const input = document.getElementById('admin-zip-input');
    input.value = '';
    input.click();
  });
  document.getElementById('admin-zip-input')?.addEventListener('change', e => {
    const file = e.target.files[0];
    if (file) _zipImportFlow(file);
  });
}

async function _zipImportFlow(file) {
  const flow   = openFlowDialog(t('admin.zipImport'));
  const cancel = { label: t('admin.zipCancel'), value: 'cancel' };
  // Not a usable ZIP: the directory import in the same window.
  const invalid = async msg => {
    const v = await flow.step({ error: msg, buttons: [
      cancel, { label: t('admin.zipFallbackBtn'), value: 'manual', primary: true }] });
    if (v === 'manual') await _dirImportFlow(flow);
    else flow.close();
  };

  flow.busy(t('admin.zipChecking'));
  const fd = new FormData();
  fd.append('file', file);
  let data;
  try {
    data = await (await csrfFetch('/api/import/zip/check', { method: 'POST', body: fd })).json();
  } catch {
    return invalid(t('toast.error'));
  }
  if (data.error)  return invalid(tErr(data.error));
  if (!data.valid) return invalid(t('admin.zipInvalidHint'));

  const go = await flow.step({ text: t('admin.zipConfirmText', data.found_file), buttons: [
    cancel, { label: t('admin.zipConfirmYes'), value: 'ok', primary: true }] });
  if (go !== 'ok') return flow.close();
  if (!(await askImportEditMode(flow))) return flow.close();

  let confirmed = false;
  for (;;) {
    flow.busy(t('admin.zipImporting'));
    const body = new FormData();
    body.append('file', file);
    body.append('confirmed', confirmed ? 'true' : 'false');
    body.append('edit_mode', _importEditMode || '');
    let res, out;
    try {
      res = await csrfFetch('/api/import/zip/apply', { method: 'POST', body });
      out = await res.json();
    } catch {
      return _flowFailed(flow, t('toast.error'));
    }
    if (out.needs_backup_confirmation && !confirmed) {
      const node = await _leftOutOrNull(flow);
      if (node === false) return flow.close();
      const ok = await flow.step({ text: t('import.backupConfirm', out.zip_name),
        node, buttons: [
        cancel, { label: t('import.backupYes'), value: 'ok', primary: true }] });
      if (ok !== 'ok') return flow.close();
      confirmed = true;
      continue;
    }
    if (!res.ok || out.error) return _flowFailed(flow, tErr(out.error));
    flow.close();
    await refreshAfterImport();
    // A ZIP carries whatever hardware config the machine it came from had.
    // This is the way a foreign config most often arrives, so it must be
    // settled here – the start check would only see it on the next load.
    await checkHardwareMatch(out.hardware);
    showToast(t('import.success'), 'success');
    return;
  }
}

/** The backup before an import leaves links out of the config out: its
 *  question carries the list (configfiles.py), or nothing. false: the list
 *  could not be fetched and the user gave up - the import stops (Codex
 *  re-check 2026-11-26: no list is no permission). */
async function _leftOutOrNull(flow) {
  const left = await _leftListOrRetry(() => fetchLeftOut({ all: true }), flow);
  if (left === null) return false;
  return left.length ? leftOutNode(left) : null;
}

// ── Import from a Git repository ────────────────────────────────────────────
// A new machine takes the config another one uploaded (Martin, 2026-12-21/23).
// Little text in the window, the details in help 5.6 (opens in a new tab, the
// window stays). Steps: address → connection check (read only) → backup
// question if a config is there → clone into a folder inside the config,
// checked there → swap → hardware question. Resolves true when imported.

const _GIT_HELP = '/help#k5-6';

function _gitHelpLink() {
  return `<a href="${_GIT_HELP}" target="_blank" rel="noopener" class="flow-help-link">${escHtml(t('info.helpLink'))}</a>`;
}

async function gitImportFlow() {
  const flow   = openFlowDialog(t('import.gitTitle'));
  const cancel = { label: t('admin.zipCancel'), value: 'cancel' };
  const node   = document.createElement('div');
  // The key itself is set up in help 5.5; 5.6 is the import (Martin,
  // 2026-12-23: after "private repository" the only link led to 5.6).
  node.innerHTML = `<p class="dialog-info">${escHtml(t('import.gitHint'))}
    <a href="/help#k5-5" target="_blank" rel="noopener" class="flow-help-link">${escHtml(t('git.sshHelpLink'))}</a></p>
    <p class="dialog-info">${_gitHelpLink()}</p>`;
  const addr = repoAddressForm('');
  node.appendChild(addr.el);

  // 1. Address and connection check.
  let error = '', failed = false, url = '', check = null;
  for (;;) {
    const go = await flow.step({ node, error, buttons: [cancel,
      { label: t(failed ? 'git.setRemoteRetry' : 'import.gitCheckBtn'), value: 'ok', primary: true }] });
    if (go !== 'ok') { flow.close(); return false; }
    url = addr.build();
    if (!url) { error = t('git.remoteMissing'); continue; }
    if (addr.userHasAt()) { error = t('git.setRemoteUserAt'); failed = false; continue; }
    flow.busy(t('git.setRemoteChecking'));
    const res = await csrfFetch('/api/import/git/check', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url }),
    }).catch(() => null);
    check = res ? await res.json().catch(() => ({})) : {};
    if (check.ok) break;
    failed = true;
    error = check.error_code
      ? t('import.gitCheckFailed', t(_PUSH_ERR_MSGS[check.error_code] || 'git.pushErr.UNKNOWN'))
      : tErr(check.error) || t('toast.error');
  }

  // 2. A config is there: the backup question, with how the swap works.
  let confirmed = false;
  if (check.needs_backup) {
    const left = await _leftOutOrNull(flow);
    if (left === false) { flow.close(); return false; }
    const ok = await flow.step({ text: t('import.gitBackupConfirm', check.zip_name), node: left,
      buttons: [cancel, { label: t('import.backupYes'), value: 'ok', primary: true }] });
    if (ok !== 'ok') { flow.close(); return false; }
    confirmed = true;
  }

  // 3. Clone, check, swap.
  let acceptParse = false, out = null;
  for (;;) {
    flow.busy(t('import.gitCloning'));
    const res = await csrfFetch('/api/import/git/apply', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url, confirmed, accept_parse: acceptParse }),
    }).catch(() => null);
    out = res ? await res.json().catch(() => ({})) : {};
    if (out.needs_parse_confirmation) {
      const list = document.createElement('div');
      list.innerHTML = (out.files || []).map(f =>
        `<p class="dialog-info"><code>${escHtml(f.file)}</code></p>
         <pre class="help-code" style="white-space:pre-wrap">${escHtml(f.detail || '')}</pre>`).join('');
      const v = await flow.step({ text: t('import.gitParseAsk'), node: list, buttons: [cancel,
        { label: t('import.gitParseAnyway'), value: 'ok', primary: true }] });
      if (v !== 'ok') { flow.close(); return false; }
      acceptParse = true;
      continue;
    }
    break;
  }
  if (!out.success) {
    let msg;
    if (out.error === 'ERR_CLONE_FAILED') {
      msg = t('import.gitCheckFailed', t(_PUSH_ERR_MSGS[out.error_code] || 'git.pushErr.UNKNOWN'));
    } else if (out.error === 'ERR_CLONE_SWAP') {
      msg = t('import.gitSwapFailed', out.zip_name || '');
    } else {
      msg = tErr(out.error) || t('toast.error');
    }
    await _flowFailed(flow, msg);
    return false;
  }
  flow.close();
  _importEditMode = null;   // the repository brings its own settings
  await refreshAfterImport();

  // 4. Which host is this machine - the same question as after every import.
  // Reading this machine's hardware needs its release (hostread.py); after a
  // clone the question matters too much to skip it silently.
  let hw = out.hardware;
  if (hw && hw.allowed === false
      && await askHostRead('read_host_hardware', t('import.gitAskHardware'))) {
    hw = await csrfFetch('/api/hardware/check').then(r => r.json()).catch(() => null);
  }
  await checkHardwareMatch(hw);
  showToast(out.zip_name ? t('import.gitSuccessBackup', out.zip_name) : t('import.gitSuccess'), 'success');
  return true;
}

function initGitImport() {
  on('admin-git-import-btn', 'click', () => gitImportFlow());
}

/** Last step of a failed process: the message and Close. */
async function _flowFailed(flow, msg) {
  await flow.step({ error: msg || t('toast.error'),
                    buttons: [{ label: t('dialog.close'), value: 'cancel', primary: true }] });
  flow.close();
}

// ── Settings Export/Import ─────────────────────────────────────────────────

function exportAppSettings() {
  window.location.href = '/api/settings/app/export';
}

function initSettingsImport() {
  on('admin-settings-export-btn', 'click', exportAppSettings);
  on('admin-settings-import-btn', 'click', () => {
    const input = document.getElementById('admin-settings-import-input');
    input.value = '';
    input.click();
  });
  document.getElementById('admin-settings-import-input')?.addEventListener('change', e => {
    const file = e.target.files[0];
    if (file) _settingsImportFlow(file);
  });
}

/** Confirm, import, reload – in one window like the config imports. */
async function _settingsImportFlow(file) {
  const flow = openFlowDialog(t('admin.settingsImport'));
  try {
    JSON.parse(await file.text());
  } catch {
    return _flowFailed(flow, t('admin.settingsImportErrJson'));
  }
  const go = await flow.step({ text: t('admin.settingsImportConfirm'), buttons: [
    { label: t('admin.zipCancel'), value: 'cancel' },
    { label: t('admin.settingsImportYes'), value: 'ok', danger: true }] });
  if (go !== 'ok') return flow.close();

  flow.busy('…');
  const fd = new FormData();
  fd.append('file', file);
  let res, result;
  try {
    res    = await csrfFetch('/api/settings/app/import', { method: 'POST', body: fd });
    result = await res.json();
  } catch {
    return _flowFailed(flow, t('toast.error'));
  }
  if (!res.ok || result.error) return _flowFailed(flow, tErr(result?.error));
  flow.close();
  showToast(t('admin.settingsImportSuccess'), 'success');
  // Reload to apply language/theme changes
  setTimeout(() => location.reload(), 800);
}

async function detachConfig() {
  if (!(await nicoConfirm(t('admin.detachConfirm')))) return;
  // The backup ZIP and the clean-up leave links out of the config alone.
  if (!(await confirmLeftOut(null, { all: true }))) return;

  try {
    await _autoSave();
    await Sidebar.flakeSave();
  } catch {
    // Best effort only – detach should still be possible.
  }

  let res, data;
  try {
    res = await csrfFetch('/api/config/detach', { method: 'POST' });
    data = await res.json();
  } catch {
    showToast(t('toast.error'), 'error');
    return;
  }

  if (!res.ok || data.error) {
    showToast(tErr(data.error) || t('toast.error'), 'error');
    return;
  }

  showToast(t('admin.detachSuccess', data.backup), 'success');
  setTimeout(() => location.reload(), 900);
}

// ── Admin-Import (directory) ───────────────────────────────────────────────

let _lastImportDir = '/etc/nixos';

function initDirImport() {
  on('admin-import-btn', 'click', () => _dirImportFlow());
}

/** Import from a directory: its own window, or the next step of the ZIP
 *  window ("Search manually"). A failed import comes back to the path with
 *  the message, so a typo is fixed in place. */
async function _dirImportFlow(flow = null) {
  flow ??= openFlowDialog(t('admin.dirImport'));
  let error = '';
  for (;;) {
    const node = document.createElement('div');
    node.innerHTML = `
      <p class="dialog-info">${escHtml(t('admin.importHint'))}</p>
      <div class="import-path-row">
        <input type="text" class="flow-dir-input" spellcheck="false" autocomplete="off">
        <button type="button" class="btn-browse" title="${escHtml(t('admin.importBrowse'))}">…</button>
      </div>
      <p class="admin-hint">${escHtml(t('admin.importPathHint'))}</p>`;
    const input = node.querySelector('input');
    input.value = _lastImportDir;
    node.querySelector('.btn-browse').addEventListener('click', () =>
      openDirBrowser(input.value.trim() || '/etc/nixos', p => { input.value = p; }));
    const go = await flow.step({ node, error, buttons: [
      { label: t('admin.zipCancel'), value: 'cancel' },
      { label: t('admin.importBtn'), value: 'ok', primary: true }] });
    if (go !== 'ok') return flow.close();
    const dir = input.value.trim();
    if (!dir) { error = t('setup.errNoDir'); continue; }
    _lastImportDir = dir;
    error = await _doAdminImport(dir.replace(/\/+$/, '') + '/configuration.nix', flow);
    if (!error) return;
  }
}

/** Edit-mode question, backup question, import – as steps of `flow`.
 *  Resolves null when finished (window closed), or the error message. */
async function _doAdminImport(configPath, flow) {
  // Links out of the source are neither read nor copied (decision Martin
  // 2026-11-26): the list comes before anything else.
  const srcLeft = await _leftListOrRetry(
    () => fetchSourceLeftOut(configPath.replace(/\/[^/]*$/, '') || '/'), flow);
  if (srcLeft === null) { flow.close(); return null; }
  if (srcLeft.length) {
    const v = await flow.step({ node: leftOutNode(srcLeft), buttons: [
      { label: t('dialog.cancel'), value: 'cancel' },
      { label: t('leftOut.proceed'), value: 'ok', primary: true }] });
    if (v !== 'ok') { flow.close(); return null; }
  }
  if (!(await askImportEditMode(flow))) { flow.close(); return null; }
  let confirmed = false;
  for (;;) {
    flow.busy(t('admin.zipImporting'));
    const body = confirmed
      ? { config_path: configPath, confirmed: true, edit_mode: _importEditMode }
      : { config_path: configPath, edit_mode: _importEditMode };
    let res, data;
    try {
      res  = await csrfFetch('/api/import/run', {
        method:  'POST',
        headers: { 'Content-Type': 'application/json' },
        body:    JSON.stringify(body),
      });
      data = await res.json();
    } catch {
      return t('toast.error');
    }
    if (data.needs_backup_confirmation && !confirmed) {
      const node = await _leftOutOrNull(flow);
      if (node === false) { flow.close(); return null; }
      const ok = await flow.step({ text: t('import.backupConfirm', data.zip_name),
        node, buttons: [
        { label: t('import.backupCancel'), value: 'cancel' },
        { label: t('import.backupYes'), value: 'ok', primary: true }] });
      if (ok !== 'ok') { flow.close(); return null; }
      confirmed = true;
      continue;
    }
    if (!res.ok || data.error) return tErr(data.error);
    flow.close();
    await refreshAfterImport();
    await checkHardwareMatch(data.hardware);
    showToast(t('import.success'), 'success');
    return null;
  }
}


function showImportResult(resultEl, data) {
  const rec   = data.recognized || {};
  const keys  = Object.keys(rec);
  const lines = [];
  if (keys.length > 0) {
    const labelMap = {
      hostname: t('field.hostname'), state_version: t('field.stateVersion'),
      timezone: t('field.timezone'), locale: t('field.locale'),
      keyboard_layout: t('field.keyboardLayout'), keyboard_console: t('field.keyboardConsole'),
      keyboard_variant: 'xkb variant',
      networkmanager: t('field.networkmanager'), ssh: t('field.ssh'),
      firewall_disable: t('field.firewallDisable'),
      firewall_tcp_enable: t('field.firewallTcpEnable'), firewall_tcp_ports: t('field.firewallTcpEnable'),
      firewall_udp_enable: t('field.firewallUdpEnable'), firewall_udp_ports: t('field.firewallUdpEnable'),
      printing: t('field.printing'), avahi: t('field.avahi'),
      bluetooth: t('field.bluetooth'), blueman: t('field.blueman'),
      pipewire: t('field.pipewire'), desktop_environment: t('field.desktopEnv'),
      desktop_environments: t('field.desktopEnv'), display_manager: t('field.displayManager'),
      ssh_askpass: t('field.sshAskpass'),
      autologin_user: t('field.autologin'), username: t('field.username'),
      allowUnfree: t('field.allowUnfree'), flakes: t('field.flakes'),
      nix_optimize_store: t('field.optimizeStore'),
    };
    lines.push(`<strong>${escHtml(t('import.recognized'))}</strong>`);
    for (const k of keys) {
      const label = labelMap[k] || k;
      const val   = rec[k];
      lines.push(`  ${escHtml(label)}: ${escHtml(typeof val === 'boolean' ? (val ? '✓' : '✗') : String(val))}`);
    }
  }
  if (data.has_brix) lines.push(`\n${escHtml(t('import.brixInfo'))}`);
  const files = data.files_copied || [];
  if (files.length > 0) {
    lines.push(`\n${escHtml(t('import.filesCopied'))}: ${files.length}`);
    for (const f of files) lines.push(`  ${escHtml(f)}`);
  }
  if (data.copy_error) lines.push(`<span class="import-err">${escHtml(tErr(data.copy_error))}</span>`);
  resultEl.innerHTML = lines.join('\n');
  resultEl.classList.remove('hidden');
}

