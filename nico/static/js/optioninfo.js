// ── Option info in the text mode and the brick editor ──────────────────────
// Stage 1 of "suggestions for options" (Martin, 2026-12-18): the mouse
// resting on an option for half a second, or F1 at the caret, shows type,
// default, example and description of that option; Escape, typing or moving
// away closes it. The list comes from the config itself (optionlist.py) and
// needs the release read_host_options – asked once, yes or no, when the text
// mode or the brick editor first opens. Description text stays English as
// NixOS ships it; the labels are translated.
//
// Which option: found by walking back from the spot over the open braces
// and reading the name before each (stage 0, hinweisliste.txt) – tree-sitter
// cannot place half-typed text. Positions in pixels are computed from the
// textarea (monospace, no wrapping), not read from the colored layer, so
// they hold even before that layer has followed a scroll.

const OptionInfo = (() => {
  const HOVER_MS = 500;
  const WAIT_MS  = 300;     // a build answered faster shows no wait window

  // ── Text analysis ─────────────────────────────────────────────────────
  const NAME = String.raw`(?:[A-Za-z_][\w'-]*|"[^"\n]*"|\$x*)`;
  const PATH = `${NAME}(?:\\s*\\.\\s*${NAME})*`;
  const RE_PATH_BEFORE = new RegExp(`(${PATH})\\s*=\\s*$`);
  // What may stand between `name =` and its `{` or `[`.
  const RE_WRAP = /(?:\s*(?:lib\s*\.\s*)?(?:mkIf\s+(?:\([^()]*\)|[\w.!]+)|mkDefault|mkForce|mkMerge|mkBefore|mkAfter|mkOverride\s+\d+|mkOrder\s+\d+)|\s*with\s+[\w.]+\s*;|\s*rec)*\s*$/;
  const RE_TOKEN = new RegExp(PATH, 'g');

  /** Comments to spaces; inside strings only the characters that steer the
   *  walk ({ } ; = #) and ${…} interpolations (to "$xxx"), so a quoted name
   *  stays readable. Same length as the text: positions stay. */
  function blank(text) {
    const out = text.split('');
    const n = text.length;
    const interp = j => {          // text[j..] starts with "${"
      let d = 0;
      for (let k = j; k < n; k++) {
        if (text[k] === '{') d++;
        else if (text[k] === '}' && --d === 0) {
          for (let m = j; m <= k; m++) if (text[m] !== '\n') out[m] = m === j ? '$' : 'x';
          return k + 1;
        }
      }
      return n;
    };
    let i = 0;
    while (i < n) {
      const c = text[i];
      if (c === '#') {
        while (i < n && text[i] !== '\n') out[i++] = ' ';
      } else if (text.startsWith('/*', i)) {
        let j = text.indexOf('*/', i + 2); j = j < 0 ? n : j + 2;
        for (let k = i; k < j; k++) if (text[k] !== '\n') out[k] = ' ';
        i = j;
      } else if (text.startsWith("''", i) || c === '"') {
        const dl = c === "'" ? 2 : 1;
        let j = i + dl;
        while (j < n && !(dl === 2 ? text.startsWith("''", j) && !text.startsWith("'''", j) : text[j] === '"')) {
          if (text.startsWith('${', j)) { j = interp(j); continue; }
          if (dl === 2 && text.startsWith("'''", j)) { j += 3; continue; }
          if ('{};=#'.includes(text[j])) out[j] = ' ';
          j += (dl === 1 && text[j] === '\\') ? 2 : 1;
        }
        i = j + dl;
      } else if (text.startsWith('${', i)) {
        i = interp(i);
      } else {
        i++;
      }
    }
    return out.join('');
  }

  const squash = s => s.replace(/\s+/g, '');

  /** The dotted name at `pos` in one line of the blanked text:
   *  { start, end } or null. */
  function tokenAt(b, pos) {
    const ls = b.lastIndexOf('\n', pos - 1) + 1;
    let le = b.indexOf('\n', pos); if (le < 0) le = b.length;
    const line = b.slice(ls, le);
    RE_TOKEN.lastIndex = 0;
    let m;
    while ((m = RE_TOKEN.exec(line))) {
      const s = ls + m.index, e = s + m[0].length;
      if (pos >= s && pos <= e) return { start: s, end: e };
      if (m[0].length === 0) RE_TOKEN.lastIndex++;
    }
    return null;
  }

  /** Path parts of the attribute sets enclosing `pos`, outermost first.
   *  Each open `{` adds the name before it; an open `[` adds "*" (a list
   *  of submodules, `swapDevices.*.device`) unless it is mkMerge's list. */
  function prefixAt(b, pos) {
    const parts = [];
    let depth = 0;
    for (let i = pos - 1; i >= 0; i--) {
      const c = b[i];
      if (c === '}' || c === ']' || c === ')') { depth++; continue; }
      if (c === '(') { if (depth) depth--; continue; }
      if (c !== '{' && c !== '[') continue;
      if (depth) { depth--; continue; }
      let before = b.slice(0, i);
      if (/:\s*$/.test(before)) break;               // a function body: a module's top
      const wrap = before.match(RE_WRAP);
      const merge = wrap && /mkMerge/.test(wrap[0]);
      if (wrap) before = before.slice(0, before.length - wrap[0].length);
      if (c === '[') {
        const m = before.match(RE_PATH_BEFORE);
        if (m) { parts.unshift(merge ? squash(m[1]) : squash(m[1]) + '.*'); i = m.index; }
        else if (!merge) parts.unshift('*');
        continue;
      }
      const m = before.match(RE_PATH_BEFORE);
      if (m) { parts.unshift(squash(m[1])); i = m.index; }
      else if (/\[\s*$/.test(before) && !merge) { /* list element: "*" added by the [ */ }
    }
    return parts.join('.').split('.').filter(Boolean);
  }

  /** The option path at `pos` of `text`: { path, kind, start, end } or null.
   *  kind 'hm' inside `home-manager.users.<n>` / `home-manager.sharedModules`,
   *  else 'auto' (the server decides by the file). */
  function pathAt(text, pos) {
    const b = blank(text);
    let tok = tokenAt(b, pos) || (pos > 0 ? tokenAt(b, pos - 1) : null);
    if (!tok) return null;
    // Name or value? A name stands at a line start or after ; or { – with
    // or without its = yet, it may be half typed. On the value side the
    // binding's name counts.
    let k = tok.start - 1;
    while (k >= 0 && (b[k] === ' ' || b[k] === '\t')) k--;
    const nameSide = k < 0 || ';{\n'.includes(b[k]);
    let own;
    if (nameSide) {
      own = squash(b.slice(tok.start, tok.end));
    } else {
      // The binding whose value this is: the last `name =` before the token
      // at the same depth.
      const m = b.slice(0, tok.start).match(new RegExp(`(${PATH})\\s*=[^;{}]*$`));
      if (!m) return null;
      own = squash(m[1]);
      tok = { start: m.index, end: m.index + m[1].length, value: tok };
    }
    let parts = [...prefixAt(b, tok.start), ...own.split('.')];
    if (parts[0] === 'config') parts = parts.slice(1);
    let kind = 'auto';
    if (parts[0] === 'home-manager' && parts[1] === 'users' && parts.length > 3) {
      parts = parts.slice(3); kind = 'hm';
    } else if (parts[0] === 'home-manager' && parts[1] === 'sharedModules' && parts.length > 3) {
      parts = parts.slice(3); kind = 'hm';
    }
    if (!parts.length || parts.some(p => p.startsWith('$'))) return null;
    const span = tok.value || tok;
    return { path: parts.join('.'), kind, start: span.start, end: span.end };
  }

  // ── Pixels ────────────────────────────────────────────────────────────
  function metrics(ta) {
    const cs = getComputedStyle(ta);
    const probe = document.createElement('span');
    probe.style.cssText = `font:${cs.font};white-space:pre;position:absolute;visibility:hidden`;
    probe.textContent = 'x'.repeat(100);
    document.body.appendChild(probe);
    const cw = probe.getBoundingClientRect().width / 100;
    probe.remove();
    return { cs, cw, lh: parseFloat(cs.lineHeight) || 21.45,
             tab: parseInt(cs.tabSize, 10) || 2 };
  }

  /** Character index under a mouse position, or -1. */
  function indexAtPoint(ta, x, y) {
    const { cs, cw, lh, tab } = metrics(ta);
    const r = ta.getBoundingClientRect();
    const line = Math.floor((y - r.top - ta.clientTop - parseFloat(cs.paddingTop) + ta.scrollTop) / lh);
    const vcol = Math.floor((x - r.left - ta.clientLeft - parseFloat(cs.paddingLeft) + ta.scrollLeft) / cw);
    const lines = ta.value.split('\n');
    if (line < 0 || line >= lines.length || vcol < 0) return -1;
    let off = 0;
    for (let i = 0; i < line; i++) off += lines[i].length + 1;
    let v = 0;
    const s = lines[line];
    for (let i = 0; i < s.length; i++) {
      const w = s[i] === '\t' ? tab - (v % tab) : 1;
      if (vcol < v + w) return off + i;
      v += w;
    }
    return -1;                                      // beyond the line's end
  }

  /** Screen position of character `pos`: { x, y, lh, inside }. */
  function pointOfIndex(ta, pos) {
    const { cs, cw, lh, tab } = metrics(ta);
    const r = ta.getBoundingClientRect();
    const before = ta.value.slice(0, pos).split('\n');
    const s = before[before.length - 1];
    let v = 0;
    for (const ch of s) v += ch === '\t' ? tab - (v % tab) : 1;
    const x = r.left + ta.clientLeft + parseFloat(cs.paddingLeft) + v * cw - ta.scrollLeft;
    const y = r.top + ta.clientTop + parseFloat(cs.paddingTop) + (before.length - 1) * lh - ta.scrollTop;
    const inside = x >= r.left && x <= r.left + ta.clientWidth && y >= r.top && y <= r.top + ta.clientHeight;
    return { x: Math.min(Math.max(x, r.left), r.left + ta.clientWidth), y, lh, inside };
  }

  // ── Server ────────────────────────────────────────────────────────────
  let _state = null;            // { allowed, asked }
  let _asking = null;           // the open question, shared by all editors
  const _ready = new Set();     // kind|file keys with a list on the server
  let _errorShown = false;

  async function state() {
    if (_state) return _state;
    try { _state = await (await csrfFetch('/api/options/state')).json(); }
    catch { _state = { allowed: false, asked: true }; }
    return _state;
  }

  /** The one question (Martin, 2026-12-18): yes = suggestions on and
   *  reading outside allowed, no = off; asked once, changeable in the
   *  settings. Resolves the answer. */
  async function ask() {
    if (_asking) return _asking;
    _asking = (async () => {
      const flow = openFlowDialog(t('optInfo.askTitle'));
      const v = await flow.step({ text: t('optInfo.askText'), buttons: [
        { label: t('optInfo.askNo'),  value: 'no' },
        { label: t('optInfo.askYes'), value: 'yes', primary: true }] });
      flow.close();
      const yes = v === 'yes';
      try {
        await csrfFetch('/api/options/answer', { method: 'POST',
          headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ yes }) });
      } catch { /* the question comes again next time */ }
      _state = { allowed: yes, asked: true };
      document.querySelectorAll('input[data-host-read-setting="read_host_options"]')
        .forEach(cb => { cb.checked = yes; });
      return yes;
    })();
    try { return await _asking; } finally { _asking = null; }
  }

  function _host() { return typeof _activeHost === 'string' ? _activeHost : ''; }

  function _fail(code) {
    if (code === 'ERR_HOST_READ_OFF') { _state = { allowed: false, asked: true }; return; }
    if (_errorShown) return;            // once per page, not on every hover
    _errorShown = true;
    showToast(tErr(code), 'error');
  }

  /** Make sure the server has a list for this kind/file; the first build
   *  shows a wait window (no cancel – 1–3 s). */
  async function prepare(kind, file) {
    const key = `${kind}|${kind === 'auto' ? file : ''}|${_host()}`;
    if (_ready.has(key)) return true;
    let flow = null;
    const timer = setTimeout(() => {
      flow = openFlowDialog(t('optInfo.waitTitle'));
      flow.busy(t('optInfo.wait'));
    }, WAIT_MS);
    try {
      const r = await csrfFetch('/api/options/prepare', { method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ kind, file, host: _host() }) });
      const d = await r.json();
      if (d.error) { _fail(d.error); return false; }
      _ready.add(key);
      return true;
    } catch { _fail(''); return false; }
    finally { clearTimeout(timer); flow?.close(); }
  }

  async function lookup(path, kind, file) {
    const ask = () => csrfFetch('/api/options/info', { method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path, kind, file, host: _host() }) }).then(r => r.json());
    try {
      let d = await ask();
      if (d.stale) {
        _ready.clear();
        if (!await prepare(kind, file)) return null;
        d = await ask();
      }
      if (d.error) { _fail(d.error); return null; }
      return d.option || null;
    } catch { return null; }
  }

  // ── The window ────────────────────────────────────────────────────────
  let _pop = null, _popFor = null;

  function hide() { _pop?.remove(); _pop = null; _popFor = null; }

  /** Description as NixOS writes it (Markdown): paragraphs, `code`, ```
   *  blocks and {option}`x` / {var}`x` roles; everything escaped first. */
  function renderDescription(md) {
    const esc = escHtml(md || '').trim();
    if (!esc) return '';
    return esc.split(/\n{2,}/).map(par => {
      if (/^```/.test(par)) return `<pre class="opt-info-code">${par.replace(/^```\w*\n?|```$/g, '')}</pre>`;
      const html = par
        .replace(/\{(?:option|var|env|command|file|manpage)\}`([^`]*)`/g, '<code>$1</code>')
        .replace(/`([^`]+)`/g, '<code>$1</code>')
        .replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g, '$1');
      return `<p>${html}</p>`;
    }).join('');
  }

  function show(opt, x, y, lh) {
    hide();
    const row = (label, value, code) => value == null || value === '' ? '' :
      `<div class="opt-info-row"><span class="opt-info-label">${escHtml(t(label))}</span>` +
      (code ? `<pre class="opt-info-code">${escHtml(value)}</pre>` : `<span>${escHtml(value)}</span>`) + '</div>';
    _pop = document.createElement('div');
    _pop.className = 'info-tip-popup opt-info';
    _pop.setAttribute('role', 'tooltip');
    _pop.innerHTML =
      `<div class="opt-info-name">${escHtml(opt.name)}${opt.readOnly ? ` <span class="opt-info-ro">${escHtml(t('optInfo.readOnly'))}</span>` : ''}</div>` +
      row('optInfo.type', opt.type) +
      row('optInfo.default', opt.default, true) +
      row('optInfo.example', opt.example, true) +
      (opt.description ? `<div class="opt-info-desc">${renderDescription(opt.description)}</div>` : '');
    document.body.appendChild(_pop);
    // Below the line, kept inside the window; above it when there is no room.
    const w = _pop.offsetWidth, h = _pop.offsetHeight;
    let left = Math.min(x, window.innerWidth - w - 8);
    let top = y + lh + 4;
    if (top + h > window.innerHeight - 8) top = Math.max(8, y - h - 4);
    _pop.style.left = `${Math.max(8, left)}px`;
    _pop.style.top = `${top}px`;
  }

  async function showAt(ta, pos, fileOf, anchor) {
    const hit = pathAt(ta.value, pos);
    if (!hit) { hide(); return; }
    const key = `${hit.path}|${hit.start}`;
    if (_pop && _popFor === key) return;
    const st = await state();
    if (!st.allowed) return;
    const file = fileOf?.() || '';
    const opt = await lookup(hit.path, hit.kind, file);
    if (!opt) { hide(); return; }
    const p = anchor || pointOfIndex(ta, hit.start);
    show(opt, p.x, p.y, p.lh);
    _popFor = key;
  }

  // ── Wiring ────────────────────────────────────────────────────────────
  /** Called by attachColoredEditor for every editor. fileOf(): the file
   *  the text belongs to, relative to the config (for NixOS vs HM). */
  function attach(ta, fileOf) {
    if (ta.dataset.optInfo) return;
    ta.dataset.optInfo = '1';
    let timer = null, lastIdx = -1;

    ta.addEventListener('mousemove', e => {
      const idx = indexAtPoint(ta, e.clientX, e.clientY);
      if (idx === lastIdx) return;
      lastIdx = idx;
      clearTimeout(timer);
      if (_pop) {
        const hit = idx >= 0 ? pathAt(ta.value, idx) : null;
        if (!hit || `${hit.path}|${hit.start}` !== _popFor) hide();
      }
      if (idx < 0) return;
      timer = setTimeout(() => {
        const { lh } = metrics(ta);
        showAt(ta, idx, fileOf, { x: e.clientX, y: e.clientY - lh / 2, lh });
      }, HOVER_MS);
    });
    ta.addEventListener('mouseleave', e => {
      clearTimeout(timer); lastIdx = -1;
      if (!_pop?.contains(e.relatedTarget)) hide();
    });
    ta.addEventListener('keydown', e => {
      if (e.key === 'F1') {
        e.preventDefault();
        clearTimeout(timer);
        const pos = ta.selectionStart;
        const p = pointOfIndex(ta, pos);
        showAt(ta, pos, fileOf, p);
        return;
      }
      if (e.key === 'Escape' && _pop) { e.preventDefault(); e.stopPropagation(); hide(); return; }
      if (_pop && !['Shift', 'Control', 'Alt', 'Meta'].includes(e.key)) hide();
    });
    ta.addEventListener('scroll', hide);
    ta.addEventListener('blur', () => setTimeout(() => {
      if (!_pop?.matches(':hover')) hide();
    }, 0));

    // The one question when an editor opens for the first time; a yes
    // builds the list right away (with its wait window).
    state().then(async st => {
      if (!st.asked) {
        const caret = [ta.selectionStart, ta.selectionEnd];
        const yes = await ask();
        // Back to typing where the window interrupted it.
        if (ta.isConnected) {
          ta.focus({ preventScroll: true });
          ta.setSelectionRange(...caret);
        }
        if (yes) prepare('auto', fileOf?.() || '');
      } else if (st.allowed) {
        prepare('auto', fileOf?.() || '');
      }
    });
  }

  window.addEventListener('scroll', hide, true);

  return { attach, pathAt, hide, _reset() { _state = null; _ready.clear(); _errorShown = false; } };
})();
