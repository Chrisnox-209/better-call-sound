#!/usr/bin/env python3
"""Better Call Sound v2.3.0 – Égaliseur système Ubuntu 10 bandes en temps réel (sans coupure).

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
from collections import Counter
from functools import lru_cache
import json
import math
import mmap
import os
import re
import signal
import struct
import subprocess
import sys
import tempfile

import cairo
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gtk, Adw, Gdk, Gio, GLib, GObject, Pango, PangoCairo

import themes as theme_mod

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
SUMI_BG_PATH = find_asset("sumi_bg.png")
COMIC_CAT_PATH = find_asset("comic_cat.png")
STEAMPUNK_BG_PATH = find_asset("steampunk_tubes_bg.png")
WINAMP_LOGO_PATH = find_asset("winamp_logo.png")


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
        self.peaks = [0.0] * NUM_SPEC
        self._phase = 0.0
        self._last_size = (720, 136)
        self._drag_band = -1
        self._active_band = 6  # 2 kHz mis en avant par défaut comme sur l'image Sumi-e
        self._drag_start = (0.0, 0.0)
        self.theme = dict(theme_mod.BUILTIN_THEMES["Ubuntu Dark (Défaut)"])
        self._sumi_surf = None
        if SUMI_BG_PATH and os.path.exists(SUMI_BG_PATH):
            try:
                self._sumi_surf = cairo.ImageSurface.create_from_png(SUMI_BG_PATH)
            except Exception:
                self._sumi_surf = None
        self._steam_surf = None
        if STEAMPUNK_BG_PATH and os.path.exists(STEAMPUNK_BG_PATH):
            try:
                self._steam_surf = cairo.ImageSurface.create_from_png(STEAMPUNK_BG_PATH)
            except Exception:
                self._steam_surf = None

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
        st = self.theme.get("style", "modern")
        is_tall = st in ("sumi_e", "nebula")
        pad_l = 58.0 if is_tall else 12.0
        pad_r = 32.0 if is_tall else 12.0
        usable_w = max(10.0, w - pad_l - pad_r)
        if not lock_band or self._drag_band < 0:
            t = max(0.0, min(1.0, (x - pad_l) / usable_w))
            self._drag_band = int(round(t * (NUM_BANDS - 1)))
            self._active_band = self._drag_band
        if is_tall:
            top_y, bot_y = 26.0, h - 78.0
            mid_y = 0.5 * (top_y + bot_y)
            half_h = max(20.0, 0.5 * (bot_y - top_y))
            raw_db = (mid_y - y) / half_h * 12.0
        else:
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

    def set_theme(self, theme_dict, redraw=True):
        self.theme = dict(theme_dict)
        if redraw:
            self.render_frame()

    def tick(self, spec):
        self.spec = spec
        self._phase = (self._phase + 0.05) % (2 * math.pi)
        for i, v in enumerate(spec):
            if v >= self.peaks[i]:
                self.peaks[i] = v
            else:
                self.peaks[i] = max(0.0, self.peaks[i] - 0.015)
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

    def _draw_sumi_e(self, cr, w, h):
        # Fond papier washi
        cr.set_source_rgb(0.969, 0.961, 0.941)
        cr.rectangle(0, 0, w, h)
        cr.fill()

        top_y, bot_y = 26.0, h - 78.0
        mid_y = 0.5 * (top_y + bot_y)
        half_h = max(20.0, 0.5 * (bot_y - top_y))
        pad_l, pad_r = 58.0, 32.0
        usable_w = max(10.0, w - pad_l - pad_r)

        # Paysage Sumi-e haute résolution
        if self._sumi_surf is not None:
            sw = self._sumi_surf.get_width()
            sh = self._sumi_surf.get_height()
            draw_h = bot_y + 18.0
            cr.save()
            cr.rectangle(0, 0, w, draw_h)
            cr.clip()
            cr.scale(w / sw, draw_h / sh)
            cr.set_source_surface(self._sumi_surf, 0, 0)
            cr.paint_with_alpha(0.96)
            cr.restore()

            # Fondu doux en bas vers le papier washi pour les labels de fréquences
            fade = cairo.LinearGradient(0, bot_y - 16, 0, bot_y + 20)
            fade.add_color_stop_rgba(0.0, 0.969, 0.961, 0.941, 0.0)
            fade.add_color_stop_rgba(1.0, 0.969, 0.961, 0.941, 1.0)
            cr.set_source(fade)
            cr.rectangle(0, bot_y - 16, w, 40)
            cr.fill()

        # Ligne pointillée horizontale à 0 dB
        cr.save()
        cr.set_source_rgba(0.25, 0.25, 0.25, 0.45)
        cr.set_line_width(1.0)
        cr.set_dash([4.0, 4.0])
        cr.move_to(pad_l - 8, round(mid_y) + 0.5)
        cr.line_to(w - pad_r + 10, round(mid_y) + 0.5)
        cr.stroke()
        cr.restore()

        # Échelle dB à gauche (+12 dB, +6, 0, -6, -12)
        cr.select_font_face("Georgia", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(12.5)
        cr.set_source_rgb(0.14, 0.14, 0.14)
        for db_val, label in ((12, "+12 dB"), (6, "+6"), (0, "0"), (-6, "−6"), (-12, "−12")):
            yy = mid_y - (db_val / 12.0) * half_h
            ext = cr.text_extents(label)
            cr.move_to(pad_l - 14 - ext.width, yy + ext.height * 0.35)
            cr.show_text(label)

        # Fines lignes verticales aux 10 bandes
        gains = self.get_gains()
        pts = []
        cr.set_source_rgba(0.2, 0.2, 0.2, 0.16)
        cr.set_line_width(1.0)
        for i, g in enumerate(gains):
            px = pad_l + (i / (NUM_BANDS - 1)) * usable_w
            py = mid_y - (max(-12.0, min(12.0, g)) / 12.0) * half_h
            pts.append((px, py))
            cr.move_to(round(px) + 0.5, top_y)
            cr.line_to(round(px) + 0.5, bot_y + 6)
        cr.stroke()

        # Courbe rouge vermillon lisse (avec léger contour washi pour lisibilité)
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
        cr.set_source_rgba(0.969, 0.961, 0.941, 0.72)
        cr.set_line_width(5.5)
        cr.stroke()

        trace_curve()
        cr.set_source_rgb(0.84, 0.16, 0.16)
        cr.set_line_width(2.6)
        cr.stroke()

        # 10 nœuds interactifs + fréquences + valeurs (badge rouge sur la bande active)
        hi_idx = self._drag_band if self._drag_band >= 0 else self._active_band
        for i, (px, py) in enumerate(pts):
            is_hi = (i == hi_idx)
            cr.new_path()
            if is_hi:
                cr.arc(px, py, 8.0, 0, 2 * math.pi)
                cr.set_source_rgb(1.0, 1.0, 1.0)
                cr.fill()
                cr.new_path()
                cr.arc(px, py, 6.2, 0, 2 * math.pi)
                cr.set_source_rgb(0.84, 0.16, 0.16)
                cr.fill()
            else:
                cr.arc(px, py, 5.2, 0, 2 * math.pi)
                cr.set_source_rgb(1.0, 1.0, 1.0)
                cr.fill_preserve()
                cr.set_source_rgb(0.84, 0.16, 0.16)
                cr.set_line_width(2.2)
                cr.stroke()

            # Fréquence (31 Hz .. 16 kHz)
            flab = BAND_LABELS[i]
            cr.select_font_face("Georgia", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(12.0)
            ext = cr.text_extents(flab)
            cr.set_source_rgb(0.14, 0.14, 0.14)
            cr.move_to(px - ext.width * 0.5, bot_y + 28)
            cr.show_text(flab)

            # Valeur dB (ex: -7, +6)
            gv = gains[i]
            if abs(gv) < 0.05:
                vtxt = "0"
            elif gv == int(gv):
                vtxt = f"+{int(gv)}" if gv > 0 else f"−{abs(int(gv))}"
            else:
                vtxt = f"+{gv:.1f}" if gv > 0 else f"−{abs(gv):.1f}"

            cr.set_font_size(13.0)
            vext = cr.text_extents(vtxt)
            vy = bot_y + 54
            if is_hi:
                bw_box, bh_box = max(36.0, vext.width + 18.0), 24.0
                bx, by = px - bw_box * 0.5, vy - 17.0
                rr = 5.0
                cr.new_sub_path()
                cr.arc(bx + bw_box - rr, by + rr, rr, -math.pi / 2, 0)
                cr.arc(bx + bw_box - rr, by + bh_box - rr, rr, 0, math.pi / 2)
                cr.arc(bx + rr, by + bh_box - rr, rr, math.pi / 2, math.pi)
                cr.arc(bx + rr, by + rr, rr, math.pi, 3 * math.pi / 2)
                cr.close_path()
                cr.set_source_rgb(0.84, 0.16, 0.16)
                cr.fill()
                cr.set_source_rgb(1.0, 1.0, 1.0)
            else:
                cr.set_source_rgb(0.14, 0.14, 0.14)
            cr.move_to(px - vext.width * 0.5, vy)
            cr.show_text(vtxt)

    def _draw_studio76(self, cr, w, h):
        r = 7.0
        cr.new_sub_path()
        cr.arc(w - r, r, r, -math.pi / 2, 0)
        cr.arc(w - r, h - r, r, 0, math.pi / 2)
        cr.arc(r, h - r, r, math.pi / 2, math.pi)
        cr.arc(r, r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()
        cr.clip_preserve()

        # Fond vert-canard profond oscilloscope
        bg = cairo.LinearGradient(0, 0, 0, h)
        bg.add_color_stop_rgb(0.0, 0.035, 0.145, 0.160)
        bg.add_color_stop_rgb(1.0, 0.055, 0.215, 0.235)
        cr.set_source(bg)
        cr.fill()

        pad_l, pad_r = 50.0, 14.0
        top_y, bot_y = 14.0, h - 14.0
        mid_y = 0.5 * (top_y + bot_y)
        half_h = max(16.0, 0.5 * (bot_y - top_y))
        usable_w = max(10.0, w - pad_l - pad_r)

        # Grille fine vert-menthe
        cr.set_line_width(1.0)
        cr.set_source_rgba(0.45, 0.90, 0.78, 0.16)
        for db_v in (12, 6, 0, -6, -12):
            yy = round(mid_y - (db_v / 12.0) * half_h) + 0.5
            cr.move_to(pad_l - 4, yy)
            cr.line_to(w - pad_r, yy)
        for i in range(NUM_BANDS):
            xx = round(pad_l + (i / (NUM_BANDS - 1)) * usable_w) + 0.5
            cr.move_to(xx, top_y)
            cr.line_to(xx, bot_y)
        cr.stroke()

        # Échelle dB à gauche
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(10.0)
        cr.set_source_rgba(0.75, 0.94, 0.88, 0.85)
        for db_v, txt in ((12, "+12 dB"), (6, "+6 dB"), (0, "0 dB"), (-6, "-6 dB"), (-12, "-12 dB")):
            yy = mid_y - (db_v / 12.0) * half_h
            ext = cr.text_extents(txt)
            cr.move_to(pad_l - 8 - ext.width, yy + ext.height * 0.35)
            cr.show_text(txt)

        # Barres fines menthe (54 barres)
        nbars = 54
        gap = 2.0
        bw = max(2.0, (usable_w - gap * (nbars - 1)) / nbars)
        gains = self.get_gains()
        pre = self.get_preamp()
        for i in range(nbars):
            x = pad_l + i * (bw + gap)
            t = i / (nbars - 1)
            sp_idx = min(NUM_SPEC - 1, int(t * NUM_SPEC))
            bpos = t * (NUM_BANDS - 1)
            b0 = int(bpos)
            b1 = min(NUM_BANDS - 1, b0 + 1)
            eq_db = gains[b0] * (1.0 - (bpos - b0)) + gains[b1] * (bpos - b0) + pre * 0.3
            idle = max(0.08, min(0.80, 0.32 + eq_db / 26.0))
            lvl = max(self.spec[sp_idx], idle * 0.45)
            bh = max(3.0, lvl * (bot_y - top_y - 6.0))
            cr.set_source_rgba(0.32, 0.78, 0.68, 0.62)
            cr.rectangle(x, bot_y - bh, bw, bh)
            cr.fill()

        # Courbe menthe lumineuse
        pts = []
        for i, g in enumerate(gains):
            px = pad_l + (i / (NUM_BANDS - 1)) * usable_w
            py = mid_y - (max(-12.0, min(12.0, g)) / 12.0) * half_h
            pts.append((px, py))

        def trace():
            cr.move_to(pts[0][0], pts[0][1])
            for i in range(len(pts) - 1):
                p0 = pts[max(0, i - 1)]
                p1, p2 = pts[i], pts[i + 1]
                p3 = pts[min(len(pts) - 1, i + 2)]
                cr.curve_to(
                    p1[0] + (p2[0] - p0[0]) / 6.0, p1[1] + (p2[1] - p0[1]) / 6.0,
                    p2[0] - (p3[0] - p1[0]) / 6.0, p2[1] - (p3[1] - p1[1]) / 6.0,
                    p2[0], p2[1],
                )

        trace()
        cr.set_source_rgba(0.55, 0.96, 0.84, 0.30)
        cr.set_line_width(6.0)
        cr.stroke()

        trace()
        cr.set_source_rgb(0.68, 0.98, 0.88)
        cr.set_line_width(2.2)
        cr.stroke()

        # 10 nœuds blancs
        for i, (px, py) in enumerate(pts):
            cr.new_path()
            rad = 5.5 if i == self._drag_band else 3.8
            cr.arc(px, py, rad, 0, 2 * math.pi)
            cr.set_source_rgb(1.0, 1.0, 1.0)
            cr.fill()

        cr.reset_clip()
        cr.new_sub_path()
        cr.arc(w - r, r, r, -math.pi / 2, 0)
        cr.arc(w - r, h - r, r, 0, math.pi / 2)
        cr.arc(r, h - r, r, math.pi / 2, math.pi)
        cr.arc(r, r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()
        cr.set_source_rgb(0.18, 0.25, 0.24)
        cr.set_line_width(2.2)
        cr.stroke()

    def _draw_nebula(self, cr, w, h):
        # Fond violet nuit spatial
        cr.set_source_rgb(0.075, 0.031, 0.141)
        cr.rectangle(0, 0, w, h)
        cr.fill()

        top_y, bot_y = 26.0, h - 78.0
        mid_y = 0.5 * (top_y + bot_y)
        half_h = max(20.0, 0.5 * (bot_y - top_y))
        pad_l, pad_r = 46.0, 24.0
        usable_w = max(10.0, w - pad_l - pad_r)

        # Halos nébuleuse doux en arrière-plan
        for gx, gy, rad, col in (
            (0.24, 0.42, 0.30, (0.18, 0.55, 0.95, 0.16)),
            (0.62, 0.36, 0.34, (0.62, 0.25, 0.95, 0.22)),
            (0.84, 0.48, 0.28, (0.88, 0.32, 0.85, 0.16)),
        ):
            rg = cairo.RadialGradient(w * gx, h * gy, 4, w * gx, h * gy, w * rad)
            rg.add_color_stop_rgba(0.0, *col)
            rg.add_color_stop_rgba(1.0, col[0], col[1], col[2], 0.0)
            cr.set_source(rg)
            cr.rectangle(0, 0, w, bot_y + 20)
            cr.fill()

        # Faisceau d'ondes soyeuses multi-couches cyan -> violet -> magenta
        gains = self.get_gains()
        energy = sum(self.spec) / max(1, len(self.spec))
        wave_grad = cairo.LinearGradient(pad_l, 0, w - pad_r, 0)
        wave_grad.add_color_stop_rgba(0.00, 0.22, 0.74, 0.97, 0.28)
        wave_grad.add_color_stop_rgba(0.45, 0.58, 0.32, 0.98, 0.30)
        wave_grad.add_color_stop_rgba(0.80, 0.85, 0.38, 0.95, 0.32)
        wave_grad.add_color_stop_rgba(1.00, 0.55, 0.28, 0.92, 0.22)

        n_waves = 14
        steps = 64
        for wi in range(n_waves):
            wf = (wi / (n_waves - 1)) - 0.5  # -0.5 .. +0.5
            cr.new_path()
            for s in range(steps + 1):
                t = s / steps
                px = pad_l + t * usable_w
                bp = t * (NUM_BANDS - 1)
                b0 = int(bp)
                b1 = min(NUM_BANDS - 1, b0 + 1)
                eq_g = gains[b0] * (1.0 - (bp - b0)) + gains[b1] * (bp - b0)
                base_y = mid_y - (eq_g / 12.0) * half_h * 0.85
                sp_v = self.spec[min(NUM_SPEC - 1, int(t * NUM_SPEC))]
                amp = (34.0 + 48.0 * sp_v + 24.0 * energy) * (0.45 + abs(wf))
                dy = math.sin(t * 10.0 + self._phase + wi * 0.42) * amp * wf * 1.65
                dy += math.cos(t * 5.6 - self._phase * 0.7 + wi * 0.25) * (20.0 * wf)
                py = max(top_y - 6, min(bot_y + 8, base_y + dy))
                if s == 0:
                    cr.move_to(px, py)
                else:
                    cr.line_to(px, py)
            cr.set_source(wave_grad)
            cr.set_line_width(1.1)
            cr.stroke()

        # Ligne pointillée 0 dB + lignes verticales fines
        cr.save()
        cr.set_source_rgba(0.75, 0.65, 0.95, 0.22)
        cr.set_line_width(1.0)
        cr.set_dash([3.0, 4.0])
        cr.move_to(pad_l - 6, round(mid_y) + 0.5)
        cr.line_to(w - pad_r + 6, round(mid_y) + 0.5)
        cr.stroke()
        cr.restore()

        pts = []
        cr.set_source_rgba(0.75, 0.65, 0.95, 0.11)
        cr.set_line_width(1.0)
        for i, g in enumerate(gains):
            px = pad_l + (i / (NUM_BANDS - 1)) * usable_w
            py = mid_y - (max(-12.0, min(12.0, g)) / 12.0) * half_h
            pts.append((px, py))
            cr.new_path()
            cr.move_to(round(px) + 0.5, top_y)
            cr.line_to(round(px) + 0.5, bot_y + 4)
            cr.stroke()

        # Échelle dB à gauche (+12, +6, 0, -6, -12)
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(11.0)
        cr.set_source_rgba(0.76, 0.68, 0.90, 0.80)
        for db_v, lbl in ((12, "+12"), (6, "+6"), (0, "0"), (-6, "-6"), (-12, "-12")):
            yy = mid_y - (db_v / 12.0) * half_h
            ext = cr.text_extents(lbl)
            cr.move_to(pad_l - 12 - ext.width, yy + ext.height * 0.35)
            cr.show_text(lbl)

        # Courbe EQ blanche lumineuse
        def trace():
            cr.move_to(pts[0][0], pts[0][1])
            for i in range(len(pts) - 1):
                p0 = pts[max(0, i - 1)]
                p1, p2 = pts[i], pts[i + 1]
                p3 = pts[min(len(pts) - 1, i + 2)]
                cr.curve_to(
                    p1[0] + (p2[0] - p0[0]) / 6.0, p1[1] + (p2[1] - p0[1]) / 6.0,
                    p2[0] - (p3[0] - p1[0]) / 6.0, p2[1] - (p3[1] - p1[1]) / 6.0,
                    p2[0], p2[1],
                )

        trace()
        cr.set_source_rgba(0.82, 0.62, 1.0, 0.35)
        cr.set_line_width(6.0)
        cr.stroke()

        trace()
        cr.set_source_rgb(0.98, 0.96, 1.0)
        cr.set_line_width(2.2)
        cr.stroke()

        # Nœuds + fréquences + pilules sombres encadrées (pilule active bordée violet)
        hi_idx = self._drag_band if self._drag_band >= 0 else self._active_band
        for i, (px, py) in enumerate(pts):
            is_hi = (i == hi_idx)
            if is_hi:
                cr.new_path()
                cr.arc(px, py, 13.0, 0, 2 * math.pi)
                cr.set_source_rgba(0.75, 0.45, 1.0, 0.42)
                cr.fill()
                cr.new_path()
                cr.arc(px, py, 6.2, 0, 2 * math.pi)
                cr.set_source_rgb(1.0, 1.0, 1.0)
                cr.fill()
            else:
                cr.new_path()
                cr.arc(px, py, 4.4, 0, 2 * math.pi)
                cr.set_source_rgb(1.0, 1.0, 1.0)
                cr.fill()

            # Fréquence
            flab = BAND_LABELS[i]
            cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(11.0)
            ext = cr.text_extents(flab)
            cr.set_source_rgba(0.95, 0.92, 1.0, 0.92 if is_hi else 0.78)
            cr.move_to(px - ext.width * 0.5, bot_y + 26)
            cr.show_text(flab)

            # Pilule valeur dB
            gv = gains[i]
            vtxt = "0" if abs(gv) < 0.05 else (f"+{int(round(gv))}" if gv > 0 else f"-{abs(int(round(gv)))}")
            cr.set_font_size(11.5)
            vext = cr.text_extents(vtxt)
            bw_b, bh_b = 40.0, 22.0
            bx, by = px - bw_b * 0.5, bot_y + 35.0
            rr = 5.0
            cr.new_path()
            cr.arc(bx + bw_b - rr, by + rr, rr, -math.pi / 2, 0)
            cr.arc(bx + bw_b - rr, by + bh_b - rr, rr, 0, math.pi / 2)
            cr.arc(bx + rr, by + bh_b - rr, rr, math.pi / 2, math.pi)
            cr.arc(bx + rr, by + rr, rr, math.pi, 3 * math.pi / 2)
            cr.close_path()
            cr.set_source_rgba(0.24, 0.12, 0.44, 0.92) if is_hi else cr.set_source_rgba(0.14, 0.07, 0.25, 0.88)
            cr.fill_preserve()
            cr.set_source_rgb(0.75, 0.52, 1.0) if is_hi else cr.set_source_rgba(0.42, 0.28, 0.65, 0.65)
            cr.set_line_width(1.6 if is_hi else 1.0)
            cr.stroke()

            cr.set_source_rgb(1.0, 1.0, 1.0) if is_hi else cr.set_source_rgba(0.84, 0.78, 0.95, 0.90)
            cr.move_to(px - vext.width * 0.5, by + 15.0)
            cr.show_text(vtxt)

    def on_draw(self, cr, w, h):
        style = self.theme.get("style", "modern")
        if style == "sumi_e":
            self._draw_sumi_e(cr, w, h)
            return
        if style == "studio76":
            self._draw_studio76(cr, w, h)
            return
        if style == "nebula":
            self._draw_nebula(cr, w, h)
            return
        r = float(self.theme.get("radius", 8))
        cr.new_sub_path()
        cr.arc(w - r, r, r, -math.pi / 2, 0)
        cr.arc(w - r, h - r, r, 0, math.pi / 2)
        cr.arc(r, h - r, r, math.pi / 2, math.pi)
        cr.arc(r, r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()
        cr.clip_preserve()

        bg1 = theme_mod.hex_to_rgb(self.theme.get("spec_bg", "#171719"))
        bg2 = theme_mod.hex_to_rgb(self.theme.get("spec_bg2", "#1f1c1f"))
        spec_is_light = (0.299 * bg1[0] + 0.587 * bg1[1] + 0.114 * bg1[2]) > 0.55
        grid_col = (0.0, 0.0, 0.0, 0.08) if spec_is_light else (1.0, 1.0, 1.0, 0.06)

        bg = cairo.LinearGradient(0, 0, 0, h)
        bg.add_color_stop_rgb(0.0, *bg1)
        bg.add_color_stop_rgb(1.0, *bg2)
        cr.set_source(bg)
        cr.fill()

        # ---------- Décors spéciaux par style ----------
        if style == "sumi_e":
            # Soleil rouge vermillon
            sun = cairo.RadialGradient(w * 0.16, h * 0.28, 2, w * 0.16, h * 0.28, h * 0.22)
            sun.add_color_stop_rgba(0.0, 0.85, 0.18, 0.14, 0.85)
            sun.add_color_stop_rgba(0.75, 0.85, 0.22, 0.16, 0.72)
            sun.add_color_stop_rgba(1.0, 0.85, 0.22, 0.16, 0.0)
            cr.set_source(sun)
            cr.arc(w * 0.16, h * 0.28, h * 0.22, 0, 2 * math.pi)
            cr.fill()

            # Montagnes sumi-e (3 plans à l'encre de Chine)
            layers = [
                (0.14, [(0.0, 0.72), (0.18, 0.45), (0.35, 0.58), (0.58, 0.22), (0.76, 0.48), (0.92, 0.34), (1.0, 0.55)]),
                (0.22, [(0.0, 0.82), (0.14, 0.58), (0.28, 0.68), (0.48, 0.44), (0.68, 0.66), (0.86, 0.42), (1.0, 0.70)]),
                (0.32, [(0.0, 0.90), (0.22, 0.75), (0.42, 0.82), (0.62, 0.72), (0.82, 0.80), (1.0, 0.65)]),
            ]
            for alpha, poly in layers:
                cr.move_to(0, h)
                for px, py in poly:
                    cr.line_to(px * w, py * h)
                cr.line_to(w, h)
                cr.close_path()
                mg = cairo.LinearGradient(0, h * 0.2, 0, h)
                mg.add_color_stop_rgba(0.0, 0.15, 0.16, 0.17, alpha)
                mg.add_color_stop_rgba(1.0, 0.15, 0.16, 0.17, 0.02)
                cr.set_source(mg)
                cr.fill()

            # Quelques oiseaux en vol
            cr.set_source_rgba(0.15, 0.15, 0.15, 0.55)
            cr.set_line_width(1.3)
            for bx, by, bs in ((0.29, 0.26, 5), (0.32, 0.31, 4), (0.34, 0.24, 3.5)):
                cr.move_to(bx * w - bs, by * h)
                cr.curve_to(bx * w - bs * 0.3, by * h - bs * 0.7, bx * w, by * h - bs * 0.2, bx * w, by * h)
                cr.curve_to(bx * w, by * h - bs * 0.2, bx * w + bs * 0.3, by * h - bs * 0.7, bx * w + bs, by * h)
                cr.stroke()

        elif style == "steampunk":
            if self._steam_surf is not None:
                sw = self._steam_surf.get_width()
                sh = self._steam_surf.get_height()
                cr.save()
                cr.scale(w / sw, h / sh)
                cr.set_source_surface(self._steam_surf, 0, 0)
                cr.paint()
                cr.restore()

        elif style == "pop_comic":
            # Trame de points BD (halftone)
            cr.set_source_rgba(0.0, 0.0, 0.25, 0.28)
            for gx in range(8, int(w), 12):
                for gy in range(8, int(h), 12):
                    cr.arc(gx, gy, 1.8, 0, 2 * math.pi)
                    cr.fill()

        # Grille
        cr.set_line_width(1.0)
        if style == "crt_retro":
            cr.set_source_rgba(0.18, 0.85, 0.38, 0.16)
        elif style == "sumi_e":
            cr.set_source_rgba(0.15, 0.15, 0.15, 0.12)
        else:
            cr.set_source_rgba(*grid_col)
        for frac in (0.25, 0.52, 0.78):
            y = round(h * frac) + 0.5
            cr.move_to(0, y)
            cr.line_to(w, y)
        cr.stroke()

        pad_x = 12.0
        usable_w = max(10.0, w - 2 * pad_x)
        for i in range(NUM_BANDS):
            x = pad_x + (i / (NUM_BANDS - 1)) * usable_w
            cr.move_to(round(x) + 0.5, 0)
            cr.line_to(round(x) + 0.5, h)
        cr.stroke()

        stops = self.theme.get("spec_stops") or [self.theme.get("accent", "#E95420"), self.theme.get("accent2", "#8A63D2")]
        grad = cairo.LinearGradient(0, 0, w, 0)
        for idx, col_hex in enumerate(stops):
            pos = idx / max(1, len(stops) - 1)
            rgb = theme_mod.hex_to_rgb(col_hex)
            grad.add_color_stop_rgba(pos, rgb[0], rgb[1], rgb[2], 0.92)

        gap = 3.0
        bar_w = max(3.0, (usable_w - gap * (NUM_SPEC - 1)) / NUM_SPEC)
        gains = self.get_gains()
        pre = self.get_preamp()

        # Barres de spectre (masquées sur Sumi-e pour garder le paysage zen pur)
        if style != "sumi_e":
            for i in range(NUM_SPEC):
                x = pad_x + i * (bar_w + gap)
                t = i / (NUM_SPEC - 1)
                band_pos = t * (NUM_BANDS - 1)
                b0 = int(band_pos)
                b1 = min(NUM_BANDS - 1, b0 + 1)
                frac = band_pos - b0
                eq_db = gains[b0] * (1.0 - frac) + gains[b1] * frac + pre * 0.4
                idle_h = max(0.06, min(0.85, 0.30 + eq_db / 28.0))
                lvl = max(self.spec[i], idle_h * (0.28 if style == "gaming" else 0.40))
                bar_h = max(4.0, lvl * (h - 14.0))
                y = h - bar_h - 4.0

                if style == "crt_retro":
                    vgrad = cairo.LinearGradient(0, h, 0, 8)
                    vgrad.add_color_stop_rgba(0.0, 0.10, 0.78, 0.32, 0.95)
                    vgrad.add_color_stop_rgba(0.65, 0.65, 0.92, 0.18, 0.95)
                    vgrad.add_color_stop_rgba(1.0, 0.95, 0.30, 0.15, 0.95)
                    cr.set_source(vgrad)
                elif style == "pop_comic":
                    cr.set_source_rgba(0.22, 0.68, 1.0, 0.85)
                elif style == "gaming":
                    cr.set_source_rgba(0.55, 0.60, 0.68, 0.26)
                else:
                    cr.set_source(grad)
                cr.rectangle(x, y, bar_w, bar_h)
                cr.fill()

                # Peak hold sur CRT Rétro
                if style == "crt_retro":
                    pk = max(self.peaks[i], lvl)
                    py_pk = h - max(6.0, pk * (h - 14.0)) - 6.0
                    cr.set_source_rgba(0.95, 0.95, 0.45, 0.92)
                    cr.rectangle(x, py_pk, bar_w, 2.2)
                    cr.fill()

            # Segments LED
            cr.set_source_rgba(bg1[0], bg1[1], bg1[2], 0.55 if style in ("crt_retro", "hifi_vintage") else 0.42)
            cr.set_line_width(1.4)
            for yy in range(int(h) - 8, 4, 5 if style == "crt_retro" else 6):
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

        if style not in ("crt_retro", "sumi_e", "pop_comic"):
            trace_curve()
            cr.line_to(pts[-1][0], h)
            cr.line_to(pts[0][0], h)
            cr.close_path()
            fill_grad = cairo.LinearGradient(0, 0, w, 0)
            for idx, col_hex in enumerate(stops):
                pos = idx / max(1, len(stops) - 1)
                rgb = theme_mod.hex_to_rgb(col_hex)
                fill_grad.add_color_stop_rgba(pos, rgb[0], rgb[1], rgb[2], 0.20)
            cr.set_source(fill_grad)
            cr.fill()

        # Halo lumineux sur les styles néon / gaming / hifi / steampunk
        if style in ("synthwave", "cyber", "gaming", "hifi_vintage", "steampunk"):
            trace_curve()
            glow_grad = cairo.LinearGradient(0, 0, w, 0)
            for idx, col_hex in enumerate(stops):
                pos = idx / max(1, len(stops) - 1)
                rgb = theme_mod.hex_to_rgb(col_hex)
                glow_grad.add_color_stop_rgba(pos, rgb[0], rgb[1], rgb[2], 0.35)
            cr.set_source(glow_grad)
            cr.set_line_width(7.0)
            cr.stroke()

        # Contour noir BD sur Pop Comic
        if style == "pop_comic":
            trace_curve()
            cr.set_source_rgb(0.05, 0.05, 0.05)
            cr.set_line_width(6.0)
            cr.stroke()

        # Trait principal de la courbe (masqué sur CRT Rétro pour garder le pur look Winamp LED)
        if style != "crt_retro":
            trace_curve()
            if style == "sumi_e":
                cr.set_source_rgb(0.84, 0.16, 0.16)
                cr.set_line_width(2.8)
            elif style == "pop_comic":
                cr.set_source_rgb(1.0, 0.84, 0.04)
                cr.set_line_width(3.2)
            else:
                stroke_grad = cairo.LinearGradient(0, 0, w, 0)
                for idx, col_hex in enumerate(stops):
                    pos = idx / max(1, len(stops) - 1)
                    rgb = theme_mod.hex_to_rgb(col_hex)
                    if not spec_is_light:
                        rgb = tuple(min(1.0, c + 0.18) for c in rgb)
                    stroke_grad.add_color_stop_rgba(pos, rgb[0], rgb[1], rgb[2], 0.98)
                cr.set_source(stroke_grad)
                cr.set_line_width(2.5)
            cr.stroke()
        else:
            # Reflet bombé verre CRT en haut de l'écran
            gl = cairo.LinearGradient(0, 0, 0, h * 0.35)
            gl.add_color_stop_rgba(0.0, 0.85, 1.0, 0.90, 0.16)
            gl.add_color_stop_rgba(1.0, 0.85, 1.0, 0.90, 0.0)
            cr.set_source(gl)
            cr.rectangle(0, 0, w, h * 0.35)
            cr.fill()

        # Reflet vitré diagonal sur Gaming & Hi-Fi Vintage
        if style in ("gaming", "hifi_vintage"):
            cr.move_to(w * 0.55, 0)
            cr.line_to(w, 0)
            cr.line_to(w, h)
            cr.line_to(w * 0.35, h)
            cr.close_path()
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.04)
            cr.fill()

        # Réticules HUD aux coins sur Cyber Sci-Fi
        if style == "cyber":
            cr.set_source_rgba(0.0, 0.90, 1.0, 0.55)
            cr.set_line_width(1.5)
            for cx, cy, dx, dy in ((8, 8, 12, 12), (w - 8, 8, -12, 12), (8, h - 8, 12, -12), (w - 8, h - 8, -12, -12)):
                cr.move_to(cx + dx, cy)
                cr.line_to(cx, cy)
                cr.line_to(cx, cy + dy)
                cr.stroke()

        # Nœuds interactifs sur la courbe (masqués sur CRT Rétro pour garder le pur look Winamp)
        acc_rgb = theme_mod.hex_to_rgb(self.theme.get("accent", "#E95420"))
        if style != "crt_retro":
            for i, (px, py) in enumerate(pts):
                active = (i == self._drag_band)
                rad = 6.0 if active else (4.6 if style in ("sumi_e", "pop_comic") else 3.8)
                cr.new_path()
                cr.arc(px, py, rad, 0, 2 * math.pi)
                if active:
                    cr.set_source_rgba(acc_rgb[0], acc_rgb[1], acc_rgb[2], 1.0)
                else:
                    cr.set_source_rgba(1.0, 1.0, 1.0, 0.95)
                cr.fill_preserve()
                if style == "sumi_e":
                    cr.set_source_rgb(0.84, 0.16, 0.16)
                    cr.set_line_width(2.0)
                elif style == "pop_comic":
                    cr.set_source_rgb(0.05, 0.05, 0.05)
                    cr.set_line_width(2.0)
                else:
                    cr.set_source_rgba(acc_rgb[0], acc_rgb[1], acc_rgb[2], 0.9) if spec_is_light else cr.set_source_rgba(0.12, 0.12, 0.12, 0.85)
                    cr.set_line_width(1.4)
                cr.stroke()

        # Bordure du cadre
        cr.reset_clip()
        cr.new_sub_path()
        cr.arc(w - r, r, r, -math.pi / 2, 0)
        cr.arc(w - r, h - r, r, 0, math.pi / 2)
        cr.arc(r, h - r, r, math.pi / 2, math.pi)
        cr.arc(r, r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()
        if style == "pop_comic":
            cr.set_source_rgb(0.06, 0.06, 0.06)
            cr.set_line_width(2.5)
        elif style in ("synthwave", "cyber"):
            cr.set_source_rgba(acc_rgb[0], acc_rgb[1], acc_rgb[2], 0.55)
            cr.set_line_width(1.5)
        elif style == "steampunk":
            cr.set_source_rgb(0.62, 0.49, 0.30)
            cr.set_line_width(2.6)
        elif style in ("hifi_vintage", "crt_retro"):
            cr.set_source_rgba(0.25, 0.25, 0.25, 0.65)
            cr.set_line_width(2.0)
        else:
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.08)
            cr.set_line_width(1.0)
        cr.stroke()


class SteampunkVent(Gtk.Picture):
    """Grille de ventilation métallique rétro avec 2 tubes rougeoyants derrière (topbar Steampunk)."""
    def __init__(self):
        super().__init__()
        self.set_size_request(180, 38)
        self.set_can_shrink(False)
        w, h = 180, 38
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
        cr = cairo.Context(surf)
        # Fond métal brossé sombre + cadre laiton
        cr.rectangle(0, 0, w, h)
        g = cairo.LinearGradient(0, 0, 0, h)
        g.add_color_stop_rgb(0.0, 0.22, 0.18, 0.14)
        g.add_color_stop_rgb(1.0, 0.13, 0.10, 0.08)
        cr.set_source(g)
        cr.fill()
        # 2 lueurs orange chaudes derrière les fentes
        for gx in (w * 0.33, w * 0.67):
            rg = cairo.RadialGradient(gx, h * 0.65, 2, gx, h * 0.65, 28)
            rg.add_color_stop_rgba(0.0, 1.0, 0.58, 0.15, 0.85)
            rg.add_color_stop_rgba(1.0, 1.0, 0.35, 0.05, 0.0)
            cr.set_source(rg)
            cr.arc(gx, h * 0.65, 28, 0, 2 * math.pi)
            cr.fill()
        # Fentes verticales d'aération
        for x in range(14, w - 12, 10):
            cr.new_path()
            cr.rectangle(x, 6, 4.5, h - 12)
            cr.set_source_rgba(0.05, 0.04, 0.03, 0.78)
            cr.fill()
        # Cadre laiton + 4 petites vis
        cr.new_path()
        cr.rectangle(1, 1, w - 2, h - 2)
        cr.set_source_rgb(0.55, 0.44, 0.27)
        cr.set_line_width(1.6)
        cr.stroke()
        for vx, vy in ((6, 6), (w - 6, 6), (6, h - 6), (w - 6, h - 6)):
            cr.new_path()
            cr.arc(vx, vy, 2.2, 0, 2 * math.pi)
            cr.set_source_rgb(0.68, 0.56, 0.36)
            cr.fill()
        surf.flush()
        tex = Gdk.MemoryTexture.new(w, h, Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED, GLib.Bytes.new(bytes(surf.get_data())), surf.get_stride())
        self.set_paintable(tex)


# ==================== WIDGETS STUDIO 76 (VU-MÈTRES + POTENTIOMÈTRES) ====================

class Studio76Badge(Gtk.Picture):
    """Logo 'S T U D I O  7 6 ///' avec les 3 bandes diagonales vintage."""
    def __init__(self):
        super().__init__()
        self.set_size_request(190, 32)
        self.set_can_shrink(False)
        w, h = 190, 32
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
        cr = cairo.Context(surf)
        cr.select_font_face("Sans", cairo.FONT_SLANT_ITALIC, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(14.5)
        cr.set_source_rgb(0.09, 0.14, 0.15)
        cr.move_to(6, 22)
        cr.show_text("S T U D I O   7 6")
        # 3 bandes diagonales vert-canard, moutarde, rouge
        stripes = [(146, (0.05, 0.30, 0.31)), (158, (0.90, 0.65, 0.20)), (170, (0.85, 0.22, 0.12))]
        for sx, col in stripes:
            cr.new_path()
            cr.move_to(sx, h - 4)
            cr.line_to(sx + 8, h - 4)
            cr.line_to(sx + 18, 4)
            cr.line_to(sx + 10, 4)
            cr.close_path()
            cr.set_source_rgb(*col)
            cr.fill()
        surf.flush()
        tex = Gdk.MemoryTexture.new(w, h, Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED, GLib.Bytes.new(bytes(surf.get_data())), surf.get_stride())
        self.set_paintable(tex)


class AnalogVUMeter(Gtk.Picture):
    """Double VU-mètre analogique vintage à aiguilles G / D animé en temps réel."""
    def __init__(self):
        super().__init__()
        self.set_size_request(260, 84)
        self.set_hexpand(True)
        self.set_can_shrink(True)
        self.set_content_fit(Gtk.ContentFit.FILL)
        self.val_l = 0.22
        self.val_r = 0.20
        self.render_frame()

    def update_levels(self, lvl_l, lvl_r):
        # Balistique VU douce
        self.val_l = 0.45 * lvl_l + 0.55 * self.val_l
        self.val_r = 0.45 * lvl_r + 0.55 * self.val_r
        self.render_frame()

    def render_frame(self):
        w, h = 280, 86
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
        cr = cairo.Context(surf)

        # Cadre sombre vert-canard/anthracite arrondi
        r = 7.0
        cr.new_sub_path()
        cr.arc(w - r, r, r, -math.pi / 2, 0)
        cr.arc(w - r, h - r, r, 0, math.pi / 2)
        cr.arc(r, h - r, r, math.pi / 2, math.pi)
        cr.arc(r, r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()
        cr.set_source_rgb(0.08, 0.16, 0.18)
        cr.fill()

        # Deux cadrans G et D
        mw = (w - 22) / 2.0
        mh = h - 16
        for idx, (lbl, val) in enumerate((("G", self.val_l), ("D", self.val_r))):
            mx = 8 + idx * (mw + 6)
            my = 8
            # Fond ambré chaud rétro
            cr.new_path()
            cr.rectangle(mx, my, mw, mh)
            g = cairo.LinearGradient(mx, my, mx, my + mh)
            g.add_color_stop_rgb(0.0, 0.98, 0.90, 0.68)
            g.add_color_stop_rgb(1.0, 0.94, 0.80, 0.52)
            cr.set_source(g)
            cr.fill()

            # Arc d'échelle (-20 à +3 dB)
            cx = mx + mw * 0.5
            cy = my + mh + 12
            rad = mh * 0.84
            a_start = -math.pi * 0.77
            a_zero = -math.pi * 0.34
            a_end = -math.pi * 0.22

            cr.new_path()
            cr.arc(cx, cy, rad, a_start, a_zero)
            cr.set_source_rgb(0.15, 0.15, 0.15)
            cr.set_line_width(1.6)
            cr.stroke()

            cr.new_path()
            cr.arc(cx, cy, rad, a_zero, a_end)
            cr.set_source_rgb(0.85, 0.20, 0.12)
            cr.set_line_width(3.0)
            cr.stroke()

            # Petits ticks + labels (-20, -10, -7, -5, -3, 0, +3)
            cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(7.5)
            for frac, ttxt, is_red in (
                (0.0, "-20", False), (0.22, "-10", False), (0.38, "-7", False),
                (0.52, "-5", False), (0.66, "-3", False), (0.80, "0", False), (0.98, "+3", True),
            ):
                ang = a_start + frac * (a_end - a_start)
                x0, y0 = cx + math.cos(ang) * (rad - 3), cy + math.sin(ang) * (rad - 3)
                x1, y1 = cx + math.cos(ang) * (rad + 4), cy + math.sin(ang) * (rad + 4)
                cr.new_path()
                cr.move_to(x0, y0)
                cr.line_to(x1, y1)
                cr.set_source_rgb(0.85, 0.20, 0.12) if is_red else cr.set_source_rgb(0.15, 0.15, 0.15)
                cr.set_line_width(1.2)
                cr.stroke()
                tx = cx + math.cos(ang) * (rad + 11)
                ty = cy + math.sin(ang) * (rad + 11)
                ext = cr.text_extents(ttxt)
                cr.move_to(tx - ext.width * 0.5, ty + 2)
                cr.show_text(ttxt)

            # Lettre G / D en bas à gauche
            cr.set_font_size(11.0)
            cr.set_source_rgb(0.12, 0.16, 0.17)
            cr.move_to(mx + 8, my + mh - 7)
            cr.show_text(lbl)

            # Aiguille noire animée
            v_clamped = max(0.0, min(1.0, val))
            ang_n = a_start + v_clamped * (a_end - a_start)
            nx = cx + math.cos(ang_n) * (rad + 2)
            ny = cy + math.sin(ang_n) * (rad + 2)
            cr.save()
            cr.rectangle(mx, my, mw, mh)
            cr.clip()
            cr.new_path()
            cr.move_to(cx, cy)
            cr.line_to(nx, ny)
            cr.set_source_rgb(0.10, 0.10, 0.10)
            cr.set_line_width(1.8)
            cr.stroke()
            cr.new_path()
            cr.arc(cx, my + mh, 6.0, math.pi, 0)
            cr.set_source_rgb(0.12, 0.14, 0.15)
            cr.fill()
            cr.restore()

        surf.flush()
        tex = Gdk.MemoryTexture.new(w, h, Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED, GLib.Bytes.new(bytes(surf.get_data())), surf.get_stride())
        self.set_paintable(tex)


class RotaryKnob(Gtk.Picture):
    """Potentiomètre rotatif aluminium brossé Studio 76 (glisser haut/bas ou molette)."""
    def __init__(self, vmin, vmax, value, size=86, ring_ticks=True, on_change=None):
        super().__init__()
        self.vmin = float(vmin)
        self.vmax = float(vmax)
        self.value = float(value)
        self.ksize = int(size)
        self.ring_ticks = ring_ticks
        self.on_change = on_change
        self.set_size_request(self.ksize, self.ksize)
        self.set_can_shrink(False)
        self._drag_val = self.value

        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-update", self._on_drag_update)
        self.add_controller(drag)

        scroll = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL)
        scroll.connect("scroll", self._on_scroll)
        self.add_controller(scroll)
        self.render_frame()

    def set_value(self, val):
        nv = max(self.vmin, min(self.vmax, float(val)))
        if abs(nv - self.value) > 1e-4:
            self.value = nv
            self.render_frame()

    def _emit(self, nv):
        nv = max(self.vmin, min(self.vmax, float(nv)))
        if abs(nv - self.value) > 1e-4:
            self.value = nv
            self.render_frame()
            if self.on_change:
                self.on_change(self.value)

    def _on_drag_begin(self, _g, _x, _y):
        self._drag_val = self.value

    def _on_drag_update(self, _g, _ox, oy):
        span = self.vmax - self.vmin
        self._emit(self._drag_val - (oy / 130.0) * span)

    def _on_scroll(self, _c, _dx, dy):
        step = (self.vmax - self.vmin) * 0.04
        self._emit(self.value - dy * step)
        return True

    def render_frame(self):
        s = self.ksize
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, s, s)
        cr = cairo.Context(surf)
        cx = cy = s * 0.5
        a0 = math.radians(135)
        a1 = math.radians(405)
        frac = (self.value - self.vmin) / max(1e-6, self.vmax - self.vmin)

        # Couronne de graduations autour du potentiomètre
        n_ticks = 25 if self.ring_ticks else 15
        r_in = s * 0.39
        r_out = s * 0.47
        for i in range(n_ticks):
            tf = i / (n_ticks - 1)
            ang = a0 + tf * (a1 - a0)
            cr.new_path()
            cr.move_to(cx + math.cos(ang) * r_in, cy + math.sin(ang) * r_in)
            cr.line_to(cx + math.cos(ang) * r_out, cy + math.sin(ang) * r_out)
            if self.ring_ticks and tf <= frac:
                cr.set_source_rgb(0.85, 0.22, 0.12) if tf > 0.82 else cr.set_source_rgb(0.06, 0.31, 0.33)
                cr.set_line_width(2.0)
            else:
                cr.set_source_rgba(0.35, 0.34, 0.30, 0.45)
                cr.set_line_width(1.2)
            cr.stroke()

        # Ombre portée du bouton
        kr = s * 0.34
        cr.new_path()
        cr.arc(cx + 1.5, cy + 3.0, kr, 0, 2 * math.pi)
        cr.set_source_rgba(0.0, 0.0, 0.0, 0.28)
        cr.fill()

        # Corps aluminium brossé (dégradé métallique)
        cr.new_path()
        cr.arc(cx, cy, kr, 0, 2 * math.pi)
        g = cairo.LinearGradient(cx - kr, cy - kr, cx + kr, cy + kr)
        g.add_color_stop_rgb(0.0, 0.96, 0.94, 0.90)
        g.add_color_stop_rgb(0.35, 0.78, 0.75, 0.69)
        g.add_color_stop_rgb(0.55, 0.93, 0.91, 0.86)
        g.add_color_stop_rgb(1.0, 0.64, 0.61, 0.56)
        cr.set_source(g)
        cr.fill_preserve()
        cr.set_source_rgb(0.45, 0.43, 0.39)
        cr.set_line_width(1.4)
        cr.stroke()

        # Ligne repère noire sur le bouton
        ang_v = a0 + frac * (a1 - a0)
        cr.new_path()
        cr.move_to(cx + math.cos(ang_v) * (kr * 0.25), cy + math.sin(ang_v) * (kr * 0.25))
        cr.line_to(cx + math.cos(ang_v) * (kr * 0.88), cy + math.sin(ang_v) * (kr * 0.88))
        cr.set_source_rgb(0.10, 0.14, 0.15)
        cr.set_line_width(2.4)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.stroke()

        surf.flush()
        tex = Gdk.MemoryTexture.new(s, s, Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED, GLib.Bytes.new(bytes(surf.get_data())), surf.get_stride())
        self.set_paintable(tex)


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
    <method name="Scroll"><arg name="delta" type="i" direction="in"/><arg name="orientation" type="s" direction="in"/></method>
    <method name="ProvideXdgActivationToken"><arg name="token" type="s" direction="in"/></method>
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
    <signal name="ItemsPropertiesUpdated">
      <arg name="updated" type="a(ia{sv})"/>
      <arg name="removed" type="a(ias)"/>
    </signal>
  </interface>
</node>
"""


