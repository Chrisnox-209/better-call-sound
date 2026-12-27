#!/usr/bin/env python3
"""Better Call Sound v2.0 – Égaliseur système Ubuntu 10 bandes en temps réel (sans coupure).

Fonctionnalités :
- Égaliseur 10 bandes + courbe interactive sur le spectre (édition à la souris)
- Compresseur / Limiteur Anti-Explosions avec curseur d'intensité + GR Meter en direct
- Comparaison A/B instantanée + gestion complète des préréglages (renommer, supprimer, import/export)
- Mixeur par application (volume et muet indépendants pour Brave, Discord, Spotify, VLC...)
- Traitement Micro en temps réel : Noise Gate + Filtre vocal + VU-mètre
- Détection automatique des périphériques (Hot-plug)
- Paramètres : Démarrage automatique Ubuntu + Profils automatiques par application
- Icône dans la barre supérieure Ubuntu (System Tray)
"""
import json
import math
import mmap
import os
import signal
import struct
import subprocess
import sys
import tempfile

import cairo
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, Gdk, Gio, GLib

APP_ID = "local.bettercallsound.eq"
APP_NAME = "Better Call Sound"
SINK_NAME = "zaudio_eq"
MIC_SOURCE_NAME = "zaudio_mic"
SHM_PATH = "/dev/shm/zaudio_dsp_state"
CONF_PATH = os.path.join(tempfile.gettempdir(), "zaudio-filter-chain.conf")
MIC_CONF_PATH = os.path.join(tempfile.gettempdir(), "zaudio-mic-chain.conf")
SETTINGS_PATH = os.path.expanduser("~/.config/zaudio/settings_v2.json")
AUTOSTART_PATH = os.path.expanduser("~/.config/autostart/better-call-sound.desktop")

# Correspondance exacte avec ZAudioShared dans zaudio_dsp.c (248 octets)
ZAUDIO_MAGIC = 0x5A415546
OUT_CTRL_FMT = "=IIif10fiiiff"     # 76 bytes (offset 0)
MIC_CTRL_FMT = "=ifif"             # 16 bytes (offset 76)
TELEM_FMT = "=ffi36f"              # 156 bytes (offset 92)
OUT_CTRL_SIZE = struct.calcsize(OUT_CTRL_FMT)
MIC_CTRL_SIZE = struct.calcsize(MIC_CTRL_FMT)
TELEM_SIZE = struct.calcsize(TELEM_FMT)
SHM_SIZE = OUT_CTRL_SIZE + MIC_CTRL_SIZE + TELEM_SIZE  # 248 bytes

NUM_BANDS = 10
NUM_SPEC = 36

