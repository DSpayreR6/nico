/** NiCo frontend — user account cards. Split from app.js; classic script sharing the global scope. */
'use strict';

// ── Benutzer (einheitliche Karten) ────────────────────────────────────────

// wheel (admin rights) is never preset: it has to be entered (Martin,
// 2026-11-18, revision finding 14). The Validator reports a config without one.
const DEFAULT_EXTRA_USER_GROUPS = ['networkmanager'];

function _userCard(idx, user, isOnly) {
  const uname  = escHtml(user.username      || '');
  const desc   = escHtml(user.description   || '');
  const pass   = escHtml(user.initial_password || '');
  const uid    = escHtml(String(user.uid    || ''));
  const groupsArr = Array.isArray(user.groups) ? user.groups : DEFAULT_EXTRA_USER_GROUPS;
  const groups = escHtml(groupsArr.join(' '));
  const shell  = user.shell || 'bash';
  const extra  = escHtml(user.extra_nix || '');
  const hash   = user.hashed_password || '';
  const hasPw  = !!(user.initial_password || hash);
  // Store as hash (Martin, 2026-12-28): on for a hash and for a new user,
  // off for a plain password in the file - shown as it is, NiCo changes
  // nothing by itself. A hash cannot be shown: the field says "set".
  const hashOn = !user.initial_password;
  const both   = !!(hash && user.initial_password);
  const delTitle = isOnly ? escHtml(t('field.lastUser')) : escHtml(t('field.removeUser'));

  return `<div class="extra-user-card" data-eu-idx="${idx}" data-hash="${escHtml(hash)}"${both ? ' data-both="1"' : ''}>
    <div class="extra-user-header eu-toggle" data-eu-idx="${idx}">
      <span class="extra-user-label">${uname || t('field.newUser')}</span>
      <span class="eu-header-actions">
        ${niIcon('chevron-down').replace('class="', 'class="eu-chevron ')}
        <button type="button" class="eu-remove-btn" data-eu-idx="${idx}"
                ${isOnly ? 'disabled' : ''} title="${delTitle}">${niIcon('x')}</button>
      </span>
    </div>
    <div class="extra-user-body">
      <label>${escHtml(t('field.username'))}</label>
      <input type="text" class="eu-username" data-eu-idx="${idx}"
             value="${uname}" placeholder="${escHtml(t('users.namePlaceholder'))}"
             spellcheck="false" autocomplete="off">

      <label>${escHtml(t('field.userDesc'))}
        <span class="hint">${escHtml(t('field.userDescHint'))}</span></label>
      <input type="text" class="eu-description" data-eu-idx="${idx}"
             value="${desc}" placeholder="${escHtml(t('users.descPlaceholder'))}">

      <label class="toggle-row" style="margin-top:4px">
        <span>${escHtml(t('field.userPass'))}
          <span class="hint">${escHtml(t('field.userPassHint'))}</span>
        </span>
        <span class="toggle-wrap">
          <input type="checkbox" class="eu-has-password" data-eu-idx="${idx}"${hasPw ? ' checked' : ''}>
          <span class="toggle-track"><span class="toggle-thumb"></span></span>
        </span>
      </label>
      <div class="eu-password-box${hasPw ? '' : ' hidden'}" data-eu-idx="${idx}">
        <input type="${hashOn ? 'password' : 'text'}" class="eu-password" data-eu-idx="${idx}"
               value="${hashOn ? '' : pass}" autocomplete="new-password" style="margin-top:6px"
               placeholder="${escHtml(t(hash && hashOn ? 'field.userPassSet' : 'field.userPassPlaceholder'))}">
        <label class="toggle-row" style="margin-top:6px">
          <span>${escHtml(t('field.userPassHash'))}
            <button type="button" class="info-tip" data-tip="field.userPassHashInfo" aria-label="${escHtml(t('info.label'))}">${niIcon('info')}</button>
          </span>
          <span class="toggle-wrap">
            <input type="checkbox" class="eu-hash" data-eu-idx="${idx}"${hashOn ? ' checked' : ''}>
            <span class="toggle-track"><span class="toggle-thumb"></span></span>
          </span>
        </label>
        <div class="hint eu-no-name hidden">${escHtml(t('field.userPassNoName'))}</div>
        <div class="hint eu-hash-off hidden" data-eu-idx="${idx}">${escHtml(t('field.userPassHashOff'))}</div>
      </div>

      <label>${escHtml(t('field.uid'))}
        <span class="hint">${escHtml(t('field.uidHint'))}</span></label>
      <input type="text" class="eu-uid" data-eu-idx="${idx}" value="${uid}" placeholder="1000">

      <label>${escHtml(t('field.groups'))}
        <span class="hint">${escHtml(t('field.groupsExtraHint'))}</span></label>
      <input type="text" class="eu-groups" data-eu-idx="${idx}" value="${groups}"
             placeholder="wheel networkmanager">

      <label>${escHtml(t('field.shell'))}</label>
      <select class="eu-shell" data-eu-idx="${idx}">
        ${['bash','zsh','fish','nushell'].map(s =>
          `<option value="${s}"${shell===s?' selected':''}>${s}</option>`).join('')}
      </select>

      <label>${escHtml(t('field.userExtraNix'))}</label>
      <textarea class="eu-extra-nix mono-input" data-eu-idx="${idx}" rows="3"
                placeholder='openssh.authorizedKeys.keys = [ "ssh-ed25519 …" ];'
                spellcheck="false">${extra}</textarea>
    </div>
  </div>`;
}

