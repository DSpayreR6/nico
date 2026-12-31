/** NiCo frontend — Tools → "In NiCo suchen". Classic script sharing the global scope.
 *
 * Finds panel fields, settings and menu entries by their name, their ⓘ text,
 * their choices and their NixOS option, and leads to the place (Martin,
 * 2026-12-31). The list is read off the page each time the window opens:
 * every new field, setting or menu entry is found without being entered
 * anywhere. Only what the page does not hold by itself stands in
 * static/data/search_words.json. NiCo Terminal does the same from its own
 * field tables (terminal/app.py _nico_search).
 *
 * An entry: {group, label, texts: [...], go()}, a panel field with its `id`.
 */
'use strict';

const NicoSearch = (() => {
  const CLIP = 110;
  let _data = null;       // {options, words}

  async function _load() {
    const get = f => fetch(`/static/data/${f}.json`).then(r => r.json()).catch(() => ({}));
    _data ??= { options: await get('field_options'), words: await get('search_words') };
    return _data;
  }

  // ── Reading the page ──────────────────────────────────────────────────────

  const _SKIP = '.info-tip, .toggle-wrap, input, select, textarea, a, button';

  /** The words of a row without its controls: name and bracketed hint apart. */
  function _name(el) {
    const c = el.cloneNode(true);
    c.querySelectorAll(_SKIP).forEach(x => x.remove());
    const hints = [...c.querySelectorAll('.hint')].map(h => { h.remove(); return h.textContent.trim(); });
    return { label: c.textContent.replace(/\s+/g, ' ').trim(), hints };
  }

  const _tips = el => [...el.querySelectorAll('.info-tip[data-tip]')].map(b => t(b.dataset.tip));
  /** Every string below a value of field_options.json (a select maps each choice). */
  const _flat = v => typeof v === 'string' ? [v] : v && typeof v === 'object' ? Object.values(v).flatMap(_flat) : [];
  const _has = key => _lang[key] && _lang[key] !== '__TODO__';

  function _panelEntries(formId, kind, { options, words }) {
    const out = [];
    for (const sec of document.querySelectorAll(`#${formId} section.collapsible`)) {
      const group = t('nsearch.panel', sec.querySelector('.sec-toggle').textContent.trim());
      for (const lab of sec.querySelectorAll('label')) {
        // Cards of a list (one user, one subvolume): the list is one entry.
        if (lab.closest('#users-list, #snapper-list, #flatpak-remotes-list, #packages-list')) continue;
        const { label, hints } = _name(lab);
        if (!label) continue;
        const ctl = lab.control, id = ctl?.id || '';
        const texts = [...hints, ..._tips(lab), ...(_has(`term.info.${id}`) ? [t(`term.info.${id}`)] : []),
          ..._flat(options[id]), ...(ctl?.classList.contains('font-check') ? [`pkgs.${ctl.value}`] : []),
          ...(ctl?.tagName === 'SELECT' ? [...ctl.options].map(o => o.textContent.trim()) : [])];
        out.push({ id, group, label, texts, go: () => _toField(kind, () => lab, label) });
      }
      for (const w of Object.values(words.fields || {})) {
        const el = document.getElementById(w.el);
        if (el && sec.contains(el)) {
          out.push({ group, label: t(w.label), texts: w.words.map(k => t(k)),
                     go: () => _toField(kind, () => el, t(w.label)) });
        }
      }
    }
    return out;
  }

  /** Home Manager: the panel is built when a home file opens. */
  function _hmEntries({ words }) {
    if (!document.querySelector('.tree-file[data-file-type="hm"]')) return [];
    return (words.hm || []).map(w => ({
      group: t('nsearch.panel', `${t('panel.hm.name')} · ${t(w.section)}`),
      label: t(w.label), texts: w.words.map(k => t(k)),
      go: () => _toField('hm', () => document.getElementById(w.el), t(w.label)),
    }));
  }

  function _adminEntries() {
    const out = [], rows = '.settings-rubrik, .settings-label, label, [data-search]';
    for (const tab of document.querySelectorAll('.admin-tab-panel')) {
      const tabName = document.querySelector(`.admin-tab[data-admin-tab="${tab.dataset.adminPanel}"]`).textContent.trim();
      for (const el of tab.querySelectorAll(rows)) {
        if (el.parentElement.closest(rows) || el.closest('.diff-select-row, .rollback-list')) continue;
        const key = (el.matches('[data-search]') ? el : el.querySelector('[data-search]'))?.dataset.search;
        // A name filled in only once the settings are open ("… ({0})").
        const label = key ? t(key).replace(/\s*[(（]\{0\}[)）]/, '') : _name(el).label;
        if (!label) continue;
        const sub = el.closest('.settings-subtab-panel')?.dataset.subtabPanel;
        const subBtn = sub && tab.querySelector(`.settings-subtab[data-subtab="${sub}"]`);
        const rubric = el.closest('.settings-group')?.querySelector('.settings-rubrik');
        // "NiCo-Einstellungen" says enough; "System" needs "Zeitmaschine" before it.
        const path = [tab.dataset.adminPanel === 'einstellungen' ? '' : tabName, subBtn?.textContent.trim(),
          rubric && rubric !== el && !el.contains(rubric) ? _name(rubric).label : ''];
        const row = el.closest('.toggle-row, .settings-action-row, .settings-value-row, .settings-path-row') || el;
        const sel = el.closest('label, div')?.parentElement?.querySelector(':scope > select');
        out.push({ group: path.filter(Boolean).join(' · '), label,
          texts: [..._name(el).hints, ..._tips(el),
                  ...(sel?.dataset.setting ? [...sel.options].map(o => o.textContent.trim()) : [])],
          go: () => _toSetting(tab.dataset.adminPanel, subBtn, row, label) });
      }
    }
    return out;
  }

  const _MENUS = [['nixos-btn', 'nixos-dropdown', () => 'NixOS'],
                  ['misc-btn', 'misc-dropdown', () => t('header.miscTitle')],
                  ['tools-btn', 'tools-dropdown', () => t('tools.title')],
                  ['help-btn', 'help-dropdown', () => t('header.helpDocs')]];

  function _menuEntries() {
    const out = [];
    for (const [btn, drop, name] of _MENUS) {
      for (const b of document.querySelectorAll(`#${drop} button`)) {
        if (b.classList.contains('hidden') || b.disabled) continue;
        out.push({ group: t('nsearch.menu', name()), label: b.textContent.trim(), texts: [],
                   go: () => _toMenu(btn, drop, b) });
      }
    }
    const lang = document.getElementById('lang-current-btn');
    out.push({ group: t('nsearch.menu', 'NiCo'), label: t('nsearch.lang'), texts: [lang.title],
               go: () => _toMenu('lang-current-btn', 'lang-dropdown', document.getElementById('lang-dropdown')) });
    return out;
  }

  // ── Leading there ─────────────────────────────────────────────────────────

  const _visible = el => !!el?.isConnected && el.getClientRects().length > 0;
  const _wait = ms => new Promise(r => setTimeout(r, ms));

  /** Scroll to it and light it up. Hidden because the switch above is off:
   *  that switch is shown instead, and a line says so. */
  async function _spot(el, label, wait = 2) {
    for (let i = 0; i < wait && !_visible(el); i++) await _wait(100);
    let at = el;
    while (at && !_visible(at)) {
      let top = at;
      while (top.parentElement && !_visible(top.parentElement)) top = top.parentElement;
      at = top.previousElementSibling || top.parentElement;
    }
    if (!at) return;
    if (at !== el) showToast(t('nsearch.depends', label));
    at.scrollIntoView({ block: 'center' });
    document.querySelectorAll('.search-spot').forEach(x => x.classList.remove('search-spot'));
    at.classList.add('search-spot');
    setTimeout(() => at.classList.remove('search-spot'), 3000);
    if (at === el) (el.control || el).focus?.({ preventScroll: true });
  }

  const _FORM = { config: ['config-form', () => 'configuration.nix'],
                  flake:  ['flake-form',  () => 'flake.nix'],
                  hm:     ['panel-hm',    () => document.querySelector('.tree-file[data-file-type="hm"]')?.dataset.path] };

  async function _toField(kind, find, label) {
    const [formId, file] = _FORM[kind];
    const form = document.getElementById(formId);
    // The open file when it has this panel (a host's), else the main one.
    if (form.classList.contains('hidden')) {
      const path = file();
      await Sidebar.selectFile(path, path.split('/').pop());
      if (form.classList.contains('hidden')) {
        // Saving what was open failed (already said), or it is in text mode.
        if (Sidebar.getActiveFile()?.path === path) showToast(t('nsearch.noPanel', path));
        return;
      }
    }
    const el = find(), sec = el?.closest('section.collapsible');
    if (!el) return;
    sec?.classList.remove('sec-hidden');              // the section filter
    if (sec?.classList.contains('collapsed')) toggleSection(sec.dataset.section, { scroll: false });
    await _spot(el, label);
  }

  async function _toSetting(tab, subBtn, row, label) {
    if (document.getElementById('admin-overlay').classList.contains('hidden')) openAdmin();
    _switchAdminTab(tab);
    subBtn?.click();
    row.closest('.settings-group')?.classList.remove('collapsed');
    await _spot(row, label, 15);         // some rows show once the server has answered
  }

  /** The menu opens with the entry lit up; pressing it stays the user's. */
  async function _toMenu(btn, drop, entry) {
    await _wait(0);         // past this click, which closes open menus
    if (document.getElementById(drop).classList.contains('hidden')) document.getElementById(btn).click();
    await _spot(entry, '');
  }

  // ── Searching ─────────────────────────────────────────────────────────────

  function _clip(text, word) {
    const flat = text.replace(/\s+/g, ' ').trim();
    if (flat.length <= CLIP) return flat;
    const from = Math.max(0, Math.min(flat.toLowerCase().indexOf(word) - CLIP / 3, flat.length - CLIP));
    return `${from ? '… ' : ''}${flat.slice(from, from + CLIP).trim()}${from + CLIP < flat.length ? ' …' : ''}`;
  }

  /** Every word of the query, anywhere in the entry; names come first. The
   *  detail beside the name says why an entry is there. Same rule as
   *  terminal/app.py nico_matches. */
  function _match(entries, q) {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    const groups = new Map();
    for (const e of entries) {
      const name = e.label.toLowerCase(), all = [name, ...e.texts.map(x => x.toLowerCase())];
      if (!words.every(w => all.some(x => x.includes(w)))) continue;
      const miss = words.find(w => !name.includes(w));
      const why = miss ? e.texts.find(x => x.toLowerCase().includes(miss)) : e.texts[0];
      if (!groups.has(e.group)) groups.set(e.group, []);
      groups.get(e.group).push({ rank: miss ? 1 : 0, text: e.label, detail: _clip(why || '', miss || ''),
                                 pick: () => { SearchWin.close(); e.go(); } });
    }
    return [...groups].map(([title, rows]) => ({ title, note: '', rows: rows.sort((a, b) => a.rank - b.rank) }));
  }

  async function _entries() {
    const data = await _load();
    return [..._panelEntries('config-form', 'config', data),
      ...(document.querySelector('.tree-file[data-path="flake.nix"]') ? _panelEntries('flake-form', 'flake', data) : []),
      ..._hmEntries(data), ..._adminEntries(), ..._menuEntries()];
  }

  async function open() {
    const entries = await _entries();
    const last = (q = null) => csrfFetch(`/api/search/last?of=nico${q === null ? '' : `&q=${encodeURIComponent(q)}`}`)
      .then(r => r.json());
    return SearchWin.open({
      key: 'nico',
      title: t('nsearch.title'),
      placeholder: t('nsearch.placeholder'),
      words: true,
      last,
      run: async q => {
        last(q).catch(() => {});
        const groups = _match(entries, q);
        const n = groups.reduce((sum, g) => sum + g.rows.length, 0);
        return { groups, status: n ? t('csearch.hits', n) : t('csearch.none', q) };
      },
    });
  }

  /** The panel field that writes this NixOS option (field_options.json), as
   *  an entry with go(), or null. For the search in the options. */
  async function fieldFor(option) {
    if (Sidebar.isPro()) return null;            // text mode without panel
    const data = await _load();
    return (await _entries()).find(e => Object.entries(data.options).some(([id, v]) =>
      id === e.id && _flat(v).includes(option))) || null;
  }

  return { open, fieldFor, clip: _clip, _entries };      // _entries: for the browser test
})();