BAND_FREQS = [31, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
BAND_LABELS = ["31 Hz", "63 Hz", "125 Hz", "250 Hz", "500 Hz", "1 kHz", "2 kHz", "4 kHz", "8 kHz", "16 kHz"]

DEFAULT_PRESETS = {
    "Dialogues (Netflix)": dict(
        gains=[-6.0, -5.0, -3.5, -1.5, 0.5, 4.0, 6.0, 4.5, 1.0, -2.0],
        pre=-1.0, bass=False, wide=False, limiter=True, lim_str=72,
    ),
    "Dialogues forts": dict(
        gains=[-9.0, -7.5, -5.0, -2.0, 1.0, 5.5, 8.0, 6.0, 1.5, -3.0],
        pre=-2.0, bass=False, wide=False, limiter=True, lim_str=88,
    ),
    "Mode nuit": dict(
        gains=[-11.0, -9.0, -6.0, -2.0, 0.5, 4.0, 6.0, 3.5, 0.0, -4.0],
        pre=-1.5, bass=False, wide=False, limiter=True, lim_str=100,
    ),
    "Bass Boost (Custom)": dict(
        gains=[5.5, 4.0, 1.5, -0.5, -2.0, -2.0, -0.5, 1.0, 3.0, 4.0],
        pre=2.5, bass=True, wide=False, limiter=False, lim_str=40,
    ),
    "Cinéma équilibré": dict(
        gains=[-2.0, -1.5, -0.5, 0.0, 0.5, 2.5, 3.5, 2.5, 1.0, 0.0],
        pre=-0.5, bass=False, wide=True, limiter=True, lim_str=55,
    ),
    "Normal (à plat)": dict(
        gains=[0.0] * 10,
        pre=0.0, bass=False, wide=False, limiter=False, lim_str=50,
    ),
}

DEFAULT_AUTO_RULES = [
    {"app": "vlc", "preset": "Dialogues (Netflix)"},
    {"app": "mpv", "preset": "Dialogues (Netflix)"},
    {"app": "spotify", "preset": "Bass Boost (Custom)"},
]

CSS = """
window, .background {
    background-color: #1f1f1f;
    color: #eaeaea;
}
headerbar {
    background-color: #2b2b2b;
    border-bottom: 1px solid #353535;
    min-height: 44px;
}
.topbar {
    background-color: #262626;
    border-bottom: 1px solid #323232;
    padding: 8px 18px;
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
.gr-badge {
    color: #ff9c75;
    font-size: 12px;
    font-weight: 600;
    font-feature-settings: "tnum";
}
.gate-open {
    background-color: #1e3d28;
    color: #6ee794;
    border: 1px solid #2f6b42;
    border-radius: 6px;
    padding: 2px 10px;
    font-weight: 700;
    font-size: 11px;
}
.gate-closed {
    background-color: #362626;
    color: #d68585;
    border: 1px solid #593535;
    border-radius: 6px;
    padding: 2px 10px;
    font-weight: 700;
    font-size: 11px;
}
button.za-btn {
    background-color: #383838;
    color: #f0f0f0;
    border: 1px solid #474747;
    border-radius: 7px;
    padding: 4px 11px;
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
progressbar trough {
    background-color: #333333;
    border-radius: 4px;
    min-height: 8px;
}
progressbar progress {
    background-image: linear-gradient(90deg, #E95420, #ff9233);
    border-radius: 4px;
    min-height: 8px;
}
progressbar.mic-vu progress {
    background-image: linear-gradient(90deg, #2ecc71, #f1c40f, #E95420);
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
.mixer-card {
    background-color: #262626;
    border: 1px solid #353535;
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
ICON_SVG_PATH = find_asset("better-call-sound.svg")


def sh(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=3).stdout
    except Exception:
        return ""


def pw_dump():
    try:
        return json.loads(sh("pw-dump"))
    except Exception:
        return []


def list_audio_sinks(data=None):
    data = pw_dump() if data is None else data
    sinks = []
    for o in data:
        if o.get("type") == "PipeWire:Interface:Node":
            props = o.get("info", {}).get("props", {})
            if props.get("media.class") == "Audio/Sink":
                name = props.get("node.name", "")
                if name and name != SINK_NAME:
                    desc = props.get("node.description") or props.get("node.nick") or name
                    sinks.append((name, desc, o["id"]))
    return sinks


def list_audio_sources(data=None):
    data = pw_dump() if data is None else data
    sources = []
    for o in data:
        if o.get("type") == "PipeWire:Interface:Node":
            props = o.get("info", {}).get("props", {})
            if props.get("media.class") == "Audio/Source":
                name = props.get("node.name", "")
                if name and name != MIC_SOURCE_NAME and not name.endswith(".monitor"):
                    desc = props.get("node.description") or props.get("node.nick") or name
                    sources.append((name, desc, o["id"]))
    return sources


def list_output_streams(data=None):
    """Retourne [(node_id, app_name, media_name, state), ...] pour le Mixeur par application."""
    data = pw_dump() if data is None else data
    streams = []
    for o in data:
        if o.get("type") == "PipeWire:Interface:Node":
            info = o.get("info", {})
            props = info.get("props", {})
            if props.get("media.class") == "Stream/Output/Audio":
                nname = props.get("node.name", "")
                if nname.startswith(SINK_NAME) or nname.startswith(MIC_SOURCE_NAME):
                    continue
                app = props.get("application.name") or props.get("node.name") or "Application"
                media = props.get("media.name") or ""
                state = info.get("state", "idle")
                streams.append((o["id"], app, media, state))
    return streams


def get_default_sink_name(data=None):
    data = pw_dump() if data is None else data
    for o in data:
        if o.get("type") == "PipeWire:Interface:Metadata":
            for m in o.get("metadata", []):
                if m.get("key") == "default.audio.sink":
                    v = m.get("value")
                    name = v.get("name") if isinstance(v, dict) else None
                    if name and name != SINK_NAME:
                        return name
    sinks = list_audio_sinks(data)
    return sinks[0][0] if sinks else None


def get_default_source_name(data=None):
    data = pw_dump() if data is None else data
    for o in data:
        if o.get("type") == "PipeWire:Interface:Metadata":
            for m in o.get("metadata", []):
                if m.get("key") == "default.audio.source":
                    v = m.get("value")
                    name = v.get("name") if isinstance(v, dict) else None
                    if name and name != MIC_SOURCE_NAME:
                        return name
    sources = list_audio_sources(data)
    return sources[0][0] if sources else None


def find_node_id(name, data=None):
    if not name:
        return None
    data = pw_dump() if data is None else data
    for o in data:
        if o.get("type") == "PipeWire:Interface:Node":
            if o.get("info", {}).get("props", {}).get("node.name") == name:
                return o["id"]
    return None


def get_node_volume(node_id):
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


def build_mic_pipewire_conf(target_source):
    tgt = f'target.object = "{target_source}"' if target_source else ""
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
            node.description = "Better Call Sound Mic"
            media.name = "Better Call Sound Mic"
            filter.graph = {{
                nodes = [
                    {{ type = ladspa name = micdsp plugin = "{DSP_PATH}" label = zaudio_mic_dsp }}
                ]
                inputs = [ "micdsp:Left input" "micdsp:Right input" ]
                outputs = [ "micdsp:Left output" "micdsp:Right output" ]
            }}
            audio.channels = 2
            audio.position = [ FL FR ]
            capture.props = {{ node.name = "{MIC_SOURCE_NAME}_in" node.passive = true {tgt} }}
            playback.props = {{ node.name = "{MIC_SOURCE_NAME}" media.class = Audio/Source }}
        }}
    }}
]
'''


class SharedDSP:
    """Pont mémoire partagée zéro-latence entre Python et les plugins DSP C (Sortie + Micro)."""
    def __init__(self):
        fd = os.open(SHM_PATH, os.O_RDWR | os.O_CREAT, 0o600)
        os.ftruncate(fd, SHM_SIZE)
        self.mm = mmap.mmap(fd, SHM_SIZE, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE)
        os.close(fd)
        self.version = 1

    def write_output(self, enabled, preamp, gains, bass, wide, limiter, limiter_strength, balance=0.0):
        self.version = (self.version + 1) & 0xFFFFFFFF
        if self.version == 0:
            self.version = 1
        packed = struct.pack(
            OUT_CTRL_FMT,
            ZAUDIO_MAGIC,
            self.version,
            1 if enabled else 0,
            float(preamp),
            *[float(g) for g in gains],
            1 if bass else 0,
            1 if wide else 0,
            1 if limiter else 0,
            float(max(0.0, min(1.0, limiter_strength / 100.0))),
            float(max(-1.0, min(1.0, balance / 100.0))),
        )
        self.mm.seek(0)
        self.mm.write(packed)

    def write_mic(self, gate_enabled, thresh_db, voice_filter, gain_db):
        packed = struct.pack(
            MIC_CTRL_FMT,
            1 if gate_enabled else 0,
            float(thresh_db),
            1 if voice_filter else 0,
            float(gain_db),
        )
        self.mm.seek(OUT_CTRL_SIZE)
        self.mm.write(packed)

    def read_telemetry(self):
        """Retourne (gr_db, mic_level_db, mic_gate_open, spectrum_tuple)."""
        self.mm.seek(OUT_CTRL_SIZE + MIC_CTRL_SIZE)
        raw = struct.unpack(TELEM_FMT, self.mm.read(TELEM_SIZE))
        return raw[0], raw[1], bool(raw[2]), raw[3:]

    def close(self):
        try:
            self.mm.close()
        except Exception:
            pass


class SpectrumWidget(Gtk.Picture):
    """Visualiseur de spectre 36 bandes + courbe EQ interactive (édition directe à la souris)."""
    def __init__(self, get_gains_cb, get_preamp_cb, get_spec_cb, on_band_drag_cb):
        super().__init__()
        self.get_gains = get_gains_cb
        self.get_preamp = get_preamp_cb
        self.get_spec = get_spec_cb
        self.on_band_drag = on_band_drag_cb
        self.set_size_request(-1, 136)
        self.set_hexpand(True)
        self.set_can_shrink(True)
        self.set_content_fit(Gtk.ContentFit.FILL)
        self.set_tooltip_text("Cliquez et glissez directement sur la courbe pour ajuster les bandes")
        self.spec = [0.0] * NUM_SPEC
        self._last_size = (720, 136)
        self._drag_band = -1
        self._drag_start = (0.0, 0.0)

        # Interaction directe sur la courbe (clic + glisser)
        click = Gtk.GestureClick()
        click.connect("pressed", self._on_press)
        click.connect("released", self._on_release)
        self.add_controller(click)

        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end", self._on_release)
        self.add_controller(drag)

    def _apply_xy(self, x, y, lock_band=False):
        w = max(320, self.get_width() or self._last_size[0])
        h = max(120, self.get_height() or self._last_size[1])
        pad_x = 12.0
        usable_w = max(10.0, w - 2 * pad_x)
        if not lock_band or self._drag_band < 0:
            t = max(0.0, min(1.0, (x - pad_x) / usable_w))
            self._drag_band = int(round(t * (NUM_BANDS - 1)))
        # Inverse de py = h * 0.52 - (eff / 12.0) * (h * 0.38)
        raw_db = (0.52 - y / h) / 0.38 * 12.0
        gain = round(max(-12.0, min(12.0, raw_db)) * 2.0) / 2.0
        self.on_band_drag(self._drag_band, gain)

    def _on_press(self, _g, _n, x, y):
        self._drag_band = -1
        self._apply_xy(x, y, lock_band=False)

    def _on_drag_begin(self, _g, x, y):
        self._drag_start = (x, y)
        self._drag_band = -1
        self._apply_xy(x, y, lock_band=False)

    def _on_drag_update(self, _g, ox, oy):
        x = self._drag_start[0] + ox
        y = self._drag_start[1] + oy
        self._apply_xy(x, y, lock_band=False)

    def _on_release(self, *_):
        self._drag_band = -1

    def tick(self, spec):
        self.spec = spec
        self.render_frame()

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

        # Grille subtile
        cr.set_line_width(1.0)
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.06)
        for frac in (0.25, 0.52, 0.78):
            y = round(h * frac) + 0.5
            cr.move_to(0, y)
            cr.line_to(w, y)
        cr.stroke()

        pad_x = 12.0
        usable_w = max(10.0, w - 2 * pad_x)
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.05)
        for i in range(NUM_BANDS):
            x = pad_x + (i / (NUM_BANDS - 1)) * usable_w
            cr.move_to(round(x) + 0.5, 0)
            cr.line_to(round(x) + 0.5, h)
        cr.stroke()

        # Dégradé orange -> rose -> violet
        grad = cairo.LinearGradient(0, 0, w, 0)
        grad.add_color_stop_rgba(0.00, 0.91, 0.33, 0.13, 0.92)
        grad.add_color_stop_rgba(0.48, 0.84, 0.36, 0.38, 0.88)
        grad.add_color_stop_rgba(1.00, 0.56, 0.42, 0.85, 0.90)

        gap = 3.0
        bar_w = max(3.0, (usable_w - gap * (NUM_SPEC - 1)) / NUM_SPEC)
        gains = self.get_gains()
        pre = self.get_preamp()

        for i in range(NUM_SPEC):
            x = pad_x + i * (bar_w + gap)
            t = i / (NUM_SPEC - 1)
            band_pos = t * (NUM_BANDS - 1)
            b0 = int(band_pos)
            b1 = min(NUM_BANDS - 1, b0 + 1)
            frac = band_pos - b0
            eq_db = gains[b0] * (1.0 - frac) + gains[b1] * frac + pre * 0.4
            idle_h = max(0.06, min(0.85, 0.30 + eq_db / 28.0))
            lvl = max(self.spec[i], idle_h * 0.40)
            bar_h = max(4.0, lvl * (h - 14.0))
            y = h - bar_h - 4.0
            cr.set_source(grad)
            cr.rectangle(x, y, bar_w, bar_h)
            cr.fill()

        # Effet barres segmentées
        cr.set_source_rgba(0.09, 0.09, 0.10, 0.45)
        cr.set_line_width(1.2)
        for yy in range(int(h) - 8, 4, 6):
            cr.move_to(pad_x, yy)
            cr.line_to(w - pad_x, yy)
        cr.stroke()

        # Points de la courbe EQ
        pts = []
        for i, g in enumerate(gains):
            px = pad_x + (i / (NUM_BANDS - 1)) * usable_w
            eff = max(-12.0, min(12.0, g))
            py = h * 0.52 - (eff / 12.0) * (h * 0.38)
            pts.append((px, py))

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

        trace_curve()
        stroke_grad = cairo.LinearGradient(0, 0, w, 0)
        stroke_grad.add_color_stop_rgba(0.0, 1.00, 0.52, 0.32, 0.95)
        stroke_grad.add_color_stop_rgba(0.5, 0.96, 0.55, 0.62, 0.95)
        stroke_grad.add_color_stop_rgba(1.0, 0.72, 0.60, 1.00, 0.95)
        cr.set_source(stroke_grad)
        cr.set_line_width(2.2)
        cr.stroke()

        # Nœuds interactifs sur la courbe (édition directe à la souris)
        for i, (px, py) in enumerate(pts):
            active = (i == self._drag_band)
            rad = 5.5 if active else 3.8
            cr.arc(px, py, rad, 0, 2 * math.pi)
            cr.set_source_rgba(1.0, 0.45, 0.22, 0.95) if active else cr.set_source_rgba(1.0, 1.0, 1.0, 0.88)
            cr.fill_preserve()
            cr.set_source_rgba(0.12, 0.12, 0.12, 0.85)
            cr.set_line_width(1.2)
            cr.stroke()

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


# ==================== SYSTEM TRAY UBUNTU (D-Bus StatusNotifierItem) ====================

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
    <method name="Activate"><arg name="x" type="i" direction="in"/><arg name="y" type="i" direction="in"/></method>
    <method name="SecondaryActivate"><arg name="x" type="i" direction="in"/><arg name="y" type="i" direction="in"/></method>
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

    def _sni_get_prop(self, _c, _s, _p, _i, prop):
        icon_dir = os.path.dirname(ICON_SVG_PATH) if ICON_SVG_PATH else ""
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

    def _sni_call(self, _c, _s, _p, _i, method, _params, invoc):
        if method == "Activate":
            GLib.idle_add(self.app.toggle_window)
        elif method == "SecondaryActivate":
            GLib.idle_add(self.app.toggle_eq_enabled)
        invoc.return_value(None)

    def _menu_get_prop(self, _c, _s, _p, _i, prop):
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

    def _menu_call(self, _c, _s, _p, _i, method, params, invoc):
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
            res = [(iid, self._item_props(*items[iid])) for iid in ids if iid in items]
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


# ==================== APPLICATION PRINCIPALE ====================

class BetterCallSoundApp(Adw.Application):
    def __init__(self, start_minimized=False):
        super().__init__(application_id=APP_ID)
        self.start_minimized = start_minimized
        self.dsp = SharedDSP()
        self.proc = None
        self.mic_proc = None
        self.sidetone_proc = None
        self.win = None
        self.loading = False

        dump = pw_dump()
        self.sinks = list_audio_sinks(dump)
        self.sources = list_audio_sources(dump)
        self.orig_sink = get_default_sink_name(dump)
        self.target_sink = self.orig_sink
        self.orig_source = get_default_source_name(dump)
        self.target_source = self.orig_source

        self.system_wide = True
        self.presets = {k: dict(v) for k, v in DEFAULT_PRESETS.items()}
        self.auto_profiles_enabled = False
        self.auto_rules = [dict(r) for r in DEFAULT_AUTO_RULES]
        self._last_auto_preset = None

        self.scales = []
        self.mixer_rows = {}
        self.timers = []
        self.save_timer = None
        self.vol_timer = None
        self.mic_timer = None
        self.tray = None
        self._quitting = False

    # ---------- Moteur PipeWire Sortie (lancé UNE FOIS -> zéro pause Netflix) ----------
    def start_engine(self):
        if not DSP_PATH:
            return
        self.stop_engine()
        with open(CONF_PATH, "w") as f:
            f.write(build_pipewire_conf(self.target_sink))
        self.proc = subprocess.Popen(["pipewire", "-c", CONF_PATH],
                                     stderr=subprocess.PIPE, text=True)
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

    # ---------- Moteur PipeWire Micro (Noise Gate + Filtre vocal) ----------
    def start_mic_engine(self):
        if not DSP_PATH or not self.target_source:
            return
        self.stop_mic_engine()
        with open(MIC_CONF_PATH, "w") as f:
            f.write(build_mic_pipewire_conf(self.target_source))
        self.mic_proc = subprocess.Popen(["pipewire", "-c", MIC_CONF_PATH],
                                         stderr=subprocess.PIPE, text=True)
        GLib.timeout_add(450, self._wait_mic_ready)

    def _wait_mic_ready(self):
        if self.mic_proc and self.mic_proc.poll() is not None:
            return False
        nid = find_node_id(MIC_SOURCE_NAME)
        if nid is None:
            return True if self.mic_proc else False
        sh("wpctl", "set-default", str(nid))
        return False

    def stop_mic_engine(self):
        if self.mic_proc:
            self.mic_proc.terminate()
            try:
                self.mic_proc.wait(2)
            except Exception:
                self.mic_proc.kill()
            self.mic_proc = None

    def start_sidetone(self):
        self.stop_sidetone()
        src = MIC_SOURCE_NAME if self.mic_dsp_switch.get_active() else self.target_source
        if not src or not self.target_sink:
            return
        self.sidetone_proc = subprocess.Popen(
            ["pw-loopback", "-n", "zaudio_sidetone", "-l", "15", "-C", src, "-P", self.target_sink],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )

    def stop_sidetone(self):
        if self.sidetone_proc:
            self.sidetone_proc.terminate()
            try:
                self.sidetone_proc.wait(1)
            except Exception:
                self.sidetone_proc.kill()
            self.sidetone_proc = None

    def on_sidetone_toggled(self, sw, _):
        if self.loading:
            return
        if sw.get_active():
            self.start_sidetone()
        else:
            self.stop_sidetone()

    def restore_default_source(self):
        nid = find_node_id(self.orig_source)
        if nid is not None:
            sh("wpctl", "set-default", str(nid))

    # ---------- État DSP temps réel ----------
    def current_eq_state(self):
        return dict(
            gains=[round(s.get_value(), 1) for s in self.scales],
            pre=round(self.pre_scale.get_value(), 1),
            bass=self.bass_switch.get_active(),
            wide=self.wide_switch.get_active(),
            limiter=self.lim_switch.get_active(),
            lim_str=int(round(self.lim_scale.get_value())),
            balance=int(round(self.bal_scale.get_value())),
        )

    def _format_balance(self, b):
        if b == 0:
            return "Centre"
        return f"G {abs(b)}%" if b < 0 else f"D {b}%"

    def push_dsp(self, *_):
        if self.loading:
            return
        gains = [s.get_value() for s in self.scales]
        pre = self.pre_scale.get_value()
        lim_str = int(round(self.lim_scale.get_value()))
        bal = int(round(self.bal_scale.get_value()))
        self.pre_val.set_text(f"{pre:+.1f} dB")
        self.lim_val.set_text(f"{lim_str} %")
        self.bal_val.set_text(self._format_balance(bal))
        self.lim_scale.set_sensitive(self.lim_switch.get_active())
        self.dsp.write_output(
            enabled=self.eq_switch.get_active(),
            preamp=pre,
            gains=gains,
            bass=self.bass_switch.get_active(),
            wide=self.wide_switch.get_active(),
            limiter=self.lim_switch.get_active(),
            limiter_strength=lim_str,
            balance=bal,
        )
        if hasattr(self, "spectrum"):
            self.spectrum.queue_draw()
        if self.tray:
            self.tray.notify_updated()
        self.schedule_save()

    def push_mic_dsp(self, *_):
        if self.loading:
            return
        thresh = self.mic_gate_scale.get_value()
        gain = self.mic_gain_scale.get_value()
        self.mic_gate_val.set_text(f"{thresh:.0f} dB")
        self.mic_gain_val.set_text(f"{gain:+.1f} dB")
        self.dsp.write_mic(
            gate_enabled=self.mic_gate_switch.get_active(),
            thresh_db=thresh,
            voice_filter=self.mic_voice_switch.get_active(),
            gain_db=gain,
        )
        self.schedule_save()

    def on_mic_proc_toggled(self, sw, _):
        if self.loading:
            return
        if sw.get_active():
            self.push_mic_dsp()
            self.start_mic_engine()
            if self.sidetone_switch.get_active():
                GLib.timeout_add(650, lambda: (self.start_sidetone(), False)[1])
        else:
            self.stop_mic_engine()
            self.restore_default_source()
            if self.sidetone_switch.get_active():
                self.start_sidetone()
        self.schedule_save()

    # ---------- Boucle télémétrie (30 FPS : Spectre + GR Meter + VU Micro) ----------
    def tick_telemetry(self):
        gr_db, mic_db, gate_open, spec = self.dsp.read_telemetry()
        if self.win and self.win.is_visible():
            self.spectrum.tick(spec)
            # GR Meter (0 .. 18 dB)
            gr_frac = max(0.0, min(1.0, gr_db / 18.0))
            self.gr_bar.set_fraction(gr_frac)
            self.gr_lbl.set_text(f"-{gr_db:.1f} dB" if gr_db >= 0.2 else "0.0 dB")

            # VU-mètre micro (-65 .. 0 dB)
            if self.mic_proc is not None:
                vu_frac = max(0.0, min(1.0, (mic_db + 65.0) / 65.0))
                self.mic_vu_bar.set_fraction(vu_frac)
                self.mic_vu_lbl.set_text(f"{mic_db:.0f} dB")
                if gate_open:
                    self.mic_gate_badge.set_text("OUVERT")
                    self.mic_gate_badge.remove_css_class("gate-closed")
                    self.mic_gate_badge.add_css_class("gate-open")
                else:
                    self.mic_gate_badge.set_text("FERMÉ")
                    self.mic_gate_badge.remove_css_class("gate-open")
                    self.mic_gate_badge.add_css_class("gate-closed")
            else:
                self.mic_vu_bar.set_fraction(0.0)
                self.mic_vu_lbl.set_text("Inactif")
                self.mic_gate_badge.set_text("BYPASS")
                self.mic_gate_badge.remove_css_class("gate-open")
                self.mic_gate_badge.add_css_class("gate-closed")
        return True

    # ---------- Sauvegarde / Chargement ----------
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
            **self.current_eq_state(),
            custom_presets={k: v for k, v in self.presets.items() if k not in DEFAULT_PRESETS},
            mic_dsp_active=self.mic_dsp_switch.get_active(),
            mic_gate=self.mic_gate_switch.get_active(),
            mic_gate_thresh=round(self.mic_gate_scale.get_value(), 1),
            mic_voice=self.mic_voice_switch.get_active(),
            mic_gain=round(self.mic_gain_scale.get_value(), 1),
            auto_profiles_enabled=self.auto_profiles_enabled,
            auto_rules=self.auto_rules,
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
            if "auto_profiles_enabled" in d:
                self.auto_profiles_enabled = bool(d["auto_profiles_enabled"])
            if isinstance(d.get("auto_rules"), list):
                self.auto_rules = d["auto_rules"]
            if len(d.get("gains", [])) == NUM_BANDS:
                d.setdefault("lim_str", 72)
                d.setdefault("balance", 0)
                d.setdefault("mic_dsp_active", False)
                d.setdefault("mic_gate", True)
                d.setdefault("mic_gate_thresh", -38.0)
                d.setdefault("mic_voice", True)
                d.setdefault("mic_gain", 0.0)
                return d
        except Exception:
            pass
        p = DEFAULT_PRESETS["Dialogues (Netflix)"]
        return dict(
            enabled=True, preset="Dialogues (Netflix)", **p,
            mic_dsp_active=False, mic_gate=True, mic_gate_thresh=-38.0,
            mic_voice=True, mic_gain=0.0,
        )

    # ---------- Gestion Préréglages (Appliquer, Sauver, Ajouter, Renommer, Supprimer, Import/Export) ----------
    def apply_preset_dict(self, p):
        self.loading = True
        for s, g in zip(self.scales, p["gains"]):
            s.set_value(g)
        self.pre_scale.set_value(p.get("pre", 0.0))
        self.pre_val.set_text(f"{p.get('pre', 0.0):+.1f} dB")
        self.bass_switch.set_active(bool(p.get("bass", False)))
        self.wide_switch.set_active(bool(p.get("wide", False)))
        self.lim_switch.set_active(bool(p.get("limiter", False)))
        self.lim_scale.set_value(p.get("lim_str", 72))
        self.loading = False
        self.push_dsp()

    def _refresh_preset_dropdown(self, select_name=None):
        self.loading = True
        names = list(self.presets.keys())
        self.preset_dd.set_model(Gtk.StringList.new(names))
        if select_name and select_name in names:
            self.preset_dd.set_selected(names.index(select_name))
        else:
            self.preset_dd.set_selected(0)
        self.loading = False

    def _current_preset_name(self):
        names = list(self.presets.keys())
        idx = self.preset_dd.get_selected()
        return names[idx] if 0 <= idx < len(names) else None

    def on_preset_changed(self, dd, _):
        if self.loading:
            return
        name = self._current_preset_name()
        if name and name in self.presets:
            self.apply_preset_dict(self.presets[name])

    def on_save_preset(self, *_):
        name = self._current_preset_name() or "Mon préréglage"
        self.presets[name] = self.current_eq_state()
        self.save_settings()
        self.save_btn.set_label("Saved ✓")
        GLib.timeout_add(1200, lambda: (self.save_btn.set_label("Save"), False)[1])

    def on_add_preset(self, *_):
        dlg = Adw.MessageDialog(
            transient_for=self.win,
            heading="Nouveau préréglage",
            body="Nom du préréglage à enregistrer :",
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
                    self.presets[name] = self.current_eq_state()
                    self._refresh_preset_dropdown(name)
                    self.save_settings()

        dlg.connect("response", on_resp)
        dlg.present()

    def on_rename_preset(self, *_):
        old = self._current_preset_name()
        if not old:
            return
        dlg = Adw.MessageDialog(
            transient_for=self.win,
            heading="Renommer le préréglage",
            body=f"Nouveau nom pour « {old} » :",
        )
        entry = Gtk.Entry(text=old)
        dlg.set_extra_child(entry)
        dlg.add_response("cancel", "Annuler")
        dlg.add_response("ok", "Renommer")
        dlg.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)

        def on_resp(_d, resp):
            if resp == "ok":
                new_name = entry.get_text().strip()
                if new_name and new_name != old:
                    self.presets[new_name] = self.presets.pop(old)
                    self._refresh_preset_dropdown(new_name)
                    self.save_settings()

        dlg.connect("response", on_resp)
        dlg.present()

    def on_delete_preset(self, *_):
        name = self._current_preset_name()
        if not name or len(self.presets) <= 1:
            return
        self.presets.pop(name, None)
        first = next(iter(self.presets))
        self._refresh_preset_dropdown(first)
        self.apply_preset_dict(self.presets[first])
        self.save_settings()

    def on_export_presets(self, *_):
        dlg = Gtk.FileDialog(title="Exporter les préréglages (.json)")
        dlg.set_initial_name("better-call-sound-presets.json")

        def done(d, res):
            try:
                f = d.save_finish(res)
                if f:
                    with open(f.get_path(), "w") as out:
                        json.dump(self.presets, out, indent=2)
            except Exception:
                pass

        dlg.save(self.win, None, done)

    def on_import_presets(self, *_):
        dlg = Gtk.FileDialog(title="Importer des préréglages (.json)")

        def done(d, res):
            try:
                f = d.open_finish(res)
                if f:
                    with open(f.get_path()) as inp:
                        loaded = json.load(inp)
                    if isinstance(loaded, dict):
                        for k, v in loaded.items():
                            if isinstance(v, dict) and len(v.get("gains", [])) == NUM_BANDS:
                                self.presets[k] = v
                        self._refresh_preset_dropdown(self._current_preset_name())
                        self.save_settings()
            except Exception:
                pass

        dlg.open(self.win, None, done)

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

    def on_curve_drag(self, band_idx, gain):
        if 0 <= band_idx < len(self.scales):
            self.scales[band_idx].set_value(gain)

    # ---------- Contrôle Sortie / Micro / Hot-plug / Auto-profils / Mixeur ----------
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

    def poll_system_state(self):
        """Hot-plug périphériques + synchro volumes + mixeur apps + profils automatiques (toutes les 2s)."""
        dump = pw_dump()

        # 1) Hot-plug Sorties & Micros
        new_sinks = list_audio_sinks(dump)
        if [(n, d) for n, d, _ in new_sinks] != [(n, d) for n, d, _ in self.sinks]:
            self.sinks = new_sinks
            self.loading = True
            labels = [d for _, d, _ in self.sinks] or ["Sortie système par défaut"]
            self.out_dd.set_model(Gtk.StringList.new(labels))
            for i, (n, _, _) in enumerate(self.sinks):
                if n == self.target_sink:
                    self.out_dd.set_selected(i)
                    break
            self.loading = False

        new_sources = list_audio_sources(dump)
        if [(n, d) for n, d, _ in new_sources] != [(n, d) for n, d, _ in self.sources]:
            self.sources = new_sources
            self.loading = True
            labels = [d for _, d, _ in self.sources] or ["Aucun micro détecté"]
            for dd in (self.in_dd, self.mic_tab_dd):
                dd.set_model(Gtk.StringList.new(labels))
                for i, (n, _, _) in enumerate(self.sources):
                    if n == self.target_source:
                        dd.set_selected(i)
                        break
            self.loading = False

        # 2) Synchro volumes système
        if not self.loading and not self.vol_timer and not self.mic_timer:
            self.loading = True
            vol, muted = get_node_volume(self._current_sink_id())
            self.master_scale.set_value(vol)
            self.master_val.set_text(f"{vol} %")
            self._update_mute_btn(self.master_mute_btn, muted, "audio-volume-high-symbolic", "audio-volume-muted-symbolic")

            mvol, mmuted = get_node_volume(self._current_source_id())
            for sc, vl, mb in (
                (self.mic_scale, self.mic_val, self.mic_mute_btn),
                (self.mic_tab_scale, self.mic_tab_val, self.mic_tab_mute_btn),
            ):
                sc.set_value(mvol)
                vl.set_text(f"{mvol} %")
                self._update_mute_btn(mb, mmuted, "audio-input-microphone-symbolic", "microphone-sensitivity-muted-symbolic")
            self.loading = False

        # 3) Mixeur par application (mise à jour si visible)
        streams = list_output_streams(dump)
        if self.win and self.win.is_visible() and self.stack.get_visible_child_name() == "mixer":
            self.refresh_mixer_ui(streams)

        # 4) Profil automatique par application
        if self.auto_profiles_enabled and self.auto_rules:
            running_apps = [
                f"{app} {media}".lower()
                for _, app, media, st in streams
                if st == "running"
            ]
            matched_preset = None
            for rule in self.auto_rules:
                kw = rule.get("app", "").strip().lower()
                pr = rule.get("preset", "")
                if kw and pr in self.presets and any(kw in a for a in running_apps):
                    matched_preset = pr
                    break
            if matched_preset and matched_preset != self._last_auto_preset:
                self._last_auto_preset = matched_preset
                names = list(self.presets.keys())
                if matched_preset in names:
                    self.preset_dd.set_selected(names.index(matched_preset))

        return True

    def refresh_mixer_ui(self, streams=None):
        if streams is None:
            streams = list_output_streams()
        # Nettoie le conteneur
        child = self.mixer_list.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.mixer_list.remove(child)
            child = nxt

        if not streams:
            empty = Gtk.Label(
                label="Aucune application ne joue de son actuellement.\nLancez Netflix, YouTube, Spotify ou Discord pour régler leur volume ici.",
                justify=Gtk.Justification.CENTER,
                margin_top=40,
            )
            empty.add_css_class("dim-text")
            self.mixer_list.append(empty)
            return

        for sid, app_name, media, state in streams:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            card.add_css_class("mixer-card")

            top = Gtk.Box(spacing=8)
            title = Gtk.Label(label=app_name, xalign=0)
            title.add_css_class("heading")
            top.append(title)
            if media and media != app_name:
                sub = Gtk.Label(label=f"— {media[:55]}", xalign=0, ellipsize=3, hexpand=True)
                sub.add_css_class("dim-text")
                top.append(sub)
            else:
                top.append(Gtk.Box(hexpand=True))
            st_lbl = Gtk.Label(label="● En lecture" if state == "running" else "○ Inactif")
            st_lbl.add_css_class("gr-badge" if state == "running" else "dim-text")
            top.append(st_lbl)
            card.append(top)

            row = Gtk.Box(spacing=10)
            vol, muted = get_node_volume(sid)
            mbtn = Gtk.Button(icon_name="audio-volume-muted-symbolic" if muted else "audio-volume-high-symbolic")
            mbtn.add_css_class("mute-btn")
            if muted:
                mbtn.add_css_class("muted")

            sc = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 150, 1)
            sc.set_hexpand(True)
            sc.set_draw_value(False)
            sc.set_value(vol)
            vl = Gtk.Label(label=f"{vol} %", width_chars=6, xalign=1)

            def _on_sv(scale, node_id=sid, lbl=vl):
                p = int(round(scale.get_value()))
                lbl.set_text(f"{p} %")
                set_node_volume(node_id, p)

            def _on_sm(btn, node_id=sid):
                toggle_node_mute(node_id)
                _, m = get_node_volume(node_id)
                self._update_mute_btn(btn, m, "audio-volume-high-symbolic", "audio-volume-muted-symbolic")

            sc.connect("value-changed", _on_sv)
            mbtn.connect("clicked", _on_sm)
            row.append(mbtn)
            row.append(sc)
            row.append(vl)
            card.append(row)
            self.mixer_list.append(card)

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
        self.mic_tab_val.set_text(f"{pct} %")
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
        for mb in (self.mic_mute_btn, self.mic_tab_mute_btn):
            self._update_mute_btn(mb, muted, "audio-input-microphone-symbolic", "microphone-sensitivity-muted-symbolic")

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

    def on_input_changed(self, dd, _):
        if self.loading or not self.sources:
            return
        idx = dd.get_selected()
        if 0 <= idx < len(self.sources):
            name, _, nid = self.sources[idx]
            if name != self.target_source:
                self.target_source = name
                self.orig_source = name
                if self.mic_dsp_switch.get_active():
                    self.start_mic_engine()
                else:
                    sh("wpctl", "set-default", str(nid))

    # ---------- Fenêtre Paramètres (Autostart Ubuntu + Profils auto par application) ----------
    def is_autostart_enabled(self):
        return os.path.exists(AUTOSTART_PATH)

    def set_autostart(self, enable):
        if enable:
            os.makedirs(os.path.dirname(AUTOSTART_PATH), exist_ok=True)
            exe = os.path.expanduser("~/.local/bin/better-call-sound")
            with open(AUTOSTART_PATH, "w") as f:
                f.write(f"""[Desktop Entry]
Type=Application
Name=Better Call Sound
Comment=Égaliseur audio 10 bandes et mode Dialogues anti-explosions
Exec={exe} --minimized
Icon=better-call-sound
Terminal=false
X-GNOME-Autostart-enabled=true
""")
        else:
            if os.path.exists(AUTOSTART_PATH):
                os.remove(AUTOSTART_PATH)

    def open_settings_window(self, *_):
        swin = Adw.Window(transient_for=self.win, modal=True, title="Paramètres — Better Call Sound")
        swin.set_default_size(520, 480)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        swin.set_content(box)

        hb = Adw.HeaderBar()
        hb.set_title_widget(Gtk.Label(label="Paramètres"))
        box.append(hb)

        sc = Gtk.ScrolledWindow(vexpand=True)
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16,
                        margin_top=16, margin_bottom=16, margin_start=18, margin_end=18)
        sc.set_child(inner)
        box.append(sc)

        # 1) Démarrage automatique Ubuntu
        sys_group = Adw.PreferencesGroup(
            title="Système Ubuntu",
            description="Lancer Better Call Sound automatiquement dans la barre supérieure au démarrage.",
        )
        auto_row = Adw.SwitchRow(
            title="Démarrage automatique avec Ubuntu",
            subtitle="Démarre discrètement dans la barre supérieure (--minimized)",
        )
        auto_row.set_active(self.is_autostart_enabled())
        auto_row.connect("notify::active", lambda r, _: self.set_autostart(r.get_active()))
        sys_group.add(auto_row)
        inner.append(sys_group)

        # 2) Profils automatiques par application
        prof_group = Adw.PreferencesGroup(
            title="Profil automatique par application",
            description="Bascule automatiquement sur un préréglage dès qu'une application joue du son.",
        )
        prof_sw = Adw.SwitchRow(
            title="Activer les profils automatiques",
            subtitle="Ex : VLC → Dialogues (Netflix), Spotify → Bass Boost",
        )
        prof_sw.set_active(self.auto_profiles_enabled)

        def _on_prof_sw(r, _):
            self.auto_profiles_enabled = r.get_active()
            self._last_auto_preset = None
            self.save_settings()

        prof_sw.connect("notify::active", _on_prof_sw)
        prof_group.add(prof_sw)
        inner.append(prof_group)

        rules_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        inner.append(rules_box)

        def rebuild_rules():
            ch = rules_box.get_first_child()
            while ch:
                nx = ch.get_next_sibling()
                rules_box.remove(ch)
                ch = nx
            for idx, rule in enumerate(self.auto_rules):
                rrow = Gtk.Box(spacing=8)
                rrow.add_css_class("mixer-card")
                lbl = Gtk.Label(label=f"{rule['app']}  →  {rule['preset']}", xalign=0, hexpand=True)
                del_b = Gtk.Button(icon_name="user-trash-symbolic")
                del_b.add_css_class("mute-btn")

                def _del(_b, i=idx):
                    if 0 <= i < len(self.auto_rules):
                        self.auto_rules.pop(i)
                        self.save_settings()
                        rebuild_rules()

                del_b.connect("clicked", _del)
                rrow.append(lbl)
                rrow.append(del_b)
                rules_box.append(rrow)

        rebuild_rules()

        add_row = Gtk.Box(spacing=8, margin_top=6)
        app_entry = Gtk.Entry(placeholder_text="Nom appli (ex: brave, vlc, spotify)", hexpand=True)
        pr_dd = Gtk.DropDown.new_from_strings(list(self.presets.keys()))
        add_b = Gtk.Button(label="Ajouter")
        add_b.add_css_class("za-btn")

        def _add_rule(*_):
            kw = app_entry.get_text().strip()
            names = list(self.presets.keys())
            pr = names[pr_dd.get_selected()] if names else ""
            if kw and pr:
                self.auto_rules.append({"app": kw, "preset": pr})
                app_entry.set_text("")
                self.save_settings()
                rebuild_rules()

        add_b.connect("clicked", _add_rule)
        add_row.append(app_entry)
        add_row.append(pr_dd)
        add_row.append(add_b)
        inner.append(add_row)

        swin.present()

    # ---------- Contrôle fenêtre / Tray ----------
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

    # ---------- Construction UI ----------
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
        self.win.set_default_size(830, 700)
        self.win.set_icon_name("better-call-sound")

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.win.set_content(root)

        self.stack = Adw.ViewStack()

        # HeaderBar avec ViewSwitcher (Égaliseur | Mixeur | Micro) + bouton Paramètres
        header = Adw.HeaderBar()
        switcher = Adw.ViewSwitcher(stack=self.stack, policy=Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(switcher)

        settings_btn = Gtk.Button(icon_name="emblem-system-symbolic")
        settings_btn.set_tooltip_text("Paramètres (Démarrage auto, Profils par application)")
        settings_btn.connect("clicked", self.open_settings_window)
        header.pack_end(settings_btn)
        root.append(header)

        data = self.load_settings()

        # ==================== PAGE 1 : ÉGALISEUR ====================
        eq_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        # Barre supérieure : Logo + Switch ... A/B + Presets + Save + Menu
        topbar = Gtk.Box(spacing=8)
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

        topbar.append(Gtk.Box(hexpand=True))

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

        # Menu ≡ (Gestion presets + Paramètres + Quitter)
        menu_btn = Gtk.MenuButton(icon_name="open-menu-symbolic")
        menu_btn.add_css_class("flat")
        pop = Gtk.Popover()
        pop_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                          margin_top=8, margin_bottom=8, margin_start=8, margin_end=8)
        for lbl, cb in (
            ("Renommer le préréglage", self.on_rename_preset),
            ("Supprimer le préréglage", self.on_delete_preset),
            ("Exporter les préréglages (.json)", self.on_export_presets),
            ("Importer des préréglages (.json)", self.on_import_presets),
            ("Paramètres...", self.open_settings_window),
            ("Quitter Better Call Sound", self.quit_app),
        ):
            b = Gtk.Button(label=lbl)
            b.add_css_class("za-btn")
            b.connect("clicked", lambda _btn, fn=cb: (pop.popdown(), fn()))
            pop_box.append(b)
        pop.set_child(pop_box)
        menu_btn.set_popover(pop)
        topbar.append(menu_btn)

        eq_page.append(topbar)

        body = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=10,
            margin_top=12, margin_bottom=10, margin_start=18, margin_end=18, vexpand=True,
        )
        eq_page.append(body)

        # Spectre + courbe EQ interactive
        self.spectrum = SpectrumWidget(
            get_gains_cb=lambda: [s.get_value() for s in self.scales],
            get_preamp_cb=lambda: self.pre_scale.get_value(),
            get_spec_cb=lambda: self.dsp.read_telemetry()[3],
            on_band_drag_cb=self.on_curve_drag,
        )
        body.append(self.spectrum)

        # Panneau Sortie, Micro, Preamp & Anti-Explosions (GR Meter)
        io_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        io_panel.add_css_class("io-panel")

        # Sortie + Volume général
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

        # Micro + Volume micro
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

        # Preamp + Anti-Explosions (Intensité + GR Meter)
        ctrl_row = Gtk.Box(spacing=10)
        pre_lbl = Gtk.Label(label="Preamp", width_chars=7, xalign=0)
        pre_lbl.add_css_class("dim-text")
        ctrl_row.append(pre_lbl)

        self.pre_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, -12.0, 12.0, 0.5)
        self.pre_scale.set_hexpand(True)
        self.pre_scale.set_draw_value(False)
        self.pre_scale.set_value(data["pre"])
        self.pre_scale.connect("value-changed", self.push_dsp)
        ctrl_row.append(self.pre_scale)
        self.pre_val = Gtk.Label(label=f"{data['pre']:+.1f} dB", width_chars=7, xalign=1)
        ctrl_row.append(self.pre_val)

        lim_lbl = Gtk.Label(label="Anti-Explosions", margin_start=10)
        lim_lbl.add_css_class("dim-text")
        ctrl_row.append(lim_lbl)

        self.lim_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 2)
        self.lim_scale.set_size_request(115, -1)
        self.lim_scale.set_draw_value(False)
        self.lim_scale.set_value(data.get("lim_str", 72))
        self.lim_scale.connect("value-changed", self.push_dsp)
        ctrl_row.append(self.lim_scale)

        self.lim_val = Gtk.Label(label=f"{data.get('lim_str', 72)} %", width_chars=5, xalign=1)
        ctrl_row.append(self.lim_val)

        # GR Meter (Indicateur de réduction en temps réel)
        self.gr_bar = Gtk.ProgressBar(valign=Gtk.Align.CENTER)
        self.gr_bar.set_size_request(75, -1)
        self.gr_bar.set_tooltip_text("GR Meter : réduction appliquée en direct sur les explosions")
        ctrl_row.append(self.gr_bar)

        self.gr_lbl = Gtk.Label(label="0.0 dB", width_chars=7, xalign=1)
        self.gr_lbl.add_css_class("gr-badge")
        ctrl_row.append(self.gr_lbl)
        io_panel.append(ctrl_row)

        # Balance Gauche / Droite (L/R)
        bal_row = Gtk.Box(spacing=10)
        bal_lbl = Gtk.Label(label="Balance", width_chars=7, xalign=0)
        bal_lbl.add_css_class("dim-text")
        bal_row.append(bal_lbl)

        l_tag = Gtk.Label(label="G")
        l_tag.add_css_class("dim-text")
        bal_row.append(l_tag)

        self.bal_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, -100, 100, 1)
        self.bal_scale.set_hexpand(True)
        self.bal_scale.set_draw_value(False)
        self.bal_scale.add_mark(0, Gtk.PositionType.BOTTOM, None)
        self.bal_scale.set_value(data.get("balance", 0))
        self.bal_scale.connect("value-changed", self.push_dsp)
        bal_row.append(self.bal_scale)

        r_tag = Gtk.Label(label="D")
        r_tag.add_css_class("dim-text")
        bal_row.append(r_tag)

        self.bal_val = Gtk.Label(label=self._format_balance(data.get("balance", 0)), width_chars=7, xalign=1)
        bal_row.append(self.bal_val)

        bal_center_btn = Gtk.Button(label="C")
        bal_center_btn.add_css_class("za-btn")
        bal_center_btn.set_tooltip_text("Recentrer la balance (50/50)")
        bal_center_btn.connect("clicked", lambda _: self.bal_scale.set_value(0))
        bal_row.append(bal_center_btn)
        io_panel.append(bal_row)

        body.append(io_panel)

        # 10 bandes EQ
        eq_area = Gtk.Box(spacing=6, vexpand=True)
        db_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=24, margin_bottom=6)
        for txt in ("+12 dB", "+6 dB", "0 dB", "-6 dB", "-12 dB"):
            l = Gtk.Label(label=txt, xalign=1, vexpand=True)
            l.add_css_class("db-label")
            db_col.append(l)
        eq_area.append(db_col)

        sliders_box = Gtk.Box(spacing=4, homogeneous=True, hexpand=True, vexpand=True)
        for freq_txt, g in zip(BAND_LABELS, data["gains"]):
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            fl = Gtk.Label(label=freq_txt)
            fl.add_css_class("freq-label")
            col.append(fl)

            s = Gtk.Scale.new_with_range(Gtk.Orientation.VERTICAL, -12.0, 12.0, 0.5)
            s.set_inverted(True)
            s.set_vexpand(True)
            s.set_size_request(-1, 185)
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

        # Barre inférieure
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

        self.bass_switch = make_toggle("Bass Enhancer", data.get("bass", False), "Renforce les basses profondes")
        self.wide_switch = make_toggle("Stereo Widener", data.get("wide", False), "Élargit la scène stéréo")
        self.lim_switch = make_toggle("Limiter", data.get("limiter", True), "Compresseur / Limiteur anti-explosions")
        eq_page.append(bot)

        p1 = self.stack.add_titled(eq_page, "eq", "Égaliseur")
        p1.set_icon_name("multimedia-equalizer-symbolic")

        # ==================== PAGE 2 : MIXEUR PAR APPLICATION ====================
        mixer_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                             margin_top=16, margin_bottom=16, margin_start=18, margin_end=18)
        mhead = Gtk.Box(spacing=10)
        mt = Gtk.Label(label="Mixeur par application", xalign=0, hexpand=True)
        mt.add_css_class("eq-title")
        mhead.append(mt)
        mref = Gtk.Button(label="Rafraîchir")
        mref.add_css_class("za-btn")
        mref.connect("clicked", lambda _: self.refresh_mixer_ui())
        mhead.append(mref)
        mixer_page.append(mhead)

        msc = Gtk.ScrolledWindow(vexpand=True)
        self.mixer_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        msc.set_child(self.mixer_list)
        mixer_page.append(msc)

        p2 = self.stack.add_titled(mixer_page, "mixer", "Mixeur")
        p2.set_icon_name("audio-speakers-symbolic")

        # ==================== PAGE 3 : MICRO (NOISE GATE + FILTRE VOCAL) ====================
        mic_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                           margin_top=16, margin_bottom=16, margin_start=18, margin_end=18)
        mict = Gtk.Label(label="Traitement Micro & Réduction de bruit", xalign=0)
        mict.add_css_class("eq-title")
        mic_page.append(mict)

        # Carte périphérique + volume
        mic_io = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        mic_io.add_css_class("io-panel")

        mr1 = Gtk.Box(spacing=10)
        mr1.append(Gtk.Label(label="Source micro", width_chars=12, xalign=0))
        self.mic_tab_dd = Gtk.DropDown.new_from_strings(src_labels)
        self.mic_tab_dd.set_hexpand(True)
        for i, (name, _, _) in enumerate(self.sources):
            if name == self.target_source:
                self.mic_tab_dd.set_selected(i)
                break
        self.mic_tab_dd.connect("notify::selected", self.on_input_changed)
        mr1.append(self.mic_tab_dd)
        mic_io.append(mr1)

        mr2 = Gtk.Box(spacing=10)
        mr2.append(Gtk.Label(label="Volume micro", width_chars=12, xalign=0))
        self.mic_tab_mute_btn = Gtk.Button(icon_name="audio-input-microphone-symbolic")
        self.mic_tab_mute_btn.add_css_class("mute-btn")
        self._update_mute_btn(self.mic_tab_mute_btn, micm, "audio-input-microphone-symbolic", "microphone-sensitivity-muted-symbolic")
        self.mic_tab_mute_btn.connect("clicked", self.on_mic_mute)
        mr2.append(self.mic_tab_mute_btn)

        self.mic_tab_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 150, 1)
        self.mic_tab_scale.set_hexpand(True)
        self.mic_tab_scale.set_draw_value(False)
        self.mic_tab_scale.set_value(micv)
        self.mic_tab_scale.connect("value-changed", self.on_mic_vol_changed)
        mr2.append(self.mic_tab_scale)
        self.mic_tab_val = Gtk.Label(label=f"{micv} %", width_chars=6, xalign=1)
        mr2.append(self.mic_tab_val)
        mic_io.append(mr2)
        mic_page.append(mic_io)

        # Carte Noise Gate & Filtre vocal
        mic_dsp_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        mic_dsp_box.add_css_class("io-panel")

        top_dsp = Gtk.Box(spacing=10)
        tl = Gtk.Label(label="Activer le micro filtré (« Better Call Sound Mic »)", xalign=0, hexpand=True)
        tl.add_css_class("heading")
        self.mic_dsp_switch = Gtk.Switch(active=data.get("mic_dsp_active", False), valign=Gtk.Align.CENTER)
        self.mic_dsp_switch.connect("notify::active", self.on_mic_proc_toggled)
        top_dsp.append(tl)
        top_dsp.append(self.mic_dsp_switch)
        mic_dsp_box.append(top_dsp)

        # VU-mètre + badge Gate
        vu_row = Gtk.Box(spacing=10)
        vu_row.append(Gtk.Label(label="Niveau en direct", width_chars=14, xalign=0))
        self.mic_vu_bar = Gtk.ProgressBar(hexpand=True, valign=Gtk.Align.CENTER)
        self.mic_vu_bar.add_css_class("mic-vu")
        vu_row.append(self.mic_vu_bar)
        self.mic_vu_lbl = Gtk.Label(label="Inactif", width_chars=7, xalign=1)
        self.mic_vu_lbl.add_css_class("db-label")
        vu_row.append(self.mic_vu_lbl)
        self.mic_gate_badge = Gtk.Label(label="BYPASS")
        self.mic_gate_badge.add_css_class("gate-closed")
        vu_row.append(self.mic_gate_badge)
        mic_dsp_box.append(vu_row)

        # Noise Gate switch + seuil
        ng_row = Gtk.Box(spacing=10)
        ng_l = Gtk.Label(label="Noise Gate (coupe bruits de clavier / ventilateur)", xalign=0, hexpand=True)
        self.mic_gate_switch = Gtk.Switch(active=data.get("mic_gate", True), valign=Gtk.Align.CENTER)
        self.mic_gate_switch.connect("notify::active", self.push_mic_dsp)
        ng_row.append(ng_l)
        ng_row.append(self.mic_gate_switch)
        mic_dsp_box.append(ng_row)

        th_row = Gtk.Box(spacing=10)
        th_row.append(Gtk.Label(label="Seuil Noise Gate", width_chars=14, xalign=0))
        self.mic_gate_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, -60.0, -15.0, 1.0)
        self.mic_gate_scale.set_hexpand(True)
        self.mic_gate_scale.set_draw_value(False)
        self.mic_gate_scale.set_value(data.get("mic_gate_thresh", -38.0))
        self.mic_gate_scale.connect("value-changed", self.push_mic_dsp)
        th_row.append(self.mic_gate_scale)
        self.mic_gate_val = Gtk.Label(label=f"{data.get('mic_gate_thresh', -38.0):.0f} dB", width_chars=7, xalign=1)
        th_row.append(self.mic_gate_val)
        mic_dsp_box.append(th_row)

        # Filtre vocal
        vf_row = Gtk.Box(spacing=10)
        vf_row.append(Gtk.Label(label="Filtre vocal (coupe-bas 85 Hz anti-souffle + clarté voix)", xalign=0, hexpand=True))
        self.mic_voice_switch = Gtk.Switch(active=data.get("mic_voice", True), valign=Gtk.Align.CENTER)
        self.mic_voice_switch.connect("notify::active", self.push_mic_dsp)
        vf_row.append(self.mic_voice_switch)
        mic_dsp_box.append(vf_row)

        # Gain micro DSP
        mg_row = Gtk.Box(spacing=10)
        mg_row.append(Gtk.Label(label="Gain vocal (dB)", width_chars=14, xalign=0))
        self.mic_gain_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, -12.0, 12.0, 0.5)
        self.mic_gain_scale.set_hexpand(True)
        self.mic_gain_scale.set_draw_value(False)
        self.mic_gain_scale.set_value(data.get("mic_gain", 0.0))
        self.mic_gain_scale.connect("value-changed", self.push_mic_dsp)
        mg_row.append(self.mic_gain_scale)
        self.mic_gain_val = Gtk.Label(label=f"{data.get('mic_gain', 0.0):+.1f} dB", width_chars=7, xalign=1)
        mg_row.append(self.mic_gain_val)
        mic_dsp_box.append(mg_row)

        # Retour micro (Sidetone / Test micro)
        st_row = Gtk.Box(spacing=10)
        st_l = Gtk.Label(
            label="S'écouter en direct (Test micro / Sidetone)",
            xalign=0, hexpand=True,
        )
        self.sidetone_switch = Gtk.Switch(active=False, valign=Gtk.Align.CENTER)
        self.sidetone_switch.set_tooltip_text("Renvoie le son du micro dans votre casque pour tester le Noise Gate et le Filtre vocal")
        self.sidetone_switch.connect("notify::active", self.on_sidetone_toggled)
        st_row.append(st_l)
        st_row.append(self.sidetone_switch)
        mic_dsp_box.append(st_row)

        mic_page.append(mic_dsp_box)

        p3 = self.stack.add_titled(mic_page, "mic", "Micro")
        p3.set_icon_name("audio-input-microphone-symbolic")

        self.stack.connect("notify::visible-child-name", lambda s, _: (
            self.refresh_mixer_ui() if s.get_visible_child_name() == "mixer" else None
        ))
        root.append(self.stack)

        # Démarrage moteurs + télémétrie + tray
        self.push_dsp()
        self.push_mic_dsp()
        self.start_engine()
        if self.mic_dsp_switch.get_active():
            self.start_mic_engine()

        self.timers.append(GLib.timeout_add(33, self.tick_telemetry))
        self.timers.append(GLib.timeout_add(2000, self.poll_system_state))
        self.tray = UbuntuTray(self)

        self.win.connect("close-request", self.on_close)
        if not self.start_minimized or not (self.tray and self.tray.active):
            self.win.present()

    def on_close(self, *_):
        if self.tray and self.tray.active and not self._quitting:
            self.win.set_visible(False)
            return True
        self.cleanup()
        return False

    def do_shutdown(self):
        self.cleanup()
        Adw.Application.do_shutdown(self)

    def cleanup(self):
        for t in self.timers:
            try:
                GLib.source_remove(t)
            except Exception:
                pass
        self.timers.clear()
        if self.tray:
            self.tray.unregister()
            self.tray = None
        self.stop_sidetone()
        self.stop_engine()
        self.stop_mic_engine()
        self.restore_default_sink()
        self.restore_default_source()
        self.dsp.close()


def main():
    minimized = "--minimized" in sys.argv
    app = BetterCallSoundApp(start_minimized=minimized)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, lambda: (app.quit(), False)[1])
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (app.quit(), False)[1])
    app.run([sys.argv[0]])


if __name__ == "__main__":
    main()