function renderAllUsers(users) {
  const list = document.getElementById('users-list');
  if (!list) return;
  const isOnly = users.length <= 1;
  list.innerHTML = users.map((u, i) => _userCard(i, u, isOnly)).join('');
  updateSectionVisibility();

  // Every card starts closed (Martin, 2026-12-28: with many users the open
  // first one is in the way of finding the one sought). A card just added
  // opens - ui.js, the name is typed next.

  // Collapse/expand toggle
  list.querySelectorAll('.eu-toggle').forEach(header => {
    header.addEventListener('click', e => {
      if (e.target.closest('.eu-remove-btn')) return;
      const card = header.closest('.extra-user-card');
      const body = card?.querySelector('.extra-user-body');
      if (!body) return;
      const open = body.classList.toggle('open');
      header.classList.toggle('open', open);
    });
  });

  // Live-update of header label as user types
  list.querySelectorAll('.eu-username').forEach(inp => {
    inp.addEventListener('input', () => {
      const card = inp.closest('.extra-user-card');
      const label = card?.querySelector('.extra-user-label');
      if (label) label.textContent = inp.value || t('field.newUser');
      schedulePreviewUpdate();
    });
  });

  // Password toggle per Karte
  list.querySelectorAll('.eu-has-password').forEach(cb => {
    const idx   = cb.dataset.euIdx;
    const pwBox = list.querySelector(`.eu-password-box[data-eu-idx="${idx}"]`);
    cb.addEventListener('change', () => {
      pwBox?.classList.toggle('hidden', !cb.checked);
      schedulePreviewUpdate();
    });
  });
  // As hash: made when the password is entered, never at saving (a hash
  // has a random salt - the file would change on every save).
  list.querySelectorAll('.extra-user-card').forEach(card => {
    const idx  = card.dataset.euIdx;
    const pw   = card.querySelector(`.eu-password[data-eu-idx="${idx}"]`);
    const sw   = card.querySelector(`.eu-hash[data-eu-idx="${idx}"]`);
    const note = card.querySelector(`.eu-hash-off[data-eu-idx="${idx}"]`);
    card.addEventListener('input',  () => _syncNoNameHint(card));
    card.addEventListener('change', () => _syncNoNameHint(card));
    pw?.addEventListener('input', () => { delete card.dataset.both; });
    pw?.addEventListener('change', () => { if (sw?.checked && pw.value) _hashCardPassword(card); });
    sw?.addEventListener('change', () => {
      delete card.dataset.both;
      // Plain text is meant to be read: no dots without the hash (Martin).
      if (pw) pw.type = sw.checked ? 'password' : 'text';
      if (sw.checked && pw?.value) _hashCardPassword(card);
      // Off with a hash and nothing typed: the hash stays until a new
      // password is entered - it cannot be turned back into the password.
      note?.classList.toggle('hidden', sw.checked || !card.dataset.hash || !!pw?.value);
      if (sw.checked && card.dataset.hash && pw) pw.placeholder = t('field.userPassSet');
      schedulePreviewUpdate();
    });
  });

  // Remove buttons
  list.querySelectorAll('.eu-remove-btn:not([disabled])').forEach(btn => {
    btn.addEventListener('click', () => {
      const idx = parseInt(btn.dataset.euIdx, 10);
      const current = getAllUsers();
      current.splice(idx, 1);
      renderAllUsers(current);
      schedulePreviewUpdate();
    });
  });
  list.querySelectorAll('input, select, textarea').forEach(el => {
    if (!el.classList.contains('eu-username')) {
      el.addEventListener('input',  schedulePreviewUpdate);
      el.addEventListener('change', schedulePreviewUpdate);
    }
  });
}

