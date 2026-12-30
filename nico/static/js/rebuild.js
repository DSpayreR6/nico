/** NiCo frontend — rebuild modal, dry-run, sudo password handling. Split from app.js; classic script sharing the global scope. */
'use strict';


// ── Sudo-Passwort-Modal ────────────────────────────────────────────────────

/**
 * Zeigt das Sudo-Passwort-Modal und gibt das Passwort zurück (oder null bei Abbruch).
 */
function promptSudoPassword() {
  return new Promise((resolve) => {
    const overlay  = document.getElementById('sudo-overlay');
    const input    = document.getElementById('sudo-password-input');
    const okBtn    = document.getElementById('sudo-ok-btn');
    const cancelBtn = document.getElementById('sudo-cancel-btn');
    const errEl    = document.getElementById('sudo-error');

    input.value = '';
    errEl.classList.add('hidden');
    overlay.classList.remove('hidden');
    setPageWaiting('sudo');                 // NiCo Tray: yellow/red
    setTimeout(() => input.focus(), 50);

    function cleanup() {
      setPageWaiting('');
      overlay.classList.add('hidden');
      okBtn.removeEventListener('click', onOk);
      cancelBtn.removeEventListener('click', onCancel);
      input.removeEventListener('keydown', onKey);
    }
    function onOk() { cleanup(); resolve(input.value); }
    function onCancel() { cleanup(); resolve(null); }
    function onKey(e) { if (e.key === 'Enter') onOk(); if (e.key === 'Escape') onCancel(); }

    okBtn.addEventListener('click', onOk);
    cancelBtn.addEventListener('click', onCancel);
    input.addEventListener('keydown', onKey);
  });
}

/**
 * Holt eine Sudo-Nonce vom Server (Passwort wird 60 s serverseitig zwischengespeichert).
 * Gibt null zurück wenn der User abbricht.
 */
async function acquireSudoNonce() {
  const password = await promptSudoPassword();
  if (password === null) return null;
  const res  = await csrfFetch('/api/sudo/acquire', {
    method:  'POST',
    headers: { 'Content-Type': 'application/json' },
    body:    JSON.stringify({ password }),
  });
  const data = await res.json();
  return data.nonce || '';
}

// ── Rebuild ───────────────────────────────────────────────────────────────────
//
// Architecture: mode ("switch"|"boot"|"test") travels as a parameter all the
// way to the server, and the options dialog lets the user pick it (2026-11-01).
// `test` is what makes trying NiCo on a real machine safe - it activates
// without touching the bootloader default, so a reboot brings the old system
// back. The README points at it for exactly that reason.
// EventSource requires GET → CSRF token passed as query param.
let _rebuildES = null;  // active EventSource, closed on modal close
let _rebuildVisHandler = null;  // visibilitychange listener of the active monitor
let _rebuildSpinner = null;     // elapsed-time spinner of the active monitor

// ── Flake host picker ────────────────────────────────────────────────────────

async function _fetchFlakeHosts() {
  try {
    const res  = await csrfFetch('/api/flake/hosts');
    const data = await res.json();
    // A flake.nix NiCo cannot represent has no panel hosts; what can be
    // built there comes as `build_hosts` (plain names, found by text search).
    if (data.flake_mode && !(data.hosts || []).length && (data.build_hosts || []).length) {
      data.hosts = data.build_hosts;
    }
    return data;
  } catch { return { flake_mode: false, hosts: [] }; }
}

/**
 * Show a host-selection dialog.
 * allowAll: add an "Alle Hosts" option (for dry-run only).
 * Returns: hostname string, '__all__', or null (cancelled).
 */
function _showHostPicker(hosts, { allowAll = false, title = '', defaultHost = null } = {}) {
  return new Promise(resolve => {
    const overlay = document.createElement('div');
    overlay.className = 'overlay';

    const allOption = allowAll
      ? `<option value="__all__">${t('flake.allHosts')}</option>` : '';
    const hostOptions = hosts
      .map(h => {
        const n = escHtml(typeof h === 'object' ? h.name : h);
        const sel = (defaultHost && n === defaultHost) ? ' selected' : '';
        return `<option value="${n}"${sel}>${n}</option>`;
      })
      .join('');

    overlay.innerHTML = `
      <div class="dialog">
        <h2 class="dialog-title">${escHtml(title || t('flake.pickHost'))}</h2>
        <p class="dialog-info">${escHtml(t('flake.pickHostInfo'))}</p>
        <select id="_host-picker-sel" class="brix-select">
          ${allOption}${hostOptions}
        </select>
        <div class="dialog-actions">
          <button id="_host-picker-ok"     class="btn-primary">${t('flake.pickHostOk')}</button>
          <button id="_host-picker-cancel" class="btn-secondary">${t('unsaved.cancel')}</button>
        </div>
      </div>`;
    document.body.appendChild(overlay);

    const ok = overlay.querySelector('#_host-picker-ok');
    const cancel = overlay.querySelector('#_host-picker-cancel');
    const sel = overlay.querySelector('#_host-picker-sel');

    ok.addEventListener('click', () => {
      document.body.removeChild(overlay);
      resolve(sel.value || null);
    });
    cancel.addEventListener('click', () => {
      document.body.removeChild(overlay);
      resolve(null);
    });
    sel.focus();
  });
}

/**
 * Zeigt den Optionen-Dialog vor dem Rebuild (nur dort, der Dry-Run hat keinen).
 * Gibt { updateFlake, updateInputs, safeMode, safeJobs, safeCores, verbose,
 * useTerminal, … } zurück, oder null bei Abbruch. `updateInputs` leer = alle.
 * Die Voreinstellungen kommen aus dem Admin-Panel.
 *
 * Zwei Ebenen (Martin, 2026-12-06): oben, was fast jeder braucht (Flake
 * aktualisieren, abgesicherter Rebuild), darunter der Bereich "Weitere
 * Optionen" im Stil der Admin-Rubriken. Es gilt, was beim Öffnen zu sehen
 * ist: Öffnet der Bereich zu, gilt darin der Standard (switch, keine
 * Detailmeldungen, kein Terminal, alle Eingänge) – gespeicherte Werte
 * wirken dann nicht unsichtbar mit. Öffnet er offen, gelten die
 * gespeicherten. Was man aufgeklappt einstellt, bleibt beim Zuklappen
 * stehen. Offen/zu merkt sich `rebuild_more_open`, beim ersten Mal zu.
 * Die Grenzen des abgesicherten Rebuilds gelten in beiden Fällen, die Zeile
 * unter dem Schalter nennt sie.
 *
 * Wird auch ohne Flakes angezeigt (2026-10-24): vorher sprang NiCo bei einer
 * Nicht-Flake-Config direkt in den Rebuild, womit auch "im Terminal starten",
 * "Befehl kopieren" und der Schonmodus wegfielen – alles Dinge, die nichts mit
 * Flakes zu tun haben. Nur das Flake-Update ist ausgegraut statt versteckt: so
 * sieht man, dass es die Möglichkeit gibt, ohne davon gestört zu werden.
 */
