/** NiCo frontend — Config-Verwaltung (Martin, 2026-12-23): the own config of
 *  this machine and the other configs NiCo opens for someone else. Classic
 *  script sharing the global scope.
 *
 *  Opening another config reloads the page: every start check (start guard,
 *  foreign and large files, file format, hardware, "Umbauen?") then runs for
 *  the config that is open, exactly as at a start. What concerns this
 *  machine - rebuild, /etc/nixos, the update mode, the machine-reading
 *  Validator rules - is refused by the server for another config
 *  (ERR_NOT_OWN_CONFIG); the page says so before the user gets there. */

/** From /api/status: false while another config is open. */
let _ownConfig = true;
/** The assistant runs for "Weitere Config einrichten": no /etc/nixos row,
 *  no symlink question, no hardware file of this machine. */
let _setupAddOther = false;
/** "Neue Config einrichten" for this machine itself (Martin, 2026-12-23: an
 *  interim config after a fresh install, the real one comes from the
 *  repository into a directory of its own). It is set up like another
 *  config; after the restart for it NiCo offers "Als eigene festlegen" with
 *  the hardware check, so nothing becomes the own config unchecked. */
let _setupAsOwn = false;
const _MAKE_OWN_KEY = 'nico.makeOwnAfterStart';

/** Called by checkStatus with the status answer. */
function applyConfigRole(status) {
  _ownConfig = status?.own_config !== false;
  const label = document.getElementById('config-dir-label');
  document.getElementById('config-role-badge')?.remove();
  if (label && !_ownConfig) {
    const b = document.createElement('span');
    b.id = 'config-role-badge';
    b.className = 'rule-badge badge-other-config';
    b.textContent = t('cfgmgr.otherBadge');
    b.title = t('cfgmgr.otherBadgeTip');
    label.after(b);
  }
  const rb = document.getElementById('nixos-rebuild-btn');
  if (rb) {
    rb.disabled = !_ownConfig;
    rb.title = _ownConfig ? '' : t('errors.ERR_NOT_OWN_CONFIG');
    rb.style.opacity = _ownConfig ? '' : '.55';
  }
}

/** After the start of another config: /etc/nixos pointing at it would make
 *  a rebuild in a terminal build it as this machine. */
async function warnIfEtcPointsHere() {
  if (_ownConfig) return;
  const st = await csrfFetch('/api/symlink/status').then(r => r.json()).catch(() => null);
  if (st?.status === 'symlink' && st.points_to_nico) await nicoAlert(t('cfgmgr.etcPointsHere'));
}

async function _cfgPost(url, body) {
  return csrfFetch(url, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}),
  }).then(r => r.json()).catch(() => ({ error: 'ERR_NETWORK' }));
}

/** /etc/nixos points somewhere else while the own config is open: offer
 *  to point it here (the same retarget as in the admin area). */
async function _offerEtcRetarget(flow) {
  const st = await csrfFetch('/api/symlink/status').then(r => r.json()).catch(() => null);
  if (st?.status !== 'symlink' || st.points_to_nico) return;
  const v = await flow.step({ text: t('cfgmgr.etcElsewhere', st.target || ''), buttons: [
    { label: t('admin.adm.moveLater'), value: 'cancel' },
    { label: t('admin.symlinkRetarget'), value: 'ok', primary: true }] });
  if (v !== 'ok') return;
  const nonce = await acquireSudoNonce();
  if (nonce === null) return;
  const r = await _cfgPost('/api/symlink/retarget', { sudo_nonce: nonce });
  if (r.error) {
    await flow.step({ error: tErr(r.error) || t('toast.error'),
                      buttons: [{ label: t('dialog.close'), value: 'cancel', primary: true }] });
  }
}

/** Save what is open, then open `path` and reload. */
async function _switchConfig(flow, path, toOwn) {
  const chk = await fetch('/api/shutdown/check').then(r => r.json()).catch(() => null);
  if (chk?.busy) { await nicoAlert(tErr(chk.busy)); return false; }
  if (!(await saveBeforeLeave())) return false;
  flow.busy(t('cfgmgr.switching'));
  const r = await _cfgPost('/api/configs/switch', { path });
  if (r.error) {
    await flow.step({ error: tErr(r.error) || t('toast.error'),
                      buttons: [{ label: t('dialog.close'), value: 'cancel', primary: true }] });
    return false;
  }
  if (toOwn) await _offerEtcRetarget(flow);
  flow.close();
  location.reload();
  return true;
}

/** "Als eigene festlegen": only when it fits this machine. The hardware
 *  check is the one before a rebuild; a mismatch is settled in its dialog
 *  first, otherwise nothing changes. */