/** Without a name the user is not in the code, so neither is the password. */
function _syncNoNameHint(card) {
  const has = card.querySelector('.eu-has-password')?.checked
    && (card.querySelector('.eu-password')?.value || card.dataset.hash);
  card.querySelector('.eu-no-name')?.classList.toggle(
    'hidden', !has || !!card.querySelector('.eu-username')?.value.trim());
}

const _pendingHashes = new Set();

/** Replace the typed password of `card` by its hash (POST /api/users/hash);
 *  the field then says "set". On failure the typed text stays, nothing is
 *  written as plain text in its place (getAllUsers), and a message says why. */
function _hashCardPassword(card) {
  const pw = card.querySelector('.eu-password');
  const typed = pw?.value || '';
  if (!typed) return Promise.resolve();
  const job = csrfFetch('/api/users/hash', { method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ password: typed }) })
    .then(r => r.json())
    .then(d => {
      if (!d?.hash) { showToast(tErr(d?.error) || t('toast.error'), 'error'); return; }
      if (pw.value !== typed) return;          // typed on meanwhile: the next change hashes
      card.dataset.hash = d.hash;
      delete card.dataset.both;
      pw.value = '';
      pw.placeholder = t('field.userPassSet');
      card.querySelector('.eu-hash-off')?.classList.add('hidden');
      schedulePreviewUpdate();
    })
    .catch(() => showToast(t('toast.error'), 'error'))
    .finally(() => _pendingHashes.delete(job));
  _pendingHashes.add(job);
  return job;
}

/** Before anything is written: hash what was typed but not yet hashed
 *  (Ctrl+S while the cursor is still in the field - no change event yet). */
async function flushPasswordHashes() {
  document.querySelectorAll('#users-list .extra-user-card').forEach(card => {
    const hasPw = card.querySelector('.eu-has-password')?.checked;
    if (hasPw && card.querySelector('.eu-hash')?.checked && card.querySelector('.eu-password')?.value) {
      _hashCardPassword(card);
    }
  });
  await Promise.all([..._pendingHashes]);
}

function _cardPasswords(card, idx) {
  const hasPw = card.querySelector(`.eu-has-password[data-eu-idx="${idx}"]`)?.checked;
  if (!hasPw) return { initial_password: '', hashed_password: '' };
  const typed = card.querySelector(`.eu-password[data-eu-idx="${idx}"]`)?.value || '';
  const hash  = card.dataset.hash || '';
  if (card.querySelector(`.eu-hash[data-eu-idx="${idx}"]`)?.checked) {
    // Never the typed text: until its hash is there the old hash stays.
    return { initial_password: '', hashed_password: hash };
  }
  // Plain text. Nothing typed: an existing hash stays (it cannot become the
  // password again); a file with both keeps both until something changes.
  if (!typed) return { initial_password: '', hashed_password: hash };
  return { initial_password: typed, hashed_password: card.dataset.both ? hash : '' };
}

function getAllUsers() {
  const list = document.getElementById('users-list');
  if (!list) return [];
  return [...list.querySelectorAll('.extra-user-card')].map(card => {
    const idx = card.dataset.euIdx;
    const groupsRaw = card.querySelector(`.eu-groups[data-eu-idx="${idx}"]`)?.value?.trim() || '';
    return {
      username:         card.querySelector(`.eu-username[data-eu-idx="${idx}"]`)?.value?.trim()  || '',
      description:      card.querySelector(`.eu-description[data-eu-idx="${idx}"]`)?.value?.trim() || '',
      ..._cardPasswords(card, idx),
      uid:              card.querySelector(`.eu-uid[data-eu-idx="${idx}"]`)?.value?.trim()        || '',
      // An emptied field means no groups, not the preset.
      groups:           groupsRaw ? groupsRaw.split(/\s+/) : [],
      shell:            card.querySelector(`.eu-shell[data-eu-idx="${idx}"]`)?.value              || 'bash',
      extra_nix:        card.querySelector(`.eu-extra-nix[data-eu-idx="${idx}"]`)?.value?.trim()  || '',
    };
  });
}

// ── Benutzer-Detail aufklappen ─────────────────────────────────────────────
function initUserDetail() {
  const btn  = document.getElementById('user-detail-toggle');
  const card = document.getElementById('user-detail-card');
  if (!btn || !card) return;

  // Restore state from localStorage
  const stored = localStorage.getItem('nico_user_detail');
  if (stored === 'expanded') {
    card.classList.add('expanded');
    btn.classList.add('expanded');
  }

  btn.addEventListener('click', () => {
    const isExpanded = card.classList.toggle('expanded');
    btn.classList.toggle('expanded', isExpanded);
    localStorage.setItem('nico_user_detail', isExpanded ? 'expanded' : 'collapsed');
  });
}