async function _showRebuildOptions(hostInfo, { hostname = '', mode = 'switch' } = {}) {
  let defaultFlakeUpdate = false;
  let defaultTerminal = false;
  let defaultSafeMode = false;    // as DEFAULT_APP_SETTINGS, if the fetch fails
  let defaultVerbose  = false;    // likewise
  let moreOpen        = false;    // "Weitere Optionen" open at the start
  let flakeInputs     = [];       // names from flake.lock, for single updates
  let inputModified   = {};       // name → Unix time of its locked state
  // How old an input's locked state is, next to its name (Martin,
  // 2026-12-06: only here, not in the flake panel – its layout has no room
  // and the inputs there are Nix-Brix). Weeks from 14 days, months from 60,
  // so only "1 day" needs a singular.
  const _inputAge = name => {
    const ts = inputModified[name];
    if (!Number.isInteger(ts)) return '';
    const days = Math.max(0, Math.floor((Date.now() / 1000 - ts) / 86400));
    if (days === 0) return t('rebuild.ageToday');
    if (days === 1) return t('rebuild.ageDay');
    if (days < 14)  return t('rebuild.ageDays', String(days));
    if (days < 60)  return t('rebuild.ageWeeks', String(Math.floor(days / 7)));
    return t('rebuild.ageMonths', String(Math.floor(days / 30)));
  };
  // Limits of the safe rebuild. `safeHint` is what NiCo suggests for this
  // machine (buildlimits.py), `stored*` what the user typed in earlier;
  // null means "automatic", so the suggestion is recalculated every time.
  let safeHint    = { jobs: 1, cores: 4, cpus: 4, measured: false };
  const _fetchSafeHint = async () => {
    const hint = await csrfFetch('/api/rebuild/safe-suggest').then(r => r.json()).catch(() => null);
    if (hint && Number.isInteger(hint.jobs) && Number.isInteger(hint.cores)) safeHint = hint;
    safeHint.fetched = true;
    // No release to read this machine: the fallback, with the button that asks.
    safeHint.readOff = hint?.error === 'ERR_HOST_READ_OFF';
  };
  const _safeHintText = () => safeHint.measured
    ? t('rebuild.safeHint', safeHint.jobs, safeHint.cores, Math.round(safeHint.available / 1024 ** 3))
    : t(safeHint.readOff ? 'rebuild.safeHintOff' : 'rebuild.safeHintFallback', safeHint.jobs, safeHint.cores);
  let storedJobs  = null;
  let storedCores = null;
  let configDir = '';
  try {
    const [cfg, app, inp] = await Promise.all([
      csrfFetch('/api/config/settings').then(r => r.json()),
      csrfFetch('/api/app/settings').then(r => r.json()),
      hostInfo.flake_mode
        ? csrfFetch('/api/rebuild/flake-inputs').then(r => r.json()).catch(() => null)
        : null,
    ]);
    if (Array.isArray(inp?.inputs)) flakeInputs = inp.inputs.filter(n => typeof n === 'string');
    if (inp?.modified && typeof inp.modified === 'object') inputModified = inp.modified;
    moreOpen           = !!app.rebuild_more_open;
    // The suggestion is fetched once the safe rebuild is chosen; the server
    // measures only with the release read_host_hardware (2026-12-29).
    if (app.rebuild_safe) await _fetchSafeHint();
    if (Number.isInteger(app.rebuild_safe_jobs))  storedJobs  = app.rebuild_safe_jobs;
    if (Number.isInteger(app.rebuild_safe_cores)) storedCores = app.rebuild_safe_cores;
    defaultFlakeUpdate = !!cfg.flake_update_on_rebuild;
    defaultTerminal    = !!app.rebuild_terminal;
    defaultSafeMode    = !!app.rebuild_safe;
    defaultVerbose     = !!app.rebuild_verbose;
    configDir          = (app.nixos_config_dir || '').trim();
  } catch {
    defaultFlakeUpdate = !!(document.getElementById('setting-flake-update-on-rebuild')?.checked);
  }

  const isFlake = !!hostInfo.flake_mode;
  if (!isFlake) defaultFlakeUpdate = false;   // ohne Flake gibt es nichts zu aktualisieren
  // Closed at the start: the defaults apply to everything in the section.
  if (!moreOpen) { defaultVerbose = false; defaultTerminal = false; }

  // Der Modus wird hier gewählt. Bewusst nicht gespeichert: `test` ist eine
  // Entscheidung für diesen einen Lauf, und ein stillschweigend gemerktes
  // `test` würde später jemanden rätseln lassen, warum seine Änderungen den
  // Neustart nicht überleben. Vorgabe ist immer `switch`.
  let selectedMode = ['switch', 'boot', 'test'].includes(mode) ? mode : 'switch';

  // Vollständiger Pfad statt '.#host': der kopierte Befehl muss aus jedem
  // Verzeichnis heraus funktionieren (manifest.md "nächste Ziele").
  // What the safe rebuild runs with: the typed value, else the suggestion.
  let safeJobs  = storedJobs  ?? safeHint.jobs;
  let safeCores = storedCores ?? safeHint.cores;
  const _buildCmd = (upd, safe, inputs = []) => {
    const mode = selectedMode;      // der im Dialog gewählte, nicht der übergebene
    const safeArgs = safe ? ` --max-jobs ${safeJobs} --cores ${safeCores}` : '';
    const flakeDir = configDir || '.';
    if (!isFlake) {
      // Muss zeigen, was NiCo selbst ausführt (routes/rebuild.py): ohne
      // -I nixos-config würde der kopierte Befehl /etc/nixos bauen und damit
      // eine andere Config als die geöffnete.
      const conf = configDir ? `${configDir}/configuration.nix` : 'configuration.nix';
      return `sudo nixos-rebuild ${mode} -I nixos-config=${conf}${safeArgs}`;
    }
    const base = `sudo nixos-rebuild ${mode} --flake ${flakeDir}#${hostname || 'hostname'}${safeArgs}`;
    const only = inputs.length ? ' ' + inputs.join(' ') : '';
    return upd ? `nix flake update --flake ${flakeDir}${only} && ${base}` : base;
  };

  // style.css only dresses text inputs and selects; give the two number
  // fields the same look.
  const numStyle = 'width:100%;background:var(--surface0);border:1px solid var(--surface1);'
                 + 'color:var(--text);padding:5px 8px;border-radius:6px;font-size:13px;font-family:inherit';

  return new Promise(resolve => {
    const overlay = document.createElement('div');
    overlay.className = 'overlay';
    overlay.innerHTML = `
      <div class="dialog-box" style="min-width:360px">
        <h2 class="dialog-title">${t('rebuild.optionsTitle')}</h2>
        <label class="toggle-row${isFlake ? '' : ' row-inactive'}"
               style="margin:12px 0 ${isFlake ? '10' : '2'}px;cursor:${isFlake ? 'pointer' : 'default'}">
          <span>${t('rebuild.optFlakeUpdate')}</span>
          <span class="toggle-wrap">
            <input type="checkbox" id="_rbo-flake-update"
                   ${defaultFlakeUpdate ? 'checked' : ''} ${isFlake ? '' : 'disabled'}>
            <span class="toggle-track"><span class="toggle-thumb"></span></span>
          </span>
        </label>
        ${isFlake ? '' : `<div class="hint" style="margin:0 0 10px;padding-left:2px">${t('rebuild.optFlakeUpdateNoFlake')}</div>`}
        <label class="toggle-row" style="margin:0 0 ${defaultSafeMode ? '2' : '10'}px;cursor:pointer" id="_rbo-safe-row">
          <span>${t('rebuild.optSafeMode')}</span>
          <span class="toggle-wrap">
            <input type="checkbox" id="_rbo-safe-mode" ${defaultSafeMode ? 'checked' : ''}>
            <span class="toggle-track"><span class="toggle-thumb"></span></span>
          </span>
        </label>
        <div id="_rbo-safe-line" class="hint" style="display:${defaultSafeMode ? 'block' : 'none'};margin:0 0 10px;padding-left:2px"></div>
        <div class="settings-group rbo-more${moreOpen ? '' : ' collapsed'}" style="margin:16px 0 12px">
          <div class="settings-rubrik settings-group-toggle" role="button" tabindex="0" id="_rbo-more-toggle">
            <span>${t('rebuild.moreOptions')}</span>
          </div>
          <div class="settings-group-body">
        <div style="margin:0 0 10px">
          <label for="_rbo-mode" style="display:block;margin-bottom:4px">${t('rebuild.optMode')}</label>
          <select id="_rbo-mode" style="width:100%">
            <option value="switch">${t('rebuild.modeSwitch')}</option>
            <option value="boot">${t('rebuild.modeBoot')}</option>
            <option value="test">${t('rebuild.modeTest')}</option>
          </select>
          <div id="_rbo-mode-hint" class="hint" style="margin-top:4px;padding-left:2px"></div>
        </div>
        <div id="_rbo-inputs" style="display:none;margin:0 0 12px">
          <div style="margin-bottom:4px">${t('rebuild.optInputs')}</div>
          <div style="display:flex;flex-direction:column;gap:2px;padding-left:14px;border-left:2px solid var(--border,#444)">
            ${flakeInputs.map(n => `
            <label class="toggle-row" style="cursor:pointer">
              <span>${escHtml(n)}${_inputAge(n)
                ? ` <span class="_rbo-input-age" style="color:var(--subtext0);font-size:0.9em">· ${escHtml(_inputAge(n))}</span>`
                : ''}</span>
              <span class="toggle-wrap">
                <input type="checkbox" class="_rbo-input" data-name="${escHtml(n)}" checked>
                <span class="toggle-track"><span class="toggle-thumb"></span></span>
              </span>
            </label>`).join('')}
          </div>
          <div id="_rbo-inputs-hint" class="hint" style="margin:4px 0 0;padding-left:2px"></div>
        </div>
        <div id="_rbo-safe-opts" style="display:${defaultSafeMode ? 'block' : 'none'};margin:0 0 12px;padding-left:14px;border-left:2px solid var(--border,#444)">
          <div style="display:grid;grid-template-columns:1fr 76px;gap:6px 10px;align-items:center;margin-bottom:6px">
            <label for="_rbo-safe-jobs" style="margin:0;font-size:13px;color:inherit">${t('rebuild.safeJobs')}</label>
            <input type="number" id="_rbo-safe-jobs" min="1" max="${safeHint.cpus}" step="1"
                   placeholder="${safeHint.jobs}" value="${storedJobs ?? ''}" style="${numStyle}">
            <label for="_rbo-safe-cores" style="margin:0;font-size:13px;color:inherit">${t('rebuild.safeCores')}</label>
            <input type="number" id="_rbo-safe-cores" min="1" max="${safeHint.cpus}" step="1"
                   placeholder="${safeHint.cores}" value="${storedCores ?? ''}" style="${numStyle}">
          </div>
          <div id="_rbo-safe-hint" class="hint" style="margin:0;padding-left:2px">${escHtml(_safeHintText())}</div>
          <button type="button" id="_rbo-safe-measure" class="btn-surface btn-small"
                  style="margin:6px 0 0;display:${safeHint.readOff ? '' : 'none'}">${escHtml(t('rebuild.safeMeasure'))}</button>
        </div>
        <label class="toggle-row" style="margin:0 0 10px;cursor:pointer">
          <span>${t('rebuild.optVerbose')}</span>
          <span class="toggle-wrap">
            <input type="checkbox" id="_rbo-verbose" ${defaultVerbose ? 'checked' : ''}>
            <span class="toggle-track"><span class="toggle-thumb"></span></span>
          </span>
        </label>
        <label class="toggle-row" style="margin:0 0 10px;cursor:pointer">
          <span>${t('rebuild.optTerminal')}</span>
          <span class="toggle-wrap">
            <input type="checkbox" id="_rbo-terminal" ${defaultTerminal ? 'checked' : ''}>
            <span class="toggle-track"><span class="toggle-thumb"></span></span>
          </span>
        </label>
        <div id="_rbo-terminal-opts" style="display:${defaultTerminal ? 'flex' : 'none'};flex-direction:column;gap:2px;margin:0 0 12px;padding-left:14px;border-left:2px solid var(--border,#444)">
          <label class="toggle-row" style="cursor:pointer">
            <span>${t('rebuild.optShutdown')}</span>
            <span class="toggle-wrap">
              <input type="checkbox" id="_rbo-shutdown">
              <span class="toggle-track"><span class="toggle-thumb"></span></span>
            </span>
          </label>
          <label class="toggle-row" style="cursor:pointer">
            <span>${t('rebuild.optPushShutdown')}</span>
            <span class="toggle-wrap">
              <input type="checkbox" id="_rbo-push-shutdown">
              <span class="toggle-track"><span class="toggle-thumb"></span></span>
            </span>
          </label>
        </div>
        <div style="margin-bottom:12px">
          <div style="font-size:0.78em;color:var(--fg-muted);margin-bottom:4px">${t('rebuild.cmdLabel')}</div>
          <div style="display:flex;align-items:center;gap:6px">
            <code id="_rbo-cmd" style="flex:1;font-size:0.8em;background:var(--bg-code,var(--bg2));padding:6px 8px;border-radius:4px;white-space:pre-wrap;word-break:break-all"></code>
            <button id="_rbo-copy" class="btn-surface btn-small" title="${t('rebuild.cmdCopy')}">⎘</button>
          </div>
        </div>
          </div>
        </div>
        <div class="dialog-actions">
          <button id="_rbo-ok"     class="btn-primary">${t('rebuild.optStart')}</button>
          <button id="_rbo-cancel" class="btn-secondary">${t('unsaved.cancel')}</button>
        </div>
      </div>`;
    document.body.appendChild(overlay);

    const cmdEl         = overlay.querySelector('#_rbo-cmd');
    const flakeToggle   = overlay.querySelector('#_rbo-flake-update');
    const safeToggle    = overlay.querySelector('#_rbo-safe-mode');
    const verboseToggle = overlay.querySelector('#_rbo-verbose');
    const termToggle    = overlay.querySelector('#_rbo-terminal');
    const termOptsEl    = overlay.querySelector('#_rbo-terminal-opts');
    const shutdownCb    = overlay.querySelector('#_rbo-shutdown');
    const pushShutCb    = overlay.querySelector('#_rbo-push-shutdown');
    const modeSel       = overlay.querySelector('#_rbo-mode');
    const modeHintEl    = overlay.querySelector('#_rbo-mode-hint');
    const safeOptsEl    = overlay.querySelector('#_rbo-safe-opts');
    const safeJobsEl    = overlay.querySelector('#_rbo-safe-jobs');
    const safeCoresEl   = overlay.querySelector('#_rbo-safe-cores');
    const safeRowEl     = overlay.querySelector('#_rbo-safe-row');
    const safeLineEl    = overlay.querySelector('#_rbo-safe-line');
    const moreEl        = overlay.querySelector('.rbo-more');
    const moreToggle    = overlay.querySelector('#_rbo-more-toggle');
    const inputsEl      = overlay.querySelector('#_rbo-inputs');
    const inputsHintEl  = overlay.querySelector('#_rbo-inputs-hint');
    const inputCbs      = [...overlay.querySelectorAll('._rbo-input')];
    const okBtn         = overlay.querySelector('#_rbo-ok');
    // Whether the section was open at some point: only then did the user see
    // the detail-messages switch, and only then is its value worth saving.
    let moreSeen        = moreOpen;
    // Ticked inputs; [] = every one ticked, which is the same as "all".
    const pickedInputs  = () => {
      const on = inputCbs.filter(cb => cb.checked).map(cb => cb.dataset.name);
      return on.length === inputCbs.length ? [] : on;
    };
    const noInputPicked = () => flakeToggle.checked && inputCbs.length > 0
                                && !inputCbs.some(cb => cb.checked);
    // An empty field means "automatic" and yields null. Anything else is
    // pulled into 1..cpus, the range the server accepts as well.
    const safeValue     = el => {
      const raw = el.value.trim();
      if (raw === '') return null;
      const n = Math.round(Number(raw));
      if (!Number.isFinite(n)) return null;
      return Math.min(Math.max(n, 1), safeHint.cpus);
    };
    const updateCmd     = () => {
      safeJobs  = safeValue(safeJobsEl)  ?? safeHint.jobs;
      safeCores = safeValue(safeCoresEl) ?? safeHint.cores;
      cmdEl.textContent = _buildCmd(flakeToggle.checked, safeToggle.checked, pickedInputs());
      safeLineEl.textContent = t('rebuild.safeLine', safeJobs, safeCores);
      inputsEl.style.display = flakeToggle.checked && inputCbs.length ? 'block' : 'none';
      const none = noInputPicked();
      inputsHintEl.textContent = none ? t('rebuild.inputsNone')
                               : pickedInputs().length ? t('rebuild.inputsSome')
                               : t('rebuild.inputsAll');
      inputsHintEl.style.color = none ? 'var(--red)' : '';
      okBtn.disabled = none;
    };
    // Open/closed is remembered at once, also when the dialog is cancelled:
    // whoever opened the section to look expects it open next time.
    const flipMore = () => {
      const open = moreEl.classList.toggle('collapsed') === false;
      if (open) moreSeen = true;
      csrfFetch('/api/app/settings', {
        method:  'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body:    JSON.stringify({ rebuild_more_open: open }),
      }).catch(() => {});
    };
    moreToggle.addEventListener('click', flipMore);
    moreToggle.addEventListener('keydown', e => {
      if (e.target === moreToggle && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); flipMore(); }
    });
    inputCbs.forEach(cb => cb.addEventListener('change', updateCmd));
    const MODE_HINTS    = { switch: 'rebuild.modeSwitchHint',
                            boot:   'rebuild.modeBootHint',
                            test:   'rebuild.modeTestHint' };
    const updateMode    = () => {
      selectedMode = modeSel.value;
      modeHintEl.textContent = t(MODE_HINTS[selectedMode] || MODE_HINTS.switch);
      updateCmd();
    };
    modeSel.value = selectedMode;
    updateMode();
    modeSel.addEventListener('change', updateMode);
    flakeToggle.addEventListener('change', updateCmd);
    safeToggle.addEventListener('change', async () => {
      safeOptsEl.style.display = safeToggle.checked ? 'block' : 'none';
      safeLineEl.style.display = safeToggle.checked ? 'block' : 'none';
      safeRowEl.style.marginBottom = safeToggle.checked ? '2px' : '10px';
      if (safeToggle.checked && !safeHint.fetched) await applySafeHint();
      updateCmd();
    });
    // The suggestion measures only with the release "hardware and system
    // values" (Martin, 2026-12-29); without it the fallback and a button
    // that asks - nothing opens by itself.
    const safeMeasureBtn = overlay.querySelector('#_rbo-safe-measure');
    async function applySafeHint() {
      await _fetchSafeHint();
      safeJobsEl.placeholder  = safeHint.jobs;
      safeCoresEl.placeholder = safeHint.cores;
      safeJobsEl.max = safeCoresEl.max = safeHint.cpus;
      overlay.querySelector('#_rbo-safe-hint').textContent = _safeHintText();
      safeMeasureBtn.style.display = safeHint.readOff ? '' : 'none';
      updateCmd();
    }
    safeMeasureBtn.addEventListener('click', async () => {
      if (await askHostRead('read_host_hardware', t('rebuild.safeAskRead'))) await applySafeHint();
    });
    for (const el of [safeJobsEl, safeCoresEl]) {
      el.addEventListener('input', updateCmd);
      // Show the value that will really be used once the field is left.
      el.addEventListener('change', () => {
        const v = safeValue(el);
        el.value = v === null ? '' : String(v);
        updateCmd();
      });
    }
    termToggle.addEventListener('change', () => {
      termOptsEl.style.display = termToggle.checked ? 'flex' : 'none';
      if (!termToggle.checked) { shutdownCb.checked = false; pushShutCb.checked = false; }
    });
    shutdownCb.addEventListener('change',  () => { if (shutdownCb.checked)  pushShutCb.checked = false; });
    pushShutCb.addEventListener('change',  () => { if (pushShutCb.checked)  shutdownCb.checked  = false; });

    overlay.querySelector('#_rbo-copy').addEventListener('click', () => {
      navigator.clipboard.writeText(cmdEl.textContent).then(
        () => showToast(t('rebuild.cmdCopied'), 'success'),
        () => showToast(t('toast.error'), 'error'),
      );
    });

    okBtn.addEventListener('click', () => {
      if (noInputPicked()) return;
      const updateFlake     = !!flakeToggle.checked;
      const updateInputs    = updateFlake ? pickedInputs() : [];
      const safeMode        = !!safeToggle.checked;
      const verbose         = !!verboseToggle.checked;
      const useTerminal     = !!termToggle.checked;
      const shutdownAfter   = !!shutdownCb.checked;
      const pushShutdownAfter = !!pushShutCb.checked;
      csrfFetch('/api/app/settings', {
        method:  'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body:    JSON.stringify({ rebuild_safe: safeMode,
                                  // Not seen, not chosen: the stored value stays.
                                  ...(moreSeen ? { rebuild_verbose: verbose } : {}),
                                  rebuild_safe_jobs:  safeValue(safeJobsEl),
                                  rebuild_safe_cores: safeValue(safeCoresEl) }),
      }).catch(() => {});
      updateCmd();
      overlay.remove();
      resolve({ mode: selectedMode, updateFlake, updateInputs, safeMode, safeJobs, safeCores, verbose, useTerminal,
                shutdownAfter, pushShutdownAfter });
    });
    overlay.querySelector('#_rbo-cancel').addEventListener('click', () => {
      overlay.remove();
      resolve(null);
    });
  });
}

