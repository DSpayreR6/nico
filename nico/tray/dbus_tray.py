"""A tray icon spoken directly over D-Bus, without a toolkit (NiCo Tray).

Decision Martin 2026-12-20: the smallest variant. Qt brought 940 MB of
download (QtWebEngine, LLVM), GTK3 72 MB; jeepney is pure Python. Two
protocols, the ones KDE, XFCE, Cinnamon and GNOME with the AppIndicator
extension use themselves:

  * org.kde.StatusNotifierItem - icon, tooltip, left click (Activate)
  * com.canonical.dbusmenu     - the right-click menu

and org.freedesktop.Notifications for messages, which work without a tray
too. Tried first as a prototype in the VM (step N0, KDE, 2026-12-20).

The icon goes as pixels (IconPixmap, ARGB32 in network byte order), so no
icon theme has to know it: the NiCo icon with the N in the state colour
(icon.py), a plain circle only if that file is missing. Menu items are (id, props) pairs in the dbusmenu
format; the owner rebuilds them and calls changed().
"""
from __future__ import annotations

import os
import time
from typing import Callable

from jeepney import (DBusAddress, HeaderFields, MessageType, new_error,
                     new_method_call, new_method_return, new_signal)
from jeepney.bus_messages import MatchRule, message_bus
from jeepney.io.blocking import open_dbus_connection

ITEM_PATH = "/StatusNotifierItem"
MENU_PATH = "/MenuBar"
SNI = "org.kde.StatusNotifierItem"
MENU = "com.canonical.dbusmenu"
PROPS = "org.freedesktop.DBus.Properties"
INTRO = "org.freedesktop.DBus.Introspectable"
NAME_TAKEN = 3            # RequestName: already owned by someone else
NOTIFY = "org.freedesktop.Notifications"
WATCHER = "org.kde.StatusNotifierWatcher"
DBUS = "org.freedesktop.DBus"
# At login NiCo Tray may start before the panel (laptop test 2026-12-21:
# "no tray" after logging in, fine after a reboot). It waits this long for
# the watcher and asks again every WATCHER_RETRY seconds before it gives up.
WATCHER_WAIT = 60.0
WATCHER_RETRY = 2.0

COLORS = {                 # calm colours; Catppuccin-like, as the default theme
    "grey":   (0x88, 0x92, 0xa6),
    "green":  (0x40, 0xa0, 0x2b),
    "yellow": (0xdf, 0x8e, 0x1d),
    "red":    (0xd2, 0x0f, 0x39),
}


def pixmap(color: str, dot: bool, size: int) -> tuple:
    """A filled circle, optionally with a white dot in the middle."""
    r0, g0, b0 = COLORS[color]
    c = (size - 1) / 2
    rad, drad = size * 0.42, size * 0.16
    out = bytearray()
    for y in range(size):
        for x in range(size):
            d = ((x - c) ** 2 + (y - c) ** 2) ** 0.5
            a = max(0.0, min(1.0, rad - d + 0.5))           # soft edge
            r, g, b = r0, g0, b0
            if dot and d < drad + 0.5:
                k = max(0.0, min(1.0, drad - d + 0.5))
                r, g, b = (int(v + (255 - v) * k) for v in (r, g, b))
            out += bytes((int(a * 255), r, g, b))
    return (size, size, bytes(out))


