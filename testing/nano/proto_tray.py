#!/usr/bin/env python3
"""NiCo Nano – tray prototype (N0, manifest 0.31.0 point 3).

Checks, before anything is built into NiCo, whether a tray icon spoken
directly over D-Bus works on the desktops NiCo users have: no toolkit, only
jeepney (pure Python). Two protocols, both what KDE, XFCE, Cinnamon and GNOME
with the AppIndicator extension use themselves:

  * org.kde.StatusNotifierItem  - the icon, tooltip, left/middle click
  * com.canonical.dbusmenu      - the right-click menu

and org.freedesktop.Notifications for the messages.

Not part of NiCo; no settings, no files. Every event is printed, so the
tester can report what arrived. Run in the VM:

    nix run github:DSpayreR6/nico/dev#nano-proto --refresh

Stop with "Beenden" in its menu or Ctrl+C.
"""
from __future__ import annotations

import os
import sys
import time

from jeepney import (DBusAddress, HeaderFields, MessageType, new_error,
                     new_method_call, new_method_return, new_signal)
from jeepney.bus_messages import message_bus
from jeepney.io.blocking import open_dbus_connection

ITEM_PATH = "/StatusNotifierItem"
MENU_PATH = "/MenuBar"
SNI = "org.kde.StatusNotifierItem"
MENU = "com.canonical.dbusmenu"
PROPS = "org.freedesktop.DBus.Properties"
INTRO = "org.freedesktop.DBus.Introspectable"

COLORS = {                      # calm colours, no signal colours for "fine"
    "grey":  (0x88, 0x92, 0xa6),
    "green": (0x40, 0xa0, 0x2b),
    "red":   (0xd2, 0x0f, 0x39),
    "yellow": (0xdf, 0x8e, 0x1d),
}
LABELS = {"grey": "Grau – nur Nano", "green": "Grün – NiCo läuft",
          "red": "Rot – Fehler", "blink": "Blinken – Rebuild läuft"}


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ── Icon: drawn in code, ARGB32 in network byte order (SNI IconPixmap) ──────

def pixmap(color: str, dot: bool, size: int) -> tuple:
    r0, g0, b0 = COLORS[color]
    c = (size - 1) / 2
    rad = size * 0.42
    drad = size * 0.16
    out = bytearray()
    for y in range(size):
        for x in range(size):
            d = ((x - c) ** 2 + (y - c) ** 2) ** 0.5
            a = max(0.0, min(1.0, rad - d + 0.5))          # soft edge
            r, g, b = r0, g0, b0
            if dot and d < drad + 0.5:                      # white dot inside
                k = max(0.0, min(1.0, drad - d + 0.5))
                r = int(r + (255 - r) * k)
                g = int(g + (255 - g) * k)
                b = int(b + (255 - b) * k)
            out += bytes((int(a * 255), r, g, b))
    return (size, size, bytes(out))