/**
 * Forecast before the start: what will be compiled on this machine.
 *
 * Runs after writing and the Validator, so it looks at the written state.
 * Packages without a binary-cache copy are built from source – bambu-studio
 * has an unfree part, Hydra never builds it, and compiling it on every
 * nixpkgs update ran the machine out of memory (Martin, 2026-11-07). The
 * rebuild itself cannot be stopped once it runs under sudo, so the question
 * has to come before.
 *
 * Returns null when cancelled, otherwise { safeMode, fetchMib } – fetchMib is
 * handed to /start so the dry build does not run a second time (null when no
 * forecast is available).
 */
async function _rebuildPrecheck(hostname, opts) {
  const overlay = document.createElement('div');
  overlay.className = 'overlay';
  overlay.innerHTML = `
    <div class="dialog-box" style="min-width:360px">
      <p id="_rpc-status" style="margin:6px 0 14px"></p>
      <div class="dialog-actions">
        <button id="_rpc-skip" class="btn-secondary">${escHtml(t('rebuild.precheck.skip'))}</button>
      </div>
    </div>`;
  document.body.appendChild(overlay);
  const statusEl = overlay.querySelector('#_rpc-status');
  const started  = Date.now();
  const tick = () => {
    statusEl.textContent = t('rebuild.precheck.running', Math.round((Date.now() - started) / 1000));
  };
  tick();
  const timer = setInterval(tick, 1000);

  // Skip and closing the page stop the forecast on the server (Martin,
  // 2026-11-29): it used to run on unseen, hold the reservation, and the
  // rebuild started right after was refused as "already running".
  // keepalive lets the request out while the page is going away.
  const cancelOnServer = () => csrfFetch('/api/rebuild/precheck/cancel',
    { method: 'POST', keepalive: true }).catch(() => null);
  window.addEventListener('pagehide', cancelOnServer);

  let skipped = false;
  const skipPromise = new Promise(res => {
    overlay.querySelector('#_rpc-skip').addEventListener('click', async (e) => {
      e.currentTarget.disabled = true;
      skipped = true;
      await cancelOnServer();
      res(null);
    });
  });
  const fetchPromise = csrfFetch('/api/rebuild/precheck', {
    method:  'POST',
    headers: { 'Content-Type': 'application/json' },
    body:    JSON.stringify({ hostname, update_flake: !!opts.updateFlake,
                              update_inputs: opts.updateInputs || [] }),
  }).then(r => r.json()).catch(() => null);

  const data = await Promise.race([fetchPromise, skipPromise]);
  window.removeEventListener('pagehide', cancelOnServer);
  clearInterval(timer);
  overlay.remove();

  const plain = { safeMode: !!opts.safeMode, fetchMib: null };
  if (skipped || !data || data.skipped || !data.ok) return plain;
  const fetchMib = typeof data.fetch_mib === 'number' ? data.fetch_mib : null;
  const heavy = Array.isArray(data.heavy) ? data.heavy : [];
  if (!heavy.length) return { safeMode: !!opts.safeMode, fetchMib };

  return new Promise(resolve => {
    const dlg = document.createElement('div');
    dlg.className = 'overlay';
    const list = heavy.map(h => `<li><code>${escHtml(h.name)}</code> ${escHtml(h.version || '')}</li>`).join('');
    dlg.innerHTML = `
      <div class="dialog-box" style="min-width:380px;max-width:560px">
        <h2 class="dialog-title">${escHtml(t('rebuild.precheck.heavyTitle'))}</h2>
        <p style="margin:8px 0 6px">${escHtml(t('rebuild.precheck.heavyBody'))}</p>
        <ul style="margin:0 0 10px 18px;max-height:180px;overflow-y:auto">${list}</ul>
        <p class="hint" style="margin:0 0 14px">${escHtml(opts.safeMode
            ? t('rebuild.precheck.heavySafeOn', opts.safeJobs ?? '?', opts.safeCores ?? '?')
            : t('rebuild.precheck.heavyHint'))}</p>
        <div class="dialog-actions">
          ${opts.safeMode ? '' : `<button id="_rpc-safe" class="btn-primary">${escHtml(t('rebuild.precheck.btnSafe'))}</button>`}
          <button id="_rpc-go" class="${opts.safeMode ? 'btn-primary' : 'btn-secondary'}">${escHtml(t(opts.safeMode
              ? 'rebuild.precheck.btnContinue' : 'rebuild.precheck.btnAnyway'))}</button>
          <button id="_rpc-cancel" class="btn-secondary">${escHtml(t('unsaved.cancel'))}</button>
        </div>
      </div>`;
    document.body.appendChild(dlg);
    setPageWaiting('question');             // NiCo Tray: yellow/red
    const done = val => { setPageWaiting(''); dlg.remove(); resolve(val); };
    dlg.querySelector('#_rpc-safe')?.addEventListener('click', () => done({ safeMode: true, fetchMib }));
    dlg.querySelector('#_rpc-go').addEventListener('click', () => done({ safeMode: !!opts.safeMode, fetchMib }));
    dlg.querySelector('#_rpc-cancel').addEventListener('click', () => done(null));
  });
}

/**
 * Visible from the moment of the click until the forecast dialog takes over.
 * Saving, writing and the Validator can take a while and used to show nothing,
 * which read as "the click did not work". Names the current step, so a slow one
 * can be told apart. Dialogs opened in between are appended later and sit on top.
 */
function _rebuildPreparing() {
  const overlay = document.createElement('div');
  overlay.className = 'overlay';
  overlay.id = 'rebuild-preparing';
  overlay.innerHTML = `
    <div class="dialog-box" style="min-width:360px">
      <p id="_rpr-status" style="margin:6px 0"></p>
    </div>`;
  document.body.appendChild(overlay);
  const statusEl = overlay.querySelector('#_rpr-status');
  let key = 'rebuild.preparing.check';
  let started = Date.now();
  const tick = () => {
    statusEl.textContent = t(key, Math.round((Date.now() - started) / 1000));
  };
  tick();
  const timer = setInterval(tick, 1000);
  return {
    step(next) { key = next; started = Date.now(); tick(); overlay.classList.remove('hidden'); },
    hide() { overlay.classList.add('hidden'); },
    close() { clearInterval(timer); overlay.remove(); },
  };
}

// True from the click until the monitor is open or the run was abandoned. The
// server only refuses a second rebuild at /start, which is far too late: two
// runs would save and write the same files side by side until then.
let _rebuildFlowActive = false;

async function openRebuild(mode = 'switch') {
  // Synchronous: the preparing window must appear in the click's own step.
  if (!_ownConfig) { nicoAlert(t('errors.ERR_NOT_OWN_CONFIG')); return; }
  if (_rebuildFlowActive) {
    showToast(t('rebuild.preparing.busy'), 'error');
    return;
  }
  _rebuildFlowActive = true;
  const preparing = _rebuildPreparing();
  try {
    await _rebuildFlow(mode, preparing);
  } finally {
    preparing.close();
    _rebuildFlowActive = false;
  }
}

async function _rebuildFlow(mode, preparing) {
  // A rebuild that already runs (another tab, an earlier start) is shown right
  // away instead of after all the steps below.
  const current = await fetch('/api/rebuild/status').then(r => r.json()).catch(() => null);
  if (current?.job?.running && current.job.mode === 'dryrun') {
    showToast(tErr('ERR_BUSY_DRYRUN'), 'error');
    return;
  }
  if (current?.job?.running) {
    showToast(t('rebuild.alreadyRunning'), 'error');
    preparing.close();
    attachRebuildMonitor();
    return;
  }

  // Foreign-file guard: pending foreign files need a decision before the
  // rebuild stages/commits anything
  if (!await checkForeignFilesBeforeCommit()) return;

  // Flake mode: pick host first
  const hostInfo = await _fetchFlakeHosts();
  let hostname = null;
  if (hostInfo.flake_mode) {
    if (!hostInfo.hosts.length) {
      showToast(t('flake.noHosts'), 'error');
      return;
    }
    if (hostInfo.hosts.length === 1) {
      hostname = typeof hostInfo.hosts[0] === 'object' ? hostInfo.hosts[0].name : hostInfo.hosts[0];
    } else {
      let defaultHost = null;
      try {
        const dh = await csrfFetch('/api/rebuild/default-host').then(r => r.json());
        defaultHost = dh.default_host || null;
      } catch { /* kein Default */ }
      preparing.hide();
      hostname = await _showHostPicker(hostInfo.hosts, {
        allowAll: false,
        title: t('rebuild.title'),
        defaultHost,
      });
      if (hostname === null) return;  // cancelled
    }
    // Gewählten Host als neuen Default speichern
    csrfFetch('/api/app/settings', {
      method:  'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify({ default_host: hostname }),
    }).catch(() => {});
  }

  preparing.hide();
  const opts = await _showRebuildOptions(hostInfo, { hostname, mode });
  if (opts === null) return;  // abgebrochen
  // Ab hier gilt der im Dialog gewählte Modus, nicht der an openRebuild
  // übergebene: `test` baut und aktiviert, lässt den Bootloader aber in
  // Ruhe, `boot` wirkt erst beim nächsten Start.
  const effMode = opts.mode || mode;

  // Flake-Formular speichern falls dirty, dann alle Änderungen schreiben
  preparing.step('rebuild.preparing.save');
  // Whatever is open must be on disk first – a refused save stops here
  // (Codex re-check 2026-11-20: an HM save could fail unnoticed).
  if (!await Sidebar.saveActive({ toast: false })) return;
  if (!await Sidebar.flakeSave()) return;
  if (!await _autoSave()) return;
  if (!await _writeNix()) return;

  // Validator auf dem geschriebenen Stand – rote Funde halten hier auf
  preparing.step('rebuild.preparing.validate');
  if (!await _validationGate(hostname ? [hostname] : [], effMode)) return;

  // Vorschau: was wird kompiliert? Kann den Schonmodus einschalten.
  preparing.close();
  const pre = await _rebuildPrecheck(hostname, opts);
  if (pre === null) return;  // abgebrochen
  opts.safeMode = pre.safeMode;

  // Terminal-Modus: Befehl in externem Terminal ausführen
  if (opts.useTerminal) {
    const res = await csrfFetch('/api/rebuild/open-terminal', {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify({ hostname, mode: effMode, update_flake: opts.updateFlake, update_inputs: opts.updateInputs || [], safe_mode: opts.safeMode, safe_jobs: opts.safeJobs, safe_cores: opts.safeCores, shutdown_after: opts.shutdownAfter, push_shutdown_after: opts.pushShutdownAfter }),
    }).catch(() => null);
    if (!res || !res.ok) {
      const err = res ? (await res.json().catch(() => ({}))).error : null;
      showToast(err === 'ERR_NO_TERMINAL' ? t('rebuild.terminalError')
                                       : (err && tErr(err)) || t('toast.error'), 'error');
    } else {
      showToast(t('rebuild.terminalLaunched'), 'success');
    }
    return;
  }

  // Sudo-Passwort VOR dem Overlay abfragen (damit das Dialog nicht dahinter liegt)
  const sudoNonce = await acquireSudoNonce();
  if (sudoNonce === null) return;  // abgebrochen

  const startRes = await csrfFetch('/api/rebuild/start', {
    method:  'POST',
    headers: { 'Content-Type': 'application/json' },
    body:    JSON.stringify({
      mode: effMode,
      hostname,
      sudo_nonce:   sudoNonce,
      update_flake: !!opts.updateFlake,
      update_inputs: opts.updateInputs || [],
      safe_mode:    !!opts.safeMode,
      safe_jobs:    opts.safeJobs,
      safe_cores:   opts.safeCores,
      verbose:      !!opts.verbose,
      ...(pre.fetchMib !== null ? { prefetch_mib: pre.fetchMib } : {}),
    }),
  }).catch(() => null);
  const startData = startRes ? await startRes.json().catch(() => null) : null;
  if (!startData?.success) {
    // A rebuild is already running (e.g. started in another tab) – show it
    // instead of starting a second one; anything else running says what.
    if (handleBusy(startData?.error)) return;
    showToast(tErr(startData?.error) || t('toast.error'), 'error');
    return;
  }

  attachRebuildMonitor();
}