class Tray:
    """One tray item with its menu. Not thread-safe: everything runs in
    run(), which calls `tick` about every `tick_seconds`."""

    def __init__(self, item_id: str, title: str, *,
                 on_activate: Callable[[], None],
                 on_click: Callable[[int], None],
                 on_no_tray: Callable[[], None] | None = None,
                 icons=None):
        self.conn = open_dbus_connection(bus="SESSION")
        self.bus_name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"
        self.item_id, self.title = item_id, title
        self.color, self.dot = "grey", False
        self.tooltip = ("", "")
        self.items: list[tuple[int, dict]] = []
        self.revision = 1
        self.running = True
        self.on_activate, self.on_click, self.on_no_tray = on_activate, on_click, on_no_tray
        self._item = DBusAddress(ITEM_PATH, interface=SNI)
        self._menu = DBusAddress(MENU_PATH, interface=MENU)
        self._icon_cache: dict = {}
        self._register_serial = -1
        self._unregistered_since: float | None = None   # watcher missing since
        self._next_register = 0.0
        self.icons = icons          # icon.Icons: the NiCo icon with a coloured N
        # Notifications with buttons: serial of the Notify call -> callback,
        # then (once the server answered with its id) id -> callback.
        self._notify_by_serial: dict = {}
        self._notify_by_id: dict = {}

    # ── owner API ───────────────────────────────────────────────────────────
    def claim(self, name: str) -> bool:
        """Own a well-known bus name; False when another process has it
        (used to run only once)."""
        reply = self.conn.send_and_get_reply(message_bus.RequestName(name, 4))  # DO_NOT_QUEUE
        return reply.body[0] != NAME_TAKEN

    def set_icon(self, color: str, dot: bool = False) -> None:
        if (color, dot) != (self.color, self.dot):
            self.color, self.dot = color, dot
            self.conn.send(new_signal(self._item, "NewIcon"))

    def set_tooltip(self, title: str, text: str) -> None:
        if (title, text) != self.tooltip:
            self.tooltip = (title, text)
            self.conn.send(new_signal(self._item, "NewToolTip"))

    def set_menu(self, items: list[tuple[int, dict]]) -> None:
        if items != self.items:
            self.items = items
            self.revision += 1
            self.conn.send(new_signal(self._menu, "LayoutUpdated", "ui", (self.revision, 0)))

    def notify(self, title: str, body: str, actions: list[tuple[str, str]] | None = None,
               on_action: Callable[[str], None] | None = None) -> None:
        """A desktop notification. With actions [(key, label), …] it carries
        buttons and stays until answered; on_action(key) is called for the
        one clicked (update available: Install / Later). The tray's own name
        as title is replaced by the message (headline.py): the desktop
        already shows it above."""
        if title == self.title:
            from ..headline import split
            title, body = split(body)
        addr = DBusAddress("/org/freedesktop/Notifications", bus_name=NOTIFY, interface=NOTIFY)
        flat = [x for pair in (actions or []) for x in pair]
        timeout = 0 if actions else 6000
        # Not waiting for the reply: it comes back through run().
        serial = next(self.conn.outgoing_serial)
        if on_action:
            self._notify_by_serial[serial] = on_action
        self.conn.send(new_method_call(addr, "Notify", "susssasa{sv}i",
                                       (self.title, 0, "", title, body, flat, {}, timeout)),
                       serial=serial)

    def stop(self) -> None:
        self.running = False

    # ── properties ──────────────────────────────────────────────────────────
    def _icons(self):
        # The NiCo icon, the N in the state colour; "dot" (blinking) shows the
        # icon unchanged. A plain circle only when the icon file is missing.
        if self.icons is not None and self.icons.available:
            return self.icons.pixmaps("white" if self.dot else self.color)
        key = (self.color, self.dot)
        if key not in self._icon_cache:
            self._icon_cache[key] = [pixmap(self.color, self.dot, s) for s in (16, 22, 32, 48)]
        return self._icon_cache[key]

    def _item_props(self) -> dict:
        return {
            "Category": ("s", "SystemServices"),
            "Id": ("s", self.item_id),
            "Title": ("s", self.title),
            "Status": ("s", "Active"),
            "WindowId": ("i", 0),
            "IconName": ("s", ""),
            "IconPixmap": ("a(iiay)", self._icons()),
            "OverlayIconName": ("s", ""),
            "OverlayIconPixmap": ("a(iiay)", []),
            "AttentionIconName": ("s", ""),
            "AttentionIconPixmap": ("a(iiay)", []),
            "AttentionMovieName": ("s", ""),
            "ToolTip": ("(sa(iiay)ss)", ("", [], self.tooltip[0], self.tooltip[1])),
            "ItemIsMenu": ("b", False),
            "Menu": ("o", MENU_PATH),
        }

    @staticmethod
    def _menu_props() -> dict:
        return {"Version": ("u", 3), "TextDirection": ("s", "ltr"),
                "Status": ("s", "normal"), "IconThemePath": ("as", [])}

    def _layout(self, names):
        def pick(p):
            return {k: v for k, v in p.items() if not names or k in names}
        children = [("(ia{sv}av)", (i, pick(p), [])) for i, p in self.items]
        return (0, {"children-display": ("s", "submenu")}, children)

    # ── dispatch ────────────────────────────────────────────────────────────
    def _handle(self, msg) -> None:
        h = msg.header
        if h.message_type == MessageType.method_return:
            if h.fields.get(HeaderFields.reply_serial) == self._register_serial:
                self._unregistered_since = None          # the tray has it
                return
            cb = self._notify_by_serial.pop(h.fields.get(HeaderFields.reply_serial), None)
            if cb and msg.body:
                self._notify_by_id[msg.body[0]] = cb
            return
        if h.message_type == MessageType.signal:
            if (h.fields.get(HeaderFields.member) == "NameOwnerChanged"
                    and msg.body and msg.body[0] == WATCHER):
                # The panel came up (at login) or started anew (plasmashell
                # restarted): a new watcher knows nothing of this item.
                if msg.body[2]:
                    self._register()
                return
            if h.fields.get(HeaderFields.interface) == NOTIFY:
                member = h.fields.get(HeaderFields.member)
                if member == "ActionInvoked":
                    cb = self._notify_by_id.pop(msg.body[0], None)
                    if cb:
                        cb(msg.body[1])
                elif member == "NotificationClosed":
                    self._notify_by_id.pop(msg.body[0], None)
            return
        if h.message_type == MessageType.error:
            # Only the answer to the registration means "no tray"; a missing
            # notification service answers the same way and is no reason.
            # Not at once: at login the panel may not be up yet (run()).
            if h.fields.get(HeaderFields.reply_serial) == self._register_serial:
                if self._unregistered_since is None:
                    self._unregistered_since = time.monotonic()
                self._next_register = time.monotonic() + WATCHER_RETRY
            return
        if h.message_type != MessageType.method_call:
            return
        path = h.fields.get(HeaderFields.path)
        iface = h.fields.get(HeaderFields.interface)
        member = h.fields.get(HeaderFields.member)
        try:
            reply = self._dispatch(msg, path, iface, member)
        except Exception as exc:      # answer and keep the tray alive
            reply = new_error(msg, "org.freedesktop.DBus.Error.Failed", "s", (str(exc),))
        if reply is not None:
            self.conn.send(reply)

    def _dispatch(self, msg, path, iface, member):
        body = msg.body
        if iface == INTRO and member == "Introspect":
            return new_method_return(msg, "s", (INTROSPECT.get(path, NODE_ROOT),))
        if iface == PROPS:
            props = self._item_props() if path == ITEM_PATH else self._menu_props()
            if member == "GetAll":
                return new_method_return(msg, "a{sv}", (props,))
            if member == "Get":
                return new_method_return(msg, "v", (props[body[1]],))
            return new_error(msg, "org.freedesktop.DBus.Error.PropertyReadOnly")
        if path == ITEM_PATH and iface in (SNI, None):
            if member in ("Activate", "SecondaryActivate"):
                self.on_activate()
                return new_method_return(msg)
            if member in ("ContextMenu", "Scroll"):
                return new_method_return(msg)
        if path == MENU_PATH and iface in (MENU, None):
            if member == "GetLayout":
                return new_method_return(msg, "u(ia{sv}av)", (self.revision, self._layout(body[2])))
            if member == "GetGroupProperties":
                ids, names = body
                items = dict(self.items)
                out = [(i, {k: v for k, v in items[i].items() if not names or k in names})
                       for i in ids if i in items]
                return new_method_return(msg, "a(ia{sv})", (out,))
            if member == "GetProperty":
                return new_method_return(msg, "v", (dict(self.items)[body[0]][body[1]],))
            if member == "Event":
                if body[1] == "clicked":
                    self.on_click(body[0])
                return new_method_return(msg)
            if member == "EventGroup":
                for i, event, _data, _ts in body[0]:
                    if event == "clicked":
                        self.on_click(i)
                return new_method_return(msg, "ai", ([],))
            if member == "AboutToShow":
                return new_method_return(msg, "b", (False,))
            if member == "AboutToShowGroup":
                return new_method_return(msg, "aiai", ([], []))
        return new_error(msg, "org.freedesktop.DBus.Error.UnknownMethod", "s",
                         (f"{iface}.{member} on {path}",))

    # ── run ─────────────────────────────────────────────────────────────────
    def run(self, tick: Callable[[], None], tick_seconds: float = 0.7) -> None:
        self.conn.send_and_get_reply(message_bus.RequestName(self.bus_name))
        # The answers to notifications with buttons arrive as signals.
        self.conn.send_and_get_reply(message_bus.AddMatch(
            MatchRule(type="signal", interface=NOTIFY)))
        # The watcher coming or changing hands (panel up, panel restarted).
        rule = MatchRule(type="signal", sender=DBUS, interface=DBUS, member="NameOwnerChanged")
        rule.add_arg_condition(0, WATCHER)
        self.conn.send_and_get_reply(message_bus.AddMatch(rule))
        self._register()
        next_tick = time.monotonic()
        while self.running:
            since = self._unregistered_since
            if since is not None:
                now = time.monotonic()
                if now - since >= WATCHER_WAIT:
                    self._unregistered_since = None
                    if self.on_no_tray:
                        self.on_no_tray()
                    continue
                if now >= self._next_register:
                    self._next_register = now + WATCHER_RETRY
                    self._register()
            try:
                msg = self.conn.receive(timeout=max(0.0, next_tick - time.monotonic()))
            except TimeoutError:
                msg = None
            if msg is not None:
                self._handle(msg)
            if time.monotonic() >= next_tick:
                next_tick = time.monotonic() + tick_seconds
                tick()


    def _register(self) -> None:
        """Announce the item to the watcher. Not waiting for the answer: the
        watcher and the panel behind it may call this item back before it
        answers, and those calls must be served (send_and_get_reply would
        drop them). The answer arrives in _handle()."""
        watcher = DBusAddress("/StatusNotifierWatcher", bus_name=WATCHER, interface=WATCHER)
        self._register_serial = next(self.conn.outgoing_serial)
        self.conn.send(new_method_call(watcher, "RegisterStatusNotifierItem", "s",
                                       (self.bus_name,)), serial=self._register_serial)