class Tray:
    def __init__(self):
        self.conn = open_dbus_connection(bus="SESSION")
        self.name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"
        self.state = "grey"
        self.dot = False
        self.revision = 1
        self.running = True
        self.item_addr = DBusAddress(ITEM_PATH, interface=SNI)
        self.menu_addr = DBusAddress(MENU_PATH, interface=MENU)

    # ── properties ──────────────────────────────────────────────────────────
    def _icon(self):
        color = "yellow" if self.state == "blink" else self.state
        dot = self.dot if self.state == "blink" else False
        return [pixmap(color, dot, s) for s in (16, 22, 32, 48)]

    def item_props(self) -> dict:
        tip = ("", [], "NiCo Nano (Prototyp)", "Zustand: " + LABELS[self.state])
        return {
            "Category": ("s", "SystemServices"),
            "Id": ("s", "nico-nano-proto"),
            "Title": ("s", "NiCo Nano"),
            "Status": ("s", "Active"),
            "WindowId": ("i", 0),
            "IconName": ("s", ""),
            "IconPixmap": ("a(iiay)", self._icon()),
            "OverlayIconName": ("s", ""),
            "OverlayIconPixmap": ("a(iiay)", []),
            "AttentionIconName": ("s", ""),
            "AttentionIconPixmap": ("a(iiay)", []),
            "AttentionMovieName": ("s", ""),
            "ToolTip": ("(sa(iiay)ss)", tip),
            "ItemIsMenu": ("b", False),
            "Menu": ("o", MENU_PATH),
        }

    def menu_props(self) -> dict:
        return {"Version": ("u", 3), "TextDirection": ("s", "ltr"),
                "Status": ("s", "normal"), "IconThemePath": ("as", [])}

    # ── menu ────────────────────────────────────────────────────────────────
    def _items(self):
        """(id, props) in order; 0 is the root."""
        def radio(i, key):
            return (i, {"label": ("s", LABELS[key]),
                        "toggle-type": ("s", "radio"),
                        "toggle-state": ("i", 1 if self.state == key else 0)})
        return [
            (1, {"label": ("s", "Zustand: " + LABELS[self.state]), "enabled": ("b", False)}),
            (2, {"type": ("s", "separator")}),
            radio(3, "grey"), radio(4, "green"), radio(5, "red"), radio(6, "blink"),
            (7, {"type": ("s", "separator")}),
            (8, {"label": ("s", "Benachrichtigung testen")}),
            (9, {"label": ("s", "Beenden")}),
        ]

    def _layout(self, names):
        def pick(p):
            return {k: v for k, v in p.items() if not names or k in names}
        children = [("(ia{sv}av)", (i, pick(p), [])) for i, p in self._items()]
        root = (0, {"children-display": ("s", "submenu")}, children)
        return root

    def _changed(self):
        self.revision += 1
        self.conn.send(new_signal(self.menu_addr, "LayoutUpdated", "ui", (self.revision, 0)))
        self.conn.send(new_signal(self.item_addr, "NewIcon"))
        self.conn.send(new_signal(self.item_addr, "NewToolTip"))

    def click(self, item_id: int):
        names = {3: "grey", 4: "green", 5: "red", 6: "blink"}
        log(f"Menü: Eintrag {item_id} angeklickt")
        if item_id in names:
            self.state = names[item_id]
            self.dot = False
            self._changed()
        elif item_id == 8:
            self.notify("NiCo Nano", "Benachrichtigung aus dem Menü – kommt an.")
        elif item_id == 9:
            self.running = False

    def notify(self, title: str, body: str):
        addr = DBusAddress("/org/freedesktop/Notifications",
                           bus_name="org.freedesktop.Notifications",
                           interface="org.freedesktop.Notifications")
        # Sent without waiting: the reply comes back through the main loop.
        self.conn.send(new_method_call(addr, "Notify", "susssasa{sv}i",
                                       ("NiCo Nano", 0, "", title, body, [], {}, 5000)))
        log("Benachrichtigung gesendet:", title)

    # ── D-Bus dispatch ──────────────────────────────────────────────────────
    def handle(self, msg):
        h = msg.header
        if h.message_type != MessageType.method_call:
            if h.message_type == MessageType.error:
                log("Fehlerantwort:", h.fields.get(HeaderFields.error_name), msg.body)
            return
        path = h.fields.get(HeaderFields.path)
        iface = h.fields.get(HeaderFields.interface)
        member = h.fields.get(HeaderFields.member)
        try:
            reply = self._dispatch(msg, path, iface, member)
        except Exception as exc:                       # report, keep running
            log("Fehler bei", iface, member, repr(exc))
            reply = new_error(msg, "org.freedesktop.DBus.Error.Failed", "s", (str(exc),))
        if reply is not None:
            self.conn.send(reply)

    def _dispatch(self, msg, path, iface, member):
        body = msg.body
        if iface == INTRO and member == "Introspect":
            return new_method_return(msg, "s", (INTROSPECT.get(path, NODE_ROOT),))
        if iface == PROPS:
            props = self.item_props() if path == ITEM_PATH else self.menu_props()
            if member == "GetAll":
                return new_method_return(msg, "a{sv}", (props,))
            if member == "Get":
                return new_method_return(msg, "v", (props[body[1]],))
            return new_error(msg, "org.freedesktop.DBus.Error.PropertyReadOnly")
        if path == ITEM_PATH and iface in (SNI, None):
            if member in ("Activate", "SecondaryActivate"):
                which = "Linksklick" if member == "Activate" else "Mittelklick"
                log(f"{which} angekommen ({member})")
                self.notify("NiCo Nano", f"{which} angekommen.")
                return new_method_return(msg)
            if member == "ContextMenu":
                log("ContextMenu angefordert (Tray zeigt das Menü nicht selbst)")
                return new_method_return(msg)
            if member == "Scroll":
                log("Mausrad:", body)
                return new_method_return(msg)
        if path == MENU_PATH and iface in (MENU, None):
            if member == "GetLayout":
                parent, _depth, names = body
                log("Menü abgefragt (GetLayout)")
                return new_method_return(msg, "u(ia{sv}av)", (self.revision, self._layout(names)))
            if member == "GetGroupProperties":
                ids, names = body
                items = dict(self._items())
                out = [(i, {k: v for k, v in items[i].items() if not names or k in names})
                       for i in ids if i in items]
                return new_method_return(msg, "a(ia{sv})", (out,))
            if member == "GetProperty":
                i, name = body
                return new_method_return(msg, "v", (dict(self._items())[i][name],))
            if member == "Event":
                i, event, _data, _ts = body
                if event == "clicked":
                    self.click(i)
                return new_method_return(msg)
            if member == "EventGroup":
                for i, event, _data, _ts in body[0]:
                    if event == "clicked":
                        self.click(i)
                return new_method_return(msg, "ai", ([],))
            if member == "AboutToShow":
                return new_method_return(msg, "b", (False,))
            if member == "AboutToShowGroup":
                return new_method_return(msg, "aiai", ([], []))
        return new_error(msg, "org.freedesktop.DBus.Error.UnknownMethod", "s",
                         (f"{iface}.{member} on {path}",))

    # ── run ─────────────────────────────────────────────────────────────────
    def run(self):
        reply = self.conn.send_and_get_reply(message_bus.RequestName(self.name))
        log("Bus-Name", self.name, "->", reply.body)
        watcher = DBusAddress("/StatusNotifierWatcher",
                              bus_name="org.kde.StatusNotifierWatcher",
                              interface="org.kde.StatusNotifierWatcher")
        # Not waiting for the reply: the watcher (and the panel behind it) may
        # call us back before it answers, and those calls must be served.
        self.conn.send(new_method_call(watcher, "RegisterStatusNotifierItem", "s", (self.name,)))
        log("Beim Tray angemeldet – wartet auf Antwort …")
        next_blink = time.monotonic() + 0.7
        while self.running:
            try:
                msg = self.conn.receive(timeout=max(0.0, next_blink - time.monotonic()))
            except TimeoutError:
                msg = None
            if msg is not None:
                if (msg.header.message_type == MessageType.error and
                        msg.header.fields.get(HeaderFields.error_name, "").endswith("ServiceUnknown")):
                    log("KEIN TRAY: Es läuft kein StatusNotifierWatcher (unter GNOME fehlt "
                        "die Erweiterung AppIndicator).")
                    self.notify("NiCo Nano", "Kein Tray gefunden – nur Benachrichtigungen gehen.")
                self.handle(msg)
            if time.monotonic() >= next_blink:
                next_blink = time.monotonic() + 0.7
                if self.state == "blink":
                    self.dot = not self.dot
                    self.conn.send(new_signal(self.item_addr, "NewIcon"))
        log("Beendet.")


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


if __name__ == "__main__":
    try:
        Tray().run()
    except KeyboardInterrupt:
        log("Abgebrochen (Strg+C).")
        sys.exit(0)
