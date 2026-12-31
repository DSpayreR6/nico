/** NiCo frontend — Tools → "Optionen durchsuchen". Classic script sharing the global scope.
 *
 * Searches name and description of every NixOS and Home Manager option of
 * the config (Martin, 2026-12-31), in the list of the option info
 * (optionlist.py), so with the same release and for the host chosen in NiCo.
 * A match opens type, default, example and description, to read and to copy
 * its name or a whole line of Nix, with <user-input> where a value is missing
 * (userinput.py); where the panel has a field for it, a button leads there. The
 * config is not touched. Same in NiCo Terminal (_option_search).
 */
'use strict';

async function openOptionSearch() {
  if (!(await OptionInfo.state()).allowed && !(await OptionInfo.ask(t('osearch.askText')))) return;

  const KINDS = [['nixos', 'NixOS'], ['hm', 'Home Manager']];
  const post = body => csrfFetch('/api/options/search', { method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...body, host: OptionInfo.host() }) }).then(r => r.json());
  const noList = {};        // kind → why this config has none; asked once per window

  async function show(opt, kind) {
    const field = kind === 'nixos' ? await NicoSearch.fieldFor(opt.name) : null;
    const copy = (label, text, done) => ({ label: t(label), run: () => navigator.clipboard.writeText(text).then(
      () => showToast(t(done), 'success'), () => showToast(t('toast.error'), 'error')) });
    const buttons = [copy('osearch.copy', opt.name, 'osearch.copied')];
    // Not for an option that is read only: it cannot be set.
    if (opt.line) buttons.push(copy('osearch.copyLine', opt.line, 'osearch.copiedLine'));
    if (field) buttons.push({ label: t('osearch.toPanel'), run: () => { closeViewer(); SearchWin.close(); field.go(); } });
    openViewer(t(kind === 'hm' ? 'osearch.oneHm' : 'osearch.one'),
      `<div class="opt-info">${OptionInfo.optHtml(opt)}</div>` + (opt.line
        ? `<div class="opt-line"><span class="opt-info-label">${escHtml(t('osearch.line'))}</span>` +
          '<pre class="code-view"><code class="language-nix"></code></pre></div>' : ''), { list: true, buttons });
    if (opt.line) highlightCode(document.querySelector('#viewer-content .opt-line code'), opt.line);
  }

  async function ask(kind, q, say) {
    if (noList[kind]) return { error: noList[kind] };
    let d = await post({ kind, q });
    if (d.stale) {
      say(t('optInfo.building'));
      const code = await OptionInfo.need(kind);
      if (code === 'ERR_OPT_NO_HM') noList[kind] = code;
      d = code ? { error: code } : await post({ kind, q });
    }
    return d;
  }

  return SearchWin.open({
    key: 'options',
    title: t('osearch.title'),
    placeholder: t('osearch.placeholder'),
    options: KINDS.map(([key, label]) => ({ key, label })),
    note: () => t('osearch.note'),
    quiet: true,
    words: true,
    last: () => csrfFetch('/api/search/last?of=options').then(r => r.json()),
    run: async (q, on, say) => {
      csrfFetch(`/api/search/last?of=options&q=${encodeURIComponent(q)}&nixos=${on.nixos ? 1 : 0}&hm=${on.hm ? 1 : 0}`).catch(() => {});
      const kinds = KINDS.filter(([k]) => on[k]);
      if (!kinds.length) return { error: t('osearch.noArea') };
      const words = q.toLowerCase().split(/\s+/), groups = [], failed = [];
      let total = 0, host = '', cut = false;
      for (const [kind, title] of kinds) {
        const d = await ask(kind, q, say);
        if (d.error) { failed.push(d.error); groups.push({ title, note: '', why: tErr(d.error), rows: [] }); continue; }
        host = d.host;
        total += d.total;
        cut ||= d.total > d.rows.length;
        if (d.total) groups.push({ title, note: t('csearch.hits', d.total), rows: d.rows.map(o => {
          const miss = words.find(w => !o.name.toLowerCase().includes(w)) || '';
          return { text: o.name, detail: NicoSearch.clip(OptionInfo.plain(o.description), miss), pick: () => show(o, kind) };
        }) });
      }
      if (failed.length === kinds.length) return { groups, status: '' };
      return { groups, status: [total ? t('csearch.hits', total) : t('csearch.none', q),
        host ? `Host: ${host}` : '', cut ? t('osearch.truncated') : ''].filter(Boolean).join(' · ') };
    },
  });
}