NODE_ROOT = """<node><node name="StatusNotifierItem"/><node name="MenuBar"/></node>"""
INTROSPECT = {
    ITEM_PATH: """<node>
 <interface name="org.kde.StatusNotifierItem">
  <property name="Category" type="s" access="read"/>
  <property name="Id" type="s" access="read"/>
  <property name="Title" type="s" access="read"/>
  <property name="Status" type="s" access="read"/>
  <property name="WindowId" type="i" access="read"/>
  <property name="IconName" type="s" access="read"/>
  <property name="IconPixmap" type="a(iiay)" access="read"/>
  <property name="OverlayIconName" type="s" access="read"/>
  <property name="OverlayIconPixmap" type="a(iiay)" access="read"/>
  <property name="AttentionIconName" type="s" access="read"/>
  <property name="AttentionIconPixmap" type="a(iiay)" access="read"/>
  <property name="AttentionMovieName" type="s" access="read"/>
  <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
  <property name="ItemIsMenu" type="b" access="read"/>
  <property name="Menu" type="o" access="read"/>
  <method name="ContextMenu"><arg name="x" type="i" direction="in"/><arg name="y" type="i" direction="in"/></method>
  <method name="Activate"><arg name="x" type="i" direction="in"/><arg name="y" type="i" direction="in"/></method>
  <method name="SecondaryActivate"><arg name="x" type="i" direction="in"/><arg name="y" type="i" direction="in"/></method>
  <method name="Scroll"><arg name="delta" type="i" direction="in"/><arg name="orientation" type="s" direction="in"/></method>
  <signal name="NewTitle"/><signal name="NewIcon"/><signal name="NewAttentionIcon"/>
  <signal name="NewOverlayIcon"/><signal name="NewToolTip"/>
  <signal name="NewStatus"><arg name="status" type="s"/></signal>
 </interface>
</node>""",
    MENU_PATH: """<node>
 <interface name="com.canonical.dbusmenu">
  <property name="Version" type="u" access="read"/>
  <property name="TextDirection" type="s" access="read"/>
  <property name="Status" type="s" access="read"/>
  <property name="IconThemePath" type="as" access="read"/>
  <method name="GetLayout"><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/><arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/></method>
  <method name="GetGroupProperties"><arg type="ai" direction="in"/><arg type="as" direction="in"/><arg type="a(ia{sv})" direction="out"/></method>
  <method name="GetProperty"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="out"/></method>
  <method name="Event"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="in"/><arg type="u" direction="in"/></method>
  <method name="EventGroup"><arg type="a(isvu)" direction="in"/><arg type="ai" direction="out"/></method>
  <method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
  <method name="AboutToShowGroup"><arg type="ai" direction="in"/><arg type="ai" direction="out"/><arg type="ai" direction="out"/></method>
  <signal name="ItemsPropertiesUpdated"><arg type="a(ia{sv})"/><arg type="a(ias)"/></signal>
  <signal name="LayoutUpdated"><arg type="u"/><arg type="i"/></signal>
  <signal name="ItemActivationRequested"><arg type="i"/><arg type="u"/></signal>
 </interface>
</node>""",
}
