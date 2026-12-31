// ── Option info in the text mode and the brick editor ──────────────────────
// Stage 1 of "suggestions for options" (Martin, 2026-12-18): the mouse
// resting on an option for half a second, or F1 at the caret, shows type,
// default, example and description of that option; Escape, typing or moving
// away closes it. The list comes from the config itself (optionlist.py) and
// needs the release read_host_options – asked once, yes or no, when the text
// mode or the brick editor first opens. Description text stays English as
// NixOS ships it; the labels are translated. Stage 2 (same list, same
// release): suggestions while a name is typed – see "Suggestions" below.
//
// Which option: found by walking back from the spot over the open braces
// and reading the name before each (stage 0, hinweisliste.txt) – tree-sitter
// cannot place half-typed text. Positions in pixels are computed from the
// textarea (monospace, no wrapping), not read from the colored layer, so
// they hold even before that layer has followed a scroll.

const OptionInfo = (() => {
  const HOVER_MS = 500;
  const NOTE_MS  = 300;     // a build answered faster shows no message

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
  function blank(text, strings = null) {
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
        strings?.push([i, j + dl]);   // [opening quote, after the closing one)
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

  const RE_TYPED = new RegExp(`((?:${NAME}\\s*\\.\\s*)*)([A-Za-z_][\\w'-]*)?$`);

  /** Stage 2: what is being typed at `pos` on the name side of a binding –
   *  { prefix, partial, kind, start } or null. prefix: the path the new
   *  name goes under (enclosing sets plus what is typed before the last
   *  dot), partial: the letters of the last name so far, start: where
   *  they begin. Only at the end of a name, never in a string or comment.
   *  empty: also where nothing is typed yet (Ctrl+Space asks for it). */
  function completionAt(text, pos, empty = false) {
    const strings = [];
    const b = blank(text, strings);
    if (/[\w'-]/.test(b[pos] || '')) return null;           // inside a name
    if (strings.some(([s, e]) => pos > s && pos < e)) return null;
    const ls = b.lastIndexOf('\n', pos - 1) + 1;
    const m = b.slice(ls, pos).match(RE_TYPED);
    if (!m || (!empty && (!m[0] || (!m[2] && !m[1])))) return null;
    const typedStart = ls + m.index;
    let k = typedStart - 1;
    while (k >= 0 && (b[k] === ' ' || b[k] === '\t')) k--;
    if (!(k < 0 || ';{\n'.includes(b[k]))) return null;      // value side
    const partial = m[2] || '';
    const typed = squash(m[1]).split('.').filter(Boolean);
    let parts = [...prefixAt(b, typedStart), ...typed];
    if (parts[0] === 'config') parts = parts.slice(1);
    let kind = 'auto';
    if (parts[0] === 'home-manager' && ['users', 'sharedModules'].includes(parts[1]) && parts.length >= 3) {
      parts = parts.slice(3); kind = 'hm';
    }
    if (parts.some(p => p.startsWith('$'))) return null;
    return { prefix: parts.join('.'), partial, kind, start: pos - partial.length };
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
  async function ask(text = t('optInfo.askText')) {
    if (_asking) return _asking;
    _asking = (async () => {
      const flow = openFlowDialog(t('optInfo.askTitle'));
      const v = await flow.step({ text, buttons: [
        { label: t('optInfo.askNo'),  value: 'no' },
        { label: t('optInfo.askYes'), value: 'yes', primary: true }] });
      flow.close();
      const yes = v === 'yes';
      try {
        await csrfFetch('/api/options/answer', { method: 'POST',
          headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ yes }) });
      } catch { /* the question comes again next time */ }
      _state = { allowed: yes, asked: true };
      document.querySelectorAll('input[data-setting="read_host_options"]')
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

  /** Make sure the server has a list for this kind/file. Never waited
   *  for by typing, F1 or the mouse (Martin, 2026-12-18: a wait window per
   *  letter broke the flow of writing): the list is built in the background
   *  when an editor opens; one build per list at a time; a slow one says so
   *  in a message at the bottom right and again when it is ready; a failed
   *  one says why, once, and is not tried again until the page reloads. */
  const _builds = new Map();    // key → promise of the running build
  const _failed = new Map();    // key → error code of a build that failed on this page
  function _key(kind, file) { return `${kind}|${kind === 'auto' ? file : ''}|${_host()}`; }

  function prepare(kind, file, quiet = false) {
    const key = _key(kind, file);
    if (_ready.has(key)) return Promise.resolve(true);
    if (_failed.has(key)) return Promise.resolve(false);
    if (_builds.has(key)) return _builds.get(key);
    let told = false;
    const timer = quiet ? 0 : setTimeout(() => { told = true; showToast(t('optInfo.building'), 'success'); }, NOTE_MS);
    const run = (async () => {
      try {
        const r = await csrfFetch('/api/options/prepare', { method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ kind, file, host: _host() }) });
        const d = await r.json();
        if (d.error) {
          _failed.set(key, d.error);
          if (d.error === 'ERR_HOST_READ_OFF') _fail(d.error);
          else if (!quiet) showToast(tErr(d.error), 'error');
          return false;
        }
        _ready.add(key);
        if (told) showToast(t('optInfo.ready'), 'success');
        return true;
      } catch {
        _failed.set(key, '');
        if (!quiet) showToast(tErr(''), 'error');
        return false;
      } finally {
        clearTimeout(timer);
        _builds.delete(key);
      }
    })();
    _builds.set(key, run);
    return run;
  }

  /** For the search window (optionsearch.js), which waits for the list and
   *  shows a failure itself: null when the list is there, else the error
   *  code. An explicit search tries again after a failure. */
  async function need(kind) {
    const key = _key(kind, '');
    _ready.delete(key);
    _failed.delete(key);
    return await prepare(kind, '', true) ? null : _failed.get(key) || 'ERR_UNKNOWN';
  }

  /** A question to the list. `stale` (no list on the server yet): start
   *  the build and answer nothing now - the next question gets the list. */
  async function query(url, body, kind, file) {
    try {
      const d = await csrfFetch(url, { method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...body, kind, file, host: _host() }) }).then(r => r.json());
      if (d.stale) {
        _ready.delete(_key(kind, file));
        prepare(kind, file);
        return null;
      }
      if (d.error) { _fail(d.error); return null; }
      return d;
    } catch { return null; }
  }

  /** {option} or {group} for a path, or null. */
  async function lookup(path, kind, file) {
    const d = await query('/api/options/info', { path }, kind, file);
    if (d?.option) return { option: d.option };
    if (d?.group) return { group: d.group };
    return null;
  }

  // ── The window ────────────────────────────────────────────────────────
  let _pop = null, _popFor = null;

  function hide() { _pop?.remove(); _pop = null; _popFor = null; }

  /** optionlist.py plain_description: without the marks of the roles. */
  function _plain(md) { return (md || '').replace(/\{(?:option|var|env|command|file|manpage)\}(?=`)/g, ''); }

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

  function optHtml(opt) {
    const row = (label, value, code) => value == null || value === '' ? '' :
      `<div class="opt-info-row"><span class="opt-info-label">${escHtml(t(label))}</span>` +
      (code ? `<pre class="opt-info-code">${escHtml(value)}</pre>` : `<span>${escHtml(value)}</span>`) + '</div>';
    return `<div class="opt-info-name">${escHtml(opt.name)}${opt.readOnly ? ` <span class="opt-info-ro">${escHtml(t('optInfo.readOnly'))}</span>` : ''}</div>` +
      row('optInfo.type', opt.type) +
      row('optInfo.default', opt.default, true) +
      row('optInfo.example', opt.example, true) +
      (opt.description ? `<div class="opt-info-desc">${renderDescription(opt.description)}</div>` : '');
  }

  /** Over a group (`services.pipewire = {`): no description from NixOS,
   *  so how many options it holds and its direct entries. */
  function groupHtml(g) {
    const rows = (g.children || []).map(c =>
      `<li><code>${escHtml(c.name)}${c.group && !c.type ? '.' : ''}</code>` +
      (c.type ? ` <span class="opt-info-label">${escHtml(c.type)}</span>` : '') + '</li>').join('');
    return `<div class="opt-info-name">${escHtml(g.name)}</div>` +
      `<div class="opt-info-row"><span>${escHtml(t('optInfo.group', g.count))}</span></div>` +
      `<ul class="opt-info-children">${rows}</ul>` +
      (g.more ? `<div class="opt-info-row"><span>${escHtml(t('optInfo.groupMore', g.more))}</span></div>` : '');
  }

  function show(hit, x, y, lh) {
    hide();
    _pop = document.createElement('div');
    _pop.className = 'info-tip-popup opt-info';
    _pop.setAttribute('role', 'tooltip');
    _pop.innerHTML = hit.note != null
      ? `<div class="opt-info-row"><span>${escHtml(hit.note)}</span></div>`
      : hit.group ? groupHtml(hit.group) : optHtml(hit.option);
    document.body.appendChild(_pop);
    // Below the line, kept inside the window; above it when there is no room.
    const w = _pop.offsetWidth, h = _pop.offsetHeight;
    let left = Math.min(x, window.innerWidth - w - 8);
    let top = y + lh + 4;
    if (top + h > window.innerHeight - 8) top = Math.max(8, y - h - 4);
    _pop.style.left = `${Math.max(8, left)}px`;
    _pop.style.top = `${top}px`;
  }

  /** explicit: F1. It never stays silent (Martin, 2026-12-28: F1 showed
   *  nothing on the laptop, the reason was told once when the editor
   *  opened): release off = the one question again; a failed list = its
   *  reason, and the next F1 tries again; a list being built = says so.
   *  Resting the mouse stays quiet in these cases. */
  async function showAt(ta, pos, fileOf, anchor, explicit = false) {
    const hit = pathAt(ta.value, pos);
    if (!hit) { hide(); return; }
    const key = `${hit.path}|${hit.start}`;
    if (_pop && _popFor === key) return;
    let st = await state();
    if (!st.allowed) {
      if (!explicit || !(await ask())) return;
      if (ta.isConnected) { ta.focus({ preventScroll: true }); ta.setSelectionRange(pos, pos); }
      st = await state();
    }
    const file = fileOf?.() || '';
    const p = anchor || pointOfIndex(ta, hit.start);
    const bkey = _key(hit.kind, file);
    if (explicit && _failed.has(bkey)) {
      const code = _failed.get(bkey);
      _failed.delete(bkey);                // the next F1 builds again
      show({ note: code ? tErr(code) : t('toast.error') }, p.x, p.y, p.lh);
      return;                            // a note never blocks the next F1
    }
    const found = await lookup(hit.path, hit.kind, file);
    if (!found) {
      if (explicit && _builds.has(bkey)) {
        show({ note: t('optInfo.building') }, p.x, p.y, p.lh);
      } else hide();
      return;
    }
    closeList();                         // never both at once
    show(found, p.x, p.y, p.lh);
    _popFor = key;
  }

  // ── Suggestions while typing (stage 2) ────────────────────────────────
  // Decided with Martin, 2026-12-18: the list comes by itself while a name
  // is typed; Tab takes the marked entry (the first one when none was
  // chosen), Enter only after a choice with ↑/↓ – a plain Enter stays a new
  // line; Esc closes. A group writes `name.` and the list goes on; an option
  // writes `name = value;` with the value selected (after nixd, PR #801),
  // only the name when `=` or `;` already follow.
  const SUGGEST_MS = 120;
  let _list = null;            // { el, ta, items, sel, ctx, fileOf }
  let _suggestTimer = null, _suggestSeq = 0;

  function closeList() {
    clearTimeout(_suggestTimer);
    _suggestSeq++;
    _list?.el.remove();
    _list = null;
  }

  function markList(i) {
    if (!_list) return;
    _list.sel = i;
    _list.el.querySelectorAll('.opt-complete-item').forEach((el, n) => {
      el.classList.toggle('selected', n === i);
      el.classList.toggle('first', i < 0 && n === 0);
    });
    // Keep the marked row in view – by hand: scrollIntoView could move the
    // page as well.
    const row = _list.el.children[Math.max(0, i)];
    if (row) {
      const box = _list.el;
      if (row.offsetTop < box.scrollTop) box.scrollTop = row.offsetTop;
      else if (row.offsetTop + row.offsetHeight > box.scrollTop + box.clientHeight)
        box.scrollTop = row.offsetTop + row.offsetHeight - box.clientHeight;
    }
  }

  function showList(ta, items, ctx, fileOf) {
    _list?.el.remove();
    hide();
    const el = document.createElement('div');
    el.className = 'info-tip-popup opt-complete';
    el.setAttribute('role', 'listbox');
    items.forEach((it, n) => {
      const row = document.createElement('div');
      row.className = 'opt-complete-item';
      row.setAttribute('role', 'option');
      row.innerHTML = `<span class="opt-complete-name">${escHtml(it.name)}` +
        `${it.group ? '<span class="opt-complete-more">…</span>' : ''}</span>` +
        `<span class="opt-complete-type">${escHtml(it.type || '')}</span>`;
      // mousedown, not click: the textarea keeps its focus and caret.
      row.addEventListener('mousedown', e => { e.preventDefault(); accept(n); });
      el.appendChild(row);
    });
    document.body.appendChild(el);
    _list = { el, ta, items, sel: -1, ctx, fileOf };
    markList(-1);
    const p = pointOfIndex(ta, ctx.start);
    const w = el.offsetWidth, h = el.offsetHeight;
    let top = p.y + p.lh + 2;
    if (top + h > window.innerHeight - 8) top = Math.max(8, p.y - h - 2);
    el.style.left = `${Math.max(8, Math.min(p.x, window.innerWidth - w - 8))}px`;
    el.style.top = `${top}px`;
  }

  async function suggest(ta, fileOf, asked = false) {
    const seq = ++_suggestSeq;
    const ctx = completionAt(ta.value, ta.selectionStart, asked);
    if (!ctx || ta.selectionStart !== ta.selectionEnd) { closeList(); return; }
    const st = await state();
    if (!st.allowed || seq !== _suggestSeq) return;
    const d = await query('/api/options/complete',
      { prefix: ctx.prefix, partial: ctx.partial }, ctx.kind, fileOf?.() || '');
    if (seq !== _suggestSeq || !ta.isConnected || document.activeElement !== ta) return;
    const items = d?.items || [];
    if (!items.length) { closeList(); return; }
    showList(ta, items, ctx, fileOf);
  }

  function scheduleSuggest(ta, fileOf) {
    clearTimeout(_suggestTimer);
    _suggestTimer = setTimeout(() => suggest(ta, fileOf), SUGGEST_MS);
  }

  const RE_PLAIN_NAME = /^[A-Za-z_][\w'-]*$/;

  /** Write entry `n` over the typed letters. */
  function accept(n) {
    if (!_list) return;
    const { ta, items, ctx, fileOf } = _list;
    const it = items[n];
    closeList();
    if (!it) return;
    const pos = ta.selectionStart;
    const name = RE_PLAIN_NAME.test(it.name) ? it.name : `"${it.name.replace(/["\\]/g, '\\$&')}"`;
    const lineEnd = (i => i < 0 ? ta.value.length : i)(ta.value.indexOf('\n', pos));
    const rest = blank(ta.value).slice(pos, lineEnd);
    let text = name, sel = null;
    if (it.group) {
      text = name + '.';
    } else if (!/^\s*[=;.]/.test(rest)) {
      let v = it.value || '';
      if (v === '[]' || v === '{}') v = v[0] + '  ' + v[1];
      text = `${name} = ${v};`;
      const vs = ctx.start + name.length + 3;
      if (!v) sel = [vs, vs];
      else if (/^\[ {2}\]$|^\{ {2}\}$/.test(v)) sel = [vs + 2, vs + 2];
      else if (/^".*"$/.test(v)) sel = [vs + 1, vs + v.length - 1];
      else sel = [vs, vs + v.length];
    }
    replaceText(ta, ctx.start, pos, text);
    if (sel) { ta.setSelectionRange(...sel); _value = ta; }
    if (it.group) suggest(ta, fileOf);
  }
  let _accepting = false;

  // After an option was written, its value stands selected (or the caret
  // waits in an empty one). Tab then takes it and moves behind the `;` -
  // as a snippet field in the usual code editors. Before, Tab indented and
  // so replaced the selected `true` by two spaces (VM test, Martin
  // 2026-12-19). Over once the caret leaves the line, the editor loses
  // focus, or Esc/Enter is pressed.
  let _value = null;
  function leaveValue(ta) {
    _value = null;
    const v = ta.value, end = ta.selectionEnd;
    const lineEnd = (i => i < 0 ? v.length : i)(v.indexOf('\n', end));
    const semi = blank(v).indexOf(';', end);
    if (semi < 0 || semi >= lineEnd) return false;
    ta.setSelectionRange(semi + 1, semi + 1);
    return true;
  }

  /** Replace from..to with text as if typed: execCommand keeps the
   *  browser's undo (Ctrl+Z) and fires `input`, so the colors and the save
   *  state follow as for typed text. Our own input listener ignores it. */
  function replaceText(ta, from, to, text) {
    ta.focus({ preventScroll: true });
    ta.setSelectionRange(from, to);
    _accepting = true;
    try {
      if (!document.execCommand('insertText', false, text)) {
        ta.setRangeText(text, from, to, 'end');
        ta.dispatchEvent(new Event('input', { bubbles: true }));
      }
    } finally { _accepting = false; }
  }

  // ── Tab without a list ───────────────────────────────────────────────
  // As in the usual web code editors (CodeMirror, Ace): Tab indents by two
  // spaces (Nix style), a selection over several lines indents every line.
  // Esc with nothing open frees the next Tab, which leaves the editor - the
  // way out by keyboard that WCAG 2.1.2 (no keyboard trap) asks for.
  // Shift+Tab stays the browser's: focus back. (Martin, 2026-12-18)
  const INDENT = '  ';
  function indent(ta) {
    const v = ta.value, a = ta.selectionStart, b = ta.selectionEnd;
    if (a === b) { replaceText(ta, a, b, INDENT); return; }
    // A selection is never replaced: its lines move in (Martin, 2026-12-19).
    if (!v.slice(a, b).includes('\n')) {
      const ls = v.lastIndexOf('\n', a - 1) + 1;
      replaceText(ta, ls, ls, INDENT);
      ta.setSelectionRange(a + INDENT.length, b + INDENT.length);
      return;
    }
    const from = v.lastIndexOf('\n', a - 1) + 1;
    // A selection ending right at a line start does not take that line.
    const to = v[b - 1] === '\n' ? b - 1 : b;
    const block = v.slice(from, to).split('\n')
      .map(l => (l.trim() ? INDENT + l : l)).join('\n');
    replaceText(ta, from, to, block);
    ta.setSelectionRange(from, from + block.length);
  }

  /** Keys while the list is open; true = handled. */
  function listKey(e) {
    if (!_list) return false;
    const n = _list.items.length;
    switch (e.key) {
      case 'ArrowDown': markList(_list.sel < 0 ? 0 : (_list.sel + 1) % n); break;
      case 'ArrowUp':   markList(_list.sel <= 0 ? n - 1 : _list.sel - 1); break;
      case 'Tab':
        if (e.shiftKey || e.ctrlKey || e.altKey) { closeList(); return false; }
        accept(_list.sel < 0 ? 0 : _list.sel); break;
      case 'Enter':
        if (_list.sel < 0) { closeList(); return false; }
        accept(_list.sel); break;
      case 'Escape': closeList(); e.stopPropagation(); break;
      case 'ArrowLeft': case 'ArrowRight': case 'Home': case 'End':
      case 'PageUp': case 'PageDown':
        closeList(); return false;
      default: return false;
    }
    e.preventDefault();
    return true;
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
    let tabOut = false;
    ta.addEventListener('keydown', e => {
      const freed = tabOut;
      if (!['Shift', 'Control', 'Alt', 'Meta'].includes(e.key)) tabOut = false;
      if (listKey(e)) return;
      // Ctrl+Space: the suggestions for where the caret is, nothing typed
      // needed - the usual key for it (VS Code, CodeMirror, Ace).
      if (e.key === ' ' && e.ctrlKey && !e.altKey && !e.metaKey && !e.shiftKey) {
        e.preventDefault();
        hide();
        clearTimeout(_suggestTimer);
        suggest(ta, fileOf, true);
        return;
      }
      if (['Escape', 'Enter', 'ArrowUp', 'ArrowDown', 'PageUp', 'PageDown'].includes(e.key)) _value = null;
      if (e.key === 'Tab' && !e.shiftKey && !e.ctrlKey && !e.altKey && !e.metaKey) {
        if (freed) return;              // Esc came first: the browser moves on
        e.preventDefault();
        hide();
        if (_value === ta && leaveValue(ta)) return;
        _value = null;
        indent(ta);
        return;
      }
      if (e.key === 'Escape' && !_pop) { tabOut = true; return; }
      if (e.key === 'F1') {
        e.preventDefault();
        clearTimeout(timer);
        const pos = ta.selectionStart;
        const p = pointOfIndex(ta, pos);
        showAt(ta, pos, fileOf, p, true);
        return;
      }
      if (e.key === 'Escape' && _pop) { e.preventDefault(); e.stopPropagation(); hide(); return; }
      if (_pop && !['Shift', 'Control', 'Alt', 'Meta'].includes(e.key)) hide();
    });
    // Suggestions: a letter or a dot typed on the name side asks for them,
    // a deleted letter asks again while the list is open; anything else
    // (space, =, a paste, undo) closes the list.
    ta.addEventListener('input', e => {
      if (_accepting) return;
      const type = e.inputType || '';
      if (type === 'insertText' && /^[\w'.-]$/.test(e.data || '')) scheduleSuggest(ta, fileOf);
      else if (type === 'deleteContentBackward' && _list?.ta === ta) scheduleSuggest(ta, fileOf);
      else closeList();
    });
    ta.addEventListener('mousedown', () => { closeList(); _value = null; });
    ta.addEventListener('scroll', () => { hide(); closeList(); });
    ta.addEventListener('blur', () => setTimeout(() => {
      tabOut = false;
      if (document.activeElement !== ta && _value === ta) _value = null;
      if (!_pop?.matches(':hover')) hide();
      if (_list?.ta === ta && document.activeElement !== ta) closeList();
    }, 0));

    // The one question when an editor opens for the first time; a yes
    // builds the list right away (in the background).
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

  // ── Panel fields (Martin, 2026-12-19) ─────────────────────────────────
  // Every panel field with a NixOS option gets an ⓘ beside its name; it
  // shows the same window as the text mode (NiCo's own explanation first,
  // where the field has one). Which option: static/data/field_options.json
  // - a select maps each value, a list names alternatives (first known
  // wins). No question on hover: without the release the ⓘ names the
  // option and where to switch the release on.
  let _fieldMap = null;
  function fieldMap() {
    _fieldMap ??= fetch('/static/data/field_options.json').then(r => r.json()).catch(() => ({}));
    return _fieldMap;
  }

  function pathsFor(entry, input) {
    if (typeof entry === 'string') return [entry];
    if (Array.isArray(entry)) return entry;
    const v = entry && input ? entry[input.value] : null;
    return v ? (Array.isArray(v) ? v : [v]) : [];
  }

  async function attachPanel() {
    const map = await fieldMap();
    for (const [id, entry] of Object.entries(map)) {
      if (id.startsWith('_')) continue;
      const input = document.getElementById(id);
      if (!input) continue;
      const label = document.querySelector(`label[for="${CSS.escape(id)}"]`) || input.closest('label');
      if (!label || label.querySelector(`.info-tip[data-field="${CSS.escape(id)}"]`)) continue;
      // An ⓘ with NiCo's own text is there already: it shows both.
      let btn = label.querySelector('.info-tip');
      if (!btn) {
        // The label's own data-i18n would wipe the ⓘ on every language
        // switch (textContent): the text moves into a span of its own.
        if (label.dataset.i18n) {
          const span = document.createElement('span');
          span.dataset.i18n = label.dataset.i18n;
          span.textContent = label.textContent;
          label.removeAttribute('data-i18n');
          label.textContent = '';
          label.appendChild(span);
        }
        btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'info-tip';
        btn.dataset.i18nAriaLabel = 'info.label';
        btn.setAttribute('aria-label', t('info.label'));
        btn.innerHTML = '<span class="ni-icon ni-icon-info" aria-hidden="true"></span>';
        const name = [...label.querySelectorAll('[data-i18n]')].find(el => !el.classList.contains('hint'));
        if (name && name.parentElement === label && label.classList.contains('toggle-row')) {
          // A switch row spreads its children apart: name and ⓘ go into
          // one span, or the ⓘ would float in the middle of the row.
          const wrap = document.createElement('span');
          name.before(wrap);
          wrap.append(name, btn);
        } else if (name) name.after(btn);
        else label.appendChild(btn);
      }
      btn.dataset.field = id;
    }
  }

  /** The option part of an ⓘ on a panel field, into `box`. */
  async function fillField(box, id, again = true) {
    const map = await fieldMap();
    const paths = pathsFor(map[id], document.getElementById(id));
    const note = key => `<p class="opt-info-note">${escHtml(t(key))}</p>`;
    if (!paths.length) { box.innerHTML = note('optInfo.fieldNone'); return; }
    const name = `<div class="opt-info-name">${escHtml(paths[0])}</div>`;
    const st = await state();
    if (!st.allowed) { box.innerHTML = name + note('optInfo.fieldOff'); return; }
    box.innerHTML = name;
    let stale = false;
    for (const p of paths) {
      const d = await query('/api/options/info', { path: p }, 'nixos', '');
      if (d === null) { stale = true; break; }
      if (d.option) { box.innerHTML = optHtml(d.option); return; }
    }
    box.innerHTML = name + note(stale ? 'optInfo.building' : 'optInfo.fieldUnknown');
    // Still open when the list is ready: fill it in (once).
    if (stale && again && await prepare('nixos', '') && box.isConnected) await fillField(box, id, false);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', attachPanel);
  else attachPanel();

  // The page scrolls: both windows would float away from their text. Not
  // for scrolling inside them (a long description, the list).
  window.addEventListener('scroll', e => {
    const t = e.target;
    if (t instanceof Node && (_pop?.contains(t) || _list?.el.contains(t))) return;
    hide(); closeList();
  }, true);

  return { state, ask, need, host: _host, optHtml, plain: _plain,
           attach, pathAt, completionAt, hide, closeList, attachPanel, fillField,
           _reset() { _state = null; _ready.clear(); _failed.clear(); _builds.clear(); _errorShown = false; } };
})();