/**
 * Opens the rebuild monitor and attaches to the current job's event stream.
 * Attaching never starts a rebuild, so this is also the path used after a tab
 * switch, a reload or a browser restart.
 */

/**
 * What git can actually do for this config right now.
 *
 * Three states, because they need different offers: no repository (nothing to
 * commit into), a local repository without remote (commit yes, push no), and a
 * repository with remote (both). Asked fresh each time – the user may have run
 * "Git initialisieren" or added a remote while the page was open.
 */
async function _gitCapabilities() {
  try {
    const res  = await csrfFetch('/api/git/remote-status');
    const data = await res.json();
    return { canCommit: !!data.has_git, canPush: !!(data.has_git && data.has_remote) };
  } catch (e) {
    // Unknown state: offer nothing rather than a button that fails.
    return { canCommit: false, canPush: false };
  }
}

// ── Load bars of the rebuild monitor (Martin, 2026-12-29) ───────────────────
// CPU, memory and swap of this machine next to the phases, like an
// equalizer: the bar shows the value now, a line holds the highest value of
// this rebuild. At the end the bars drop to zero and the lines stay, with
// "max. N %" below. Nothing is stored; a reload starts the lines anew.
// Behind the release read_host_hardware; without it only a button that asks.
const _rebuildLoad = (() => {
  const KINDS = ['cpu', 'ram', 'swap'];
  let timer = null, running = false, peaks = {}, zram = false;
  // CPU at 100 % is normal while building, so only memory turns yellow/red.
  const level = (kind, v) => (kind === 'cpu' || v == null) ? ''
                             : v >= 95 ? 'crit' : v >= 80 ? 'warn' : '';
  const col = k => document.querySelector(`#rebuild-load .rload-col[data-kind="${k}"]`);
  const show = bars => {
    document.getElementById('rebuild-load-bars')?.classList.toggle('hidden', !bars);
    document.getElementById('rebuild-load-ask')?.classList.toggle('hidden', bars);
  };
  function render(vals, done) {
    for (const k of KINDS) {
      const c = col(k);
      if (!c) continue;
      const v = done ? null : vals?.[k];
      const p = peaks[k];
      const fill = c.querySelector('.rload-fill');
      const peak = c.querySelector('.rload-peak');
      fill.style.height = `${v ?? 0}%`;
      fill.dataset.level = level(k, v);
      peak.classList.toggle('hidden', p == null);
      peak.style.bottom = `calc(${p ?? 0}% - 1px)`;
      peak.dataset.level = level(k, p);
      c.querySelector('.rload-val').textContent = done
        ? (p == null ? '–' : t('rebuild.loadMax', p))
        : (v == null ? '–' : t('rebuild.loadPct', v));
    }
    const sw = col('swap')?.querySelector('.rload-label');
    if (sw) sw.textContent = t(zram ? 'rebuild.loadZram' : 'rebuild.loadSwap');
  }
  const stopTimer = () => { if (timer) { clearInterval(timer); timer = null; } };
  async function tick() {
    const r = await csrfFetch('/api/rebuild/load').catch(() => null);
    if (!running || !r) return;
    if (r.status === 403) { stopTimer(); show(false); return; }
    const d = await r.json().catch(() => null);
    if (!running || !d) return;
    show(true);
    zram = !!d.zram;
    for (const k of KINDS)
      if (Number.isInteger(d[k])) peaks[k] = Math.max(peaks[k] ?? 0, d[k]);
    render(d, false);
  }
  function poll() {
    stopTimer();
    tick();
    // The CPU share needs two readings: the second follows soon.
    setTimeout(() => { if (running) tick(); }, 600);
    timer = setInterval(tick, 2000);
  }
  document.getElementById('rebuild-load-ask')?.addEventListener('click', async () => {
    if (!await askHostRead('read_host_hardware', t('rebuild.loadAskRead'))) return;
    show(true);
    if (running) poll(); else render(null, true);
  });
  return {
    start() { running = true; peaks = {}; zram = false; render(null, false); poll(); },
    finish() { running = false; stopTimer(); render(null, true); },
  };
})();

