/** NiCo frontend — the search window of the Tools menu. Classic script sharing the global scope.
 *
 * SearchWin is only the window: field, tick boxes, status line, result list.
 * What is searched comes as a description: the config (below), NiCo's own
 * settings (nicosearch.js), the options (optionsearch.js):
 *
 *   key          remembers list and scroll position per search
 *   title        heading
 *   placeholder  of the field
 *   options      [{key, label}] tick boxes
 *   note()       a line above the results, or ''; a warning unless `quiet`
 *   words        the words of the term count one by one: each is marked
 *   last()       → {q, …options}: the last search, from the server
 *   run(q, on, say) – say(text) shows a line while it works
 *                → {status, groups: [{title, note, rows}]} or {error};
 *                a row: {label, text, pick} – pick() on a click, null = no target;
 *                a group may say in `why` that it could not be searched;
 *                with `detail` instead of a label: a name and a line beside it
 */
'use strict';

const SearchWin = (() => {
  const $ = id => document.getElementById(id);
  let spec = null;
  let seq  = 0;             // a slow earlier search never overwrites a newer one
  const seen = {};          // per spec.key: {sig, top, row}

  /** The terms marked in a text; everything escaped. */
  function _mark(text, terms) {
    const re = terms.filter(Boolean).sort((a, b) => b.length - a.length)
      .map(w => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|');
    if (!re) return escHtml(text);
    return text.split(new RegExp(`(${re})`, 'gi')).map((part, i) =>
      i % 2 ? `<mark class="searchwin-mark">${escHtml(part)}</mark>` : escHtml(part)).join('');
  }

  function _ticked() {
    const on = {};
    document.querySelectorAll('#searchwin-options input').forEach(cb => { on[cb.dataset.key] = cb.checked; });
    return on;
  }

  async function run() {
    const q = $('searchwin-input').value.trim();
    const box = $('searchwin-results'), status = $('searchwin-status');
    const mine = ++seq, cur = spec, on = _ticked();
    if (!q) { box.innerHTML = ''; status.textContent = ''; return; }
    const terms = cur.words ? q.split(/\s+/) : [q];
    const say = text => { if (mine === seq && spec === cur) { box.innerHTML = ''; status.textContent = text; } };
    const res = await cur.run(q, on, say).catch(() => ({ error: t('toast.error') }));
    if (mine !== seq || spec !== cur) return;
    box.innerHTML = '';
    status.textContent = res.error || res.status;
    const sig = JSON.stringify([q, on]);
    if (seen[cur.key]?.sig !== sig) seen[cur.key] = { sig, top: 0, row: null };
    const mem = seen[cur.key];
    for (const g of res.groups || []) {
      const h = document.createElement('div');
      h.className = 'searchwin-group';
      h.innerHTML = `<span>${_mark(g.title, g.markTitle ? terms : [])}</span><span class="hint">${escHtml(g.note || '')}</span>`;
      box.appendChild(h);
      if (g.why) {
        const w = document.createElement('div');
        w.className = 'searchwin-why';
        w.textContent = g.why;
        box.appendChild(w);
      }
      for (const r of g.rows) {
        const id = `${g.title}|${r.label}|${r.text}`;
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'searchwin-hit' + (mem.row === id ? ' visited' : '');
        b.disabled = !r.pick;
        b.innerHTML = r.detail === undefined
          ? `<span class="searchwin-label">${escHtml(r.label || '')}</span><code>${_mark(r.text, terms)}</code>`
          : `<span class="searchwin-name">${_mark(r.text, terms)}</span><span class="hint">${_mark(r.detail, terms)}</span>`;
        b.addEventListener('click', () => {
          mem.row = id;
          mem.top = box.scrollTop;
          box.querySelectorAll('.visited').forEach(el => el.classList.remove('visited'));
          b.classList.add('visited');
          r.pick();
        });
        box.appendChild(b);
      }
    }
    box.scrollTop = mem.top;
  }

  async function open(s) {
    spec = s;
    seq++;
    const input = $('searchwin-input');
    $('searchwin-title').textContent = s.title;
    input.placeholder = s.placeholder;
    $('searchwin-results').innerHTML = '';
    $('searchwin-status').textContent = '';
    const note = s.note?.() || '';
    $('searchwin-note').textContent = note;
    $('searchwin-note').classList.toggle('hidden', !note);
    $('searchwin-note').classList.toggle('quiet', !!s.quiet);
    const last = await s.last().catch(() => null) || {};
    if (spec !== s) return;
    input.value = last.q || '';
    $('searchwin-options').innerHTML = (s.options || []).map(o => `
      <label class="toggle-row">
        <span>${escHtml(o.label)}</span>
        <span class="toggle-wrap">
          <input type="checkbox" data-key="${o.key}"${last[o.key] ? ' checked' : ''}>
          <span class="toggle-track"><span class="toggle-thumb"></span></span>
        </span>
      </label>`).join('');
    // A tick changes what the list means: search again at once.
    document.querySelectorAll('#searchwin-options input').forEach(cb => cb.addEventListener('change', run));
    $('searchwin-overlay').classList.remove('hidden');
    input.focus();
    input.select();
    if (input.value) await run();
  }

  function close() {
    seq++;
    spec = null;
    $('searchwin-overlay').classList.add('hidden');
  }

  function init() {
    $('searchwin-go').addEventListener('click', run);
    $('searchwin-close').addEventListener('click', close);
    $('searchwin-input').addEventListener('keydown', e => {
      if (e.key === 'Enter')  { e.preventDefault(); run(); }
      if (e.key === 'Escape') close();
    });
  }

  return { init, open, close };
})();

// ── Config durchsuchen (configsearch.py, Martin 2026-12-31) ────────────────

function openConfigSearch() {
  const get = url => csrfFetch(url).then(r => r.json());

  async function show(f, q, hit) {
    if (f.view === 'editor') {
      SearchWin.close();
      await Sidebar.revealHit(f.path, q, hit);
      return;
    }
    // No editor for it in NiCo: to read, above the list.
    const d = await get(`/api/search/file?path=${encodeURIComponent(f.path)}`).catch(() => null);
    if (!d || d.error) { showToast(tErr(d?.error) || t('toast.error'), 'error'); return; }
    const rows = d.content.split('\n').map((l, i) =>
      `<span class="searchwin-no">${i + 1}</span>${escHtml(l)}`);
    if (hit) rows[hit.line - 1] = `<span class="searchwin-at">${rows[hit.line - 1] || ''}</span>`;
    openViewer(`${f.path} (${t('csearch.readOnly')})`, `<div class="searchwin-file">${rows.join('\n')}</div>`);
    document.querySelector('#viewer-content .searchwin-at')?.scrollIntoView({ block: 'center' });
  }

  return SearchWin.open({
    key: 'config',
    title: t('csearch.title'),
    placeholder: t('csearch.placeholder'),
    options: [{ key: 'lock',  label: t('csearch.optLock') },
              { key: 'other', label: t('csearch.optOther') }],
    note: () => Sidebar.hasUnsaved() ? t('csearch.unsaved') : '',
    last: () => get('/api/search/last'),
    run: async (q, on) => {
      const d = await get(`/api/search?q=${encodeURIComponent(q)}&lock=${on.lock ? 1 : 0}&other=${on.other ? 1 : 0}`);
      if (d.error) return { error: tErr(d.error) };
      const ro = f => f.view === 'viewer' ? t('csearch.readOnly') : '';
      const groups = [];
      if (d.names.length) {
        groups.push({ title: t('csearch.names'), note: String(d.names.length), rows: d.names.map(f => ({
          label: '', text: f.path, pick: f.view ? () => show(f, q, null) : null })) });
      }
      for (const f of d.files) {
        if (!f.lines.length) continue;           // beyond the listed lines
        groups.push({ title: f.path, note: [t('csearch.hits', f.count), ro(f)].filter(Boolean).join(' · '),
          rows: f.lines.map(l => ({ label: t('csearch.line', l.line), text: l.text,
                                    pick: () => show(f, q, l) })) });
      }
      const status = !groups.length ? t('csearch.none', q) : t('csearch.summary', d.total, d.files.length);
      return { groups, status: [status, d.truncated ? t('csearch.truncated') : '',
        d.skipped.length ? t('csearch.skipped', d.skipped.length) : ''].filter(Boolean).join(' · ') };
    },
  });
}
