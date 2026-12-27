#!/usr/bin/env python3
"""ZAudio Equalizer – Égaliseur système Ubuntu 10 bandes en temps réel (sans coupure).

Moteur DSP natif en mémoire partagée : les réglages s'appliquent instantanément
sans jamais redémarrer PipeWire ni mettre Netflix/YouTube en pause.
"""
import json
import math
import mmap
import os
import signal
import struct
import subprocess
import tempfile

import cairo
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, Gdk, Gio, GLib

APP_ID = "local.bettercallsound.eq"
APP_NAME = "Better Call Sound"
SINK_NAME = "zaudio_eq"
SHM_PATH = "/dev/shm/zaudio_dsp_state"
CONF_PATH = os.path.join(tempfile.gettempdir(), "zaudio-filter-chain.conf")
SETTINGS_PATH = os.path.expanduser("~/.config/zaudio/settings_v2.json")

ZAUDIO_MAGIC = 0x5A415544
CTRL_FMT = "=IIif10fiiif"
CTRL_SIZE = struct.calcsize(CTRL_FMT)  # 72 bytes
NUM_BANDS = 10
NUM_SPEC = 36
SHM_SIZE = CTRL_SIZE + NUM_SPEC * 4    # 216 bytes

BAND_FREQS = [31, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
BAND_LABELS = ["31 Hz", "63 Hz", "125 Hz", "250 Hz", "500 Hz", "1 kHz", "2 kHz", "4 kHz", "8 kHz", "16 kHz"]

DEFAULT_PRESETS = {
    "Dialogues (Netflix)": dict(
        gains=[-6.0, -5.0, -3.5, -1.5, 0.5, 4.0, 6.0, 4.5, 1.0, -2.0],
        pre=-1.0, bass=False, wide=False, limiter=True,
    ),
    "Dialogues forts": dict(
        gains=[-9.0, -7.5, -5.0, -2.0, 1.0, 5.5, 8.0, 6.0, 1.5, -3.0],
        pre=-2.0, bass=False, wide=False, limiter=True,
    ),
    "Mode nuit": dict(
        gains=[-11.0, -9.0, -6.0, -2.0, 0.5, 4.0, 6.0, 3.5, 0.0, -4.0],
        pre=-1.5, bass=False, wide=False, limiter=True,
    ),
    "Bass Boost (Custom)": dict(
        gains=[5.5, 4.0, 1.5, -0.5, -2.0, -2.0, -0.5, 1.0, 3.0, 4.0],
        pre=2.5, bass=True, wide=False, limiter=False,
    ),
    "Cinéma équilibré": dict(
        gains=[-2.0, -1.5, -0.5, 0.0, 0.5, 2.5, 3.5, 2.5, 1.0, 0.0],
        pre=-0.5, bass=False, wide=True, limiter=True,
    ),
    "Normal (à plat)": dict(
        gains=[0.0] * 10,
        pre=0.0, bass=False, wide=False, limiter=False,
    ),
}

CSS = """
window, .background {
    background-color: #1f1f1f;
    color: #eaeaea;
}
headerbar {
    background-color: #2b2b2b;
    border-bottom: 1px solid #353535;
    min-height: 42px;
}
.topbar {
    background-color: #262626;
    border-bottom: 1px solid #323232;
    padding: 10px 18px;
}
.bottombar {
    background-color: #262626;
    border-top: 1px solid #323232;
    padding: 10px 18px;
}
.eq-title {
    font-size: 16px;
    font-weight: 700;
    color: #ffffff;
}
.dim-text {
    color: #a8a8a8;
    font-size: 13px;
}
.db-label {
    color: #9e9e9e;
    font-size: 11px;
    font-feature-settings: "tnum";
}
.freq-label {
    color: #dcdcdc;
    font-size: 12px;
    font-weight: 500;
}
button.za-btn {
    background-color: #383838;
    color: #f0f0f0;
    border: 1px solid #474747;
    border-radius: 7px;
    padding: 5px 13px;
    font-weight: 500;
    min-height: 30px;
}
button.za-btn:hover {
    background-color: #464646;
}
button.za-btn.applied {
    background-color: #3d2a22;
    border-color: #E95420;
    color: #ffb89e;
}
dropdown > button {
    background-color: #343434;
    border: 1px solid #454545;
    border-radius: 7px;
    color: #f0f0f0;
    min-height: 30px;
}
switch {
    background-color: #4a4a4a;
    border-radius: 99px;
    min-width: 44px;
    min-height: 24px;
}
switch:checked {
    background-color: #E95420;
}
switch > slider {
    background-color: #ffffff;
    border-radius: 99px;
    margin: 2px;
    min-width: 20px;
    min-height: 20px;
}
scale trough {
    background-color: #464646;
    border-radius: 3px;
    min-width: 4px;
    min-height: 4px;
}
scale highlight {
    background-color: #E95420;
    border-radius: 3px;
}
scale slider {
    background-color: #E95420;
    border: 2px solid #ff7644;
    border-radius: 99px;
    min-width: 16px;
    min-height: 16px;
    box-shadow: 0 1px 4px rgba(0, 0, 0, 0.55);
}
scale marks indicator {
    color: #5a5a5a;
    min-width: 6px;
    min-height: 1px;
}
separator.eq-sep {
    background-color: #323232;
    min-height: 1px;
}
.io-panel {
    background-color: #252525;
    border: 1px solid #343434;
    border-radius: 10px;
    padding: 10px 14px;
}
button.mute-btn {
    background-color: #343434;
    border: 1px solid #454545;
    border-radius: 7px;
    min-width: 32px;
    min-height: 30px;
    padding: 2px 6px;
}
button.mute-btn:hover {
    background-color: #444444;
}
button.mute-btn.muted {
    background-color: #4a2320;
    border-color: #E95420;
    color: #ff8c69;
}
"""


def find_asset(filename):
    here = os.path.dirname(os.path.realpath(__file__))
    for p in (
        os.path.join(here, filename),
        os.path.expanduser(f"~/.local/share/zaudio/{filename}"),
    ):
        if os.path.exists(p):
            return p
    return None


DSP_PATH = find_asset("zaudio_dsp.so")
LOGO_PATH = find_asset("logo.png")
ICON_PNG_PATH = find_asset("better-call-sound.svg")


def sh(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True).stdout


def pw_dump():
    try:
        return json.loads(sh("pw-dump"))
    except Exception:
        return []


def list_audio_sinks():
    """Retourne [(node_name, description, id), ...] hors zaudio_eq."""
    sinks = []
    for o in pw_dump():
        if o.get("type") == "PipeWire:Interface:Node":
            props = o.get("info", {}).get("props", {})
            if props.get("media.class") == "Audio/Sink":
                name = props.get("node.name", "")
                if name and name != SINK_NAME:
                    desc = props.get("node.description") or props.get("node.nick") or name
                    sinks.append((name, desc, o["id"]))
    return sinks


def list_audio_sources():
    """Retourne [(node_name, description, id), ...] pour les micros."""
    sources = []
    for o in pw_dump():
        if o.get("type") == "PipeWire:Interface:Node":
            props = o.get("info", {}).get("props", {})
            if props.get("media.class") == "Audio/Source":
                name = props.get("node.name", "")
                if name and not name.endswith(".monitor"):
                    desc = props.get("node.description") or props.get("node.nick") or name
                    sources.append((name, desc, o["id"]))
    return sources


def get_default_sink_name():
    for o in pw_dump():
        if o.get("type") == "PipeWire:Interface:Metadata":
            for m in o.get("metadata", []):
                if m.get("key") == "default.audio.sink":
                    v = m.get("value")
                    name = v.get("name") if isinstance(v, dict) else None
                    if name and name != SINK_NAME:
                        return name
    sinks = list_audio_sinks()
    return sinks[0][0] if sinks else None


def get_default_source_name():
    for o in pw_dump():
        if o.get("type") == "PipeWire:Interface:Metadata":
            for m in o.get("metadata", []):
                if m.get("key") == "default.audio.source":
                    v = m.get("value")
                    name = v.get("name") if isinstance(v, dict) else None
                    if name:
                        return name
    sources = list_audio_sources()
    return sources[0][0] if sources else None


def get_node_volume(node_id):
    """Retourne (volume_pct: int, muted: bool)."""
    if node_id is None:
        return 100, False
    out = sh("wpctl", "get-volume", str(node_id)).strip()
    muted = "[MUTED]" in out
    pct = 100
    parts = out.split()
    if len(parts) >= 2:
        try:
            pct = int(round(float(parts[1]) * 100))
        except ValueError:
            pass
    return max(0, min(150, pct)), muted


def set_node_volume(node_id, pct):
    if node_id is None:
        return
    val = max(0.0, min(1.5, pct / 100.0))
    subprocess.Popen(["wpctl", "set-volume", str(node_id), f"{val:.2f}"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def toggle_node_mute(node_id):
    if node_id is None:
        return
    sh("wpctl", "set-mute", str(node_id), "toggle")


def find_node_id(name):
    if not name:
        return None
    for o in pw_dump():
        if o.get("type") == "PipeWire:Interface:Node":
            if o.get("info", {}).get("props", {}).get("node.name") == name:
                return o["id"]
    return None


def build_pipewire_conf(target_sink):
    tgt = f'target.object = "{target_sink}"' if target_sink else ""
    return f'''
context.properties = {{ log.level = 1 }}
context.spa-libs = {{
    audio.convert.* = audioconvert/libspa-audioconvert
    support.*       = support/libspa-support
}}
context.modules = [
    {{ name = libpipewire-module-rt args = {{ nice.level = -11 }} flags = [ ifexists nofail ] }}
    {{ name = libpipewire-module-protocol-native }}
    {{ name = libpipewire-module-client-node }}
    {{ name = libpipewire-module-adapter }}
    {{ name = libpipewire-module-filter-chain
        args = {{
            node.description = "Better Call Sound"
            media.name = "Better Call Sound"
            filter.graph = {{
                nodes = [
                    {{ type = ladspa name = dsp plugin = "{DSP_PATH}" label = zaudio_dsp }}
                ]
                inputs = [ "dsp:Left input" "dsp:Right input" ]
                outputs = [ "dsp:Left output" "dsp:Right output" ]
            }}
            audio.channels = 2
            audio.position = [ FL FR ]
            capture.props = {{ node.name = "{SINK_NAME}" media.class = Audio/Sink }}
            playback.props = {{ node.name = "{SINK_NAME}_out" node.passive = true {tgt} }}
        }}
    }}
]
'''


class SharedDSP:
    """Pont mémoire partagée zéro-latence entre l'UI Python et le plugin DSP C."""
    def __init__(self):
        fd = os.open(SHM_PATH, os.O_RDWR | os.O_CREAT, 0o600)
        os.ftruncate(fd, SHM_SIZE)
        self.mm = mmap.mmap(fd, SHM_SIZE, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE)
        os.close(fd)
        self.version = 1

    def write(self, enabled, preamp, gains, bass, wide, limiter, limiter_strength=0.72):
        self.version = (self.version + 1) & 0xFFFFFFFF
        if self.version == 0:
            self.version = 1
        packed = struct.pack(
            CTRL_FMT,
            ZAUDIO_MAGIC,
            self.version,
            1 if enabled else 0,
            float(preamp),
            *[float(g) for g in gains],
            1 if bass else 0,
            1 if wide else 0,
            1 if limiter else 0,
            float(limiter_strength),
        )
        self.mm.seek(0)
        self.mm.write(packed)

    def read_spectrum(self):
        self.mm.seek(CTRL_SIZE)
        return struct.unpack(f"={NUM_SPEC}f", self.mm.read(NUM_SPEC * 4))

    def close(self):
        try:
            self.mm.close()
        except Exception:
            pass


class SpectrumWidget(Gtk.Picture):
    """Visualiseur de spectre 36 bandes + courbe EQ lisse orange -> violet (Cairo -> Gdk.MemoryTexture)."""
    def __init__(self, get_gains_cb, get_preamp_cb, get_spec_cb):
        super().__init__()
        self.get_gains = get_gains_cb
        self.get_preamp = get_preamp_cb
        self.get_spec = get_spec_cb
        self.set_size_request(-1, 136)
        self.set_hexpand(True)
        self.set_can_shrink(True)
        self.set_content_fit(Gtk.ContentFit.FILL)
        self.spec = [0.0] * NUM_SPEC
        self._last_size = (720, 136)

    def tick(self):
        self.spec = self.get_spec()
        self.render_frame()
        return True

    def queue_draw(self):
        self.render_frame()

    def render_frame(self):
        w = max(320, self.get_width() or self._last_size[0])
        h = max(120, self.get_height() or self._last_size[1])
        self._last_size = (w, h)
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
        cr = cairo.Context(surface)
        self.on_draw(cr, w, h)
        surface.flush()
        data = bytes(surface.get_data())
        tex = Gdk.MemoryTexture.new(
            w, h,
            Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED,
            GLib.Bytes.new(data),
            surface.get_stride(),
        )
        self.set_paintable(tex)

    def on_draw(self, cr, w, h):
        r = 10.0
        # Fond arrondi sombre
        cr.new_sub_path()
        cr.arc(w - r, r, r, -math.pi / 2, 0)
        cr.arc(w - r, h - r, r, 0, math.pi / 2)
        cr.arc(r, h - r, r, math.pi / 2, math.pi)
        cr.arc(r, r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()
        cr.clip_preserve()

        bg = cairo.LinearGradient(0, 0, 0, h)
        bg.add_color_stop_rgb(0.0, 0.09, 0.09, 0.10)
        bg.add_color_stop_rgb(1.0, 0.12, 0.11, 0.12)
        cr.set_source(bg)
        cr.fill()

        # Grille subtile (horizontale et logarithmique verticale)
        cr.set_line_width(1.0)
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.06)
        for frac in (0.25, 0.5, 0.75):
            y = round(h * frac) + 0.5
            cr.move_to(0, y)
            cr.line_to(w, y)
        cr.stroke()

        log_min, log_max = math.log10(25.0), math.log10(18000.0)
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.05)
        for f in (31, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000):
            x = (math.log10(f) - log_min) / (log_max - log_min) * w
            cr.move_to(round(x) + 0.5, 0)
            cr.line_to(round(x) + 0.5, h)
        cr.stroke()

        # Dégradé horizontal orange -> rose -> violet
        grad = cairo.LinearGradient(0, 0, w, 0)
        grad.add_color_stop_rgba(0.00, 0.91, 0.33, 0.13, 0.92)  # #E95420
        grad.add_color_stop_rgba(0.48, 0.84, 0.36, 0.38, 0.88)
        grad.add_color_stop_rgba(1.00, 0.56, 0.42, 0.85, 0.90)  # violet

        # Barres de spectre en temps réel (style LED / barres segmentées subtiles)
        pad_x = 10.0
        usable_w = max(10.0, w - 2 * pad_x)
        gap = 3.0
        bar_w = max(3.0, (usable_w - gap * (NUM_SPEC - 1)) / NUM_SPEC)
        gains = self.get_gains()
        pre = self.get_preamp()

        for i in range(NUM_SPEC):
            x = pad_x + i * (bar_w + gap)
            # Combine spectre audio temps réel + léger plancher visuel basé sur l'EQ
            t = i / (NUM_SPEC - 1)
            band_pos = t * (NUM_BANDS - 1)
            b0 = int(band_pos)
            b1 = min(NUM_BANDS - 1, b0 + 1)
            frac = band_pos - b0
            eq_db = gains[b0] * (1.0 - frac) + gains[b1] * frac + pre * 0.4
            idle_h = max(0.06, min(0.85, 0.30 + eq_db / 28.0))
            lvl = max(self.spec[i], idle_h * 0.42)
            bar_h = max(4.0, lvl * (h - 14.0))
            y = h - bar_h - 4.0

            cr.set_source(grad)
            cr.rectangle(x, y, bar_w, bar_h)
            cr.fill()

        # Fines lignes horizontales sombres pour l'effet barres segmentées
        cr.set_source_rgba(0.09, 0.09, 0.10, 0.45)
        cr.set_line_width(1.2)
        for yy in range(int(h) - 8, 4, 6):
            cr.move_to(pad_x, yy)
            cr.line_to(w - pad_x, yy)
        cr.stroke()

        # Courbe lisse de réponse EQ superposée
        pts = []
        for i, g in enumerate(gains):
            px = pad_x + (i / (NUM_BANDS - 1)) * usable_w
            eff = max(-12.0, min(12.0, g + pre * 0.35))
            py = h * 0.52 - (eff / 12.0) * (h * 0.38)
            pts.append((px, py))

        # Remplissage translucide sous la courbe
        def trace_curve():
            cr.move_to(pts[0][0], pts[0][1])
            for i in range(len(pts) - 1):
                p0 = pts[max(0, i - 1)]
                p1 = pts[i]
                p2 = pts[i + 1]
                p3 = pts[min(len(pts) - 1, i + 2)]
                c1x = p1[0] + (p2[0] - p0[0]) / 6.0
                c1y = p1[1] + (p2[1] - p0[1]) / 6.0
                c2x = p2[0] - (p3[0] - p1[0]) / 6.0
                c2y = p2[1] - (p3[1] - p1[1]) / 6.0
                cr.curve_to(c1x, c1y, c2x, c2y, p2[0], p2[1])

        trace_curve()
        cr.line_to(pts[-1][0], h)
        cr.line_to(pts[0][0], h)
        cr.close_path()
        fill_grad = cairo.LinearGradient(0, 0, w, 0)
        fill_grad.add_color_stop_rgba(0.0, 0.91, 0.33, 0.13, 0.18)
        fill_grad.add_color_stop_rgba(1.0, 0.56, 0.42, 0.85, 0.18)
        cr.set_source(fill_grad)
        cr.fill()

        # Trait lumineux de la courbe EQ
        trace_curve()
        stroke_grad = cairo.LinearGradient(0, 0, w, 0)
        stroke_grad.add_color_stop_rgba(0.0, 1.00, 0.52, 0.32, 0.95)
        stroke_grad.add_color_stop_rgba(0.5, 0.96, 0.55, 0.62, 0.95)
        stroke_grad.add_color_stop_rgba(1.0, 0.72, 0.60, 1.00, 0.95)
        cr.set_source(stroke_grad)
        cr.set_line_width(2.2)
        cr.stroke()

        # Bordure subtile du cadre
        cr.reset_clip()
        cr.new_sub_path()
        cr.arc(w - r, r, r, -math.pi / 2, 0)
        cr.arc(w - r, h - r, r, 0, math.pi / 2)
        cr.arc(r, h - r, r, math.pi / 2, math.pi)
        cr.arc(r, r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.08)
        cr.set_line_width(1.0)
        cr.stroke()


SNI_XML = """
<node>
  <interface name="org.kde.StatusNotifierItem">
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="WindowId" type="u" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="IconThemePath" type="s" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <method name="Activate">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="SecondaryActivate">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <signal name="NewIcon"/>
    <signal name="NewStatus"><arg type="s"/></signal>
  </interface>
</node>
"""

MENU_XML = """
<node>
  <interface name="com.canonical.dbusmenu">
    <property name="Version" type="u" access="read"/>
    <property name="Status" type="s" access="read"/>
    <method name="GetLayout">
      <arg name="parentId" type="i" direction="in"/>
      <arg name="recursionDepth" type="i" direction="in"/>
      <arg name="propertyNames" type="as" direction="in"/>
      <arg name="revision" type="u" direction="out"/>
      <arg name="layout" type="(ia{sv}av)" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg name="ids" type="ai" direction="in"/>
      <arg name="propertyNames" type="as" direction="in"/>
      <arg name="properties" type="a(ia{sv})" direction="out"/>
    </method>
    <method name="Event">
      <arg name="id" type="i" direction="in"/>
      <arg name="eventId" type="s" direction="in"/>
      <arg name="data" type="v" direction="in"/>
      <arg name="timestamp" type="u" direction="in"/>
    </method>
    <method name="AboutToShow">
      <arg name="id" type="i" direction="in"/>
      <arg name="needUpdate" type="b" direction="out"/>
    </method>
    <signal name="LayoutUpdated">
      <arg name="revision" type="u"/>
      <arg name="parent" type="i"/>
    </signal>
  </interface>
</node>
"""


class UbuntuTray:
    """Icône native dans la barre supérieure Ubuntu (StatusNotifierItem + DBusMenu)."""
    def __init__(self, app):
        self.app = app
        self.bus = None
        self.reg_ids = []
        self.revision = 1
        self.active = False
        self._items = []
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            sni_info = Gio.DBusNodeInfo.new_for_xml(SNI_XML)
            menu_info = Gio.DBusNodeInfo.new_for_xml(MENU_XML)
            self.reg_ids.append(self.bus.register_object(
                "/StatusNotifierItem", sni_info.interfaces[0],
                self._sni_call, self._sni_get_prop, None,
            ))
            self.reg_ids.append(self.bus.register_object(
                "/MenuBar", menu_info.interfaces[0],
                self._menu_call, self._menu_get_prop, None,
            ))
            self.bus.call_sync(
                "org.kde.StatusNotifierWatcher",
                "/StatusNotifierWatcher",
                "org.kde.StatusNotifierWatcher",
                "RegisterStatusNotifierItem",
                GLib.Variant("(s)", ("/StatusNotifierItem",)),
                None, Gio.DBusCallFlags.NONE, 2000, None,
            )
            self.active = True
        except Exception:
            self.active = False

    def _build_menu_items(self):
        items = [
            (1, "Afficher / Masquer", None, None),
            (2, "Égaliseur actif", "checkmark", 1 if self.app.eq_switch.get_active() else 0),
            (3, None, "separator", None),
        ]
        quick = ["Dialogues (Netflix)", "Dialogues forts", "Mode nuit", "Bass Boost (Custom)", "Normal (à plat)"]
        sel_idx = self.app.preset_dd.get_selected()
        names = list(self.app.presets.keys())
        cur_name = names[sel_idx] if 0 <= sel_idx < len(names) else ""
        nid = 10
        for p in quick:
            if p in self.app.presets:
                items.append((nid, p, "radio", 1 if p == cur_name else 0))
                nid += 1
        items.append((98, None, "separator", None))
        items.append((99, "Quitter Better Call Sound", None, None))
        self._items = items
        return items

    def notify_updated(self):
        if not self.active or not self.bus:
            return
        self.revision += 1
        try:
            self.bus.emit_signal(
                None, "/MenuBar", "com.canonical.dbusmenu", "LayoutUpdated",
                GLib.Variant("(ui)", (self.revision, 0)),
            )
        except Exception:
            pass

    def _sni_get_prop(self, _conn, _sender, _path, _iface, prop):
        icon_dir = os.path.dirname(ICON_PNG_PATH) if ICON_PNG_PATH else ""
        props = {
            "Category": GLib.Variant("s", "ApplicationStatus"),
            "Id": GLib.Variant("s", "better-call-sound"),
            "Title": GLib.Variant("s", APP_NAME),
            "Status": GLib.Variant("s", "Active"),
            "WindowId": GLib.Variant("u", 0),
            "IconName": GLib.Variant("s", "better-call-sound"),
            "IconThemePath": GLib.Variant("s", icon_dir),
            "Menu": GLib.Variant("o", "/MenuBar"),
            "ItemIsMenu": GLib.Variant("b", False),
        }
        return props.get(prop)

    def _sni_call(self, _conn, _sender, _path, _iface, method, _params, invoc):
        if method == "Activate":
            GLib.idle_add(self.app.toggle_window)
        elif method == "SecondaryActivate":
            GLib.idle_add(self.app.toggle_eq_enabled)
        invoc.return_value(None)

    def _menu_get_prop(self, _conn, _sender, _path, _iface, prop):
        if prop == "Version":
            return GLib.Variant("u", 3)
        if prop == "Status":
            return GLib.Variant("s", "normal")
        return None

    def _item_props(self, label, kind, state):
        if kind == "separator":
            return {"type": GLib.Variant("s", "separator"), "visible": GLib.Variant("b", True)}
        d = {
            "label": GLib.Variant("s", label or ""),
            "enabled": GLib.Variant("b", True),
            "visible": GLib.Variant("b", True),
        }
        if kind in ("checkmark", "radio"):
            d["toggle-type"] = GLib.Variant("s", kind)
            d["toggle-state"] = GLib.Variant("i", int(state or 0))
        return d

    def _menu_call(self, _conn, _sender, _path, _iface, method, params, invoc):
        if method == "GetLayout":
            items = self._build_menu_items()
            children = [
                GLib.Variant("(ia{sv}av)", (iid, self._item_props(lbl, kind, st), []))
                for iid, lbl, kind, st in items
            ]
            root = (0, {"children-display": GLib.Variant("s", "submenu")}, children)
            invoc.return_value(GLib.Variant("(u(ia{sv}av))", (self.revision, root)))
        elif method == "GetGroupProperties":
            ids = params.unpack()[0]
            items = {iid: (lbl, kind, st) for iid, lbl, kind, st in self._build_menu_items()}
            res = []
            for iid in ids:
                if iid in items:
                    res.append((iid, self._item_props(*items[iid])))
            invoc.return_value(GLib.Variant("(a(ia{sv}))", (res,)))
        elif method == "AboutToShow":
            self._build_menu_items()
            invoc.return_value(GLib.Variant("(b)", (True,)))
        elif method == "Event":
            iid, ev, _data, _ts = params.unpack()
            if ev == "clicked":
                GLib.idle_add(self._handle_click, iid)
            invoc.return_value(None)
        else:
            invoc.return_value(None)

    def _handle_click(self, iid):
        if iid == 1:
            self.app.toggle_window()
        elif iid == 2:
            self.app.toggle_eq_enabled()
        elif iid == 99:
            self.app.quit_app()
        else:
            for item_id, label, kind, _st in self._items:
                if item_id == iid and kind == "radio" and label in self.app.presets:
                    names = list(self.app.presets.keys())
                    self.app.preset_dd.set_selected(names.index(label))
                    break
        return False

    def unregister(self):
        if self.bus:
            for rid in self.reg_ids:
                try:
                    self.bus.unregister_object(rid)
                except Exception:
                    pass
        self.reg_ids.clear()
        self.active = False


class ZAudioApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)
        self.dsp = SharedDSP()
        self.proc = None
        self.win = None
        self.loading = False
        self.sinks = list_audio_sinks()
        self.sources = list_audio_sources()
        self.orig_sink = get_default_sink_name()
        self.target_sink = self.orig_sink
        self.target_source = get_default_source_name()
        self.system_wide = True
        self.presets = {k: dict(v) for k, v in DEFAULT_PRESETS.items()}
        self.scales = []
        self.spec_timer = None
        self.save_timer = None
        self.vol_timer = None
        self.mic_timer = None
        self.sync_vol_timer = None
        self.tray = None
        self._quitting = False

    # ---------- moteur PipeWire (lancé UNE SEULE FOIS -> zéro pause sur Netflix) ----------
    def start_engine(self):
        if not DSP_PATH:
            return
        self.stop_engine()
        with open(CONF_PATH, "w") as f:
            f.write(build_pipewire_conf(self.target_sink))
        self.proc = subprocess.Popen(
            ["pipewire", "-c", CONF_PATH],
            stderr=subprocess.PIPE,
            text=True,
        )
        GLib.timeout_add(400, self._wait_sink_ready)

    def _wait_sink_ready(self):
        if self.proc and self.proc.poll() is not None:
            return False
        nid = find_node_id(SINK_NAME)
        if nid is None:
            return True if self.proc else False
        if self.system_wide:
            sh("wpctl", "set-default", str(nid))
        return False

    def stop_engine(self):
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(2)
            except Exception:
                self.proc.kill()
            self.proc = None

    def restore_default_sink(self):
        nid = find_node_id(self.orig_sink)
        if nid is not None:
            sh("wpctl", "set-default", str(nid))

    # ---------- mise à jour temps réel SANS redémarrer PipeWire ----------
    def push_dsp(self, *_):
        if self.loading:
            return
        gains = [s.get_value() for s in self.scales]
        pre = self.pre_scale.get_value()
        self.pre_val.set_text(f"{pre:+.1f} dB")
        self.dsp.write(
            enabled=self.eq_switch.get_active(),
            preamp=pre,
            gains=gains,
            bass=self.bass_switch.get_active(),
            wide=self.wide_switch.get_active(),
            limiter=self.lim_switch.get_active(),
        )
        if hasattr(self, "spectrum"):
            self.spectrum.queue_draw()
        if self.tray:
            self.tray.notify_updated()
        self.schedule_save()

    def schedule_save(self):
        if self.save_timer:
            GLib.source_remove(self.save_timer)
        self.save_timer = GLib.timeout_add(500, self.save_settings)

    def save_settings(self):
        self.save_timer = None
        os.makedirs(os.path.dirname(SETTINGS_PATH), exist_ok=True)
        names = list(self.presets.keys())
        sel = self.preset_dd.get_selected()
        cur_name = names[sel] if 0 <= sel < len(names) else "Dialogues (Netflix)"
        data = dict(
            enabled=self.eq_switch.get_active(),
            preset=cur_name,
            gains=[round(s.get_value(), 1) for s in self.scales],
            pre=round(self.pre_scale.get_value(), 1),
            bass=self.bass_switch.get_active(),
            wide=self.wide_switch.get_active(),
            limiter=self.lim_switch.get_active(),
            custom_presets={k: v for k, v in self.presets.items() if k not in DEFAULT_PRESETS},
        )
        with open(SETTINGS_PATH, "w") as f:
            json.dump(data, f, indent=2)
        return False

    def load_settings(self):
        try:
            with open(SETTINGS_PATH) as f:
                d = json.load(f)
            for k, v in d.get("custom_presets", {}).items():
                self.presets[k] = v
            if len(d.get("gains", [])) == NUM_BANDS:
                return d
        except Exception:
            pass
        p = DEFAULT_PRESETS["Dialogues (Netflix)"]
        return dict(
            enabled=True,
            preset="Dialogues (Netflix)",
            gains=list(p["gains"]),
            pre=p["pre"],
            bass=p["bass"],
            wide=p["wide"],
            limiter=p["limiter"],
        )

    # ---------- actions UI ----------
    def apply_preset_dict(self, p):
        self.loading = True
        for s, g in zip(self.scales, p["gains"]):
            s.set_value(g)
        self.pre_scale.set_value(p["pre"])
        self.pre_val.set_text(f"{p['pre']:+.1f} dB")
        self.bass_switch.set_active(bool(p.get("bass", False)))
        self.wide_switch.set_active(bool(p.get("wide", False)))
        self.lim_switch.set_active(bool(p.get("limiter", False)))
        self.loading = False
        self.push_dsp()

    def on_preset_changed(self, dd, _):
        if self.loading:
            return
        names = list(self.presets.keys())
        idx = dd.get_selected()
        if 0 <= idx < len(names):
            self.apply_preset_dict(self.presets[names[idx]])

    def on_save_preset(self, *_):
        names = list(self.presets.keys())
        idx = self.preset_dd.get_selected()
        name = names[idx] if 0 <= idx < len(names) else "Mon préréglage"
        self.presets[name] = dict(
            gains=[round(s.get_value(), 1) for s in self.scales],
            pre=round(self.pre_scale.get_value(), 1),
            bass=self.bass_switch.get_active(),
            wide=self.wide_switch.get_active(),
            limiter=self.lim_switch.get_active(),
        )
        self.save_settings()
        self.save_btn.set_label("Saved ✓")
        GLib.timeout_add(1200, lambda: (self.save_btn.set_label("Save"), False)[1])

    def on_add_preset(self, *_):
        dlg = Adw.MessageDialog(
            transient_for=self.win,
            heading="Nouveau préréglage",
            body="Nom du préréglage à enregistrer avec les réglages actuels :",
        )
        entry = Gtk.Entry(placeholder_text="Ex : Films action, Casque...")
        dlg.set_extra_child(entry)
        dlg.add_response("cancel", "Annuler")
        dlg.add_response("add", "Ajouter")
        dlg.set_response_appearance("add", Adw.ResponseAppearance.SUGGESTED)

        def on_resp(_d, resp):
            if resp == "add":
                name = entry.get_text().strip()
                if name:
                    self.presets[name] = dict(
                        gains=[round(s.get_value(), 1) for s in self.scales],
                        pre=round(self.pre_scale.get_value(), 1),
                        bass=self.bass_switch.get_active(),
                        wide=self.wide_switch.get_active(),
                        limiter=self.lim_switch.get_active(),
                    )
                    self.loading = True
                    names = list(self.presets.keys())
                    self.preset_dd.set_model(Gtk.StringList.new(names))
                    self.preset_dd.set_selected(names.index(name))
                    self.loading = False
                    self.save_settings()

        dlg.connect("response", on_resp)
        dlg.present()

    def on_reset(self, *_):
        self.apply_preset_dict(DEFAULT_PRESETS["Normal (à plat)"])

    def on_apply_system_wide(self, *_):
        self.system_wide = not self.system_wide
        if self.system_wide:
            nid = find_node_id(SINK_NAME)
            if nid is not None:
                sh("wpctl", "set-default", str(nid))
            self.apply_btn.add_css_class("applied")
            self.apply_btn.set_label("Apply System-wide ✓")
        else:
            self.restore_default_sink()
            self.apply_btn.remove_css_class("applied")
            self.apply_btn.set_label("Apply System-wide")

    def _current_sink_id(self):
        for name, _, nid in self.sinks:
            if name == self.target_sink:
                return nid
        return find_node_id(self.target_sink)

    def _current_source_id(self):
        for name, _, nid in self.sources:
            if name == self.target_source:
                return nid
        return find_node_id(self.target_source)

    def _update_mute_btn(self, btn, muted, icon_on, icon_off):
        btn.set_icon_name(icon_off if muted else icon_on)
        if muted:
            btn.add_css_class("muted")
        else:
            btn.remove_css_class("muted")

    def sync_system_volumes(self):
        if self.loading or self.vol_timer or self.mic_timer:
            return True
        self.loading = True
        vol, muted = get_node_volume(self._current_sink_id())
        self.master_scale.set_value(vol)
        self.master_val.set_text(f"{vol} %")
        self._update_mute_btn(self.master_mute_btn, muted, "audio-volume-high-symbolic", "audio-volume-muted-symbolic")

        mvol, mmuted = get_node_volume(self._current_source_id())
        self.mic_scale.set_value(mvol)
        self.mic_val.set_text(f"{mvol} %")
        self._update_mute_btn(self.mic_mute_btn, mmuted, "audio-input-microphone-symbolic", "microphone-sensitivity-muted-symbolic")
        self.loading = False
        return True

    def on_master_vol_changed(self, scale):
        if self.loading:
            return
        pct = int(round(scale.get_value()))
        self.master_val.set_text(f"{pct} %")
        if self.vol_timer:
            GLib.source_remove(self.vol_timer)
        self.vol_timer = GLib.timeout_add(35, self._apply_master_vol, pct)

    def _apply_master_vol(self, pct):
        self.vol_timer = None
        set_node_volume(self._current_sink_id(), pct)
        return False

    def on_master_mute(self, *_):
        nid = self._current_sink_id()
        toggle_node_mute(nid)
        _, muted = get_node_volume(nid)
        self._update_mute_btn(self.master_mute_btn, muted, "audio-volume-high-symbolic", "audio-volume-muted-symbolic")

    def on_mic_vol_changed(self, scale):
        if self.loading:
            return
        pct = int(round(scale.get_value()))
        self.mic_val.set_text(f"{pct} %")
        if self.mic_timer:
            GLib.source_remove(self.mic_timer)
        self.mic_timer = GLib.timeout_add(35, self._apply_mic_vol, pct)

    def _apply_mic_vol(self, pct):
        self.mic_timer = None
        set_node_volume(self._current_source_id(), pct)
        return False

    def on_mic_mute(self, *_):
        nid = self._current_source_id()
        toggle_node_mute(nid)
        _, muted = get_node_volume(nid)
        self._update_mute_btn(self.mic_mute_btn, muted, "audio-input-microphone-symbolic", "microphone-sensitivity-muted-symbolic")

    def on_output_changed(self, dd, _):
        if self.loading or not self.sinks:
            return
        idx = dd.get_selected()
        if 0 <= idx < len(self.sinks):
            new_sink = self.sinks[idx][0]
            if new_sink != self.target_sink:
                self.target_sink = new_sink
                self.orig_sink = new_sink
                self.start_engine()
                self.sync_system_volumes()

    def on_input_changed(self, dd, _):
        if self.loading or not self.sources:
            return
        idx = dd.get_selected()
        if 0 <= idx < len(self.sources):
            name, _, nid = self.sources[idx]
            self.target_source = name
            sh("wpctl", "set-default", str(nid))
            self.sync_system_volumes()

    def toggle_window(self):
        if not self.win:
            return False
        if self.win.is_visible():
            self.win.set_visible(False)
        else:
            self.win.set_visible(True)
            self.win.present()
        return False

    def toggle_eq_enabled(self):
        self.eq_switch.set_active(not self.eq_switch.get_active())
        return False

    def quit_app(self, *_):
        self._quitting = True
        self.quit()
        return False

    # ---------- construction de l'interface ----------
    def do_activate(self):
        if self.win:
            self.win.set_visible(True)
            self.win.present()
            return

        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS.encode("utf-8"))
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self.win = Adw.ApplicationWindow(application=self, title=APP_NAME)
        self.win.set_default_size(800, 650)
        self.win.set_icon_name("better-call-sound")

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.win.set_content(root)

        # HeaderBar style Ubuntu
        header = Adw.HeaderBar()
        header.set_title_widget(Gtk.Label(label=APP_NAME))
        root.append(header)

        data = self.load_settings()

        # Barre supérieure : Logo Better Call Sound + [Switch] ... Presets [DropDown] [Save] [≡]
        topbar = Gtk.Box(spacing=12)
        topbar.add_css_class("topbar")

        if LOGO_PATH and os.path.exists(LOGO_PATH):
            logo_pic = Gtk.Picture.new_for_filename(LOGO_PATH)
            logo_pic.set_size_request(96, 46)
            logo_pic.set_can_shrink(True)
            logo_pic.set_content_fit(Gtk.ContentFit.CONTAIN)
            topbar.append(logo_pic)
        else:
            eq_lbl = Gtk.Label(label=APP_NAME)
            eq_lbl.add_css_class("eq-title")
            topbar.append(eq_lbl)

        self.eq_switch = Gtk.Switch(active=data.get("enabled", True), valign=Gtk.Align.CENTER)
        self.eq_switch.set_tooltip_text("Activer / désactiver l'égaliseur sans couper le son")
        self.eq_switch.connect("notify::active", self.push_dsp)
        topbar.append(self.eq_switch)

        spacer = Gtk.Box(hexpand=True)
        topbar.append(spacer)

        presets_lbl = Gtk.Label(label="Presets")
        presets_lbl.add_css_class("dim-text")
        topbar.append(presets_lbl)

        preset_names = list(self.presets.keys())
        self.preset_dd = Gtk.DropDown.new_from_strings(preset_names)
        cur_preset = data.get("preset", "Dialogues (Netflix)")
        self.preset_dd.set_selected(preset_names.index(cur_preset) if cur_preset in preset_names else 0)
        self.preset_dd.connect("notify::selected", self.on_preset_changed)
        topbar.append(self.preset_dd)

        self.save_btn = Gtk.Button(label="Save")
        self.save_btn.add_css_class("za-btn")
        self.save_btn.connect("clicked", self.on_save_preset)
        topbar.append(self.save_btn)

        menu_btn = Gtk.MenuButton(icon_name="open-menu-symbolic")
        menu_btn.add_css_class("flat")
        pop = Gtk.Popover()
        pop_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=6, margin_bottom=6, margin_start=8, margin_end=8)
        info_lbl = Gtk.Label(
            label="Better Call Sound\nChangement en temps réel sans coupure.\nActivez « Limiter » pour calmer les explosions Netflix.",
            xalign=0,
        )
        info_lbl.add_css_class("dim-text")
        pop_box.append(info_lbl)
        quit_btn = Gtk.Button(label="Quitter l'application")
        quit_btn.add_css_class("za-btn")
        quit_btn.connect("clicked", self.quit_app)
        pop_box.append(quit_btn)
        pop.set_child(pop_box)
        menu_btn.set_popover(pop)
        topbar.append(menu_btn)

        root.append(topbar)

        # Zone centrale
        body = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=12,
            margin_top=14,
            margin_bottom=10,
            margin_start=18,
            margin_end=18,
            vexpand=True,
        )
        root.append(body)

        # Graphique spectre + courbe EQ
        self.spectrum = SpectrumWidget(
            get_gains_cb=lambda: [s.get_value() for s in self.scales],
            get_preamp_cb=lambda: self.pre_scale.get_value(),
            get_spec_cb=self.dsp.read_spectrum,
        )
        body.append(self.spectrum)

        # Panneau Sortie, Entrée (Micro), Volumes & Preamp EQ
        io_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        io_panel.add_css_class("io-panel")

        # Ligne 1 : Sortie + Volume général
        out_row = Gtk.Box(spacing=10)
        out_lbl = Gtk.Label(label="Sortie", width_chars=7, xalign=0)
        out_lbl.add_css_class("dim-text")
        out_row.append(out_lbl)

        sink_labels = [desc for _, desc, _ in self.sinks] or ["Sortie système par défaut"]
        self.out_dd = Gtk.DropDown.new_from_strings(sink_labels)
        self.out_dd.set_size_request(230, -1)
        for i, (name, _, _) in enumerate(self.sinks):
            if name == self.target_sink:
                self.out_dd.set_selected(i)
                break
        self.out_dd.connect("notify::selected", self.on_output_changed)
        out_row.append(self.out_dd)

        self.master_mute_btn = Gtk.Button(icon_name="audio-volume-high-symbolic")
        self.master_mute_btn.add_css_class("mute-btn")
        self.master_mute_btn.set_tooltip_text("Couper / réactiver le son général")
        self.master_mute_btn.connect("clicked", self.on_master_mute)
        out_row.append(self.master_mute_btn)

        mvol, mmuted = get_node_volume(self._current_sink_id())
        self._update_mute_btn(self.master_mute_btn, mmuted, "audio-volume-high-symbolic", "audio-volume-muted-symbolic")
        self.master_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 150, 1)
        self.master_scale.set_hexpand(True)
        self.master_scale.set_draw_value(False)
        self.master_scale.set_value(mvol)
        self.master_scale.connect("value-changed", self.on_master_vol_changed)
        out_row.append(self.master_scale)

        self.master_val = Gtk.Label(label=f"{mvol} %", width_chars=6, xalign=1)
        out_row.append(self.master_val)
        io_panel.append(out_row)

        # Ligne 2 : Entrée (Micro) + Volume micro
        in_row = Gtk.Box(spacing=10)
        in_lbl = Gtk.Label(label="Micro", width_chars=7, xalign=0)
        in_lbl.add_css_class("dim-text")
        in_row.append(in_lbl)

        src_labels = [desc for _, desc, _ in self.sources] or ["Aucun micro détecté"]
        self.in_dd = Gtk.DropDown.new_from_strings(src_labels)
        self.in_dd.set_size_request(230, -1)
        for i, (name, _, _) in enumerate(self.sources):
            if name == self.target_source:
                self.in_dd.set_selected(i)
                break
        self.in_dd.connect("notify::selected", self.on_input_changed)
        in_row.append(self.in_dd)

        self.mic_mute_btn = Gtk.Button(icon_name="audio-input-microphone-symbolic")
        self.mic_mute_btn.add_css_class("mute-btn")
        self.mic_mute_btn.set_tooltip_text("Couper / réactiver le micro")
        self.mic_mute_btn.connect("clicked", self.on_mic_mute)
        in_row.append(self.mic_mute_btn)

        micv, micm = get_node_volume(self._current_source_id())
        self._update_mute_btn(self.mic_mute_btn, micm, "audio-input-microphone-symbolic", "microphone-sensitivity-muted-symbolic")
        self.mic_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 150, 1)
        self.mic_scale.set_hexpand(True)
        self.mic_scale.set_draw_value(False)
        self.mic_scale.set_value(micv)
        self.mic_scale.connect("value-changed", self.on_mic_vol_changed)
        in_row.append(self.mic_scale)

        self.mic_val = Gtk.Label(label=f"{micv} %", width_chars=6, xalign=1)
        in_row.append(self.mic_val)
        io_panel.append(in_row)

        # Ligne 3 : Preamp EQ
        pre_row = Gtk.Box(spacing=10)
        pre_lbl = Gtk.Label(label="Preamp", width_chars=7, xalign=0)
        pre_lbl.add_css_class("dim-text")
        pre_row.append(pre_lbl)

        self.pre_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, -12.0, 12.0, 0.5)
        self.pre_scale.set_hexpand(True)
        self.pre_scale.set_draw_value(False)
        self.pre_scale.set_value(data["pre"])
        self.pre_scale.connect("value-changed", self.push_dsp)
        pre_row.append(self.pre_scale)

        self.pre_val = Gtk.Label(label=f"{data['pre']:+.1f} dB", width_chars=7, xalign=1)
        pre_row.append(self.pre_val)
        io_panel.append(pre_row)

        body.append(io_panel)

        sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        sep.add_css_class("eq-sep")
        body.append(sep)

        # Zone 10 bandes EQ avec échelle dB à gauche
        eq_area = Gtk.Box(spacing=6, vexpand=True)

        # Échelle dB à gauche
        db_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=26, margin_bottom=6)
        for txt in ("+12 dB", "+6 dB", "0 dB", "-6 dB", "-12 dB"):
            l = Gtk.Label(label=txt, xalign=1, vexpand=True)
            l.add_css_class("db-label")
            db_col.append(l)
        eq_area.append(db_col)

        sliders_box = Gtk.Box(spacing=4, homogeneous=True, hexpand=True, vexpand=True)
        for freq_txt, g in zip(BAND_LABELS, data["gains"]):
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            fl = Gtk.Label(label=freq_txt)
            fl.add_css_class("freq-label")
            col.append(fl)

            s = Gtk.Scale.new_with_range(Gtk.Orientation.VERTICAL, -12.0, 12.0, 0.5)
            s.set_inverted(True)
            s.set_vexpand(True)
            s.set_size_request(-1, 210)
            s.set_draw_value(False)
            s.set_value(g)
            for mk in (-12, -9, -6, -3, 0, 3, 6, 9, 12):
                s.add_mark(mk, Gtk.PositionType.LEFT, None)
                s.add_mark(mk, Gtk.PositionType.RIGHT, None)
            s.connect("value-changed", self.push_dsp)
            self.scales.append(s)
            col.append(s)
            sliders_box.append(col)

        eq_area.append(sliders_box)
        body.append(eq_area)

        # Barre inférieure : Reset | Add Preset | Apply System-wide ... Bass Enhancer | Stereo Widener | Limiter
        bot = Gtk.Box(spacing=8)
        bot.add_css_class("bottombar")

        reset_btn = Gtk.Button(label="Reset")
        reset_btn.add_css_class("za-btn")
        reset_btn.connect("clicked", self.on_reset)
        bot.append(reset_btn)

        add_btn = Gtk.Button(label="Add Preset")
        add_btn.add_css_class("za-btn")
        add_btn.connect("clicked", self.on_add_preset)
        bot.append(add_btn)

        self.apply_btn = Gtk.Button(label="Apply System-wide ✓")
        self.apply_btn.add_css_class("za-btn")
        self.apply_btn.add_css_class("applied")
        self.apply_btn.set_tooltip_text("Appliquer l'égaliseur sur tout le son du PC (Netflix, YouTube, etc.)")
        self.apply_btn.connect("clicked", self.on_apply_system_wide)
        bot.append(self.apply_btn)

        bot.append(Gtk.Box(hexpand=True))

        def make_toggle(label_txt, active_val, tip):
            lbl = Gtk.Label(label=label_txt, margin_start=6)
            lbl.add_css_class("dim-text")
            sw = Gtk.Switch(active=active_val, valign=Gtk.Align.CENTER)
            sw.set_tooltip_text(tip)
            sw.connect("notify::active", self.push_dsp)
            bot.append(lbl)
            bot.append(sw)
            return sw

        self.bass_switch = make_toggle(
            "Bass Enhancer", data.get("bass", False), "Renforce les basses profondes"
        )
        self.wide_switch = make_toggle(
            "Stereo Widener", data.get("wide", False), "Élargit la scène stéréo"
        )
        self.lim_switch = make_toggle(
            "Limiter", data.get("limiter", True), "Compresseur / Limiteur anti-explosions (idéal pour Netflix)"
        )

        root.append(bot)

        # Pousse l'état initial en mémoire partagée puis lance PipeWire UNE FOIS
        self.push_dsp()
        self.start_engine()
        self.spec_timer = GLib.timeout_add(33, self.spectrum.tick)
        self.sync_vol_timer = GLib.timeout_add(1500, self.sync_system_volumes)
        self.tray = UbuntuTray(self)

        self.win.connect("close-request", self.on_close)
        self.win.present()

    def on_close(self, *_):
        # Si l'icône est dans la barre supérieure Ubuntu, on masque juste la fenêtre
        # pour que l'égaliseur reste actif en arrière-plan !
        if self.tray and self.tray.active and not self._quitting:
            self.win.set_visible(False)
            return True
        self.cleanup()
        return False

    def do_shutdown(self):
        self.cleanup()
        Adw.Application.do_shutdown(self)

    def cleanup(self):
        if self.spec_timer:
            GLib.source_remove(self.spec_timer)
            self.spec_timer = None
        if self.sync_vol_timer:
            GLib.source_remove(self.sync_vol_timer)
            self.sync_vol_timer = None
        if self.tray:
            self.tray.unregister()
            self.tray = None
        self.stop_engine()
        self.restore_default_sink()
        self.dsp.close()


def main():
    app = ZAudioApp()
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, lambda: (app.quit(), False)[1])
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (app.quit(), False)[1])
    app.run()


if __name__ == "__main__":
    main()