function attachRebuildMonitor(fromIndex = 0) {
  const overlay      = document.getElementById('rebuild-overlay');
  const logEl        = document.getElementById('rebuild-log');
  const logWinEl     = document.getElementById('rebuild-log-window');
  const outcomeEl    = document.getElementById('rebuild-outcome');
  const monitorEl    = document.getElementById('rebuild-monitor');
  const resultEl     = document.getElementById('rebuild-result');
  const closeBtn     = document.getElementById('rebuild-close-btn');
  const logBtn       = document.getElementById('rebuild-log-btn');
  const pushBtn      = document.getElementById('rebuild-push-btn');
  const pushInfoEl   = document.getElementById('rebuild-push-info');
  const counterEl    = document.getElementById('rph-build-counter');
  const buildPkgEl   = document.getElementById('rph-build-pkg');
  const fetchDoneEl  = document.getElementById('rph-fetch-done');
  const fetchRemainEl= document.getElementById('rph-fetch-remain');
  const fetchCopyEl  = document.getElementById('rph-fetch-copy');
  const verboseEl    = document.getElementById('rebuild-verbose-toggle');
  const summaryEl    = document.getElementById('rebuild-summary-toggle');
  _summaryPending = false;

  // Detail messages of nix. The same remembered choice as in the options
  // dialog; here it also reaches the running job, so the lines start or
  // stop at once. What was dropped before does not come back.
  // `onchange`, not addEventListener: the monitor is attached again after a
  // reload or tab switch and must not stack handlers.
  csrfFetch('/api/app/settings').then(r => r.json())
    .then(a => { verboseEl.checked = !!a.rebuild_verbose;
                 summaryEl.checked = a.rebuild_summary !== false; })
    .catch(() => {});
  // The window "what changed" after closing (Martin, 2026-12-06): same
  // setting as in that window and in the admin area.
  summaryEl.onchange = () => {
    const on = summaryEl.checked;
    csrfFetch('/api/app/settings', {
      method:  'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify({ rebuild_summary: on }),
    }).catch(() => { summaryEl.checked = !on; showToast(t('toast.error'), 'error'); });
  };
  // Shut down after the rebuild (N5b): only while a rebuild or generation
  // switch runs; the state comes from the job (NiCo Tray may set it too).
  const poweroffRow = document.getElementById('rebuild-poweroff-row');
  const poweroffEl  = document.getElementById('rebuild-poweroff-toggle');
  poweroffRow.classList.add('hidden');
  poweroffEl.checked = false;
  poweroffEl.onchange = () => {
    const on = poweroffEl.checked;
    csrfFetch('/api/rebuild/poweroff-after', {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify({ on }),
    }).then(r => { if (!r.ok) throw new Error(); })
      .catch(() => { poweroffEl.checked = !on; showToast(t('toast.error'), 'error'); });
  };
  verboseEl.onchange = () => {
    const on = verboseEl.checked;
    csrfFetch('/api/rebuild/verbose', {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify({ on }),
    }).then(r => { if (!r.ok) throw new Error(); })
      .catch(() => { verboseEl.checked = !on; showToast(t('toast.error'), 'error'); });
  };

  // Batched log rendering – prevents per-line reflow in Firefox
  const MAX_LOG_LINES = 500;
  let _logBuffer = [];
  let _logRafId  = null;

  function _resetMonitor() {
    if (_logRafId) { cancelAnimationFrame(_logRafId); _logRafId = null; }
    _logBuffer = [];
    logEl.innerHTML        = '';
    // Part of the monitor state like log and result line – without this the
    // previous run's failed-unit report hangs below the fresh log and only
    // vanishes when the new run reports done.
    document.getElementById('rebuild-failed-units')?.remove();
    document.getElementById('rebuild-error-lines')?.remove();
    document.getElementById('rebuild-explain')?.remove();
    document.getElementById('rebuild-unrestarted-units')?.remove();
    document.getElementById('rebuild-poweroff-note')?.remove();
    resultEl.className     = 'rebuild-result hidden';
    resultEl.textContent   = '';
    outcomeEl.classList.add('hidden');
    counterEl.textContent  = '';
    buildPkgEl.textContent = '';
    fetchDoneEl.textContent   = '';
    fetchRemainEl.textContent = '';
    fetchCopyEl.textContent   = '';
    document.querySelectorAll('.rebuild-phase-col').forEach(el => el.classList.remove('active'));
    closeBtn.disabled = true;
    logBtn.classList.add('hidden');
    pushBtn.classList.add('hidden');
    pushBtn.disabled = false;
    pushInfoEl.classList.add('hidden');
    pushInfoEl.textContent = '';
    // After an update the close button reads "Later" next to "Restart".
    document.getElementById('rebuild-restart-btn')?.classList.add('hidden');
    closeBtn.textContent = t('rebuild.close');
    closeBtn.className   = 'btn-green';
  }

  // Reset state
  _resetMonitor();
  overlay.classList.remove('hidden');
  _rebuildLoad.start();

  // The same monitor runs the NiCo update; its title names that function
  // (Martin, 2026-12-15: "NixOS-Rebuild" above an update misleads). The
  // hint about restarting the machine does not apply there – the end of
  // the update says NiCo itself needs a restart. Set from the job's mode,
  // so a monitor reopened after a reload shows the right title too.
  // Swapping data-i18n keeps a language switch right.
  const _setMonitorKind = selfupdate => {
    const logo = overlay.querySelector('.modal-logo');
    const key  = selfupdate ? 'header.helpUpdate' : 'rebuild.title';
    if (logo) { logo.dataset.i18n = key; logo.textContent = t(key); }
    overlay.querySelector('[data-i18n="rebuild.restartHint"]')
      ?.classList.toggle('hidden', selfupdate);
    // Nothing of the rebuild's own parts applies to the update (Martin,
    // 2026-12-19): the detail filter only works on a rebuild's output, no
    // summary follows, and `nix profile upgrade` reports no phases - the
    // bar stayed empty.
    for (const id of ['rebuild-verbose-toggle', 'rebuild-summary-toggle'])
      document.getElementById(id)?.closest('.toggle-row')?.classList.toggle('hidden', selfupdate);
    document.getElementById('rebuild-monitor')?.classList.toggle('hidden', selfupdate);
  };
  _setMonitorKind(false);

  // Spinner with the elapsed time as the line after the output. It counts
  // from the job's start on the server (same machine, same clock), so a
  // monitor reopened after a reload shows the real duration. Until the
  // status answers it counts from now; a job already finished hides it.
  const spinEl = document.getElementById('rebuild-spinner');
  _rebuildSpinner?.stop();
  _rebuildSpinner = startElapsedSpinner(spinEl);
  spinEl.classList.remove('hidden');
  const spinner = _rebuildSpinner;
  fetch('/api/rebuild/status').then(r => r.json()).then(d => {
    if (spinner !== _rebuildSpinner) return;  // a newer monitor took over
    _setMonitorKind(d.job?.mode === 'selfupdate');
    if (d.job && d.job.running && d.job.started) spinner.setStart(d.job.started * 1000);
    if (d.job && d.job.running && d.job.can_poweroff) {
      poweroffRow.classList.remove('hidden');
      poweroffEl.checked = !!d.job.poweroff_after;
    }
    else if (d.job && !d.job.running) _stopSpinner();
  }).catch(() => {});

  // Close any previous stream
  if (_rebuildES) { _rebuildES.close(); _rebuildES = null; }

  const url = `/api/rebuild/stream?token=${encodeURIComponent(CSRF_TOKEN)}&from=${fromIndex}`;
  const es  = new EventSource(url);
  _rebuildES = es;

  let isRunning         = true;
  let firstErrorLine    = '';
  let hasGlobalProgress = false;
  let maxBuildTotal     = 0;
  let maxDlExpected     = 0;
  let maxCopiedTotal    = 0;
  let maxCopiedExpected = 0;
  let prefetchTotalBytes = 0;
  // The planned size is announced before the first transfer: shown at once,
  // with the last counts, and a note while it is still being determined.
  let sizePending        = false;
  let lastDl             = [0, 0, 0, 0, 0, ''];

  function _flushLog() {
    _logRafId = null;
    if (!_logBuffer.length) return;
    const frag = document.createDocumentFragment();
    for (const { text, cls } of _logBuffer) {
      const span = document.createElement('span');
      if (cls) span.className = cls;
      span.textContent = text;
      frag.appendChild(span);
    }
    _logBuffer = [];
    logEl.appendChild(frag);
    // Trim oldest lines to keep DOM lean
    while (logEl.childElementCount > MAX_LOG_LINES) {
      logEl.removeChild(logEl.firstChild);
    }
    logWinEl.scrollTop = logWinEl.scrollHeight;
  }

  /**
   * Bring the outcome into view inside the log window.
   *
   * Short outcome: scroll to the end, the last output lines stay above it.
   * Long one (many error lines or journals): its first line goes to the top
   * edge, so the headline is what is seen, not the tail of a list.
   * In a frame of its own – the boxes are added after the result, and an
   * output flush still pending must run first or it scrolls to the end again.
   */
  function _revealOutcome() {
    requestAnimationFrame(() => {
      const top = outcomeEl.getBoundingClientRect().top
                - logWinEl.getBoundingClientRect().top + logWinEl.scrollTop;
      const end = logWinEl.scrollHeight - logWinEl.clientHeight;
      logWinEl.scrollTop = Math.max(0, Math.min(top, end));
    });
  }

  function _appendLog(line) {
    _logBuffer.push({ text: line + '\n', cls: _logLineClass(line) });
    if (!_logRafId) _logRafId = requestAnimationFrame(_flushLog);
  }

  function _stopSpinner() {
    _rebuildSpinner?.stop();
    _rebuildSpinner = null;
    document.getElementById('rebuild-spinner')?.classList.add('hidden');
  }

  function _phaseCol(phase) {
    return document.getElementById('rph-' + phase);
  }

  function _setPhaseActive(phase, active, pkg) {
    const col = _phaseCol(phase);
    if (!col) return;
    if (active) col.classList.add('active');
    else        col.classList.remove('active');
  }

  function _fmtBytes(b) {
    if (b < 1024)       return b + ' B';
    if (b < 1048576)    return (b / 1024).toFixed(1) + ' KB';
    if (b < 1073741824) return (b / 1048576).toFixed(1) + ' MB';
    return (b / 1073741824).toFixed(2) + ' GB';
  }

  function _setBuildProgress(done, total, pkg) {
    const stableTotal = Math.max(maxBuildTotal, total || 0);
    maxBuildTotal = stableTotal;
    counterEl.textContent  = stableTotal > 0
      ? t('rebuild.progBuilt', done || 0, stableTotal) : '';
    buildPkgEl.textContent = pkg || '';
  }

  function _setDlProgress(done, expected, copiedDone = 0, copiedTotal = 0, copiedExpected = 0, copiedLabel = '') {
    lastDl = [done, expected, copiedDone, copiedTotal, copiedExpected, copiedLabel];
    maxDlExpected = Math.max(maxDlExpected, expected || 0);
    maxCopiedTotal = Math.max(maxCopiedTotal, copiedTotal || 0);
    maxCopiedExpected = Math.max(maxCopiedExpected, copiedExpected || 0);

    const stableExpected = prefetchTotalBytes > 0
      ? Math.max(maxDlExpected, prefetchTotalBytes)
      : maxDlExpected;
    const stableCopiedTotal = maxCopiedTotal;
    const stableCopiedExpected = maxCopiedExpected;
    const remain = Math.max(0, stableExpected - (done || 0));
    const copiedRemain = Math.max(0, stableCopiedTotal - (copiedDone || 0));

    fetchDoneEl.textContent   = stableExpected > 0
      ? t('rebuild.progLoaded', _fmtBytes(done || 0)) : '';
    fetchRemainEl.textContent = stableExpected > 0
      ? t('rebuild.progRemain', _fmtBytes(remain))
      : (sizePending ? t('rebuild.dlSizePending') : '');
    if (stableCopiedTotal > 0) {
      let copiedText = t('rebuild.progCopyRemain', copiedRemain, stableCopiedTotal);
      if (stableCopiedExpected > 0) copiedText += ` (${_fmtBytes(Math.max(0, stableCopiedExpected - (done || 0)))})`;
      fetchCopyEl.textContent = copiedText;
    } else {
      fetchCopyEl.textContent = '';
    }
  }

  /**
   * Which systemd units are in a failed state after the build.
   *
   * nixos-rebuild answers with an exit code; the reason sits somewhere in a
   * log that has long scrolled past. A btrfs unit out of an imported
   * Nix-Brick brought a rebuild down on 2026-10-30 and the one line that
   * explained it had to be found with systemctl by hand (Martins VM-Test).
   * Shown after a successful build as well – a unit failing quietly there is
   * the one nobody looks for.
   */
  function _showFailedUnits(units) {
    document.getElementById('rebuild-failed-units')?.remove();
    if (!Array.isArray(units) || !units.length) return;

    const box = document.createElement('div');
    box.id = 'rebuild-failed-units';
    box.className = 'rebuild-failed-units';
    const rows = units.map(u => {
      const desc = u.description ? ` – ${escHtml(u.description)}` : '';
      const log  = (u.journal || '').trim();
      const logHtml = log
        ? `<pre style="margin:4px 0 0 14px;white-space:pre-wrap;overflow-wrap:anywhere;font-size:0.85em;opacity:0.85">${escHtml(log)}</pre>`
        : '';
      return `<div style="margin:8px 0">
                <div style="overflow-wrap:anywhere"><strong>${escHtml(u.unit)}</strong>${desc}</div>
                ${logHtml}
              </div>`;
    }).join('');
    box.innerHTML = `<div style="color:var(--red);font-weight:600">${escHtml(
                       t('rebuild.failedUnits', String(units.length)))}</div>
                     ${rows}
                     <div style="margin-top:6px;opacity:0.8">${escHtml(t('rebuild.failedUnitsHint'))}</div>`;
    resultEl.insertAdjacentElement('afterend', box);
  }

  /**
   * The lines that say why the build stopped.
   *
   * nix answers a failed build with `Cannot build … 1 dependency failed`,
   * which names nothing, and the line that does name something is builder
   * output – never forwarded before 0.15.0, and gone from the saved log
   * because the 5 MB cap keeps the tail. On 2026-11-01 that left a failing
   * `python3.13-fpdf2` test suite looking like a corrupted flake.nix for
   * days. The server collects these apart from the log, so the cap cannot
   * reach them.
   *
   * Only on failure: the collection keeps warnings too, and a flake rebuild
   * out of a dirty git tree warns every single time.
   */
  function _showErrorLines(lines, dropped, success) {
    document.getElementById('rebuild-error-lines')?.remove();
    if (success || !Array.isArray(lines) || !lines.length) return;

    const box = document.createElement('div');
    box.id = 'rebuild-error-lines';
    box.className = 'rebuild-failed-units';
    const more = dropped
      ? `<div style="margin-top:6px;opacity:0.8">${escHtml(t('rebuild.errorLinesDropped', String(dropped)))}</div>`
      : '';
    box.innerHTML = `<div style="color:var(--red);font-weight:600">${escHtml(
                       t('rebuild.errorLines', String(lines.length)))}</div>
                     <pre style="margin:4px 0 0 0;white-space:pre-wrap;overflow-wrap:anywhere;font-size:0.85em">${
                       escHtml(lines.join('\n'))}</pre>
                     ${more}
                     <div style="margin-top:6px;opacity:0.8">${escHtml(t('rebuild.errorLinesHint'))}</div>`;
    resultEl.insertAdjacentElement('afterend', box);
  }

  /**
   * Built and switched, but some units did not restart.
   *
   * switch-to-configuration answers that with status 4 and nixos-rebuild with
   * a failure, although the new system is running (Martins runs of
   * 2026-11-01 and 2026-11-13: a VirtualBox address unit lost a race against
   * its own interface and was up again three seconds later). Yellow, not
   * red – and not a mere note either: the same status can mean sshd.
   */
  function _showUnrestartedUnits(units) {
    document.getElementById('rebuild-unrestarted-units')?.remove();
    const names = Array.isArray(units) ? units : [];
    const box = document.createElement('div');
    box.id = 'rebuild-unrestarted-units';
    box.className = 'rebuild-failed-units';
    const rows = names.length
      ? names.map(u => `<div style="margin:4px 0;overflow-wrap:anywhere"><strong>${escHtml(u)}</strong></div>`).join('')
      : `<div style="margin:4px 0">${escHtml(t('rebuild.unrestartedNone'))}</div>`;
    box.innerHTML = `<div style="color:var(--yellow);font-weight:600">${escHtml(
                       t('rebuild.unrestartedUnits', String(names.length)))}</div>
                     ${rows}
                     <div style="margin-top:6px;opacity:0.8">${escHtml(t('rebuild.unrestartedHint'))}</div>`;
    resultEl.insertAdjacentElement('afterend', box);
  }

  // A failed rebuild with flake update left a new, unbuilt flake.lock on
  // disk; the next checkpoint would take it along (2026-12-04). Ask whether
  // it goes back to the last checkpoint – only this file, nothing committed.
  function _showLockRestore() {
    const box = document.createElement('div');
    box.id = 'rebuild-lock-restore';
    box.className = 'rebuild-failed-units';
    box.innerHTML = `<div style="color:var(--yellow)">${escHtml(t('rebuild.lockRestore.text'))}</div>
                     <div class="confirm-buttons" style="margin-top:8px">
                       <button type="button" class="btn-secondary" data-act="keep">${escHtml(t('rebuild.lockRestore.keep'))}</button>
                       <button type="button" class="btn-yellow" data-act="restore">${escHtml(t('rebuild.lockRestore.restore'))}</button>
                     </div>`;
    box.querySelector('[data-act="keep"]').addEventListener('click', () => box.remove());
    const restoreBtn = box.querySelector('[data-act="restore"]');
    restoreBtn.addEventListener('click', async () => {
      restoreBtn.disabled = true;
      try {
        const res  = await csrfFetch('/api/rebuild/restore-lock', { method: 'POST' });
        const data = await res.json();
        if (!data.success) {
          if (handleBusy(data.error)) return;
          showToast(tErr(data.message || data.error), 'error');
          return;
        }
        box.innerHTML = `<div style="color:var(--green)">${escHtml(t('rebuild.lockRestore.done'))}</div>`;
        if (_gitSync || _gitStatusOnly) checkGitStatus();
      } catch {
        showToast(t('toast.error'), 'error');
      } finally {
        restoreBtn.disabled = false;
      }
    });
    resultEl.insertAdjacentElement('afterend', box);
  }

  // `success` is true, false or 'warning' (built and active, see above).
  function _finishMonitor(success, message) {
    isRunning = false;
    _rebuildLoad.finish();
    poweroffRow.classList.add('hidden');
    _stopSpinner();
    counterEl.textContent     = '';
    buildPkgEl.textContent    = '';
    fetchDoneEl.textContent   = '';
    fetchRemainEl.textContent = '';
    fetchCopyEl.textContent   = '';
    document.querySelectorAll('.rebuild-phase-col').forEach(el => el.classList.remove('active'));
    resultEl.className  = 'rebuild-result ' + (success === 'warning' ? 'result-warning'
                                               : success ? 'result-success' : 'result-failed');
    resultEl.innerHTML  = message;
    if (!success) appendValidationHint(resultEl);
    closeBtn.disabled    = false;
    outcomeEl.classList.remove('hidden');
    _revealOutcome();
  }

  es.onmessage = (event) => {
    let msg;
    try { msg = JSON.parse(event.data); } catch { return; }

    if (msg.type === 'output') {
      const line = msg.line;
      if (!firstErrorLine && _logLineClass(line) === 'log-error') firstErrorLine = line.trim();
      _appendLog(line);

    } else if (msg.type === 'phase') {
      _setPhaseActive(msg.phase, msg.active, msg.pkg || '');

    } else if (msg.type === 'progress') {
      if (hasGlobalProgress) return;
      _setBuildProgress(msg.done, msg.total, msg.pkg || '');

    } else if (msg.type === 'dl_progress') {
      if (hasGlobalProgress) return;
      _setDlProgress(msg.done, msg.expected, msg.copied_done || 0, msg.copied_total || 0);

    } else if (msg.type === 'prefetch_pending') {
      sizePending = true;
      _setDlProgress(...lastDl);

    } else if (msg.type === 'prefetch_total') {
      prefetchTotalBytes = (msg.mib || 0) * 1024 * 1024;
      sizePending = false;
      _setDlProgress(...lastDl);

    } else if (msg.type === 'global_progress') {
      hasGlobalProgress = true;
      _setBuildProgress(msg.built_done || 0, msg.built_total || 0, buildPkgEl.textContent || '');
      _setDlProgress(
        msg.dl_done || 0,
        msg.dl_expected || 0,
        msg.copied_done || 0,
        msg.copied_total || 0,
        msg.copied_expected || 0,
        msg.copied_label || '',
      );

    } else if (msg.type === 'done') {
      _flushLog();
      const activatedWarn = !msg.success && !!msg.activated_with_warnings;
      // A system state switched in the time machine (System side) is no
      // build: its own success line, and no checkpoint offer below – the
      // config files did not change.
      const isGeneration = msg.kind === 'generation';
      // An update of NiCo itself: no build of the config either.
      const isSelfupdate = msg.kind === 'selfupdate';
      // Set here as well, not only from /api/rebuild/status: a quick update
      // finished before that answer arrived, and the rebuild's switches and
      // phase bar were still showing (browser test test_restart_ui, 2026-12-19).
      if (isSelfupdate) _setMonitorKind(true);
      // Old -> new version, or "already up to date" (Martin, 2026-12-19).
      const upToDate = msg.success && isSelfupdate && msg.same === true;
      const label = upToDate
        ? niIcon('check-circle') + ' ' + escHtml(t('selfupdate.upToDate', msg.new_version || ''))
        : msg.success && isSelfupdate
        ? niIcon('check-circle') + ' ' + escHtml(t('selfupdate.done'))
          + (msg.old_version && msg.new_version
             ? '<br>' + escHtml(t('selfupdate.versions', msg.old_version, msg.new_version)) : '')
        : msg.success && isGeneration
        ? niIcon('check-circle') + ' ' + escHtml(t(msg.mode === 'boot' ? 'generations.doneBoot'
                                                                      : 'generations.doneSwitch', msg.number))
        : msg.success
        ? niIcon('check-circle') + ' ' + t('rebuild.success')
        : isGeneration && msg.entered && msg.failed_step === 'activate'
        // Two steps reported apart (F8): entered yes, activated no.
        ? niIcon('alert-triangle') + ' ' + escHtml(t(msg.mode === 'boot' ? 'generations.partialBoot'
                                                                         : 'generations.partialSwitch', msg.number))
        : activatedWarn
        ? niIcon('alert-triangle') + ' ' + escHtml(t('rebuild.activatedWarn'))
        : niIcon('x-circle') + ' ' + t('rebuild.failed') + (firstErrorLine ? ': ' + escHtml(firstErrorLine.substring(0, 80)) : '');
      _finishMonitor(activatedWarn ? 'warning' : msg.success, label);
      // A rebuild that built and switched: the summary window follows when
      // the monitor is closed. Not for a system state switch or an update.
      _summaryPending = (msg.success || activatedWarn) && !isGeneration && !isSelfupdate;
      // Updated NiCo: offer the restart right here (Martin, 2026-11-25).
      if (msg.success && isSelfupdate && !upToDate) {
        document.getElementById('rebuild-restart-btn')?.classList.remove('hidden');
        closeBtn.textContent = t('rebuild.later');
        closeBtn.className   = 'btn-secondary';
      }
      // The flake.lock question goes in first, so it ends up below the cause
      // (every later box inserts right after the result line, on top).
      document.getElementById('rebuild-lock-restore')?.remove();
      if (msg.lock_restorable && !isGeneration && !isSelfupdate) _showLockRestore();
      // Units first, error lines second: both insert right after the result
      // line, so the later call ends up on top – and the cause belongs above
      // the consequence.
      _showFailedUnits(msg.failed_units);
      // With named units the error lines only repeat them in red.
      const unitsNamed = activatedWarn && Array.isArray(msg.unrestarted_units)
                         && msg.unrestarted_units.length > 0;
      _showErrorLines(msg.error_lines, msg.error_lines_dropped, msg.success || unitsNamed);
      // Plain words above the raw lines: inserted last, so it ends up on top.
      document.getElementById('rebuild-explain')?.remove();
      if (!msg.success && !unitsNamed) {
        const box = nixExplainBox(msg.explain, 'rebuild-explain', closeRebuild);
        if (box) resultEl.insertAdjacentElement('afterend', box);
      }
      document.getElementById('rebuild-unrestarted-units')?.remove();
      if (activatedWarn) _showUnrestartedUnits(msg.unrestarted_units);
      // Saved while it built (decision Martin 2026-11-26): the build is the
      // state from its start, the change comes with the next rebuild.
      document.getElementById('rebuild-changed-during')?.remove();
      if (msg.changed_during) {
        const note = document.createElement('div');
        note.id = 'rebuild-changed-during';
        note.className = 'validate-hint';
        note.textContent = t('rebuild.changedDuring');
        resultEl.insertAdjacentElement('afterend', note);
      }
      if (msg.log_written) {
        logBtn.classList.remove('hidden');
        // This run's log from the archive, not "the newest" (rebuildlog.py).
        logBtn.onclick = () => showRebuildLog(msg.log_name || '');
      }
      es.close();
      _rebuildES = null;
      // The new system runs in both cases, so the config on disk is the
      // state worth a checkpoint (decided 2026-11-13).
      if ((msg.success || activatedWarn) && !isGeneration && !isSelfupdate) {
        csrfFetch('/api/config/settings').then(r => r.json()).then(async cfg => {
          // What git can do here decides what is offered: committing needs a
          // repository, pushing needs a remote on top of that. Offering
          // "Commit & Push" without either is a button that can only fail.
          const git = await _gitCapabilities();
          // Saved while it built: the files on disk are not what was built.
          // Uploading them as "rebuild succeeded" put an untested state on
          // the remote, marked as built (revision 2026-12-19, finding 08,
          // decision Martin: no automatic upload, say why). By hand it stays
          // possible, under a label that does not claim a build.
          const changedDuring = !!msg.changed_during;
          const commitLabel = changedDuring
            ? 'NiCo: rebuilt, with changes saved during the build'
            : 'NiCo: rebuild succeeded';
          const autoPush = _gitSync && cfg.push_after_rebuild && git.canPush;
          if (autoPush && changedDuring) {
            const note = document.getElementById('rebuild-changed-during');
            if (note) note.textContent += ' ' + t('rebuild.changedDuringNoPush');
          }
          if (autoPush && !changedDuring) {
            csrfFetch('/api/git/commit-push', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              // auto: an incomplete checkpoint is not uploaded by itself
              body: JSON.stringify({ label: commitLabel, auto: true }),
            }).then(r => r.json()).then(async d => {
              if (d.success) {
                pushInfoEl.textContent = t('rebuild.pushDone');
                pushInfoEl.classList.remove('hidden');
                await _finishAfterPush(d.info);
              } else if (d.error_code === 'ERR_CHECKPOINT_INCOMPLETE') {
                // Files left out for their size: the window from the header
                // names them; uploading stays possible by hand.
                pushInfoEl.textContent = tErr(d.message);
                pushInfoEl.classList.remove('hidden');
                pushBtn.classList.remove('hidden');
              } else {
                // Offer a retry: the commit exists, only the push is missing.
                _showGitPushErrorModal(d.message || t('toast.error'), d.error_code);
                pushBtn.classList.remove('hidden');
              }
            }).catch(e => {
              _showGitPushErrorModal(String(e));
              pushBtn.classList.remove('hidden');
            });
          } else if (git.canCommit) {
            // No repository at all → no button; the only sensible action is
            // "Git initialisieren" in the admin panel.
            pushBtn.textContent = git.canPush ? t('rebuild.commitPush') : t('rebuild.commitOnly');
            pushBtn.classList.remove('hidden');
          }
          // Manual button – also the retry path after a failed auto-push.
          pushBtn.onclick = async () => {
            const origText = pushBtn.textContent;
            pushBtn.disabled = true;
            pushBtn.textContent = '…';
            try {
              const res  = await csrfFetch(git.canPush ? '/api/git/commit-push' : '/api/git/commit', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ label: commitLabel }),
              });
              const data = await res.json();
              if (data.success) {
                pushBtn.classList.add('hidden');
                pushInfoEl.textContent = git.canPush ? t('rebuild.pushDone') : t('rebuild.commitDone');
                pushInfoEl.classList.remove('hidden');
                if (git.canPush) await _finishAfterPush(data.info);
              } else {
                _showGitPushErrorModal(data.message || t('toast.error'), data.error_code);
              }
            } catch (e) {
              _showGitPushErrorModal(String(e));
            } finally {
              // Never leave the button stuck on '…': a failed push must stay
              // retryable without reloading the page.
              pushBtn.disabled    = false;
              pushBtn.textContent = origText;
            }
          };
        }).catch(() => {});
      }
    } else if (msg.type === 'poweroff') {
      // Comes just before "done": shutting down asked, or why not (N5b).
      const box = document.createElement('div');
      box.id = 'rebuild-poweroff-note';
      box.className = 'rebuild-failed-units';
      box.style.color = msg.ok ? 'var(--green)' : 'var(--yellow)';
      box.textContent = t(msg.message_key, ...(msg.params || []));
      resultEl.insertAdjacentElement('afterend', box);
    } else if (msg.type === 'error') {
      // Codes (ERR_…) are translated; an exception text passes through as is.
      const errText = msg.message ? tErr(msg.message) : t('rebuild.error');
      const span = document.createElement('span');
      span.className   = 'log-error';
      span.textContent = '\n[!] ' + errText + '\n';
      logEl.appendChild(span);
      // escHtml: the text is nix output or an exception, and a config from
      // elsewhere can make nix say `throw "<img src=x onerror=…>"`.
      _finishMonitor(false, niIcon('x-circle') + ' ' + escHtml(errText));
      es.close();
      _rebuildES = null;

    } else if (msg.type === 'eof') {
      // Server has nothing left to send. Closing here is what stops the
      // browser from reconnecting in a loop.
      _flushLog();
      if (isRunning) {
        // No 'done' seen – the job is gone (e.g. NiCo was restarted mid-build)
        _finishMonitor(false, niIcon('x-circle') + ' ' + t('rebuild.connectionError'));
      }
      es.close();
      _rebuildES = null;
    }
  };

  // A dropped connection is no longer fatal: the job lives in the server, so we
  // let EventSource reconnect (it resends Last-Event-ID and resumes where it
  // stopped). Only a definitively closed stream ends the monitor.
  es.onerror = () => {
    if (es.readyState === EventSource.CLOSED) {
      if (isRunning) {
        _finishMonitor(false, niIcon('x-circle') + ' ' + t('rebuild.connectionError'));
      }
      _rebuildES = null;
    }
  };

  // Log rendering runs on requestAnimationFrame, which browsers pause in
  // background tabs. Flush what arrived meanwhile when the tab is shown again.
  if (_rebuildVisHandler) document.removeEventListener('visibilitychange', _rebuildVisHandler);
  _rebuildVisHandler = () => { if (!document.hidden) _flushLog(); };
  document.addEventListener('visibilitychange', _rebuildVisHandler);
}

