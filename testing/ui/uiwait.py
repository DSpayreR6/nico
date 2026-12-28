"""Waiting for readiness instead of fixed pauses (Martin, 2026-12-28).

The browser tests waited a fixed time after every start: 2 s for the server,
4 s after loading the page - 757 pauses, about 20 of 28 minutes of the
suite. Here they wait for the thing itself, but never longer than the old
pause, so no test gets slower and none waits less than its page needs:

  install(d)          once after the driver is created: counts the page's
                      open fetch/XHR requests from the first script on
                      (Page.addScriptToEvaluateOnNewDocument).
  wait_port(port, s)  until the test server accepts connections.
  settle(d, s)        until the document is loaded and no request has been
                      open for QUIET seconds; at most s seconds.

Fixed pauses that wait for a timer of NiCo itself (hover delay, a toast
that goes away) stay as they are - those are no readiness.
"""
import socket
import time

QUIET = 0.3          # seconds without an open request that count as "settled"
POLL = 0.05

_COUNTER = r"""
(() => {
  if (window.__nicoOpen !== undefined) return;
  window.__nicoOpen = 0;
  window.__nicoLast = performance.now();
  const done = () => { window.__nicoOpen--; window.__nicoLast = performance.now(); };
  const f = window.fetch;
  window.fetch = function (...a) {
    window.__nicoOpen++; window.__nicoLast = performance.now();
    return f.apply(this, a).then(r => { done(); return r; }, e => { done(); throw e; });
  };
  const send = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.send = function (...a) {
    window.__nicoOpen++; window.__nicoLast = performance.now();
    this.addEventListener('loadend', done, { once: true });
    return send.apply(this, a);
  };
})();
"""


def install(d) -> None:
    """Count the page's requests from now on, on every page the driver opens."""
    d.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {"source": _COUNTER})


def wait_port(port: int, limit: float = 2.0) -> None:
    """Until 127.0.0.1:port accepts a connection, at most `limit` seconds."""
    end = time.monotonic() + limit
    while time.monotonic() < end:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return
        except OSError:
            time.sleep(POLL)


LEAST = 0.5          # after an action: NiCo's own short timers (debounce, hover) first


def after(d, limit: float) -> None:
    """After a click or a script: at least LEAST seconds - a request a timer
    of NiCo starts a moment later is then open or done - and then settled,
    all at most `limit` seconds, the old fixed pause."""
    least = min(LEAST, limit)
    time.sleep(least)
    settle(d, limit - least)


def settle(d, limit: float) -> None:
    """Until the page is loaded and quiet for QUIET seconds, at most `limit`."""
    end = time.monotonic() + limit
    quiet_ms = QUIET * 1000
    while time.monotonic() < end:
        try:
            ok = d.execute_script(
                "return document.readyState === 'complete' && window.__nicoOpen === 0"
                " && performance.now() - window.__nicoLast >= arguments[0]", quiet_ms)
        except Exception:
            ok = False
        if ok:
            return
        time.sleep(POLL)