async function _makeOwn(flow, entry) {
  const v = await flow.step({ text: t('cfgmgr.makeOwnAsk', entry.name), buttons: [
    { label: t('dialog.cancel'), value: 'cancel' },
    { label: t('cfgmgr.makeOwn'), value: 'ok', primary: true }] });
  if (v !== 'ok') return false;
  const check = () => csrfFetch('/api/hardware/check?as_own=1').then(r => r.json()).catch(() => null);
  let d = await check();
  if (d?.allowed === false) {
    if (!(await askHostRead('read_host_hardware', t('cfgmgr.askHardware')))) return false;
    d = await check();
  }
  if (d?.blocking) {
    flow.el.classList.add('hidden');
    await _showHardwareDialog(d);
    flow.el.classList.remove('hidden');
    d = await check();
  }
  if (!d || d.allowed === false || d.blocking) {
    await flow.step({ error: t('cfgmgr.notFitting'),
                      buttons: [{ label: t('dialog.close'), value: 'cancel', primary: true }] });
    return false;
  }
  const r = await _cfgPost('/api/configs/make-own');
  if (r.error) {
    await flow.step({ error: tErr(r.error) || t('toast.error'),
                      buttons: [{ label: t('dialog.close'), value: 'cancel', primary: true }] });
    return false;
  }
  await _offerEtcRetarget(flow);
  await flow.step({ text: t('cfgmgr.madeOwn'),
                    buttons: [{ label: t('dialog.close'), value: 'cancel', primary: true }] });
  flow.close();
  location.reload();
  return true;
}

function _cfgRow(e, onAction) {
  const row = document.createElement('div');
  row.className = 'settings-action-row cfgmgr-row' + (e.active ? ' cfgmgr-active' : '');
  const lab = document.createElement('span');
  lab.className = 'settings-label cfgmgr-label';
  const name = document.createElement('strong');
  name.textContent = e.name;
  const path = document.createElement('code');
  path.className = 'cfgmgr-path';
  path.textContent = e.path;
  lab.append(name, path);
  if (e.active) {
    const b = document.createElement('span');
    b.className = 'rule-badge';
    b.textContent = t('cfgmgr.isOpen');
    name.after(' ', b);
  }
  if (!e.exists) {
    const m = document.createElement('span');
    m.className = 'cfgmgr-missing';
    m.textContent = t('cfgmgr.missing');
    lab.append(m);
  }
  const btns = document.createElement('span');
  btns.className = 'settings-buttons';
  const add = (key, act, cls) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = cls + ' btn-small';
    b.textContent = t(key);
    b.dataset.cfgAct = act;
    b.addEventListener('click', () => onAction(act, e));
    btns.append(b);
  };
  if (!e.active && e.exists) add('cfgmgr.open', 'open', 'btn-primary');
  if (e.active && !e.own && e.exists) add('cfgmgr.makeOwn', 'own', 'btn-secondary');
  if (!e.active && !e.own) add('cfgmgr.remove', 'remove', 'action-btn btn-red');
  row.append(lab, btns);
  return row;
}