/**
 * After a successful commit+push there is nothing left to decide in the
 * monitor, so it closes itself instead of making the user confirm a finished
 * job twice. The transfer window shows what went out; closing waits until it
 * has been read.
 */
async function _finishAfterPush(info) {
  const shown = await _showTransferModal('push', info);
  if (!shown) showToast(t('rebuild.pushDone'), 'success');
  closeRebuild();
}

function closeRebuild() {
  if (_rebuildES) { _rebuildES.close(); _rebuildES = null; }
  _rebuildSpinner?.stop();
  _rebuildSpinner = null;
  document.getElementById('rebuild-overlay').classList.add('hidden');
  // Tell the server the result was seen, so a reload stops reopening it
  csrfFetch('/api/rebuild/ack', { method: 'POST' }).catch(() => {});
  // A system state switched on the System side of the time machine: back to
  // its list, not to the panel (VM test 2026-11-21).
  if (typeof _returnToGenerations !== 'undefined' && _returnToGenerations) {
    _returnToGenerations = false;
    openAdmin();
    _switchAdminTab('zeitmaschine');
  }
  if (_summaryPending) {
    _summaryPending = false;
    openRebuildSummary();
  }
}

// ── Summary after the rebuild (Martin, 2026-12-06) ──────────────────────────
// Its own window after the monitor (the monitor is full enough): downloaded,
// built here, your programs from version a to b, kernel and NixOS, the rest
// folded. Once per rebuild; the setting rebuild_summary switches it off
// here, in the monitor and in the admin area.

let _summaryPending = false;
const _summaryShown = new Set();