@lru_cache(maxsize=128)
def tray_device_label(description, suffix=""):
    """Garder le modèle et la connectique sans élargir le menu AppIndicators."""
    text = " ".join(description.split())
    text = re.sub(r"(?<=\S) High Definition Audio Controller\b", "", text, flags=re.I)
    text = re.sub(r"(?<=\S) (?:Stéréo (?:analogique|numérique)|(?:Analog|Digital) Stereo)(?=$| \()",
                  "", text, flags=re.I)
    # DBusMenu n'expose pas de largeur. Réserver la place de la coche et
    # de l'indentation du sous-menu par rapport à une ligne toujours visible.
    layout = Pango.Layout.new(PangoCairo.FontMap.get_default().create_context())
    layout.set_font_description(Pango.FontDescription("Sans 11"))

    def width(label):
        layout.set_text(label, -1)
        return layout.get_pixel_size().width

    limit = width("Quitter Better Call Sound") * 0.78
    if width(text + suffix) <= limit:
        return text + suffix
    port = re.search(r" \([^()]{1,14}\)$", text)
    if port and width("…" + port.group() + suffix) < limit * 0.8:
        suffix = port.group() + suffix
        text = text[:port.start()]
    for count in range(min(len(text) - 1, 32), 0, -1):
        tail = 0 if suffix else count // 3
        short = text[:count - tail].rstrip() + "…" + text[len(text) - tail:].lstrip() + suffix
        if width(short) <= limit:
            return short
    return "…" + suffix