/** The window: the own config on top, set apart; the others below. */
async function openConfigManager() {
  const flow = openFlowDialog(t('cfgmgr.title'));
  flow.el.querySelector('.flow-dialog')?.classList.add('cfgmgr-dialog');
  for (;;) {
    const st = await fetch('/api/configs').then(r => r.json()).catch(() => null);
    if (!st) { flow.close(); showToast(t('toast.error'), 'error'); return; }
    let chosen = null;
    const node = document.createElement('div');
    node.className = 'cfgmgr';
    const head = (key, tip) => {
      const h = document.createElement('div');
      h.className = 'settings-rubrik cfgmgr-head';
      h.innerHTML = `<span>${escHtml(t(key))}</span> <button type="button" class="info-tip" data-tip="${tip}" data-help="k3-8" aria-label="Info">${niIcon('info')}</button>`;
      node.append(h);
    };
    const pick = (act, e) => {
      chosen = { act, e };
      flow.el.querySelector('[data-flow="row"]')?.click();
    };
    head('cfgmgr.ownHead', 'cfgmgr.ownInfo');
    const own = st.configs.filter(e => e.own);
    const box = document.createElement('div');
    box.className = 'cfgmgr-own';
    if (own.length) own.forEach(e => box.append(_cfgRow(e, pick)));
    else {
      const p = document.createElement('p');
      p.className = 'setup-hint';
      p.textContent = t('cfgmgr.noOwn');
      box.append(p);
    }
    node.append(box);
    head('cfgmgr.otherHead', 'cfgmgr.otherInfo');
    const others = st.configs.filter(e => !e.own);
    if (others.length) others.forEach(e => node.append(_cfgRow(e, pick)));
    else {
      const p = document.createElement('p');
      p.className = 'setup-hint';
      p.textContent = t('cfgmgr.noOther');
      node.append(p);
    }
    const stepP = flow.step({ node, buttons: [
      { label: t('dialog.close'), value: 'cancel' },
      { label: t('cfgmgr.add'), value: 'add', primary: true },
      { label: '', value: 'row' }] });
    flow.el.querySelector('[data-flow="row"]')?.classList.add('hidden');
    if (typeof initInfoTips === 'function') initInfoTips(flow.el);
    const v = await stepP;
    if (v === 'cancel') { flow.close(); return; }
    if (v === 'add') {
      const chk = await fetch('/api/shutdown/check').then(r => r.json()).catch(() => null);
      if (chk?.busy) { await nicoAlert(tErr(chk.busy)); continue; }
      if (!(await saveBeforeLeave())) continue;
      const kind = await flow.step({ text: t('cfgmgr.addAsk'), stacked: true, buttons: [
        { label: t('cfgmgr.addForOther'), value: 'other' },
        { label: t('cfgmgr.addForOwn'), value: 'own' },
        { label: t('dialog.cancel'), value: 'cancel' }] });
      if (kind === 'cancel') continue;
      flow.close();
      startAddOtherConfig(kind === 'own');
      return;
    }
    if (!chosen) continue;
    const { act, e } = chosen;
    if (act === 'open') {
      if (await _switchConfig(flow, e.path, e.own)) return;
    } else if (act === 'own') {
      if (await _makeOwn(flow, e)) return;
    } else if (act === 'remove') {
      const ok = await flow.step({ text: t('cfgmgr.removeAsk', e.name, e.path), buttons: [
        { label: t('dialog.cancel'), value: 'cancel' },
        { label: t('cfgmgr.remove'), value: 'ok', danger: true }] });
      if (ok === 'ok') {
        const r = await _cfgPost('/api/configs/remove', { path: e.path });
        if (r.error) showToast(tErr(r.error) || t('toast.error'), 'error');
      }
    }
  }
}

/** The assistant once more, for another config. Cancel goes back to the
 *  config that was open: nothing has changed on the server until "Einrichten". */
function startAddOtherConfig(asOwn = false) {
  _setupAddOther = true;
  _setupAsOwn = !!asOwn;
  showSetupOverlay();
  const input = document.getElementById('nixos-dir-input');
  if (input) input.value = '';
  const hint = document.getElementById('setup-add-other-hint');
  if (hint) {
    hint.textContent = t(_setupAsOwn ? 'cfgmgr.addHintOwn' : 'cfgmgr.addHint');
    hint.classList.remove('hidden');
  }
  document.getElementById('setup-cancel-btn')?.classList.remove('hidden');
  input?.focus();
}

/** Before the restart for a config set up as the new own one. */
function rememberMakeOwn(path) {
  if (_setupAsOwn) sessionStorage.setItem(_MAKE_OWN_KEY, path);
}

/** After the start checks: the config set up as the new own one is open -
 *  offer "Als eigene festlegen" (hardware check first). Once only. */
async function offerMakeOwnAfterStart(status) {
  const want = sessionStorage.getItem(_MAKE_OWN_KEY);
  if (!want) return;
  sessionStorage.removeItem(_MAKE_OWN_KEY);
  if (status?.own_config !== false || status.nixos_config_dir !== want) return;
  const flow = openFlowDialog(t('cfgmgr.title'));
  if (!(await _makeOwn(flow, { name: status.config_name || want, path: want }))) flow.close();
}

function initConfigManager() {
  document.getElementById('misc-btn')?.addEventListener('click', e => {
    e.stopPropagation();
    toggleMenu('misc-dropdown');
  });
  document.addEventListener('click', () => {
    document.getElementById('misc-dropdown')?.classList.add('hidden');
  });
  document.getElementById('cfgmgr-btn')?.addEventListener('click', () => {
    document.getElementById('misc-dropdown')?.classList.add('hidden');
    openConfigManager();
  });
  document.getElementById('cfgsearch-btn')?.addEventListener('click', () => {
    document.getElementById('misc-dropdown')?.classList.add('hidden');
    openConfigSearch();
  });
  document.getElementById('optsearch-btn')?.addEventListener('click', () => {
    document.getElementById('misc-dropdown')?.classList.add('hidden');
    openOptionSearch();
  });
  document.getElementById('nicosearch-btn')?.addEventListener('click', () => {
    document.getElementById('misc-dropdown')?.classList.add('hidden');
    NicoSearch.open();
  });
  document.getElementById('setup-cancel-btn')?.addEventListener('click', () => location.reload());
}