function _fmtBytes(n) {
  if (!n) return '0 MB';
  const mb = n / (1024 * 1024);
  return mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${Math.max(1, Math.round(mb))} MB`;
}

async function openRebuildSummary() {
  let app, s;
  try {
    app = await csrfFetch('/api/app/settings').then(r => r.json());
    if (app.rebuild_summary === false) return;
    s = await csrfFetch('/api/rebuild/summary').then(r => r.json());
  } catch { return; }
  if (!s?.available || _summaryShown.has(s.job_id)) return;
  _summaryShown.add(s.job_id);

  // Columns instead of an arrow (Martin, 2026-12-06): name | before | after,
  // "–" where a package was not there – no direction to misread, also when
  // a restored older state takes a version back down.
  const cell = 'padding:2px 12px 2px 0;vertical-align:top;overflow-wrap:anywhere';
  const table = entries => `<table class="summary-table" style="border-collapse:collapse;width:100%">
    <thead><tr style="color:var(--subtext0);font-size:0.85em;text-align:left">
      <th style="${cell}">${escHtml(t('summary.colName'))}</th>
      <th style="${cell}">${escHtml(t('summary.colBefore'))}</th>
      <th style="${cell}">${escHtml(t('summary.colAfter'))}</th></tr></thead>
    <tbody>${entries.map(e => `<tr>
      <td style="${cell}"><strong>${escHtml(e.name)}</strong></td>
      <td style="${cell}">${escHtml(e.before || '–')}</td>
      <td style="${cell}">${escHtml(e.after || '–')}</td></tr>`).join('')}</tbody></table>`;
  const block = (title, entries) => entries.length
    ? `<div class="settings-rubrik" style="margin-top:12px">${escHtml(title)}</div>${table(entries)}`
    : '';

  const versionsHtml = s => {
    if (s.versions) {
      const v = s.versions;
      // Kernel and NixOS first, then your programs, the rest folded (Martin).
      let html = block(t('summary.system'), v.system);
      // A kernel cannot be swapped in a running system: after switch/test
      // the new one runs only after a restart (Martin, 2026-12-15 – the
      // unchanged `uname -r` looked like a failure). Boot mode says so for
      // the whole system already, above.
      if (s.mode !== 'boot' && v.system.some(e => e.name === 'linux' && e.after && e.before !== e.after)) {
        html += `<p class="hint" style="margin-top:4px">${escHtml(t('summary.kernelReboot'))}</p>`;
      }
      html += block(t('summary.mine'), v.mine);
      if (v.rest.length) {
        html += `<div class="settings-group collapsed" style="margin-top:12px" id="_sum-rest">
          <div class="settings-rubrik settings-group-toggle" role="button" tabindex="0">
            <span>${escHtml(t('summary.rest', String(v.rest.length)))}</span></div>
          <div class="settings-group-body">${table(v.rest)}</div></div>`;
      }
      if (!v.mine.length && !v.system.length && !v.rest.length) {
        html = `<p>${escHtml(t('summary.noVersionChange'))}</p>`;
      }
      return html;
    }
    if (!s.allowed) {
      // switch/boot: the versions follow right after the release (the
      // generation before is found afterwards); test: from the next rebuild.
      const text = s.mode === 'test' ? t('summary.needsRelease') : t('summary.needsReleaseNow');
      return `<p class="hint" style="margin-top:12px">${escHtml(text)}</p>
        ${hostReadButton('read_host_generations')}`;
    }
    return '';
  };
  const versions = versionsHtml(s);
  const dur = s.duration || 0;
  const durText = dur < 60   ? t('summary.durS', String(dur))
                : dur < 3600 ? t('summary.durMS', String(Math.floor(dur / 60)), String(dur % 60))
                : t('summary.durHM', String(Math.floor(dur / 3600)), String(Math.floor((dur % 3600) / 60)));

  const overlay = document.createElement('div');
  overlay.className = 'overlay';
  overlay.innerHTML = `
    <div class="modal modal-wide" style="max-height:85vh;display:flex;flex-direction:column">
      <div class="modal-logo">${escHtml(t('summary.title'))}</div>
      ${s.mode === 'boot' ? `<p class="hint">${escHtml(t('summary.boot'))}</p>` : ''}
      <div style="overflow-y:auto;flex:1;min-height:0">
        <p>${escHtml(t('summary.duration', durText))}<br>
           ${escHtml(t('summary.downloaded', _fmtBytes(s.downloaded)))}<br>
           ${escHtml(s.built.length ? t('summary.built', String(s.built.length), s.built.join(', '))
                                    : t('summary.builtNone'))}</p>
        <div id="_sum-versions">${versions}</div>
        ${s.flatpak ? `<p class="hint" style="margin-top:12px">${escHtml(t('summary.flatpak'))}</p>` : ''}
      </div>
      <label class="toggle-row" style="margin-top:12px;cursor:pointer">
        <span>${escHtml(t('summary.dontShow'))}</span>
        <span class="toggle-wrap"><input type="checkbox" id="_sum-off">
          <span class="toggle-track"><span class="toggle-thumb"></span></span></span>
      </label>
      <div class="dialog-actions">
        <button type="button" class="btn-primary" id="_sum-close">${escHtml(t('dialog.close'))}</button>
      </div>
    </div>`;
  document.body.appendChild(overlay);
  const bindRest = () => {
    const rest = overlay.querySelector('#_sum-rest');
    rest?.querySelector('.settings-group-toggle').addEventListener('click', () => rest.classList.toggle('collapsed'));
  };
  bindRest();
  // Released right here: load the versions into the same window.
  overlay.addEventListener('host-read-released', async () => {
    const again = await csrfFetch(`/api/rebuild/summary?job=${encodeURIComponent(s.job_id)}`)
      .then(r => r.json()).catch(() => null);
    if (!again?.available) return;
    overlay.querySelector('#_sum-versions').innerHTML = versionsHtml(again);
    bindRest();
  });
  overlay.querySelector('#_sum-close').addEventListener('click', () => {
    if (overlay.querySelector('#_sum-off').checked) {
      csrfFetch('/api/app/settings', {
        method:  'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body:    JSON.stringify({ rebuild_summary: false }),
      }).catch(() => {});
    }
    overlay.remove();
  });
}

/**
 * Job state of this page load. Several callers need it while the page starts up
 * (monitor restore, git start guard), so the request is made once and shared.
 */
let _rebuildJobPromise = null;

function getRebuildJob() {
  if (!_rebuildJobPromise) {
    _rebuildJobPromise = fetch('/api/rebuild/status')
      .then(r => r.json())
      .then(d => d.job || null)
      .catch(() => null);  // no job / server not ready
  }
  return _rebuildJobPromise;
}

/**
 * True while a rebuild is running, and also while a finished rebuild has not
 * been acknowledged yet – in both cases the monitor still owns the working tree
 * (its 'done' handler is what commits and pushes), so start-up dialogs that
 * offer to discard changes must stay out of the way.
 */
async function rebuildJobOwnsWorktree() {
  const job = await getRebuildJob();
  // A dry run commits and pushes nothing (2026-11-26: a job since then).
  return !!job && job.mode !== 'dryrun' && (job.running || !job.acked);
}

/**
 * On page load: if a rebuild is running – or finished without the result having
 * been seen – reopen the monitor and replay its output from the beginning.
 * A dry run reopens its own window.
 */
async function restoreRebuildMonitor() {
  const job = await getRebuildJob();
  if (job && job.mode === 'dryrun' && (job.running || !job.acked)) {
    restoreDryRun(job);
    return;
  }
  if (await rebuildJobOwnsWorktree()) attachRebuildMonitor(0);
}

// ── Shared output helpers ─────────────────────────────────────────────────────

/**
 * Colour class of one output line: 'log-error', 'log-warning' or ''.
 *
 * `error:` counts as a word of its own – at the start of the line or after
 * a blank, the rule the server uses for its error lines (_RE_RAW_ERR). A
 * plain search for the letters also hit `subprocess.CalledProcessError:`,
 * the last line of nixos-rebuild's traceback, and painted it red under a
 * yellow result (Martins VM run of 2026-11-15).
 *
 * A `debug:` line of nixos-rebuild is never an error, whatever it quotes:
 * on the same run `debug: nixos_rebuild.process: captured output …` became
 * the headline of the failure. The monitor's headline is the first line this
 * function calls an error.
 */
function _logLineClass(line) {
  // nix colours its own `error:`; the escape would stand in front of the word.
  const plain = String(line).replace(/\x1b\[[0-9;]*[A-Za-z]/g, '');
  if (/^\s*debug:/.test(plain))          return '';
  if (/(?:^|\s)error:/i.test(plain))     return 'log-error';
  if (/warning:/i.test(plain))           return 'log-warning';
  return '';
}

// Render plain text into colorized HTML spans (safe: escapes HTML before inserting)
function _colorizedOutput(text) {
  return text.split('\n').map(line => {
    const esc = line.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    const cls = _logLineClass(line);
    return cls ? `<span class="${cls}">${esc}</span>` : esc;
  }).join('\n');
}

// ── Nix errors in plain words (2026-12-03) ───────────────────────────────────
// Codes from nico/nixerrors.py and which of their data fill {0}, {1} of the
// title. A code missing here is shown as `unknown`, so a newer backend
// cannot leave a raw key in the interface.
const _NIXERR_ARGS = {
  syntax: [], option_missing: ['option'], option_type: ['option', 'type'],
  option_conflict: ['option'], option_undefined: ['option'],
  renamed: ['old', 'new'], removed: ['name'],
  undefined_variable: ['name'], attr_missing: ['name'],
  pkg_unfree: ['pkg'], pkg_insecure: ['pkg'], pkg_broken: ['pkg'], pkg_platform: ['pkg'],
  assertion: [], path_missing: ['path'], not_in_git: ['path'],
  build_failed: ['drv'], hash_mismatch: ['drv'], download: [], disk_full: [],
  recursion: [], channel_missing: ['name'], unknown: [],
};

/** The "What happened?" box for the findings of nixerrors.explain: per
 *  finding what failed, where (a click opens the file there), what usually
 *  helps, nix's own line and, for a failed build, the last lines of its
 *  output. `close` hides the window the box sits in before the file opens.
 *  Built from elements, not markup: every value comes from nix output. */
function nixExplainBox(findings, id, close) {
  if (!Array.isArray(findings) || !findings.length) return null;
  const box = document.createElement('div');
  box.id = id;
  box.className = 'rebuild-failed-units';
  const div = (text, css) => {
    const el = document.createElement('div');
    if (css) el.style.cssText = css;
    el.textContent = text;
    return el;
  };
  const pre = text => {
    const el = document.createElement('pre');
    el.style.cssText = 'margin:4px 0 0 0;white-space:pre-wrap;overflow-wrap:anywhere;font-size:0.85em';
    el.textContent = text;
    return el;
  };
  box.appendChild(div(t('nixerr.title'), 'color:var(--red);font-weight:600'));
  findings.forEach((f, i) => {
    const code = _NIXERR_ARGS[f.code] ? f.code : 'unknown';
    const d    = f.data || {};
    const item = document.createElement('div');
    item.style.marginTop = i ? '12px' : '6px';
    item.appendChild(div(t(`nixerr.${code}`, ..._NIXERR_ARGS[code].map(k => d[k] || '?')),
                         'font-weight:600;overflow-wrap:anywhere'));
    if (f.file) {
      const a = document.createElement('a');
      a.href = '#';
      a.className = 'type-panel-link';
      a.textContent = f.line ? t('nixerr.location', f.file, String(f.line))
                             : t('nixerr.locationFile', f.file);
      a.title = t('nixerr.open');
      a.addEventListener('click', ev => {
        ev.preventDefault();
        close?.();
        Sidebar.revealLine(f.file, f.line || 0, f.col || 0);
      });
      item.appendChild(a);
    }
    item.appendChild(div(t(`nixerr.${code}.hint`), 'margin-top:4px;opacity:0.8'));
    if (code === 'attr_missing' && d.suggest) item.appendChild(div(t('nixerr.didYouMean', d.suggest), 'margin-top:4px'));
    if (code === 'hash_mismatch' && d.got)    item.appendChild(div(t('nixerr.hashGot', d.got), 'margin-top:4px;overflow-wrap:anywhere'));
    if (f.msg) {
      item.appendChild(div(t('nixerr.nixSays'), 'margin-top:4px;opacity:0.8'));
      item.appendChild(pre(f.msg));
    }
    if (Array.isArray(f.tail) && f.tail.length) {
      item.appendChild(div(t('nixerr.buildTail'), 'margin-top:4px;opacity:0.8'));
      item.appendChild(pre(f.tail.join('\n')));
    }
    box.appendChild(item);
  });
  return box;
}

// ── Dry-Run / Syntax-Prüfung ─────────────────────────────────────────────────

function _dryRunResetStatus() {
  const logo   = document.getElementById('dryrun-logo');
  const status = document.getElementById('dryrun-status');
  if (logo)   { logo.className = 'modal-logo'; }
  if (status) { status.className = 'dryrun-status hidden'; status.textContent = ''; }
  document.getElementById('dryrun-explain')?.remove();
}

function _dryRunShowStatus(ok) {
  const logo   = document.getElementById('dryrun-logo');
  const status = document.getElementById('dryrun-status');
  if (logo)   logo.classList.add(ok ? 'logo-ok' : 'logo-failed');
  if (status) {
    status.innerHTML = (ok ? niIcon('check') : niIcon('x-circle')) + ' ' + escHtml(ok ? t('dryrun.success') : t('dryrun.failed'));
    status.className   = 'dryrun-status ' + (ok ? 'status-ok' : 'status-failed');
    if (!ok) appendValidationHint(status);
  }
}

/** Red line below a failed build: most of these failures are things the
 *  validator names in plain words, and it is not obvious that it exists. */
function appendValidationHint(container) {
  if (!container || container.querySelector('.validate-hint')) return;
  const box = document.createElement('div');
  box.className = 'validate-hint';
  const text = document.createElement('span');
  text.textContent = t('rebuild.validateHint');
  const btn = document.createElement('button');
  btn.type        = 'button';
  btn.className   = 'btn-surface btn-small';
  btn.textContent = t('rebuild.validateBtn');
  btn.addEventListener('click', () => runValidation());
  box.append(text, btn);
  container.appendChild(box);
}

function _dryRunHostHeader(body) {
  if (body.all_hosts) return `Host: ${t('flake.allHosts')}\n\n`;
  if (body.hostname)  return `Host: ${body.hostname}\n\n`;
  return '';
}

/** Host names the gate below has to check for a dry-run body. */
function _dryRunGateHosts(hostInfo, body) {
  if (!hostInfo?.flake_mode) return [];
  if (body.all_hosts) {
    return (hostInfo.hosts || []).map(h => (typeof h === 'object' ? h.name : h));
  }
  return body.hostname ? [body.hostname] : [];
}

/** Run the Validator silently before building and stop at red findings.
 *
 * Runs on the written state on disk, so it belongs after the save and write
 * calls, not before them. Warnings and hints never interrupt – only an error
 * brings the output up, with the force button at its end.
 *
 * A gate that cannot do its job must not be what stops a build on its own:
 * a failure asks the user whether to build anyway (revision 2026-12-19,
 * finding 12 - it used to let the run through without a word).
 */
async function _validationGate(hosts, mode) {
  if (!await indexGate()) return false;
  // A rebuild builds for this machine, whatever host is picked: the server
  // then also checks the picked host's hardware config against it. Not for
  // the dry run - it activates nothing, and "all hosts" must stay quiet
  // about the other machines' files.
  const buildHere = mode !== 'dryrun';
  const targets = (hosts && hosts.length) ? hosts : [null];
  const seen = new Set();
  const findings = [];
  const failures = [];

  for (const host of targets) {
    let list;
    let failed = '';
    try {
      const res = await csrfFetch('/api/validate', {
        method:  'POST',
        headers: { 'Content-Type': 'application/json' },
        body:    JSON.stringify({ host, build_here: buildHere }),
      });
      const data = await res.json().catch(() => null);
      if (res.ok && Array.isArray(data?.findings)) list = data.findings;
      else failed = tErr(data?.error) || `HTTP ${res.status}`;
    } catch (e) {
      failed = String(e);
    }
    // The gate still never stops a build by itself, but it no longer lets
    // it through in silence: the user decides (revision 2026-12-19,
    // finding 12, decision Martin: warn, then go on or cancel). Collected,
    // not returned: with several hosts the first failure ended the loop,
    // an error of an earlier host stayed unseen and the later hosts went
    // unchecked (Codex re-check 2026-12-19, rest of finding 12).
    if (failed) {
      failures.push({ host, reason: failed });
      continue;
    }
    for (const f of list) {
      // The shared base config produces the same finding for every host.
      const key = [f.rule_id, f.message_key, (f.params || []).join(''),
                   f.message].join('|');
      if (seen.has(key)) continue;
      seen.add(key);
      findings.push(f);
    }
  }

  // One host, no findings, the check failed: the short question as before.
  if (failures.length && !findings.length && targets.length === 1) {
    return await nicoConfirm(t('validator.gateFailed', failures[0].reason), {
      okLabel: t('validator.gateFailedGo'),
    });
  }
  // Otherwise every unchecked host is a red card among the findings, in
  // the same window: the user decides once, with everything in view.
  for (const { host, reason } of failures) {
    findings.push({
      severity: 'error', rule_id: 'validator_unavailable',
      message: t('validator.gateHostFailed', host || 'configuration.nix', reason),
    });
  }
  if (!findings.some(f => f.severity === 'error')) return true;
  return await showValidationGate(findings, mode);
}

async function _buildDryRunBody(hostInfo = null) {
  if (!hostInfo) hostInfo = await _fetchFlakeHosts();
  await flushPasswordHashes();
  const base = getFormData();

  if (!hostInfo.flake_mode) return base;

  if (!hostInfo.hosts.length) {
    showToast(t('flake.noHosts'), 'error');
    return null;
  }
  const choice = await _showHostPicker(hostInfo.hosts, {
    allowAll: true,
    title: t('dryrun.title'),
  });
  if (choice === null) return null;

  return {
    ...base,
    all_hosts: choice === '__all__',
    hostname:  choice === '__all__' ? undefined : choice,
  };
}

/** A start refused because something else runs (reserve(), 2026-11-26):
 *  says what, and shows the monitor when that something lives in it.
 *  Returns true when `code` was such a refusal. */
function handleBusy(code) {
  if (!code || !(code === 'ERR_REBUILD_RUNNING' || code.startsWith('ERR_BUSY_'))) return false;
  showToast(tErr(code), 'error');
  if (['ERR_REBUILD_RUNNING', 'ERR_BUSY_GENERATION', 'ERR_BUSY_UPDATE'].includes(code)) {
    attachRebuildMonitor();
  }
  return true;
}

// ── Dry run as a job (revision 2026-11-25, D1) ───────────────────────────────
// /api/dry-run starts a job in the same frame as the rebuild: reserved like
// it, so it never runs next to a rebuild, a move or an update, and its
// result waits on the server until it was seen - a reload does not lose it.

/** Start a dry run and wait for its result: {ok, mode, output,
 *  changed_during}; null on a network error. Something else running: ok
 *  false and the error code as output (tErr names it). */
async function requestDryRun(body) {
  const res = await csrfFetch('/api/dry-run', {
    method:  'POST',
    headers: { 'Content-Type': 'application/json' },
    body:    JSON.stringify(body),
  }).catch(() => null);
  if (!res) return null;
  const d = await res.json().catch(() => null);
  if (!d) return null;
  if (d.error) return { ok: false, output: d.error };
  return waitDryRunResult(d.job_id);
}

/** Follow job `jobId` until its dry-run result arrives, then mark that
 *  one seen. Resolves null when the job ended without one. The id goes
 *  along to the stream and the ack: without it a second run started
 *  before this tab attached delivered its result here (Codex re-check
 *  2026-11-26). A result no longer kept answers ERR_DRY_GONE - not ok, so
 *  a save waiting on it stops. */
function waitDryRunResult(jobId) {
  return new Promise(resolve => {
    let done = false;
    const finish = v => {
      if (done) return;
      done = true;
      es.close();
      csrfFetch('/api/rebuild/ack', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ job: jobId || '' }) }).catch(() => {});
      resolve(v);
    };
    const es = new EventSource(`/api/rebuild/stream?token=${encodeURIComponent(CSRF_TOKEN)}&from=0`
                               + (jobId ? `&job=${encodeURIComponent(jobId)}` : ''));
    es.onmessage = e => {
      let m;
      try { m = JSON.parse(e.data); } catch { return; }
      if (m.type === 'done' && m.kind === 'dryrun') finish(m.dry || null);
      else if (m.type === 'gone') finish({ ok: false, output: 'ERR_DRY_GONE' });
      else if (m.type === 'error') finish({ ok: false, output: m.message });
      else if (m.type === 'eof') finish(null);
    };
    es.onerror = () => { if (es.readyState === EventSource.CLOSED) finish(null); };
  });
}

/** The result in the dry-run window, with the note when the config
 *  changed while it ran (decision Martin 2026-11-26). */
function _showDryRunResult(output, data, header = '') {
  output.style.color = '';
  document.getElementById('dryrun-explain')?.remove();
  if (!data) { output.textContent = t('dryrun.networkError'); return; }
  output.innerHTML = _colorizedOutput(header + (data.output ? tErr(data.output) : ''));
  if (!data.ok) {
    const box = nixExplainBox(data.explain, 'dryrun-explain',
      () => document.getElementById('dryrun-overlay')?.classList.add('hidden'));
    if (box) output.insertAdjacentElement('beforebegin', box);
  }
  if (data.changed_during) {
    const note = document.createElement('div');
    note.className = 'validate-hint';
    note.textContent = t('dryrun.changedDuring');
    output.appendChild(note);
  }
  _dryRunShowStatus(!!data.ok);
}

/** On page load: a dry run that is still running or whose result was not
 *  seen opens its window again. */
async function restoreDryRun(job) {
  const overlay = document.getElementById('dryrun-overlay');
  const output  = document.getElementById('dryrun-output');
  if (!overlay || !output) return;
  _dryRunResetStatus();
  overlay.classList.remove('hidden');
  const spinner = startElapsedSpinner(output);
  if (job.started) spinner.setStart(job.started * 1000);
  const data = await waitDryRunResult(job.id);
  spinner.stop();
  _showDryRunResult(output, data);
}

async function runDryRun() {
  document.getElementById('dryrun-overlay')?.classList.add('hidden');
  const hostInfo = await _fetchFlakeHosts();
  const body     = await _buildDryRunBody(hostInfo);
  if (body === null) return;

  const overlay = document.getElementById('dryrun-overlay');
  const output  = document.getElementById('dryrun-output');
  output.style.color = '';
  _dryRunResetStatus();
  overlay.classList.remove('hidden');
  // Counts from the click: a dry-run does not outlive a reload.
  const spinner = startElapsedSpinner(output);

  try {
    if (!await Sidebar.saveActive({ toast: false })) return;
    if (!await Sidebar.flakeSave()) return;
    if (!await _autoSave()) return;
    if (!await _writeNix()) return;

    if (!await _validationGate(_dryRunGateHosts(hostInfo, body), 'dryrun')) {
      overlay.classList.add('hidden');
      return;
    }

    const data = await requestDryRun(body);
    spinner.stop();
    _showDryRunResult(output, data, _dryRunHostHeader(body));
  } finally {
    spinner.stop();
  }
}

async function runSaveAndDryRun() {
  document.getElementById('dryrun-overlay')?.classList.add('hidden');
  const hostInfo = await _fetchFlakeHosts();
  const body     = await _buildDryRunBody(hostInfo);
  if (body === null) return;

  // Whatever is open must be on disk first – a refused save stops here
  // (Codex re-check 2026-11-20: an HM save could fail unnoticed).
  if (!await Sidebar.saveActive({ toast: false })) return;
  if (!await Sidebar.flakeSave()) return;
  if (!await _autoSave()) return;
  if (!await _writeNix()) return;

  if (!await _validationGate(_dryRunGateHosts(hostInfo, body), 'dryrun')) return;

  const overlay = document.getElementById('dryrun-overlay');
  const output  = document.getElementById('dryrun-output');
  output.style.color = '';
  _dryRunResetStatus();
  overlay.classList.remove('hidden');
  const spinner = startElapsedSpinner(output);

  let data;
  try {
    data = await requestDryRun(body);
  } finally {
    spinner.stop();
  }
  // tErr as in runDryRun (_showDryRunResult): the output may be a code
  // (ERR_DRY_…), and this path used to show it as it came.
  _showDryRunResult(output, data, _dryRunHostHeader(body));
}


// ── Rebuild logs (archive, manifest 0.31.0 part 1, Martin 2026-12-20) ────────
// Every rebuild keeps its own log; the last ten stay (rebuildlog.py). The
// list uses the rows of the time machine (rollback-item), the log opens in
// the viewer.

/** One log in the viewer; `name` from the archive, '' = the newest. */
async function showRebuildLog(name, title = t('rebuild.openLog')) {
  try {
    const res = await fetch('/api/rebuild/log' + (name ? '?name=' + encodeURIComponent(name) : ''));
    if (!res.ok) {
      const d = await res.json().catch(() => null);
      showToast(tErr(d?.error) || t('toast.error'), 'error');
      return;
    }
    const pre = document.createElement('pre');
    pre.style.margin = '0';
    pre.textContent  = await res.text();
    openViewer(title, pre.outerHTML);
  } catch {
    showToast(t('toast.error'), 'error');
  }
}

function _logSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

async function openRebuildLogs() {
  const data = await fetch('/api/rebuild/logs').then(r => r.json()).catch(() => null);
  if (!data) { showToast(t('toast.error'), 'error'); return; }
  const logs = Array.isArray(data.logs) ? data.logs : [];
  const rows = logs.map(l => {
    const ok = l.result === 'ok', legacy = l.result === 'legacy';
    const what = legacy ? t('logs.legacy')
      : [l.mode === 'upgrade' ? t('tray.jobUpgrade') : l.mode === 'selfupdate' ? t('header.helpUpdate') : l.mode, l.host].filter(Boolean).join(' · ') + ' · ' + t(ok ? 'logs.ok' : 'logs.failed');
    const cls = legacy ? '' : (ok ? ' log-ok' : ' log-failed');
    return `<div class="rollback-item">
      <span class="rollback-hash${cls}">${legacy ? '–' : (ok ? '✓' : '✗')}</span>
      <span class="rollback-msg" title="${escHtml(what)}">${escHtml(what)}</span>
      <span class="rollback-date">${escHtml(l.date)} · ${escHtml(_logSize(l.size))}</span>
      <button type="button" class="rollback-btn" data-log="${escHtml(l.name)}">${escHtml(t('logs.show'))}</button>
    </div>`;
  }).join('');
  const body = logs.length
    ? `<p class="hint" style="margin:0 0 10px">${escHtml(t('logs.intro', data.keep || 10))}</p><div class="rollback-list">${rows}</div>`
    : `<p class="hint">${escHtml(t('logs.empty'))}</p>`;
  openViewer(t('logs.title'), body, { list: true });
  document.querySelectorAll('#viewer-content [data-log]').forEach(btn =>
    btn.addEventListener('click', () => {
      const l = logs.find(x => x.name === btn.dataset.log);
      showRebuildLog(btn.dataset.log, `${t('logs.title')} – ${l ? l.date : ''}`);
    }));
}