class UbuntuTray:
    QUICK_PRESETS = ("Dialogues (Netflix)", "Dialogues forts", "Mode nuit", "Bass Boost (Custom)", "Normal (à plat)")

    def __init__(self, app):
        self.app = app
        self.bus = None
        self.reg_ids = []
        self.revision = 1
        self.active = False
        self._device_ids = {}
        self._activation_token = None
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

    def _has_output(self):
        return any(name == self.app.target_sink for name, _, _ in self.app.sinks)

    def _volume_props(self):
        pct = self.app.master_volume
        available = self._has_output()
        label = f"Régler le volume… {pct} %" if available else "Volume indisponible"
        return {
            "label": GLib.Variant("s", label),
            "enabled": GLib.Variant("b", available),
            "x-bcs-volume": GLib.Variant("(si)", (self.app.target_sink if available else "", pct)),
        }

    def notify_volume(self):
        # Changer les valeurs seules évite de refermer un sous-menu ouvert.
        if self.active and self.bus:
            self.bus.emit_signal(
                None, "/MenuBar", "com.canonical.dbusmenu", "ItemsPropertiesUpdated",
                GLib.Variant("(a(ia{sv})a(ias))", ([(9, self._volume_props())], [])),
            )

    def _build_menu_items(self):
        items = {
            0: {"children-display": GLib.Variant("s", "submenu")},
            1: self._item_props("Afficher / Masquer"),
            2: self._item_props("Égaliseur actif", "checkmark", self.app.eq_switch.get_active()),
            3: self._item_props(None, "separator"),
            4: self._item_props("Sortie audio", "submenu"),
            5: self._item_props("Source micro", "submenu"),
            6: self._item_props(None, "separator"),
            9: self._volume_props(),
        }
        children = {0: [1, 2, 3, 4, 5, 9, 6], 4: [], 5: []}
        for parent, devices, target, empty in (
            (4, self.app.sinks, self.app.target_sink, "Aucune sortie détectée"),
            (5, self.app.sources, self.app.target_source, "Aucun micro détecté"),
        ):
            labels = [tray_device_label(desc) for _, desc, _ in devices]
            counts = Counter(labels)
            for (name, desc, node_id), label in zip(devices, labels):
                if counts[label] > 1:
                    label = tray_device_label(desc, f" #{node_id}")
                # Un clic en attente doit toujours désigner le même périphérique après un hot-plug.
                iid = self._device_ids.setdefault((parent, name), 100 + len(self._device_ids))
                items[iid] = self._item_props(label.replace("_", "__"), "radio", name == target)
                children[parent].append(iid)
            if not devices:
                iid = parent + 3
                items[iid] = self._item_props(empty, "disabled")
                children[parent].append(iid)

        cur_name = self.app._current_preset_name()
        for iid, p in enumerate(self.QUICK_PRESETS, 10):
            if p in self.app.presets:
                items[iid] = self._item_props(p, "radio", p == cur_name)
                children[0].append(iid)
        items[98] = self._item_props(None, "separator")
        items[99] = self._item_props("Quitter Better Call Sound")
        children[0].extend((98, 99))
        return items, children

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
        if method == "ProvideXdgActivationToken":
            self._activation_token, = _params.unpack()
        elif method == "Activate":
            self._activation_token = None
            GLib.idle_add(self.app.toggle_window)
        elif method == "SecondaryActivate":
            GLib.idle_add(self.app.toggle_eq_enabled)
        elif method == "Scroll":
            delta, orientation = _params.unpack()
            if orientation == "vertical" and delta and self._has_output():
                # Ubuntu AppIndicators transmet un delta négatif vers le haut.
                self._adjust_volume(1 if delta < 0 else -1)
        invoc.return_value(None)

    def _adjust_volume(self, delta):
        self.app.master_scale.set_value(max(0, min(150, self.app.master_volume + delta)))

    def _menu_get_prop(self, _c, _s, _p, _i, prop):
        if prop == "Version":
            return GLib.Variant("u", 3)
        if prop == "Status":
            return GLib.Variant("s", "normal")
        return None

    def _item_props(self, label, kind=None, state=None):
        if kind == "separator":
            return {"type": GLib.Variant("s", "separator"), "visible": GLib.Variant("b", True)}
        d = {
            "label": GLib.Variant("s", label or ""),
            "enabled": GLib.Variant("b", kind != "disabled"),
            "visible": GLib.Variant("b", True),
        }
        if kind == "submenu":
            d["children-display"] = GLib.Variant("s", "submenu")
        elif kind in ("checkmark", "radio"):
            d["toggle-type"] = GLib.Variant("s", kind)
            d["toggle-state"] = GLib.Variant("i", int(state or 0))
        return d

    def _menu_call(self, _c, _s, _p, _i, method, params, invoc):
        if method == "GetLayout":
            parent, depth, _props = params.unpack()
            items, children = self._build_menu_items()
            if parent not in items:
                invoc.return_dbus_error("com.canonical.dbusmenu.Error.InvalidMenuitem", "Élément inconnu")
                return

            def layout(iid, remaining):
                nodes = []
                if remaining != 0:
                    for child in children.get(iid, ()):
                        nodes.append(GLib.Variant("(ia{sv}av)", layout(child, remaining - 1)))
                return iid, items[iid], nodes

            root = layout(parent, depth)
            invoc.return_value(GLib.Variant("(u(ia{sv}av))", (self.revision, root)))
        elif method == "GetGroupProperties":
            ids = params.unpack()[0]
            items, _ = self._build_menu_items()
            res = [(iid, items[iid]) for iid in ids if iid in items]
            invoc.return_value(GLib.Variant("(a(ia{sv}))", (res,)))
        elif method == "AboutToShow":
            # LayoutUpdated signale déjà les changements. Une reconstruction ici
            # ferait refermer le sous-menu que GNOME vient d'ouvrir.
            invoc.return_value(GLib.Variant("(b)", (False,)))
        elif method == "Event":
            iid, ev, data, _ts = params.unpack()
            if ev == "clicked":
                GLib.idle_add(self._handle_click, iid, self._activation_token)
                self._activation_token = None
            elif (iid == 9 and ev == "x-bcs-set-volume"
                  and params.get_child_value(2).get_variant().get_type_string() == "(si)"):
                # Un glissement commencé sur une ancienne sortie doit rester sans effet.
                target, pct = data
                if target == self.app.target_sink and self._has_output() and 0 <= pct <= 150:
                    self.app.master_scale.set_value(pct)
            invoc.return_value(None)
        else:
            invoc.return_value(None)

    def _handle_click(self, iid, activation_token=None):
        if iid == 1:
            self.app.toggle_window()
        elif iid == 2:
            self.app.toggle_eq_enabled()
        elif iid == 99:
            self.app.quit_app()
        elif iid == 9 and self._has_output():
            self.app.show_volume_slider(activation_token)
        elif 10 <= iid < 10 + len(self.QUICK_PRESETS):
            name = self.QUICK_PRESETS[iid - 10]
            if name in self.app.presets:
                self.app.preset_dd.set_selected(list(self.app.presets).index(name))
        elif iid >= 100:
            for parent, devices, select in (
                (4, self.app.sinks, self.app.select_output),
                (5, self.app.sources, self.app.select_input),
            ):
                for idx, (name, _, _) in enumerate(devices):
                    if self._device_ids.get((parent, name)) == iid:
                        select(idx)
                        return False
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
        self.themes = theme_mod.load_all_themes()
        self.theme_name = "Ubuntu Dark (Défaut)"
        self.css_provider = None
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
        self.volume_window = None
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
        if hasattr(self, "s76_spectrum"):
            self._sync_studio76_ui()
        if hasattr(self, "comic_spectrum"):
            self._sync_comic_ui()
        if hasattr(self, "neb_spectrum"):
            self._sync_nebula_ui()
        if hasattr(self, "win_spectrum"):
            self._sync_winamp_ui()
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
            if hasattr(self, "s76_view") and self.s76_view.is_visible():
                self.s76_spectrum.tick(spec)
                l_lvl = min(1.0, (sum(spec[:18]) / 18.0) * 1.65)
                r_lvl = min(1.0, (sum(spec[12:]) / max(1, len(spec[12:]))) * 1.65)
                self.s76_vu.update_levels(l_lvl, r_lvl)
            elif hasattr(self, "comic_view") and self.comic_view.is_visible():
                self.comic_spectrum.tick(spec)
            elif hasattr(self, "neb_view") and self.neb_view.is_visible():
                self.neb_spectrum.tick(spec)
            elif hasattr(self, "win_view") and self.win_view.is_visible():
                self.win_spectrum.tick(spec)
            else:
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
            theme=self.theme_name,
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
            if d.get("theme") in self.themes:
                self.theme_name = d["theme"]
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

    def _sync_device_selectors(self, refresh_lists=False):
        """Synchronise les vues et le menu sans relancer les moteurs audio."""
        if self.volume_window:
            self.volume_window.set_visible(False)
        self.loading = True
        try:
            for devices, target, dropdowns, empty in (
                (self.sinks, self.target_sink,
                 (self.out_dd, self.s76_out_dd, self.comic_out_dd, self.neb_out_dd, self.win_out_dd),
                 "Sortie système par défaut"),
                (self.sources, self.target_source,
                 (self.in_dd, self.mic_tab_dd, self.s76_in_dd, self.comic_in_dd, self.neb_in_dd, self.win_in_dd),
                 "Aucun micro détecté"),
            ):
                labels = [desc for _, desc, _ in devices]
                idx = next((i for i, (name, _, _) in enumerate(devices) if name == target), len(labels))
                if idx == len(labels):
                    labels.append("Sélectionner…" if devices else empty)
                update_model = refresh_lists or dropdowns[0].get_model().get_n_items() != len(labels)
                if update_model:
                    model = Gtk.StringList.new(labels)
                for dd in dropdowns:
                    if update_model:
                        dd.set_model(model)
                    dd.set_selected(idx)
        finally:
            self.loading = False
        if self.tray:
            self.tray.notify_updated()

    def poll_system_state(self):
        """Hot-plug périphériques + synchro volumes + mixeur apps + profils automatiques (toutes les 2s)."""
        dump = pw_dump()

        # 1) Hot-plug Sorties & Micros
        new_sinks = list_audio_sinks(dump)
        new_sources = list_audio_sources(dump)
        if new_sinks != self.sinks or new_sources != self.sources:
            self.sinks, self.sources = new_sinks, new_sources
            self._sync_device_selectors(refresh_lists=True)

        # 2) Synchro volumes système
        if not self.loading and not self.vol_timer and not self.mic_timer:
            self.loading = True
            self._sync_master_volume(*get_node_volume(self._current_sink_id()))

            mvol, mmuted = get_node_volume(self._current_source_id())
            for sc, vl, mb in (
                (self.mic_scale, self.mic_val, self.mic_mute_btn),
                (self.mic_tab_scale, self.mic_tab_val, self.mic_tab_mute_btn),
            ):
                sc.set_value(mvol)
                vl.set_text(f"{mvol} %")
                self._update_mute_btn(mb, mmuted, "audio-input-microphone-symbolic", "microphone-sensitivity-muted-symbolic")
            if hasattr(self, "s76_mic_scale"):
                self.s76_mic_scale.set_value(mvol)
                self.s76_mic_val.set_text(f"{mvol} %")
                self._update_mute_btn(self.s76_mic_mute, mmuted, "audio-input-microphone-symbolic", "microphone-sensitivity-muted-symbolic")
            if hasattr(self, "comic_mic_scale"):
                self.comic_mic_scale.set_value(mvol)
                self.comic_mic_val.set_text(f"{mvol} %")
                self._update_mute_btn(self.comic_mic_mute, mmuted, "audio-input-microphone-symbolic", "microphone-sensitivity-muted-symbolic")
            if hasattr(self, "neb_mic_scale"):
                self.neb_mic_scale.set_value(mvol)
                self.neb_mic_val.set_text(f"{mvol} %")
                self._update_mute_btn(self.neb_mic_mute, mmuted, "audio-input-microphone-symbolic", "microphone-sensitivity-muted-symbolic")
            if hasattr(self, "win_mic_scale"):
                self.win_mic_scale.set_value(mvol)
                self.win_mic_val.set_text(f"{mvol} %")
                self._update_mute_btn(self.win_mic_mute, mmuted, "audio-input-microphone-symbolic", "microphone-sensitivity-muted-symbolic")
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

    def _sync_master_volume(self, pct, muted):
        changed = pct != self.master_volume
        self.master_volume, self.master_muted = pct, muted
        loading = self.loading
        self.loading = True
        try:
            for scale, label, button in (
                (self.master_scale, self.master_val, self.master_mute_btn),
                (self.s76_vol_knob, self.s76_vol_lcd, self.s76_out_mute),
                (self.comic_vol_scale, self.comic_vol_val, self.comic_out_mute),
                (self.neb_vol_scale, self.neb_vol_val, self.neb_out_mute),
                (self.win_vol_scale, self.win_vol_val, self.win_out_mute),
            ):
                scale.set_value(pct)
                label.set_text(f"{pct} %")
                self._update_mute_btn(button, muted, "audio-volume-high-symbolic", "audio-volume-muted-symbolic")
        finally:
            self.loading = loading
        if changed and self.tray:
            self.tray.notify_volume()

    def on_master_vol_changed(self, scale):
        if self.loading:
            return
        pct = int(round(scale.get_value()))
        self._sync_master_volume(pct, self.master_muted)
        # Envoyer le dernier niveau toutes les 35 ms, même pendant un glissement continu.
        if not self.vol_timer:
            self.vol_timer = GLib.timeout_add(35, self._apply_master_vol, self._current_sink_id())

    def _apply_master_vol(self, nid):
        self.vol_timer = None
        if nid is not None and nid == self._current_sink_id():
            set_node_volume(nid, self.master_volume)
        return False

    def on_master_mute(self, *_):
        nid = self._current_sink_id()
        toggle_node_mute(nid)
        pct, muted = get_node_volume(nid)
        self._sync_master_volume(self.master_volume if self.vol_timer else pct, muted)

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
        if not self.loading:
            self.select_output(dd.get_selected())

    def select_output(self, idx):
        if 0 <= idx < len(self.sinks):
            new_sink = self.sinks[idx][0]
            if new_sink != self.target_sink:
                if self.vol_timer:
                    GLib.source_remove(self.vol_timer)
                    self.vol_timer = None
                self.target_sink = new_sink
                self.orig_sink = new_sink
                self._sync_master_volume(*get_node_volume(self.sinks[idx][2]))
                self._sync_device_selectors()
                self.start_engine()
                if not self.system_wide:
                    self.restore_default_sink()
                if self.sidetone_switch.get_active():
                    self.start_sidetone()

    def on_input_changed(self, dd, _):
        if not self.loading:
            self.select_input(dd.get_selected())

    def select_input(self, idx):
        if 0 <= idx < len(self.sources):
            name, _, nid = self.sources[idx]
            if name != self.target_source:
                self.target_source = name
                self.orig_source = name
                self._sync_device_selectors()
                if self.mic_dsp_switch.get_active():
                    self.start_mic_engine()
                else:
                    sh("wpctl", "set-default", str(nid))
                    if self.sidetone_switch.get_active():
                        self.start_sidetone()

    # ---------- Système de Thèmes & Studio de création ----------
    def apply_theme(self, theme_or_name, save=True):
        if isinstance(theme_or_name, str):
            t = self.themes.get(theme_or_name) or theme_mod.BUILTIN_THEMES["Ubuntu Dark (Défaut)"]
            self.theme_name = theme_or_name if theme_or_name in self.themes else "Ubuntu Dark (Défaut)"
        else:
            t = theme_or_name
        scheme = Adw.ColorScheme.FORCE_LIGHT if t.get("mode") == "light" else Adw.ColorScheme.FORCE_DARK
        Adw.StyleManager.get_default().set_color_scheme(scheme)
        css = theme_mod.build_theme_css(t)
        if self.css_provider is None:
            self.css_provider = Gtk.CssProvider()
            Gtk.StyleContext.add_provider_for_display(
                Gdk.Display.get_default(), self.css_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )
        self.css_provider.load_from_data(css.encode("utf-8"))
        if hasattr(self, "spectrum"):
            self.spectrum.set_theme(t)
            is_sumi = (t.get("style") == "sumi_e")
            is_s76 = (t.get("style") == "studio76")
            is_comic = (t.get("style") == "pop_comic")
            is_neb = (t.get("style") == "nebula")
            is_steam = (t.get("style") == "steampunk")
            is_win = (t.get("style") == "crt_retro" and self.theme_name == "Winamp CRT Retro")
            self.spectrum.set_size_request(-1, 355 if is_sumi else (175 if is_steam else 136))
            self.spectrum.set_vexpand(is_sumi)
            if hasattr(self, "steam_vent"):
                self.steam_vent.set_visible(is_steam)
            if hasattr(self, "s76_view") and hasattr(self, "comic_view") and hasattr(self, "neb_view") and hasattr(self, "win_view") and hasattr(self, "std_eq_page"):
                self.s76_view.set_visible(is_s76)
                self.comic_view.set_visible(is_comic)
                self.neb_view.set_visible(is_neb)
                self.win_view.set_visible(is_win)
                self.std_eq_page.set_visible(not is_s76 and not is_comic and not is_neb and not is_win)
                if is_s76:
                    self.s76_spectrum.set_theme(t)
                    self._sync_studio76_ui()
                elif is_comic:
                    self.comic_spectrum.set_theme(t)
                    self._sync_comic_ui()
                elif is_neb:
                    self.neb_spectrum.set_theme(t)
                    self._sync_nebula_ui()
                elif is_win:
                    self.win_spectrum.set_theme(t)
                    self._sync_winamp_ui()
            if hasattr(self, "eq_area"):
                self.eq_area.set_visible(not is_sumi)
            if hasattr(self, "sumi_badge"):
                self.sumi_badge.set_visible(is_sumi)
            if hasattr(self, "logo_widget"):
                self.logo_widget.set_visible(not is_sumi)
            if hasattr(self, "bal_row"):
                self.bal_row.set_visible(not is_sumi)
        if save:
            self.schedule_save()

    def open_theme_studio(self, *_):
        self.themes = theme_mod.load_all_themes()
        twin = Adw.Window(transient_for=self.win, modal=False, title="Studio de Thèmes — Better Call Sound")
        twin.set_default_size(780, 620)
        root_b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        twin.set_content(root_b)

        hb = Adw.HeaderBar()
        hb.set_title_widget(Gtk.Label(label="Studio de Thèmes"))
        root_b.append(hb)

        split = Gtk.Box(spacing=14, margin_top=14, margin_bottom=14, margin_start=14, margin_end=14, vexpand=True)
        root_b.append(split)

        # Colonne gauche : liste cliquable de tous les thèmes (aperçu instantané)
        left_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        left_col.set_size_request(250, -1)
        lt = Gtk.Label(label="Thèmes disponibles (clic = aperçu)", xalign=0)
        lt.add_css_class("dim-text")
        left_col.append(lt)

        lsc = Gtk.ScrolledWindow(vexpand=True)
        listbox = Gtk.ListBox()
        listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        lsc.set_child(listbox)
        left_col.append(lsc)

        io_btns = Gtk.Box(spacing=6)
        imp_b = Gtk.Button(label="Importer")
        imp_b.add_css_class("za-btn")
        exp_b = Gtk.Button(label="Exporter")
        exp_b.add_css_class("za-btn")
        io_btns.append(imp_b)
        io_btns.append(exp_b)
        left_col.append(io_btns)
        split.append(left_col)

        # Colonne droite : Éditeur / Créateur de thème en temps réel
        right_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, hexpand=True)
        right_col.add_css_class("io-panel")
        rt = Gtk.Label(label="Créer ou personnaliser un thème", xalign=0)
        rt.add_css_class("eq-title")
        right_col.append(rt)

        name_row = Gtk.Box(spacing=8)
        name_row.append(Gtk.Label(label="Nom", width_chars=10, xalign=0))
        name_entry = Gtk.Entry(text=self.theme_name, hexpand=True)
        name_row.append(name_entry)
        right_col.append(name_row)

        mode_row = Gtk.Box(spacing=8)
        mode_row.append(Gtk.Label(label="Mode", width_chars=10, xalign=0))
        mode_dd = Gtk.DropDown.new_from_strings(["Sombre (Dark)", "Clair (Light)"])
        mode_row.append(mode_dd)
        right_col.append(mode_row)

        style_keys = list(theme_mod.STYLE_NAMES.keys())
        style_row = Gtk.Box(spacing=8)
        style_row.append(Gtk.Label(label="Style", width_chars=10, xalign=0))
        style_dd = Gtk.DropDown.new_from_strings([theme_mod.STYLE_NAMES[k] for k in style_keys])
        style_dd.set_hexpand(True)
        style_row.append(style_dd)
        right_col.append(style_row)

        # 6 ColorDialogButtons
        color_fields = [
            ("bg", "Fond principal"),
            ("panel_bg", "Panneaux / cartes"),
            ("header_bg", "Barre de titre"),
            ("accent", "Accent 1 (sliders)"),
            ("accent2", "Accent 2 (dégradé)"),
            ("spec_bg", "Fond du spectre"),
        ]
        color_btns = {}
        color_grid = Gtk.Grid(column_spacing=12, row_spacing=8, margin_top=4)
        cdlg = Gtk.ColorDialog()
        for idx, (key, label) in enumerate(color_fields):
            r_i, c_i = divmod(idx, 2)
            cell = Gtk.Box(spacing=8, hexpand=True)
            lbl = Gtk.Label(label=label, xalign=0, hexpand=True)
            lbl.add_css_class("dim-text")
            cbtn = Gtk.ColorDialogButton(dialog=cdlg)
            color_btns[key] = cbtn
            cell.append(lbl)
            cell.append(cbtn)
            color_grid.attach(cell, c_i, r_i, 1, 1)
        right_col.append(color_grid)

        # Arrondi & épaisseur bordure
        rad_row = Gtk.Box(spacing=8)
        rad_row.append(Gtk.Label(label="Arrondi", width_chars=10, xalign=0))
        rad_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 16, 1)
        rad_scale.set_hexpand(True)
        rad_scale.set_draw_value(True)
        rad_row.append(rad_scale)
        right_col.append(rad_row)

        bw_row = Gtk.Box(spacing=8)
        bw_row.append(Gtk.Label(label="Bordures", width_chars=10, xalign=0))
        bw_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 1, 3, 1)
        bw_scale.set_hexpand(True)
        bw_scale.set_draw_value(True)
        bw_row.append(bw_scale)
        right_col.append(bw_row)

        right_col.append(Gtk.Box(vexpand=True))

        hint = Gtk.Label(
            label=f"Astuce : les thèmes créés sont enregistrés en JSON dans {theme_mod.USER_THEMES_DIR}",
            xalign=0, wrap=True,
        )
        hint.add_css_class("db-label")
        right_col.append(hint)

        act_row = Gtk.Box(spacing=8)
        save_t_btn = Gtk.Button(label="Enregistrer ce thème")
        save_t_btn.add_css_class("za-btn")
        save_t_btn.add_css_class("applied")
        del_t_btn = Gtk.Button(label="Supprimer")
        del_t_btn.add_css_class("za-btn")
        act_row.append(save_t_btn)
        act_row.append(del_t_btn)
        right_col.append(act_row)
        split.append(right_col)

        editor_busy = [False]
        draft = [dict(self.themes.get(self.theme_name, theme_mod.BUILTIN_THEMES["Ubuntu Dark (Défaut)"]))]

        def rgba_to_hex(rgba):
            return "#{:02x}{:02x}{:02x}".format(
                int(round(rgba.red * 255)),
                int(round(rgba.green * 255)),
                int(round(rgba.blue * 255)),
            )

        def set_btn_hex(btn, hx):
            c = Gdk.RGBA()
            c.parse(hx)
            btn.set_rgba(c)

        def load_into_editor(name, tdict):
            editor_busy[0] = True
            draft[0] = dict(tdict)
            name_entry.set_text(name)
            mode_dd.set_selected(1 if tdict.get("mode") == "light" else 0)
            st_key = tdict.get("style", "modern")
            style_dd.set_selected(style_keys.index(st_key) if st_key in style_keys else 0)
            for k, b in color_btns.items():
                set_btn_hex(b, tdict.get(k, "#252525"))
            rad_scale.set_value(tdict.get("radius", 8))
            bw_scale.set_value(tdict.get("border_width", 1))
            del_t_btn.set_sensitive(name not in theme_mod.BUILTIN_THEMES)
            editor_busy[0] = False

        def build_draft_from_editor():
            t = dict(draft[0])
            is_light = (mode_dd.get_selected() == 1)
            t["mode"] = "light" if is_light else "dark"
            t["style"] = style_keys[style_dd.get_selected()]
            for k, b in color_btns.items():
                t[k] = rgba_to_hex(b.get_rgba())
            t["bar_bg"] = t["panel_bg"]
            t["spec_bg2"] = t["spec_bg"]
            t["text"] = "#1c1c1c" if is_light else "#f0f0f0"
            t["text_dim"] = "#555555" if is_light else "#a4a4a4"
            t["border"] = "#c8c8c8" if is_light else "#383838"
            t["btn_bg"] = "#e8e8e8" if is_light else "#343434"
            t["btn_hover"] = "#dadada" if is_light else "#444444"
            t["trough"] = "#c5c5c5" if is_light else "#464646"
            t["spec_stops"] = [t["accent"], t["accent2"]]
            t["radius"] = int(rad_scale.get_value())
            t["border_width"] = int(bw_scale.get_value())
            return t

        def on_editor_change(*_):
            if editor_busy[0]:
                return
            t = build_draft_from_editor()
            draft[0] = t
            self.apply_theme(t, save=False)

        mode_dd.connect("notify::selected", on_editor_change)
        style_dd.connect("notify::selected", on_editor_change)
        rad_scale.connect("value-changed", on_editor_change)
        bw_scale.connect("value-changed", on_editor_change)
        for b in color_btns.values():
            b.connect("notify::rgba", on_editor_change)

        def rebuild_list(select_name=None):
            self.themes = theme_mod.load_all_themes()
            ch = listbox.get_first_child()
            while ch:
                nx = ch.get_next_sibling()
                listbox.remove(ch)
                ch = nx
            target_row = None
            for tname, tdata in self.themes.items():
                row = Gtk.ListBoxRow()
                row._theme_name = tname
                rbox = Gtk.Box(spacing=8, margin_top=6, margin_bottom=6, margin_start=8, margin_end=8)
                dot = Gtk.Label(label="●")
                dot.set_markup(f'<span foreground="{tdata["accent"]}">●</span>')
                rbox.append(dot)
                lbl = Gtk.Label(label=tname, xalign=0, hexpand=True)
                rbox.append(lbl)
                tag = Gtk.Label(label="Clair" if tdata.get("mode") == "light" else "Sombre")
                tag.add_css_class("db-label")
                rbox.append(tag)
                row.set_child(rbox)
                listbox.append(row)
                if tname == (select_name or self.theme_name):
                    target_row = row
            if target_row:
                listbox.select_row(target_row)

        def on_row_selected(_lb, row):
            if not row:
                return
            tname = row._theme_name
            if tname in self.themes:
                self.apply_theme(tname, save=True)
                load_into_editor(tname, self.themes[tname])

        listbox.connect("row-selected", on_row_selected)

        def on_save_theme(*_):
            nm = name_entry.get_text().strip() or "Mon Thème"
            t = build_draft_from_editor()
            theme_mod.save_user_theme(nm, t)
            self.themes = theme_mod.load_all_themes()
            self.apply_theme(nm, save=True)
            rebuild_list(nm)
            save_t_btn.set_label("Enregistré ✓")
            GLib.timeout_add(1200, lambda: (save_t_btn.set_label("Enregistrer ce thème"), False)[1])

        def on_del_theme(*_):
            nm = name_entry.get_text().strip()
            if nm not in theme_mod.BUILTIN_THEMES and theme_mod.delete_user_theme(nm):
                self.themes = theme_mod.load_all_themes()
                self.apply_theme("Ubuntu Dark (Défaut)", save=True)
                rebuild_list("Ubuntu Dark (Défaut)")

        def on_exp_theme(*_):
            dlg = Gtk.FileDialog(title="Exporter le thème (.json)")
            dlg.set_initial_name(f"{theme_mod.slugify(name_entry.get_text())}.json")

            def done(d, res):
                try:
                    f = d.save_finish(res)
                    if f:
                        payload = dict(draft[0])
                        payload["name"] = name_entry.get_text().strip() or "Mon Thème"
                        with open(f.get_path(), "w", encoding="utf-8") as out:
                            json.dump(payload, out, indent=2, ensure_ascii=False)
                except Exception:
                    pass

            dlg.save(twin, None, done)

        def on_imp_theme(*_):
            dlg = Gtk.FileDialog(title="Importer un thème (.json)")

            def done(d, res):
                try:
                    f = d.open_finish(res)
                    if f:
                        with open(f.get_path(), encoding="utf-8") as inp:
                            loaded = json.load(inp)
                        if isinstance(loaded, dict) and "bg" in loaded and "accent" in loaded:
                            nm = loaded.get("name") or os.path.splitext(os.path.basename(f.get_path()))[0]
                            theme_mod.save_user_theme(nm, loaded)
                            self.themes = theme_mod.load_all_themes()
                            self.apply_theme(nm, save=True)
                            rebuild_list(nm)
                except Exception:
                    pass

            dlg.open(twin, None, done)

        save_t_btn.connect("clicked", on_save_theme)
        del_t_btn.connect("clicked", on_del_theme)
        exp_b.connect("clicked", on_exp_theme)
        imp_b.connect("clicked", on_imp_theme)

        rebuild_list(self.theme_name)
        load_into_editor(self.theme_name, self.themes.get(self.theme_name, theme_mod.BUILTIN_THEMES["Ubuntu Dark (Défaut)"]))
        twin.present()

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

    def _make_fixed_dropdown(self, strings, width_px=245, max_chars=26):
        dd = Gtk.DropDown.new_from_strings(strings)
        dd.set_size_request(width_px, -1)
        dd.set_hexpand(False)

        btn_factory = Gtk.SignalListItemFactory()
        def _setup_btn(_f, item):
            lbl = Gtk.Label(xalign=0, single_line_mode=True, ellipsize=Pango.EllipsizeMode.END,
                            max_width_chars=max_chars, width_chars=max_chars)
            item.set_child(lbl)
        def _bind_btn(_f, item):
            obj = item.get_item()
            text = obj.get_string() if obj else ""
            item.get_child().set_text(text)
            item.get_child().set_tooltip_text(text)
        btn_factory.connect("setup", _setup_btn)
        btn_factory.connect("bind", _bind_btn)
        dd.set_factory(btn_factory)

        list_factory = Gtk.SignalListItemFactory()
        def _setup_list(_f, item):
            lbl = Gtk.Label(xalign=0)
            item.set_child(lbl)
        def _bind_list(_f, item):
            obj = item.get_item()
            item.get_child().set_text(obj.get_string() if obj else "")
        list_factory.connect("setup", _setup_list)
        list_factory.connect("bind", _bind_list)
        dd.set_list_factory(list_factory)
        return dd

    # ---------- Contrôle fenêtre / Tray ----------
    def show_volume_slider(self, activation_token=None):
        if self.volume_window is None:
            win = Gtk.Window(application=self, title="Volume de sortie", default_width=360,
                             resizable=False, hide_on_close=True)
            header = Gtk.Box(spacing=10, margin_top=8, margin_start=16, margin_end=8)
            title = Gtk.Label(label="Volume de sortie", xalign=0, hexpand=True)
            title.add_css_class("heading")
            header.append(title)
            value = Gtk.Label(width_chars=6, xalign=1)
            value.add_css_class("heading")
            self.master_val.bind_property("label", value, "label", GObject.BindingFlags.SYNC_CREATE)
            header.append(value)
            close = Gtk.Button(icon_name="window-close-symbolic", tooltip_text="Fermer")
            close.add_css_class("flat")
            close.connect("clicked", lambda *_: win.close())
            header.append(close)
            win.set_titlebar(Gtk.WindowHandle(child=header))

            row = Gtk.Box(spacing=8, margin_top=8, margin_bottom=14, margin_start=16, margin_end=16)
            mute = Gtk.Button(tooltip_text="Couper ou rétablir le son", valign=Gtk.Align.CENTER)
            mute.add_css_class("flat")
            self.master_mute_btn.bind_property("icon-name", mute, "icon-name", GObject.BindingFlags.SYNC_CREATE)
            mute.connect("clicked", self.on_master_mute)
            row.append(mute)
            # Les deux curseurs partagent le même ajustement GTK.
            self.volume_slider = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL,
                                           adjustment=self.master_scale.get_adjustment(),
                                           hexpand=True, draw_value=False, round_digits=0)
            self.volume_slider.update_property([Gtk.AccessibleProperty.LABEL], ["Volume de sortie"])
            for level in (0, 100, 150):
                self.volume_slider.add_mark(level, Gtk.PositionType.BOTTOM, f"{level} %")
            row.append(self.volume_slider)
            win.set_child(row)

            def on_active_changed(window, _):
                if not window.is_active():
                    window.set_visible(False)

            keys = Gtk.EventControllerKey()
            keys.connect("key-pressed", lambda _, key, *_args: self._close_on_escape(win, key))
            win.add_controller(keys)
            win.connect("notify::is-active", on_active_changed)
            self.volume_window = win
        if activation_token:
            self.volume_window.set_startup_id(activation_token)
        self.volume_window.present()
        self.volume_slider.grab_focus()

    @staticmethod
    def _close_on_escape(win, key):
        if key == Gdk.KEY_Escape:
            win.close()
            return True
        return False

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

    def _sync_studio76_ui(self):
        if not hasattr(self, "s76_scales") or self.loading:
            return
        self.loading = True
        for sc, vl, src_sc in zip(self.s76_scales, self.s76_val_labels, self.scales):
            v = src_sc.get_value()
            sc.set_value(v)
            vl.set_text(f"{v:+.0f} dB" if abs(v) >= 0.5 else "0 dB")
        pre = self.pre_scale.get_value()
        lim = int(round(self.lim_scale.get_value()))
        self.s76_pre_knob.set_value(pre)
        self.s76_pre_val.set_text(f"{pre:+.1f} dB".replace(".", ","))
        self.s76_lim_knob.set_value(lim)
        self.s76_lim_val.set_text(f"{lim} %")
        self.s76_bass_sw.set_active(self.bass_switch.get_active())
        self.s76_wide_sw.set_active(self.wide_switch.get_active())
        self.s76_lim_sw.set_active(self.lim_switch.get_active())
        if self.eq_switch.get_active():
            self.s76_led.remove_css_class("s76-led-off")
            self.s76_led.add_css_class("s76-led-on")
        else:
            self.s76_led.remove_css_class("s76-led-on")
            self.s76_led.add_css_class("s76-led-off")
        self.s76_preset_dd.set_selected(self.preset_dd.get_selected())
        self.s76_out_dd.set_selected(self.out_dd.get_selected())
        self.s76_in_dd.set_selected(self.in_dd.get_selected())
        self.s76_spectrum.queue_draw()
        self.loading = False

    def _build_studio76_view(self, data, sink_labels, src_labels, mvol, mmuted, micv, micm):
        view = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        # ---- Barre supérieure Studio 76 : [Power] [LED] | PROFIL [DropDown] [💾] [+] ... STUDIO 76 /// ----
        tb = Gtk.Box(spacing=10)
        tb.add_css_class("topbar")

        pwr_btn = Gtk.Button(icon_name="system-shutdown-symbolic")
        pwr_btn.add_css_class("s76-power")
        pwr_btn.set_tooltip_text("Activer / désactiver l'égaliseur")
        pwr_btn.connect("clicked", lambda _: self.eq_switch.set_active(not self.eq_switch.get_active()))
        tb.append(pwr_btn)

        self.s76_led = Gtk.Box(valign=Gtk.Align.CENTER)
        self.s76_led.add_css_class("s76-led-on" if data.get("enabled", True) else "s76-led-off")
        tb.append(self.s76_led)

        sep0 = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
        sep0.add_css_class("s76-sep")
        tb.append(sep0)

        plbl = Gtk.Label(label="PROFIL")
        plbl.add_css_class("s76-label")
        tb.append(plbl)

        self.s76_preset_dd = self._make_fixed_dropdown(list(self.presets.keys()), width_px=210, max_chars=22)
        self.s76_preset_dd.set_selected(self.preset_dd.get_selected())
        self.s76_preset_dd.connect("notify::selected", lambda d, _: (
            self.preset_dd.set_selected(d.get_selected()) if not self.loading else None
        ))
        tb.append(self.s76_preset_dd)

        save_ic = Gtk.Button(icon_name="document-save-symbolic")
        save_ic.add_css_class("za-btn")
        save_ic.set_tooltip_text("Enregistrer le préréglage")
        save_ic.connect("clicked", self.on_save_preset)
        tb.append(save_ic)

        add_ic = Gtk.Button(icon_name="list-add-symbolic")
        add_ic.add_css_class("za-btn")
        add_ic.set_tooltip_text("Nouveau préréglage")
        add_ic.connect("clicked", self.on_add_preset)
        tb.append(add_ic)

        tb.append(Gtk.Box(hexpand=True))
        tb.append(Studio76Badge())
        view.append(tb)

        # ---- Zone centrale en 2 colonnes (Gauche 64% : Oscilloscope + 10 faders | Droite 36% : VU + Knobs + I/O) ----
        main_cols = Gtk.Box(spacing=14, margin_top=12, margin_bottom=10, margin_start=16, margin_end=16, vexpand=True)
        view.append(main_cols)

        # === COLONNE GAUCHE ===
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, hexpand=True, vexpand=True)
        self.s76_spectrum = SpectrumWidget(
            get_gains_cb=lambda: [s.get_value() for s in self.scales],
            get_preamp_cb=lambda: self.pre_scale.get_value(),
            get_spec_cb=lambda: self.dsp.read_telemetry()[3],
            on_band_drag_cb=self.on_curve_drag,
        )
        self.s76_spectrum.set_size_request(-1, 155)
        self.s76_spectrum.set_theme(theme_mod.BUILTIN_THEMES["Studio 76"], redraw=False)
        left.append(self.s76_spectrum)

        # 10 faders verticaux ivoire avec valeurs -7 dB .. -3 dB en bas
        fader_row = Gtk.Box(spacing=4, vexpand=True)
        db_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=22, margin_bottom=22)
        for txt in ("+12 dB", "+9 dB", "+6 dB", "+3 dB", "0 dB", "-3 dB", "-6 dB", "-9 dB", "-12 dB"):
            l = Gtk.Label(label=txt, xalign=1, vexpand=True)
            l.add_css_class("db-label")
            db_col.append(l)
        fader_row.append(db_col)

        self.s76_scales = []
        self.s76_val_labels = []
        fgrid = Gtk.Box(spacing=2, homogeneous=True, hexpand=True, vexpand=True)
        for idx, (freq_txt, g) in enumerate(zip(BAND_LABELS, data["gains"])):
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            fl = Gtk.Label(label=freq_txt)
            fl.add_css_class("freq-label")
            col.append(fl)

            s = Gtk.Scale.new_with_range(Gtk.Orientation.VERTICAL, -12.0, 12.0, 0.5)
            s.set_inverted(True)
            s.set_vexpand(True)
            s.set_size_request(-1, 215)
            s.set_draw_value(False)
            s.set_value(g)
            for mk in (-12, -9, -6, -3, 0, 3, 6, 9, 12):
                s.add_mark(mk, Gtk.PositionType.LEFT, None)
                s.add_mark(mk, Gtk.PositionType.RIGHT, None)

            def _on_s76_band(sc, i=idx):
                if not self.loading:
                    self.scales[i].set_value(sc.get_value())

            s.connect("value-changed", _on_s76_band)
            self.s76_scales.append(s)
            col.append(s)

            vl = Gtk.Label(label=f"{g:+.0f} dB" if abs(g) >= 0.5 else "0 dB")
            vl.add_css_class("db-label")
            self.s76_val_labels.append(vl)
            col.append(vl)
            fgrid.append(col)

        fader_row.append(fgrid)
        left.append(fader_row)
        main_cols.append(left)

        vsep = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
        vsep.add_css_class("s76-sep")
        main_cols.append(vsep)

        # === COLONNE DROITE ===
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        right.set_size_request(280, -1)

        # 1) Double VU-mètre analogique G / D
        self.s76_vu = AnalogVUMeter()
        right.append(self.s76_vu)

        hsep1 = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        hsep1.add_css_class("s76-sep")
        right.append(hsep1)

        # 2) Volume Principal (Gros potentiomètre rotatif alu brossé + afficheur LCD vert-canard)
        vol_box = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER)
        vlbl = Gtk.Label(label="VOLUME\nPRINCIPAL", justify=Gtk.Justification.LEFT, valign=Gtk.Align.CENTER)
        vlbl.add_css_class("s76-label")
        vol_box.append(vlbl)

        def _on_s76_vol(val):
            if not self.loading:
                self.master_scale.set_value(round(val))
                self.s76_vol_lcd.set_text(f"{int(round(val))} %")

        self.s76_vol_knob = RotaryKnob(0, 150, mvol, size=94, ring_ticks=True, on_change=_on_s76_vol)
        vol_box.append(self.s76_vol_knob)

        self.s76_vol_lcd = Gtk.Label(label=f"{mvol} %", valign=Gtk.Align.CENTER, width_chars=5)
        self.s76_vol_lcd.add_css_class("s76-lcd")
        vol_box.append(self.s76_vol_lcd)
        right.append(vol_box)

        # 3) Sortie & Micro
        out_r = Gtk.Box(spacing=8)
        self.s76_out_mute = Gtk.Button(icon_name="audio-volume-high-symbolic")
        self.s76_out_mute.add_css_class("mute-btn")
        self._update_mute_btn(self.s76_out_mute, mmuted, "audio-volume-high-symbolic", "audio-volume-muted-symbolic")
        self.s76_out_mute.connect("clicked", self.on_master_mute)
        out_r.append(self.s76_out_mute)
        ol = Gtk.Label(label="SORTIE", width_chars=6, xalign=0)
        ol.add_css_class("s76-label")
        out_r.append(ol)
        self.s76_out_dd = self._make_fixed_dropdown(sink_labels, width_px=165, max_chars=17)
        self.s76_out_dd.set_selected(self.out_dd.get_selected())
        self.s76_out_dd.connect("notify::selected", lambda d, _: (
            self.out_dd.set_selected(d.get_selected()) if not self.loading else None
        ))
        out_r.append(self.s76_out_dd)
        right.append(out_r)

        mic_r = Gtk.Box(spacing=8)
        self.s76_mic_mute = Gtk.Button(icon_name="audio-input-microphone-symbolic")
        self.s76_mic_mute.add_css_class("mute-btn")
        self._update_mute_btn(self.s76_mic_mute, micm, "audio-input-microphone-symbolic", "microphone-sensitivity-muted-symbolic")
        self.s76_mic_mute.connect("clicked", self.on_mic_mute)
        mic_r.append(self.s76_mic_mute)
        ml = Gtk.Label(label="MICRO", width_chars=6, xalign=0)
        ml.add_css_class("s76-label")
        mic_r.append(ml)
        self.s76_in_dd = self._make_fixed_dropdown(src_labels, width_px=165, max_chars=17)
        self.s76_in_dd.set_selected(self.in_dd.get_selected())
        self.s76_in_dd.connect("notify::selected", lambda d, _: (
            self.in_dd.set_selected(d.get_selected()) if not self.loading else None
        ))
        mic_r.append(self.s76_in_dd)
        right.append(mic_r)

        mic_vol_r = Gtk.Box(spacing=8)
        self.s76_mic_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 150, 1)
        self.s76_mic_scale.add_css_class("s76-mic")
        self.s76_mic_scale.set_hexpand(True)
        self.s76_mic_scale.set_draw_value(False)
        self.s76_mic_scale.set_value(micv)
        self.s76_mic_scale.connect("value-changed", lambda sc: (
            self.mic_scale.set_value(sc.get_value()) if not self.loading else None
        ))
        mic_vol_r.append(self.s76_mic_scale)
        self.s76_mic_val = Gtk.Label(label=f"{micv} %", width_chars=5, xalign=1)
        self.s76_mic_val.add_css_class("s76-val")
        mic_vol_r.append(self.s76_mic_val)
        right.append(mic_vol_r)

        hsep2 = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        hsep2.add_css_class("s76-sep")
        right.append(hsep2)

        # 4) Deux petits potentiomètres rotatifs : PRÉAMPLI & ANTI-EXPLOSIONS
        knobs_row = Gtk.Box(spacing=10, homogeneous=True, vexpand=True, valign=Gtk.Align.CENTER)

        pre_b = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        pre_t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
        ptl = Gtk.Label(label="PRÉAMPLI", xalign=0)
        ptl.add_css_class("s76-label")
        self.s76_pre_val = Gtk.Label(label=f"{data['pre']:+.1f} dB".replace(".", ","), xalign=0)
        self.s76_pre_val.add_css_class("s76-val")
        pre_t.append(ptl)
        pre_t.append(self.s76_pre_val)
        self.s76_pre_knob = RotaryKnob(-12.0, 12.0, data["pre"], size=62, ring_ticks=False, on_change=lambda v: (
            self.pre_scale.set_value(round(v * 2) / 2.0) if not self.loading else None
        ))
        pre_b.append(pre_t)
        pre_b.append(self.s76_pre_knob)
        knobs_row.append(pre_b)

        lim_b = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        lim_t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
        ltl = Gtk.Label(label="ANTI-\nEXPLOSIONS", xalign=0)
        ltl.add_css_class("s76-label")
        self.s76_lim_val = Gtk.Label(label=f"{data.get('lim_str', 72)} %", xalign=0)
        self.s76_lim_val.add_css_class("s76-val")
        lim_t.append(ltl)
        lim_t.append(self.s76_lim_val)
        self.s76_lim_knob = RotaryKnob(0.0, 100.0, data.get("lim_str", 72), size=62, ring_ticks=False, on_change=lambda v: (
            self.lim_scale.set_value(round(v)) if not self.loading else None
        ))
        lim_b.append(lim_t)
        lim_b.append(self.s76_lim_knob)
        knobs_row.append(lim_b)
        right.append(knobs_row)

        main_cols.append(right)

        # ---- Barre inférieure Studio 76 : [↺ RÉINITIALISER] | GRAVES | LARGEUR STÉRÉO | LIMITEUR | [✓ APPLIQUER AU SYSTÈME] ----
        bb = Gtk.Box(spacing=12)
        bb.add_css_class("bottombar")

        rst = Gtk.Button(label="↺  RÉINITIALISER")
        rst.add_css_class("za-btn")
        rst.connect("clicked", self.on_reset)
        bb.append(rst)

        def _s76_toggle(title, target_sw):
            sp = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
            sp.add_css_class("s76-sep")
            bb.append(sp)
            l = Gtk.Label(label=title)
            l.add_css_class("s76-label")
            sw = Gtk.Switch(active=target_sw.get_active(), valign=Gtk.Align.CENTER)
            sw.connect("notify::active", lambda s, _: (
                target_sw.set_active(s.get_active()) if not self.loading else None
            ))
            bb.append(l)
            bb.append(sw)
            return sw

        self.s76_bass_sw = _s76_toggle("GRAVES", self.bass_switch)
        self.s76_wide_sw = _s76_toggle("LARGEUR STÉRÉO", self.wide_switch)
        self.s76_lim_sw = _s76_toggle("LIMITEUR", self.lim_switch)

        bb.append(Gtk.Box(hexpand=True))
        app_b = Gtk.Button(label="✓  APPLIQUER AU SYSTÈME")
        app_b.add_css_class("za-btn")
        app_b.add_css_class("applied")
        app_b.connect("clicked", self.on_apply_system_wide)
        bb.append(app_b)
        view.append(bb)

        return view

    def _sync_comic_ui(self):
        if not hasattr(self, "comic_scales") or self.loading:
            return
        self.loading = True
        for sc, vl, src_sc in zip(self.comic_scales, self.comic_val_labels, self.scales):
            v = src_sc.get_value()
            sc.set_value(v)
            if abs(v) < 0.05:
                vl.set_text("0")
            else:
                vl.set_text(f"+{int(round(v))}" if v > 0 else f"−{abs(int(round(v)))}")
        pre = self.pre_scale.get_value()
        lim = int(round(self.lim_scale.get_value()))
        self.comic_pre_scale.set_value(pre)
        self.comic_pre_val.set_text(f"{pre:+.1f} dB".replace(".", ","))
        self.comic_lim_scale.set_value(lim)
        self.comic_lim_val.set_text(f"{lim} %")
        self.comic_bass_sw.set_active(self.bass_switch.get_active())
        self.comic_wide_sw.set_active(self.wide_switch.get_active())
        self.comic_lim_sw.set_active(self.lim_switch.get_active())
        self.comic_preset_dd.set_selected(self.preset_dd.get_selected())
        self.comic_out_dd.set_selected(self.out_dd.get_selected())
        self.comic_in_dd.set_selected(self.in_dd.get_selected())
        self.comic_spectrum.queue_draw()
        self.loading = False

    def _build_comic_view(self, data, sink_labels, src_labels, mvol, mmuted, micv, micm):
        view = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                       margin_top=8, margin_bottom=8, margin_start=8, margin_end=8)

        # ---- Zone principale 2 cases BD ----
        cols = Gtk.Box(spacing=8, vexpand=True)
        view.append(cols)

        # === CASE GAUCHE : PROFIL + SPECTRE BLEU HALFTONE + 10 FADERS JAUNES ===
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, hexpand=True, vexpand=True)
        left.add_css_class("comic-panel")

        # Barre PROFIL interne
        ptop = Gtk.Box(spacing=8, margin_top=8, margin_bottom=4, margin_start=10, margin_end=10)
        pl = Gtk.Label(label="PROFIL")
        pl.add_css_class("comic-title")
        ptop.append(pl)

        self.comic_preset_dd = self._make_fixed_dropdown(list(self.presets.keys()), width_px=200, max_chars=20)
        self.comic_preset_dd.set_selected(self.preset_dd.get_selected())
        self.comic_preset_dd.connect("notify::selected", lambda d, _: (
            self.preset_dd.set_selected(d.get_selected()) if not self.loading else None
        ))
        ptop.append(self.comic_preset_dd)

        add_b = Gtk.Button(icon_name="list-add-symbolic")
        add_b.add_css_class("za-btn")
        add_b.set_tooltip_text("Ajouter un préréglage")
        add_b.connect("clicked", self.on_add_preset)
        ptop.append(add_b)

        save_b = Gtk.Button(icon_name="document-save-symbolic")
        save_b.add_css_class("za-btn")
        save_b.set_tooltip_text("Enregistrer")
        save_b.connect("clicked", self.on_save_preset)
        ptop.append(save_b)

        ptop.append(Gtk.Box(hexpand=True))
        rst_b = Gtk.Button(label="↺  Réinitialiser")
        rst_b.add_css_class("za-btn")
        rst_b.connect("clicked", self.on_reset)
        ptop.append(rst_b)
        left.append(ptop)

        # Spectre bleu BD avec halftone & courbe jaune
        sp_wrap = Gtk.Box(margin_start=8, margin_end=8)
        self.comic_spectrum = SpectrumWidget(
            get_gains_cb=lambda: [s.get_value() for s in self.scales],
            get_preamp_cb=lambda: self.pre_scale.get_value(),
            get_spec_cb=lambda: self.dsp.read_telemetry()[3],
            on_band_drag_cb=self.on_curve_drag,
        )
        self.comic_spectrum.set_size_request(-1, 155)
        self.comic_spectrum.set_theme(theme_mod.BUILTIN_THEMES["Pop Comic"], redraw=False)
        sp_wrap.append(self.comic_spectrum)
        left.append(sp_wrap)

        # 10 faders verticaux jaunes BD + valeurs en gras
        frow = Gtk.Box(spacing=4, vexpand=True, margin_start=8, margin_end=8, margin_bottom=8)
        db_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=22, margin_bottom=22)
        for txt in ("+12 dB", "+6", "0", "−6", "−12"):
            l = Gtk.Label(label=txt, xalign=1, vexpand=True)
            l.add_css_class("comic-title")
            db_col.append(l)
        frow.append(db_col)

        self.comic_scales = []
        self.comic_val_labels = []
        fgrid = Gtk.Box(spacing=2, homogeneous=True, hexpand=True, vexpand=True)
        for idx, (freq_txt, g) in enumerate(zip(BAND_LABELS, data["gains"])):
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            fl = Gtk.Label(label=freq_txt)
            fl.add_css_class("comic-title")
            col.append(fl)

            s = Gtk.Scale.new_with_range(Gtk.Orientation.VERTICAL, -12.0, 12.0, 0.5)
            s.set_inverted(True)
            s.set_vexpand(True)
            s.set_size_request(-1, 195)
            s.set_draw_value(False)
            s.set_value(g)
            for mk in (-12, -9, -6, -3, 0, 3, 6, 9, 12):
                s.add_mark(mk, Gtk.PositionType.LEFT, None)
                s.add_mark(mk, Gtk.PositionType.RIGHT, None)

            def _on_c_band(sc, i=idx):
                if not self.loading:
                    self.scales[i].set_value(sc.get_value())

            s.connect("value-changed", _on_c_band)
            self.comic_scales.append(s)
            col.append(s)

            vtxt = "0" if abs(g) < 0.05 else (f"+{int(round(g))}" if g > 0 else f"−{abs(int(round(g)))}")
            vl = Gtk.Label(label=vtxt)
            vl.add_css_class("comic-band-val")
            self.comic_val_labels.append(vl)
            col.append(vl)
            fgrid.append(col)

        frow.append(fgrid)
        left.append(frow)
        cols.append(left)

        # === CASE DROITE : CHAT POP! + SORTIE + MICRO + PRÉAMPLI + ANTI-EXPLOSIONS ===
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        right.add_css_class("comic-panel")
        right.set_size_request(275, -1)

        # 1) Vignette BD du chat POP!
        if COMIC_CAT_PATH and os.path.exists(COMIC_CAT_PATH):
            cat_pic = Gtk.Picture.new_for_filename(COMIC_CAT_PATH)
            cat_pic.set_size_request(270, 185)
            cat_pic.set_can_shrink(True)
            cat_pic.set_content_fit(Gtk.ContentFit.COVER)
            right.append(cat_pic)
            s0 = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
            s0.add_css_class("comic-sep")
            right.append(s0)

        # 2) Bloc Sortie
        out_b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                        margin_top=8, margin_bottom=8, margin_start=10, margin_end=10)
        or1 = Gtk.Box(spacing=8)
        self.comic_out_mute = Gtk.Button(icon_name="audio-volume-high-symbolic")
        self.comic_out_mute.add_css_class("mute-btn")
        self._update_mute_btn(self.comic_out_mute, mmuted, "audio-volume-high-symbolic", "audio-volume-muted-symbolic")
        self.comic_out_mute.connect("clicked", self.on_master_mute)
        or1.append(self.comic_out_mute)
        ol = Gtk.Label(label="Sortie", xalign=0, hexpand=True)
        ol.add_css_class("comic-title")
        or1.append(ol)
        self.comic_vol_val = Gtk.Label(width_chars=5, xalign=1, label=f"{mvol} %")
        self.comic_vol_val.add_css_class("comic-val")
        or1.append(self.comic_vol_val)
        out_b.append(or1)

        self.comic_out_dd = self._make_fixed_dropdown(sink_labels, width_px=248, max_chars=24)
        self.comic_out_dd.set_selected(self.out_dd.get_selected())
        self.comic_out_dd.connect("notify::selected", lambda d, _: (
            self.out_dd.set_selected(d.get_selected()) if not self.loading else None
        ))
        out_b.append(self.comic_out_dd)

        self.comic_vol_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 150, 1)
        self.comic_vol_scale.set_draw_value(False)
        self.comic_vol_scale.set_value(mvol)
        self.comic_vol_scale.connect("value-changed", lambda sc: (
            self.master_scale.set_value(sc.get_value()) if not self.loading else None
        ))
        out_b.append(self.comic_vol_scale)
        right.append(out_b)

        s1 = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        s1.add_css_class("comic-sep")
        right.append(s1)

        # 3) Bloc Micro
        mic_b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                        margin_top=8, margin_bottom=8, margin_start=10, margin_end=10)
        mr1 = Gtk.Box(spacing=8)
        self.comic_mic_mute = Gtk.Button(icon_name="audio-input-microphone-symbolic")
        self.comic_mic_mute.add_css_class("mute-btn")
        self._update_mute_btn(self.comic_mic_mute, micm, "audio-input-microphone-symbolic", "microphone-sensitivity-muted-symbolic")
        self.comic_mic_mute.connect("clicked", self.on_mic_mute)
        mr1.append(self.comic_mic_mute)
        ml = Gtk.Label(label="Micro", xalign=0, hexpand=True)
        ml.add_css_class("comic-title")
        mr1.append(ml)
        self.comic_mic_val = Gtk.Label(width_chars=5, xalign=1, label=f"{micv} %")
        self.comic_mic_val.add_css_class("comic-val")
        mr1.append(self.comic_mic_val)
        mic_b.append(mr1)

        self.comic_in_dd = self._make_fixed_dropdown(src_labels, width_px=248, max_chars=24)
        self.comic_in_dd.set_selected(self.in_dd.get_selected())
        self.comic_in_dd.connect("notify::selected", lambda d, _: (
            self.in_dd.set_selected(d.get_selected()) if not self.loading else None
        ))
        mic_b.append(self.comic_in_dd)

        self.comic_mic_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 150, 1)
        self.comic_mic_scale.set_draw_value(False)
        self.comic_mic_scale.set_value(micv)
        self.comic_mic_scale.connect("value-changed", lambda sc: (
            self.mic_scale.set_value(sc.get_value()) if not self.loading else None
        ))
        mic_b.append(self.comic_mic_scale)
        right.append(mic_b)

        s2 = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        s2.add_css_class("comic-sep")
        right.append(s2)

        # 4) Bloc Préampli & Anti-explosions
        pa_b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4,
                       margin_top=8, margin_bottom=8, margin_start=10, margin_end=10, vexpand=True)
        pr_h = Gtk.Box()
        prl = Gtk.Label(label="Préampli", xalign=0, hexpand=True)
        prl.add_css_class("comic-title")
        self.comic_pre_val = Gtk.Label(label=f"{data['pre']:+.1f} dB".replace(".", ","))
        self.comic_pre_val.add_css_class("comic-title")
        pr_h.append(prl)
        pr_h.append(self.comic_pre_val)
        pa_b.append(pr_h)

        self.comic_pre_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, -12.0, 12.0, 0.5)
        self.comic_pre_scale.set_draw_value(False)
        self.comic_pre_scale.set_value(data["pre"])
        self.comic_pre_scale.connect("value-changed", lambda sc: (
            self.pre_scale.set_value(sc.get_value()) if not self.loading else None
        ))
        pa_b.append(self.comic_pre_scale)

        al_h = Gtk.Box(margin_top=4)
        allbl = Gtk.Label(label="Anti-explosions", xalign=0, hexpand=True)
        allbl.add_css_class("comic-title")
        self.comic_lim_val = Gtk.Label(label=f"{data.get('lim_str', 72)} %")
        self.comic_lim_val.add_css_class("comic-title")
        al_h.append(allbl)
        al_h.append(self.comic_lim_val)
        pa_b.append(al_h)

        self.comic_lim_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 2)
        self.comic_lim_scale.set_draw_value(False)
        self.comic_lim_scale.set_value(data.get("lim_str", 72))
        self.comic_lim_scale.connect("value-changed", lambda sc: (
            self.lim_scale.set_value(sc.get_value()) if not self.loading else None
        ))
        pa_b.append(self.comic_lim_scale)
        right.append(pa_b)

        cols.append(right)

        # ---- Case du bas : Graves | Largeur stéréo | Limiteur | [✓ Appliquer au système] ----
        bot = Gtk.Box(spacing=12)
        bot.add_css_class("comic-panel")
        bot_in = Gtk.Box(spacing=12, margin_top=8, margin_bottom=8, margin_start=14, margin_end=14, hexpand=True)
        bot.append(bot_in)

        def _c_toggle(title, target_sw, sep=True):
            if sep:
                sp = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
                sp.add_css_class("comic-sep")
                bot_in.append(sp)
            l = Gtk.Label(label=title)
            l.add_css_class("comic-title")
            sw = Gtk.Switch(active=target_sw.get_active(), valign=Gtk.Align.CENTER)
            sw.connect("notify::active", lambda s, _: (
                target_sw.set_active(s.get_active()) if not self.loading else None
            ))
            bot_in.append(l)
            bot_in.append(sw)
            return sw

        self.comic_bass_sw = _c_toggle("Graves", self.bass_switch, sep=False)
        self.comic_wide_sw = _c_toggle("Largeur stéréo", self.wide_switch)
        self.comic_lim_sw = _c_toggle("Limiteur", self.lim_switch)

        bot_in.append(Gtk.Box(hexpand=True))
        app_b = Gtk.Button(label="✓  Appliquer au système")
        app_b.add_css_class("comic-apply")
        app_b.connect("clicked", self.on_apply_system_wide)
        bot_in.append(app_b)
        view.append(bot)

        return view

    def _sync_nebula_ui(self):
        if not hasattr(self, "neb_spectrum") or self.loading:
            return
        self.loading = True
        self.neb_eq_sw.set_active(self.eq_switch.get_active())
        pre = self.pre_scale.get_value()
        lim = int(round(self.lim_scale.get_value()))
        self.neb_pre_scale.set_value(pre)
        self.neb_pre_val.set_text(f"{pre:+.1f} dB".replace(".", ","))
        self.neb_lim_scale.set_value(lim)
        self.neb_lim_val.set_text(f"{lim} %")
        self.neb_bass_sw.set_active(self.bass_switch.get_active())
        self.neb_wide_sw.set_active(self.wide_switch.get_active())
        self.neb_lim_sw.set_active(self.lim_switch.get_active())
        self.neb_preset_dd.set_selected(self.preset_dd.get_selected())
        self.neb_out_dd.set_selected(self.out_dd.get_selected())
        self.neb_in_dd.set_selected(self.in_dd.get_selected())
        cur_p = self._current_preset_name() or ""
        for p_target, btn in self.neb_prof_btns:
            if p_target == cur_p:
                btn.add_css_class("neb-nav-active")
            else:
                btn.remove_css_class("neb-nav-active")
        self.neb_spectrum.queue_draw()
        self.loading = False

    def _build_nebula_view(self, data, sink_labels, src_labels, mvol, mmuted, micv, micm):
        view = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, vexpand=True)

        # === BARRE LATÉRALE GAUCHE (Sidebar Nébuleuse) ===
        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        side.add_css_class("neb-sidebar")
        side.set_size_request(185, -1)

        # Logo onde + Better Call Sound
        brand = Gtk.Box(spacing=8, margin_bottom=14, margin_start=4)
        wave_ic = Gtk.Label(label="〰")
        wave_ic.set_markup('<span foreground="#c084fc" size="xx-large"><b>〰</b></span>')
        brand_lbl = Gtk.Label(label="Better Call\nSound", xalign=0)
        brand_lbl.set_markup('<b>Better Call\nSound</b>')
        brand.append(wave_ic)
        brand.append(brand_lbl)
        side.append(brand)

        # Navigation (Égaliseur | Mixeur | Micro)
        for label_txt, target_tab, is_act in (
            ("Égaliseur", "eq", True),
            ("Mixeur", "mixer", False),
            ("Micro", "mic", False),
        ):
            nb = Gtk.Button(label=label_txt)
            nb.set_halign(Gtk.Align.FILL)
            nb.add_css_class("neb-nav-btn")
            if is_act:
                nb.add_css_class("neb-nav-active")
            nb.connect("clicked", lambda _b, t=target_tab: self.stack.set_visible_child_name(t))
            side.append(nb)

        sp_s = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL, margin_top=10, margin_bottom=6)
        sp_s.add_css_class("neb-sep")
        side.append(sp_s)

        # Section PROFILS +
        ph = Gtk.Box(margin_start=6, margin_end=4)
        pl = Gtk.Label(label="PROFILS", xalign=0, hexpand=True)
        pl.add_css_class("neb-sec-lbl")
        padd = Gtk.Button(label="+")
        padd.add_css_class("neb-nav-btn")
        padd.set_tooltip_text("Ajouter un préréglage")
        padd.connect("clicked", self.on_add_preset)
        ph.append(pl)
        ph.append(padd)
        side.append(ph)

        self.neb_prof_btns = []
        quick_map = [
            ("Neutre", "Normal (à plat)"),
            ("Dialogues", "Dialogues (Netflix)"),
            ("Musique", "Bass Boost (Custom)"),
            ("Cinéma", "Cinéma équilibré"),
            ("Nuit", "Mode nuit"),
        ]
        for short_name, full_name in quick_map:
            pb = Gtk.Button(label=short_name)
            pb.add_css_class("neb-nav-btn")
            def _pick(_b, fn=full_name):
                names = list(self.presets.keys())
                if fn in names:
                    self.preset_dd.set_selected(names.index(fn))
            pb.connect("clicked", _pick)
            self.neb_prof_btns.append((full_name, pb))
            side.append(pb)

        side.append(Gtk.Box(vexpand=True))
        sp_b = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL, margin_bottom=6)
        sp_b.add_css_class("neb-sep")
        side.append(sp_b)

        th_b = Gtk.Button(label="✦  Nébuleuse")
        th_b.add_css_class("neb-nav-btn")
        th_b.connect("clicked", self.open_theme_studio)
        side.append(th_b)

        st_b = Gtk.Button(label="⚙  Paramètres")
        st_b.add_css_class("neb-nav-btn")
        st_b.connect("clicked", self.open_settings_window)
        side.append(st_b)

        view.append(side)

        # === ZONE PRINCIPALE DROITE ===
        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, hexpand=True, vexpand=True,
                       margin_top=14, margin_bottom=12, margin_start=20, margin_end=20)
        view.append(main)

        # Titre Égaliseur + Switch violet
        head_r = Gtk.Box(spacing=14)
        bt = Gtk.Label(label="Égaliseur", xalign=0)
        bt.add_css_class("neb-big-title")
        head_r.append(bt)
        self.neb_eq_sw = Gtk.Switch(active=data.get("enabled", True), valign=Gtk.Align.CENTER)
        self.neb_eq_sw.connect("notify::active", lambda s, _: (
            self.eq_switch.set_active(s.get_active()) if not self.loading else None
        ))
        head_r.append(self.neb_eq_sw)
        main.append(head_r)

        # Ligne Préréglage + Reset + Enregistrer
        pr_r = Gtk.Box(spacing=8)
        self.neb_preset_dd = self._make_fixed_dropdown(list(self.presets.keys()), width_px=240, max_chars=24)
        self.neb_preset_dd.set_selected(self.preset_dd.get_selected())
        self.neb_preset_dd.connect("notify::selected", lambda d, _: (
            self.preset_dd.set_selected(d.get_selected()) if not self.loading else None
        ))
        pr_r.append(self.neb_preset_dd)
        pr_r.append(Gtk.Box(hexpand=True))

        rst_b = Gtk.Button(icon_name="view-refresh-symbolic")
        rst_b.add_css_class("za-btn")
        rst_b.set_tooltip_text("Réinitialiser à plat")
        rst_b.connect("clicked", self.on_reset)
        pr_r.append(rst_b)

        sav_b = Gtk.Button(label="Enregistrer")
        sav_b.add_css_class("za-btn")
        sav_b.connect("clicked", self.on_save_preset)
        pr_r.append(sav_b)
        main.append(pr_r)

        # Grand graphique ondes Nébuleuse interactif
        self.neb_spectrum = SpectrumWidget(
            get_gains_cb=lambda: [s.get_value() for s in self.scales],
            get_preamp_cb=lambda: self.pre_scale.get_value(),
            get_spec_cb=lambda: self.dsp.read_telemetry()[3],
            on_band_drag_cb=self.on_curve_drag,
        )
        self.neb_spectrum.set_size_request(-1, 275)
        self.neb_spectrum.set_vexpand(True)
        self.neb_spectrum.set_theme(theme_mod.BUILTIN_THEMES["Nébuleuse"], redraw=False)
        main.append(self.neb_spectrum)

        sep1 = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        sep1.add_css_class("neb-sep")
        main.append(sep1)

        # Ligne Sortie | Micro (2 colonnes)
        io_r = Gtk.Box(spacing=16, homogeneous=True)

        # Sortie
        out_c = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        oh = Gtk.Box(spacing=8)
        self.neb_out_mute = Gtk.Button(icon_name="audio-volume-high-symbolic")
        self.neb_out_mute.add_css_class("mute-btn")
        self._update_mute_btn(self.neb_out_mute, mmuted, "audio-volume-high-symbolic", "audio-volume-muted-symbolic")
        self.neb_out_mute.connect("clicked", self.on_master_mute)
        oh.append(self.neb_out_mute)

        ob_t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        ob_t.append(Gtk.Label(label="Sortie", xalign=0))
        self.neb_out_dd = self._make_fixed_dropdown(sink_labels, width_px=155, max_chars=16)
        self.neb_out_dd.set_selected(self.out_dd.get_selected())
        self.neb_out_dd.connect("notify::selected", lambda d, _: (
            self.out_dd.set_selected(d.get_selected()) if not self.loading else None
        ))
        ob_t.append(self.neb_out_dd)
        oh.append(ob_t)

        self.neb_vol_val = Gtk.Label(width_chars=5, xalign=1, label=f"{mvol} %", valign=Gtk.Align.CENTER)
        self.neb_vol_val.add_css_class("neb-val")
        oh.append(self.neb_vol_val)
        out_c.append(oh)

        self.neb_vol_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 150, 1)
        self.neb_vol_scale.set_draw_value(False)
        self.neb_vol_scale.set_value(mvol)
        self.neb_vol_scale.connect("value-changed", lambda sc: (
            self.master_scale.set_value(sc.get_value()) if not self.loading else None
        ))
        out_c.append(self.neb_vol_scale)
        io_r.append(out_c)

        # Micro
        mic_c = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        mh = Gtk.Box(spacing=8)
        self.neb_mic_mute = Gtk.Button(icon_name="audio-input-microphone-symbolic")
        self.neb_mic_mute.add_css_class("mute-btn")
        self._update_mute_btn(self.neb_mic_mute, micm, "audio-input-microphone-symbolic", "microphone-sensitivity-muted-symbolic")
        self.neb_mic_mute.connect("clicked", self.on_mic_mute)
        mh.append(self.neb_mic_mute)

        mb_t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        mb_t.append(Gtk.Label(label="Micro", xalign=0))
        self.neb_in_dd = self._make_fixed_dropdown(src_labels, width_px=155, max_chars=16)
        self.neb_in_dd.set_selected(self.in_dd.get_selected())
        self.neb_in_dd.connect("notify::selected", lambda d, _: (
            self.in_dd.set_selected(d.get_selected()) if not self.loading else None
        ))
        mb_t.append(self.neb_in_dd)
        mh.append(mb_t)

        self.neb_mic_val = Gtk.Label(width_chars=5, xalign=1, label=f"{micv} %", valign=Gtk.Align.CENTER)
        self.neb_mic_val.add_css_class("neb-val")
        mh.append(self.neb_mic_val)
        mic_c.append(mh)

        self.neb_mic_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 150, 1)
        self.neb_mic_scale.set_draw_value(False)
        self.neb_mic_scale.set_value(micv)
        self.neb_mic_scale.connect("value-changed", lambda sc: (
            self.mic_scale.set_value(sc.get_value()) if not self.loading else None
        ))
        mic_c.append(self.neb_mic_scale)
        io_r.append(mic_c)
        main.append(io_r)

        # Ligne Préampli | Anti-explosions
        pa_r = Gtk.Box(spacing=10)
        pa_r.append(Gtk.Label(label="Préampli"))
        self.neb_pre_val = Gtk.Label(label=f"{data['pre']:+.1f} dB".replace(".", ","), width_chars=6)
        self.neb_pre_val.add_css_class("neb-accent-val")
        pa_r.append(self.neb_pre_val)
        self.neb_pre_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, -12.0, 12.0, 0.5)
        self.neb_pre_scale.set_hexpand(True)
        self.neb_pre_scale.set_draw_value(False)
        self.neb_pre_scale.set_value(data["pre"])
        self.neb_pre_scale.connect("value-changed", lambda sc: (
            self.pre_scale.set_value(sc.get_value()) if not self.loading else None
        ))
        pa_r.append(self.neb_pre_scale)

        vsp = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
        vsp.add_css_class("neb-sep")
        pa_r.append(vsp)

        pa_r.append(Gtk.Label(label="Anti-explosions"))
        self.neb_lim_val = Gtk.Label(label=f"{data.get('lim_str', 72)} %", width_chars=5)
        self.neb_lim_val.add_css_class("neb-accent-val")
        pa_r.append(self.neb_lim_val)
        self.neb_lim_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 2)
        self.neb_lim_scale.set_hexpand(True)
        self.neb_lim_scale.set_draw_value(False)
        self.neb_lim_scale.set_value(data.get("lim_str", 72))
        self.neb_lim_scale.connect("value-changed", lambda sc: (
            self.lim_scale.set_value(sc.get_value()) if not self.loading else None
        ))
        pa_r.append(self.neb_lim_scale)
        main.append(pa_r)

        sep2 = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        sep2.add_css_class("neb-sep")
        main.append(sep2)

        # Barre inférieure : Graves | Largeur stéréo | Limiteur | [✓ Appliquer au système]
        bot = Gtk.Box(spacing=12)
        def _n_toggle(title, target_sw, sep=True):
            if sep:
                sp = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
                sp.add_css_class("neb-sep")
                bot.append(sp)
            bot.append(Gtk.Label(label=title))
            sw = Gtk.Switch(active=target_sw.get_active(), valign=Gtk.Align.CENTER)
            sw.connect("notify::active", lambda s, _: (
                target_sw.set_active(s.get_active()) if not self.loading else None
            ))
            bot.append(sw)
            return sw

        self.neb_bass_sw = _n_toggle("Graves", self.bass_switch, sep=False)
        self.neb_wide_sw = _n_toggle("Largeur stéréo", self.wide_switch)
        self.neb_lim_sw = _n_toggle("Limiteur", self.lim_switch)

        bot.append(Gtk.Box(hexpand=True))
        app_b = Gtk.Button(label="✓  Appliquer au système")
        app_b.add_css_class("neb-apply")
        app_b.connect("clicked", self.on_apply_system_wide)
        bot.append(app_b)
        main.append(bot)

        return view

    def _sync_winamp_ui(self):
        if not hasattr(self, "win_scales") or self.loading:
            return
        self.loading = True
        for sc, src_sc in zip(self.win_scales, self.scales):
            sc.set_value(src_sc.get_value())
        pre = self.pre_scale.get_value()
        lim = int(round(self.lim_scale.get_value()))
        self.win_pre_scale.set_value(pre)
        self.win_pre_val.set_text(f"{pre:+.1f} dB")
        self.win_lim_scale.set_value(lim)
        self.win_lim_val.set_text(f"{lim} %")
        self.win_bass_chk.set_active(self.bass_switch.get_active())
        self.win_wide_chk.set_active(self.wide_switch.get_active())
        self.win_lim_chk.set_active(self.lim_switch.get_active())
        self.win_preset_dd.set_selected(self.preset_dd.get_selected())
        self.win_out_dd.set_selected(self.out_dd.get_selected())
        self.win_in_dd.set_selected(self.in_dd.get_selected())
        self.win_spectrum.queue_draw()
        self.loading = False

    def _build_winamp_view(self, data, sink_labels, src_labels, mvol, mmuted, micv, micm):
        view = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0, vexpand=True)

        # ---- Zone principale en 2 colonnes ----
        cols = Gtk.Box(spacing=8, margin_top=8, margin_bottom=6, margin_start=8, margin_end=8, vexpand=True)
        view.append(cols)

        # === COLONNE GAUCHE : RACK MÉTAL BLEU-GRIS + LOGO RÉTRO + 10 FADERS 3D + LEDS VERTES ===
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True, vexpand=True)
        left.add_css_class("win-rack")

        if WINAMP_LOGO_PATH and os.path.exists(WINAMP_LOGO_PATH):
            wlogo = Gtk.Picture.new_for_filename(WINAMP_LOGO_PATH)
            wlogo.set_size_request(360, 100)
            wlogo.set_can_shrink(True)
            wlogo.set_content_fit(Gtk.ContentFit.COVER)
            left.append(wlogo)

        frow = Gtk.Box(spacing=4, vexpand=True, margin_top=6, margin_bottom=8, margin_start=8, margin_end=8)
        db_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=6, margin_bottom=26)
        for txt in ("+12 dB", "+6 dB", "0 dB", "-6 dB", "-12 dB"):
            l = Gtk.Label(label=txt, xalign=1, vexpand=True)
            l.add_css_class("db-label")
            db_col.append(l)
        frow.append(db_col)

        self.win_scales = []
        fgrid = Gtk.Box(spacing=2, homogeneous=True, hexpand=True, vexpand=True)
        for idx, (freq_txt, g) in enumerate(zip(BAND_LABELS, data["gains"])):
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)

            k_top = Gtk.Box(halign=Gtk.Align.CENTER)
            k_top.add_css_class("win-mini-knob")
            col.append(k_top)

            s = Gtk.Scale.new_with_range(Gtk.Orientation.VERTICAL, -12.0, 12.0, 0.5)
            s.set_inverted(True)
            s.set_vexpand(True)
            s.set_size_request(-1, 210)
            s.set_draw_value(False)
            s.set_value(g)
            for mk in (-12, -9, -6, -3, 0, 3, 6, 9, 12):
                s.add_mark(mk, Gtk.PositionType.LEFT, None)
                s.add_mark(mk, Gtk.PositionType.RIGHT, None)

            def _on_w_band(sc, i=idx):
                if not self.loading:
                    self.scales[i].set_value(sc.get_value())

            s.connect("value-changed", _on_w_band)
            self.win_scales.append(s)
            col.append(s)

            led = Gtk.Box(halign=Gtk.Align.CENTER)
            led.add_css_class("win-led")
            col.append(led)

            k_bot = Gtk.Box(halign=Gtk.Align.CENTER)
            k_bot.add_css_class("win-mini-knob")
            col.append(k_bot)

            fl = Gtk.Label(label=freq_txt)
            fl.add_css_class("db-label")
            col.append(fl)
            fgrid.append(col)

        frow.append(fgrid)
        left.append(frow)
        cols.append(left)

        # === COLONNE DROITE : BOÎTIER BEIGE CRT EN HAUT + BOÎTIER BLEU-GRIS I/O EN BAS ===
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, hexpand=True, vexpand=True)

        # 1) Boîtier beige CRT + Presets
        crt_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, vexpand=True)
        crt_box.add_css_class("win-beige")
        crt_in = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                         margin_top=8, margin_bottom=10, margin_start=10, margin_end=10, vexpand=True)
        crt_box.append(crt_in)

        pr = Gtk.Box(spacing=6)
        pr.append(Gtk.Label(label="Presets:"))
        self.win_preset_dd = self._make_fixed_dropdown(list(self.presets.keys()), width_px=195, max_chars=20)
        self.win_preset_dd.set_selected(self.preset_dd.get_selected())
        self.win_preset_dd.connect("notify::selected", lambda d, _: (
            self.preset_dd.set_selected(d.get_selected()) if not self.loading else None
        ))
        pr.append(self.win_preset_dd)
        sav = Gtk.Button(label="Save")
        sav.add_css_class("za-btn")
        sav.connect("clicked", self.on_save_preset)
        pr.append(sav)
        crt_in.append(pr)

        self.win_spectrum = SpectrumWidget(
            get_gains_cb=lambda: [s.get_value() for s in self.scales],
            get_preamp_cb=lambda: self.pre_scale.get_value(),
            get_spec_cb=lambda: self.dsp.read_telemetry()[3],
            on_band_drag_cb=self.on_curve_drag,
        )
        self.win_spectrum.set_size_request(-1, 185)
        self.win_spectrum.set_vexpand(False)
        self.win_spectrum.set_theme(theme_mod.BUILTIN_THEMES["Winamp CRT Retro"], redraw=False)
        crt_in.append(self.win_spectrum)
        right.append(crt_box)

        # 2) Boîtier bleu-gris Sortie / Micro / Preamp / Anti-Explosions
        io_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        io_box.add_css_class("win-io")
        io_in = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                        margin_top=8, margin_bottom=10, margin_start=10, margin_end=10)
        io_box.append(io_in)

        io_in.append(Gtk.Label(label="Sortie", xalign=0))
        orow = Gtk.Box(spacing=6)
        self.win_out_dd = self._make_fixed_dropdown(sink_labels, width_px=175, max_chars=18)
        self.win_out_dd.set_selected(self.out_dd.get_selected())
        self.win_out_dd.connect("notify::selected", lambda d, _: (
            self.out_dd.set_selected(d.get_selected()) if not self.loading else None
        ))
        orow.append(self.win_out_dd)
        self.win_out_mute = Gtk.Button(icon_name="audio-volume-high-symbolic")
        self.win_out_mute.add_css_class("mute-btn")
        self._update_mute_btn(self.win_out_mute, mmuted, "audio-volume-high-symbolic", "audio-volume-muted-symbolic")
        self.win_out_mute.connect("clicked", self.on_master_mute)
        orow.append(self.win_out_mute)
        self.win_vol_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 150, 1)
        self.win_vol_scale.set_hexpand(True)
        self.win_vol_scale.set_draw_value(False)
        self.win_vol_scale.set_value(mvol)
        self.win_vol_scale.connect("value-changed", lambda sc: (
            self.master_scale.set_value(sc.get_value()) if not self.loading else None
        ))
        orow.append(self.win_vol_scale)
        self.win_vol_val = Gtk.Label(label=f"{mvol} %", width_chars=5, xalign=1)
        orow.append(self.win_vol_val)
        io_in.append(orow)

        io_in.append(Gtk.Label(label="Micro", xalign=0))
        mrow = Gtk.Box(spacing=6)
        self.win_in_dd = self._make_fixed_dropdown(src_labels, width_px=175, max_chars=18)
        self.win_in_dd.set_selected(self.in_dd.get_selected())
        self.win_in_dd.connect("notify::selected", lambda d, _: (
            self.in_dd.set_selected(d.get_selected()) if not self.loading else None
        ))
        mrow.append(self.win_in_dd)
        self.win_mic_mute = Gtk.Button(icon_name="audio-input-microphone-symbolic")
        self.win_mic_mute.add_css_class("mute-btn")
        self._update_mute_btn(self.win_mic_mute, micm, "audio-input-microphone-symbolic", "microphone-sensitivity-muted-symbolic")
        self.win_mic_mute.connect("clicked", self.on_mic_mute)
        mrow.append(self.win_mic_mute)
        self.win_mic_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 150, 1)
        self.win_mic_scale.set_hexpand(True)
        self.win_mic_scale.set_draw_value(False)
        self.win_mic_scale.set_value(micv)
        self.win_mic_scale.connect("value-changed", lambda sc: (
            self.mic_scale.set_value(sc.get_value()) if not self.loading else None
        ))
        mrow.append(self.win_mic_scale)
        self.win_mic_val = Gtk.Label(label=f"{micv} %", width_chars=5, xalign=1)
        mrow.append(self.win_mic_val)
        io_in.append(mrow)

        pa_row = Gtk.Box(spacing=10, margin_top=4)
        pcol = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        ph = Gtk.Box()
        ph.append(Gtk.Label(label="Preamp", xalign=0, hexpand=True))
        self.win_pre_val = Gtk.Label(label=f"{data['pre']:+.1f} dB")
        ph.append(self.win_pre_val)
        pcol.append(ph)
        self.win_pre_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, -12.0, 12.0, 0.5)
        self.win_pre_scale.set_draw_value(False)
        self.win_pre_scale.set_value(data["pre"])
        self.win_pre_scale.connect("value-changed", lambda sc: (
            self.pre_scale.set_value(sc.get_value()) if not self.loading else None
        ))
        pcol.append(self.win_pre_scale)
        pa_row.append(pcol)

        acol = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        ah = Gtk.Box()
        ah.append(Gtk.Label(label="Anti-Explosions", xalign=0, hexpand=True))
        self.win_lim_val = Gtk.Label(label=f"{data.get('lim_str', 72)} %")
        ah.append(self.win_lim_val)
        acol.append(ah)
        self.win_lim_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 2)
        self.win_lim_scale.set_draw_value(False)
        self.win_lim_scale.set_value(data.get("lim_str", 72))
        self.win_lim_scale.connect("value-changed", lambda sc: (
            self.lim_scale.set_value(sc.get_value()) if not self.loading else None
        ))
        acol.append(self.win_lim_scale)
        pa_row.append(acol)
        io_in.append(pa_row)

        right.append(io_box)
        cols.append(right)

        # ---- Barre inférieure XP beige (onglets XP en haut + boutons & options colorées en bas) ----
        bot_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        bot_wrap.add_css_class("win-bottom")

        tabs_r = Gtk.Box(spacing=3)
        for lbl, tname, is_act in (("Égaliseur", "eq", True), ("Mixeur", "mixer", False), ("Micro", "mic", False)):
            tb = Gtk.Button(label=lbl)
            tb.add_css_class("win-tab")
            if is_act:
                tb.add_css_class("win-tab-active")
            tb.connect("clicked", lambda _b, t=tname: self.stack.set_visible_child_name(t))
            tabs_r.append(tb)
        bot_wrap.append(tabs_r)

        bot = Gtk.Box(spacing=10)
        for lbl, cb in (
            ("Reset", self.on_reset),
            ("Add Preset", self.on_add_preset),
            ("Apply System-wide ✓", self.on_apply_system_wide),
        ):
            b = Gtk.Button(label=lbl)
            b.add_css_class("za-btn")
            b.connect("clicked", cb)
            bot.append(b)

        bot.append(Gtk.Box(hexpand=True))

        def _w_chk(title, target_sw, pill_cls):
            cbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            cb = Gtk.CheckButton(label=title, active=target_sw.get_active())
            cb.connect("toggled", lambda c: (
                target_sw.set_active(c.get_active()) if not self.loading else None
            ))
            pill = Gtk.Box()
            pill.add_css_class(pill_cls)
            cbox.append(cb)
            cbox.append(pill)
            bot.append(cbox)
            return cb

        self.win_bass_chk = _w_chk("Bass Enhancer", self.bass_switch, "win-pill-green")
        self.win_wide_chk = _w_chk("Stereo Widener", self.wide_switch, "win-pill-green")
        self.win_lim_chk = _w_chk("Limiter", self.lim_switch, "win-pill-orange")
        bot_wrap.append(bot)
        view.append(bot_wrap)

        return view

    # ---------- Construction UI ----------
    def do_activate(self):
        if self.win:
            self.win.set_visible(True)
            self.win.present()
            return

        data = self.load_settings()
        self.apply_theme(self.theme_name, save=False)

        self.win = Adw.ApplicationWindow(application=self, title=APP_NAME)
        self.win.set_default_size(830, 720)
        self.win.set_icon_name("better-call-sound")

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.win.set_content(root)

        self.stack = Adw.ViewStack()

        # HeaderBar avec ViewSwitcher (Égaliseur | Mixeur | Micro) + Thèmes + Paramètres
        header = Adw.HeaderBar()
        switcher = Adw.ViewSwitcher(stack=self.stack, policy=Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(switcher)

        settings_btn = Gtk.Button(icon_name="emblem-system-symbolic")
        settings_btn.set_tooltip_text("Paramètres (Démarrage auto, Profils par application)")
        settings_btn.connect("clicked", self.open_settings_window)
        header.pack_end(settings_btn)

        theme_btn = Gtk.Button(icon_name="applications-graphics-symbolic")
        theme_btn.set_tooltip_text("Studio de Thèmes (14 thèmes + créateur personnalisé)")
        theme_btn.connect("clicked", self.open_theme_studio)
        header.pack_end(theme_btn)
        root.append(header)

        # ==================== PAGE 1 : ÉGALISEUR ====================
        eq_page_wrapper = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.std_eq_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True)
        eq_page = self.std_eq_page
        eq_page_wrapper.append(self.std_eq_page)

        # Barre supérieure : Logo + Switch ... A/B + Presets + Save + Menu
        topbar = Gtk.Box(spacing=8)
        topbar.add_css_class("topbar")

        if LOGO_PATH and os.path.exists(LOGO_PATH):
            logo_pic = Gtk.Picture.new_for_filename(LOGO_PATH)
            logo_pic.set_size_request(96, 46)
            logo_pic.set_can_shrink(True)
            logo_pic.set_content_fit(Gtk.ContentFit.CONTAIN)
            self.logo_widget = logo_pic
            topbar.append(logo_pic)
        else:
            eq_lbl = Gtk.Label(label=APP_NAME)
            eq_lbl.add_css_class("eq-title")
            self.logo_widget = eq_lbl
            topbar.append(eq_lbl)

        # Badge Sumi (affiché uniquement sur le thème Sumi-e)
        self.sumi_badge = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        s_txt = Gtk.Label(label="Sumi")
        s_txt.set_markup('<b><i><span size="large">Sumi</span></i></b>')
        s_seal = Gtk.Label(label="音")
        s_seal.add_css_class("sumi-seal")
        self.sumi_badge.append(s_txt)
        self.sumi_badge.append(s_seal)
        self.sumi_badge.set_visible(False)
        topbar.append(self.sumi_badge)

        self.eq_switch = Gtk.Switch(active=data.get("enabled", True), valign=Gtk.Align.CENTER)
        self.eq_switch.set_tooltip_text("Activer / désactiver l'égaliseur sans couper le son")
        self.eq_switch.connect("notify::active", self.push_dsp)
        topbar.append(self.eq_switch)

        topbar.append(Gtk.Box(hexpand=True))

        self.steam_vent = SteampunkVent()
        self.steam_vent.set_visible(False)
        topbar.append(self.steam_vent)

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
            ("Studio de Thèmes...", self.open_theme_studio),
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
        self.spectrum.set_theme(
            self.themes.get(self.theme_name, theme_mod.BUILTIN_THEMES["Ubuntu Dark (Défaut)"]),
            redraw=False,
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
        self.out_dd = self._make_fixed_dropdown(sink_labels)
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
        self.master_volume, self.master_muted = mvol, mmuted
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
        self.in_dd = self._make_fixed_dropdown(src_labels)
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
        self.bal_row = Gtk.Box(spacing=10)
        bal_row = self.bal_row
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
        self.eq_area = Gtk.Box(spacing=6, vexpand=True)
        eq_area = self.eq_area
        eq_area.add_css_class("eq-deck")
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

        # Vue dédiée Studio 76 (copie conforme 2 colonnes + VU-mètres G/D + potentiomètres rotatifs)
        self.s76_view = self._build_studio76_view(data, sink_labels, src_labels, mvol, mmuted, micv, micm)
        self.s76_view.set_visible(False)
        eq_page_wrapper.append(self.s76_view)

        # Vue dédiée Pop Comic (copie conforme cases BD + chat POP! + 10 faders jaunes)
        self.comic_view = self._build_comic_view(data, sink_labels, src_labels, mvol, mmuted, micv, micm)
        self.comic_view.set_visible(False)
        eq_page_wrapper.append(self.comic_view)

        # Vue dédiée Nébuleuse (copie conforme sidebar + ondes spatiales + pilules)
        self.neb_view = self._build_nebula_view(data, sink_labels, src_labels, mvol, mmuted, micv, micm)
        self.neb_view.set_visible(False)
        eq_page_wrapper.append(self.neb_view)

        # Vue dédiée Winamp CRT Retro (copie conforme 2 colonnes + écran CRT + rack bleu-gris)
        self.win_view = self._build_winamp_view(data, sink_labels, src_labels, mvol, mmuted, micv, micm)
        self.win_view.set_visible(False)
        eq_page_wrapper.append(self.win_view)

        p1 = self.stack.add_titled(eq_page_wrapper, "eq", "Égaliseur")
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
        self.mic_tab_dd = self._make_fixed_dropdown(src_labels)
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

        # Applique le layout du thème actif (ex: mode Sumi-e grand graphique)
        self.apply_theme(self.theme_name, save=False)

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
