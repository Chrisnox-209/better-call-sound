"""Moteur de thèmes multi-styles pour Better Call Sound.

Chaque thème définit non seulement sa palette de couleurs, mais aussi un
véritable STYLE VISUEL (faders métalliques 3D, néons Synthwave, écran CRT
Winamp, façade alu & bois Hi-Fi Vintage, papier & encre Sumi-e, bordures BD
Pop Comic, tubes Steampunk, carbone Gaming, HUD Cyber).
"""
import json
import os
import re

USER_THEMES_DIR = os.path.expanduser("~/.config/zaudio/themes")

STYLE_NAMES = {
    "modern": "Moderne (Ubuntu / Clean)",
    "gaming": "Gaming Carbon (Faders métal + Néon)",
    "crt_retro": "Winamp / XP Rétro (3D + Écran CRT)",
    "hifi_vintage": "Hi-Fi Vintage (Alu brossé + Bois + Ambre)",
    "synthwave": "Synthwave (Halo néon Cyan/Rose)",
    "sumi_e": "Sumi-e (Papier Washi + Paysage Encre)",
    "steampunk": "Steampunk (Laiton + Tubes à vide)",
    "pop_comic": "Pop Comic (BD + Ombres dures)",
    "cyber": "Cyber Sci-Fi (HUD + Néon Cyan)",
    "studio76": "Studio 76 (Analogique 70s)",
    "nebula": "Nébuleuse (Sidebar + Ondes spatiales)",
}


def hex_to_rgb(h):
    h = h.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        return (0.91, 0.33, 0.13)
    return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0)


BUILTIN_THEMES = {
    "Ubuntu Dark (Défaut)": {
        "style": "modern", "mode": "dark",
        "bg": "#1f1f1f", "header_bg": "#2b2b2b", "bar_bg": "#262626", "panel_bg": "#252525",
        "border": "#353535", "text": "#eaeaea", "text_dim": "#a8a8a8",
        "accent": "#E95420", "accent2": "#8A63D2",
        "btn_bg": "#383838", "btn_hover": "#464646", "trough": "#464646",
        "spec_bg": "#171719", "spec_bg2": "#1f1c1f",
        "spec_stops": ["#E95420", "#D65C61", "#8A63D2"],
        "radius": 8, "border_width": 1,
    },
    "Gaming Carbon": {
        "style": "gaming", "mode": "dark",
        "bg": "#151618", "header_bg": "#1e2024", "bar_bg": "#1a1b1f", "panel_bg": "#1e2025",
        "border": "#383b44", "text": "#f2f3f5", "text_dim": "#9ca0ad",
        "accent": "#ff5722", "accent2": "#a855f7",
        "btn_bg": "#25272e", "btn_hover": "#32353f", "trough": "#0e0f12",
        "spec_bg": "#0b0d10", "spec_bg2": "#14171d",
        "spec_stops": ["#ff7b29", "#ff3b5c", "#a855f7"],
        "radius": 4, "border_width": 1,
    },
    "RGB Gamer": {
        "style": "gaming", "mode": "dark",
        "bg": "#121317", "header_bg": "#1a1b20", "bar_bg": "#17181d", "panel_bg": "#1d1f26",
        "border": "#353845", "text": "#f4f5f7", "text_dim": "#9ca3af",
        "accent": "#ff5526", "accent2": "#22d3ee",
        "btn_bg": "#252730", "btn_hover": "#333645", "trough": "#0c0d10",
        "spec_bg": "#090a0d", "spec_bg2": "#12141a",
        "spec_stops": ["#00c2ff", "#22e584", "#facc15", "#ff3b3b", "#c026d3"],
        "radius": 4, "border_width": 1,
    },
    "Winamp CRT Retro": {
        "style": "crt_retro", "mode": "light",
        "bg": "#c6d0db", "header_bg": "#1155cc", "bar_bg": "#b6c3d1", "panel_bg": "#d5dde7",
        "border": "#6e7d8f", "text": "#141a21", "text_dim": "#3d4a57",
        "accent": "#2db84b", "accent2": "#eab308",
        "btn_bg": "#e4e9ef", "btn_hover": "#f2f5f9", "trough": "#2c343d",
        "spec_bg": "#06190c", "spec_bg2": "#0c2b15",
        "spec_stops": ["#22c55e", "#84cc16", "#facc15"],
        "radius": 3, "border_width": 1, "header_text": "#ffffff",
    },
    "Hi-Fi Vintage": {
        "style": "hifi_vintage", "mode": "light",
        "bg": "#d9d4c6", "header_bg": "#26231f", "bar_bg": "#e3dfd2", "panel_bg": "#dfdad0",
        "border": "#9e9684", "text": "#23201b", "text_dim": "#595347",
        "accent": "#e08b22", "accent2": "#f5b942",
        "btn_bg": "#dad4c6", "btn_hover": "#e8e3d6", "trough": "#211e1a",
        "spec_bg": "#17120c", "spec_bg2": "#241b11",
        "spec_stops": ["#f59e0b", "#fbbf24", "#fde68a"],
        "radius": 4, "border_width": 1, "header_text": "#ebe5d8",
    },
    "Synthwave Outrun": {
        "style": "synthwave", "mode": "dark",
        "bg": "#110a21", "header_bg": "#170e2e", "bar_bg": "#140c29", "panel_bg": "#1b1136",
        "border": "#4a277a", "text": "#f7ecff", "text_dim": "#b394d4",
        "accent": "#00f5ff", "accent2": "#ff2e93",
        "btn_bg": "#241647", "btn_hover": "#332063", "trough": "#2b1c4f",
        "spec_bg": "#090514", "spec_bg2": "#160b2e",
        "spec_stops": ["#00f5ff", "#9b5de5", "#ff2e93"],
        "radius": 8, "border_width": 1,
    },
    "Sumi-e (Encre)": {
        "style": "sumi_e", "mode": "light",
        "bg": "#f7f5f0", "header_bg": "#f7f5f0", "bar_bg": "#f5f2eb", "panel_bg": "#fbfaf7",
        "border": "#d6d0c4", "text": "#1b1b1b", "text_dim": "#635f57",
        "accent": "#d62828", "accent2": "#1b1b1b",
        "btn_bg": "#f0ece3", "btn_hover": "#e5dfd3", "trough": "#1b1b1b",
        "spec_bg": "#f7f5f0", "spec_bg2": "#ece8df",
        "spec_stops": ["#d62828", "#b91c1c", "#991b1b"],
        "radius": 4, "border_width": 1,
    },
    "Cyber Sci-Fi": {
        "style": "cyber", "mode": "dark",
        "bg": "#0a131f", "header_bg": "#0e1b2b", "bar_bg": "#0c1826", "panel_bg": "#112133",
        "border": "#1e5178", "text": "#dff6ff", "text_dim": "#7ab0cc",
        "accent": "#00e5ff", "accent2": "#9d4edd",
        "btn_bg": "#132940", "btn_hover": "#1b3a59", "trough": "#163047",
        "spec_bg": "#060d17", "spec_bg2": "#0b1929",
        "spec_stops": ["#00f5ff", "#38bdf8", "#a855f7"],
        "radius": 6, "border_width": 1,
    },
    "Steampunk Tubes": {
        "style": "steampunk", "mode": "dark",
        "bg": "#241b13", "header_bg": "#332518", "bar_bg": "#2c2015", "panel_bg": "#36271a",
        "border": "#7a5b38", "text": "#f5e6cc", "text_dim": "#c4aa85",
        "accent": "#f59e0b", "accent2": "#ea580c",
        "btn_bg": "#473422", "btn_hover": "#59422c", "trough": "#1b130c",
        "spec_bg": "#140e08", "spec_bg2": "#24180d",
        "spec_stops": ["#fbbf24", "#f97316", "#ea580c"],
        "radius": 5, "border_width": 1,
    },
    "Pop Comic": {
        "style": "pop_comic", "mode": "light",
        "bg": "#fffdf5", "header_bg": "#ffd60a", "bar_bg": "#fff5c2", "panel_bg": "#ffffff",
        "border": "#111111", "text": "#111111", "text_dim": "#333333",
        "accent": "#e63946", "accent2": "#ffd60a",
        "btn_bg": "#ffffff", "btn_hover": "#ffe66d", "trough": "#111111",
        "spec_bg": "#0035a8", "spec_bg2": "#0052d9",
        "spec_stops": ["#ffd60a", "#38bdf8", "#ffd60a"],
        "radius": 6, "border_width": 2, "header_text": "#111111",
    },
    "Studio 76": {
        "style": "studio76", "mode": "light",
        "bg": "#f2ece1", "header_bg": "#ebe3d5", "bar_bg": "#ede6d9", "panel_bg": "#f7f3eb",
        "border": "#c4b9a3", "text": "#1f2421", "text_dim": "#5c574d",
        "accent": "#d9381e", "accent2": "#0d4f4f",
        "btn_bg": "#e4dccb", "btn_hover": "#d9cfb9", "trough": "#1f3a3d",
        "spec_bg": "#0b2c30", "spec_bg2": "#113c42",
        "spec_stops": ["#2dd4bf", "#6ee7b7", "#a7f3d0"],
        "radius": 5, "border_width": 1,
    },
    "Nébuleuse": {
        "style": "nebula", "mode": "dark",
        "bg": "#130824", "header_bg": "#130824", "bar_bg": "#0f061d", "panel_bg": "#1a0d2e",
        "border": "#321c54", "text": "#f5efff", "text_dim": "#a992cf",
        "accent": "#c084fc", "accent2": "#38bdf8",
        "btn_bg": "#21113b", "btn_hover": "#311a57", "trough": "#2c194a",
        "spec_bg": "#130824", "spec_bg2": "#130824",
        "spec_stops": ["#38bdf8", "#a855f7", "#e879f9"],
        "radius": 10, "border_width": 1,
    },
    "Clean Light": {
        "style": "modern", "mode": "light",
        "bg": "#f3f5f8", "header_bg": "#ffffff", "bar_bg": "#f8fafc", "panel_bg": "#ffffff",
        "border": "#d8dee9", "text": "#1e293b", "text_dim": "#64748b",
        "accent": "#2563eb", "accent2": "#14b8a6",
        "btn_bg": "#e9eef5", "btn_hover": "#dce4f0", "trough": "#cbd5e1",
        "spec_bg": "#eef2f7", "spec_bg2": "#f8fafc",
        "spec_stops": ["#2563eb", "#0ea5e9", "#14b8a6"],
        "radius": 10, "border_width": 1,
    },
    "Windows XP Luna": {
        "style": "crt_retro", "mode": "light",
        "bg": "#ece9d8", "header_bg": "#0a5be0", "bar_bg": "#e4e0cc", "panel_bg": "#f5f3e8",
        "border": "#aca899", "text": "#1a1a1a", "text_dim": "#555248",
        "accent": "#2d6cdf", "accent2": "#38a832",
        "btn_bg": "#f3f1e6", "btn_hover": "#e0e8f8", "trough": "#b8b4a4",
        "spec_bg": "#0b1120", "spec_bg2": "#131c33",
        "spec_stops": ["#00c2ff", "#f97316", "#ec4899"],
        "radius": 4, "border_width": 1, "header_text": "#ffffff",
    },
}


def load_all_themes():
    themes = {k: dict(v) for k, v in BUILTIN_THEMES.items()}
    if os.path.isdir(USER_THEMES_DIR):
        for fname in sorted(os.listdir(USER_THEMES_DIR)):
            if fname.endswith(".json"):
                path = os.path.join(USER_THEMES_DIR, fname)
                try:
                    with open(path, encoding="utf-8") as f:
                        d = json.load(f)
                    if isinstance(d, dict) and "bg" in d and "accent" in d:
                        name = d.get("name") or os.path.splitext(fname)[0]
                        base = dict(BUILTIN_THEMES["Ubuntu Dark (Défaut)"])
                        base.update(d)
                        themes[name] = base
                except Exception:
                    pass
    return themes


def slugify(name):
    s = re.sub(r"[^a-zA-Z0-9_-]+", "_", name.strip()).strip("_").lower()
    return s or "custom_theme"


def save_user_theme(name, data):
    os.makedirs(USER_THEMES_DIR, exist_ok=True)
    payload = dict(data)
    payload["name"] = name
    path = os.path.join(USER_THEMES_DIR, f"{slugify(name)}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
    return path


def delete_user_theme(name):
    if not os.path.isdir(USER_THEMES_DIR):
        return False
    for fname in os.listdir(USER_THEMES_DIR):
        if fname.endswith(".json"):
            path = os.path.join(USER_THEMES_DIR, fname)
            try:
                with open(path, encoding="utf-8") as f:
                    d = json.load(f)
                if d.get("name") == name or os.path.splitext(fname)[0] == slugify(name):
                    os.remove(path)
                    return True
            except Exception:
                pass
    return False


def _style_specific_css(style, t):
    acc = t["accent"]
    acc2 = t.get("accent2", acc)

    if style == "gaming":
        return f"""
headerbar {{
    background-image: linear-gradient(180deg, #2b2d34, #191a1f);
    border-bottom: 2px solid {acc};
}}
.io-panel, .mixer-card {{
    background-image: linear-gradient(180deg, #25272e, #1a1c21);
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.06), 0 2px 6px rgba(0,0,0,0.45);
}}
button.za-btn {{
    background-image: linear-gradient(180deg, #2f323b, #1f2127);
    box-shadow: 0 1px 3px rgba(0,0,0,0.5);
    text-transform: uppercase;
    letter-spacing: 0.6px;
    font-size: 12px;
}}
button.za-btn.applied {{
    border: 1px solid #22c55e;
    color: #4ade80;
    background-image: linear-gradient(180deg, #173324, #102419);
    box-shadow: 0 0 10px rgba(34,197,94,0.35);
}}
scale.vertical trough {{
    min-width: 6px;
    background-color: #0b0c0f;
    border: 1px solid #2a2d36;
}}
scale.vertical highlight {{
    box-shadow: 0 0 8px {acc};
}}
scale.vertical slider {{
    min-width: 24px;
    min-height: 14px;
    border-radius: 3px;
    background-image: linear-gradient(180deg, #525663, #23252c 48%, {acc} 50%, #23252c 54%, #3c404a);
    border: 1px solid #111;
    box-shadow: 0 2px 5px rgba(0,0,0,0.75);
}}
scale.horizontal slider {{
    min-width: 14px;
    min-height: 22px;
    border-radius: 3px;
    background-image: linear-gradient(90deg, #4b4f5c, #24262d, #4b4f5c);
    border: 1px solid {acc};
}}
"""

    if style == "crt_retro":
        return f"""
window, .background {{
    background-color: #ece9d8;
    color: #141a21;
    font-family: "Tahoma", "Ubuntu", "Sans", sans-serif;
}}
headerbar {{
    background-image: linear-gradient(180deg, #4b9bff 0%, #1665e0 18%, #0c52c7 82%, #083b96 100%);
    border-bottom: 2px solid #062b70;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.45);
}}
.win-rack {{
    background-image: linear-gradient(180deg, #98adc2 0%, #7d93aa 48%, #63788f 100%);
    border: 2px solid #4e6073;
    border-radius: 4px;
    box-shadow: inset 1px 1px 0 rgba(255,255,255,0.55), inset -1px -1px 0 rgba(0,0,0,0.35);
}}
.win-rack label {{
    color: #f4f7fa;
    text-shadow: 0 1px 1px rgba(0,0,0,0.55);
}}
.win-beige {{
    background-image: linear-gradient(180deg, #f3f0e1, #dfd9c3);
    border: 2px solid #8a8574;
    border-radius: 4px;
    box-shadow: inset 1px 1px 0 #ffffff, inset -1px -1px 0 #a8a28e;
}}
.win-io {{
    background-image: linear-gradient(180deg, #9fb4c9 0%, #7d94ad 100%);
    border: 2px solid #53667a;
    border-radius: 4px;
    box-shadow: inset 1px 1px 0 rgba(255,255,255,0.55), inset -1px -1px 0 rgba(0,0,0,0.28);
}}
.win-io label {{
    color: #f5f8fc;
    font-weight: 700;
    text-shadow: 0 1px 1px rgba(0,0,0,0.4);
}}
.win-io dropdown label {{
    color: #141a21;
    font-weight: 600;
    text-shadow: none;
}}
.win-led {{
    background-image: radial-gradient(circle at 35% 35%, #b9ffca, #22c55e 65%, #15803d);
    border: 1px solid #0e4f26;
    border-radius: 99px;
    min-width: 7px;
    min-height: 7px;
    box-shadow: 0 0 5px rgba(34,197,94,0.85);
}}
.win-mini-knob {{
    background-image: radial-gradient(circle at 35% 30%, #ffffff, #c8d2dc 55%, #6e7d8c 100%);
    border: 1px solid #3c4854;
    border-radius: 99px;
    min-width: 16px;
    min-height: 16px;
    box-shadow: 0 1px 2px rgba(0,0,0,0.45);
}}
.win-bottom {{
    background-image: linear-gradient(180deg, #f4f1e4, #e3decb);
    border-top: 2px solid #9e9987;
    padding: 6px 12px 10px 12px;
}}
button.win-tab {{
    background-image: linear-gradient(180deg, #f7f5ec, #dfd9c6);
    border: 1px solid #918c7b;
    border-bottom: none;
    border-radius: 4px 4px 0 0;
    padding: 3px 14px;
    color: #222222;
    font-weight: 600;
    min-height: 24px;
}}
button.win-tab-active {{
    background-image: linear-gradient(180deg, #ffffff, #f4f1e4);
    border-top: 3px solid #e68a1e;
    color: #000000;
    font-weight: 700;
}}
.win-pill-green {{
    background-image: linear-gradient(90deg, #43b84b, #95e06c 55%, #b5b8b1 56%, #d4d1c5);
    border: 1px solid #6e6c60;
    border-radius: 99px;
    min-width: 96px;
    min-height: 12px;
}}
.win-pill-orange {{
    background-image: linear-gradient(90deg, #f09526, #f7c35c 72%, #b5b8b1 73%, #d4d1c5);
    border: 1px solid #6e6c60;
    border-radius: 99px;
    min-width: 96px;
    min-height: 12px;
}}
.topbar, .bottombar {{
    background-image: linear-gradient(180deg, #dfe6ee, #b8c4d2);
    border-color: #7c8a99;
}}
.io-panel, .mixer-card {{
    background-image: linear-gradient(180deg, #e7edf4, #cdd6e0);
    border: 1px solid #7c8a99;
    box-shadow: inset 1px 1px 0 #ffffff, inset -1px -1px 0 #8d9aa8;
}}
button.za-btn, dropdown > button {{
    background-image: linear-gradient(180deg, #ffffff 0%, #ece9dc 55%, #d6d1be 100%);
    border: 1px solid #706d60;
    border-radius: 3px;
    color: #141a21;
    font-weight: 600;
    box-shadow: inset 1px 1px 0 #ffffff;
}}
button.za-btn:hover {{
    background-image: linear-gradient(180deg, #ffffff 0%, #eef4fc 100%);
    border-color: #2b6cd6;
}}
button.mute-btn {{
    background-image: linear-gradient(180deg, #ffffff, #d9dfe6);
    border: 1px solid #596775;
    color: #1e262e;
}}
button.mute-btn.muted {{
    background-image: linear-gradient(180deg, #e88076, #c95147);
    border: 1px solid #8a332b;
    color: #ffffff;
}}
scale.vertical trough {{
    min-width: 4px;
    background-color: #232b33;
    border: 1px solid #a8b9ca;
    box-shadow: inset 1px 1px 2px rgba(0,0,0,0.8);
}}
scale.vertical highlight {{
    background-image: linear-gradient(0deg, #22c55e 0%, #a3e635 60%, #eab308 100%);
    min-width: 4px;
}}
scale.vertical slider {{
    min-width: 24px;
    min-height: 15px;
    border-radius: 2px;
    background-image: linear-gradient(180deg, #ffffff 0%, #d4dce4 44%, #7c8896 50%, #d4dce4 56%, #b5c0cc 100%);
    border: 1px solid #45515c;
    box-shadow: 0 2px 3px rgba(0,0,0,0.45);
}}
scale.horizontal trough {{
    min-height: 4px;
    background-color: #465361;
    border: 1px solid #b8c8d8;
}}
scale.horizontal highlight {{
    background-image: none;
    background-color: #465361;
}}
scale.horizontal slider {{
    min-width: 12px;
    min-height: 20px;
    border-radius: 2px;
    background-image: linear-gradient(90deg, #ffffff, #cdd6e0, #aab5c2);
    border: 1px solid #45515c;
}}
"""

    if style == "hifi_vintage":
        return f"""
window, .background {{
    background-image: linear-gradient(90deg, #4a2d18 0px, #6e4425 8px, #3b2210 14px, #d8d3c5 15px, #e4e0d3 50%, #d8d3c5 calc(100% - 15px), #3b2210 calc(100% - 14px), #6e4425 calc(100% - 8px), #4a2d18 100%);
}}
headerbar {{
    background-image: linear-gradient(180deg, #322d27, #1c1916);
    border-bottom: 2px solid #8a7e6b;
}}
.topbar, .bottombar {{
    background-image: linear-gradient(180deg, #ebe6da, #d4cebe);
    border-color: #9e9684;
}}
.io-panel, .mixer-card {{
    background-image: linear-gradient(180deg, #ebe7dc, #d9d3c3);
    border: 1px solid #9e9684;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.75), 0 1px 3px rgba(0,0,0,0.18);
}}
button.za-btn {{
    background-image: linear-gradient(180deg, #f0ece0, #cfc8b6);
    border: 1px solid #8f8775;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.8), 0 1px 2px rgba(0,0,0,0.2);
}}
scale.vertical trough {{
    min-width: 5px;
    background-color: #1c1915;
    box-shadow: inset 0 1px 3px rgba(0,0,0,0.8);
}}
scale.vertical highlight {{
    background-image: none;
    background-color: #1c1915;
}}
scale.vertical slider {{
    min-width: 24px;
    min-height: 18px;
    border-radius: 3px;
    background-image: linear-gradient(180deg, #f7f4ec 0%, #c9c2b2 44%, {acc} 48%, #70695c 52%, #d9d3c3 58%, #aba392 100%);
    border: 1px solid #5c5549;
    box-shadow: 0 3px 5px rgba(0,0,0,0.45);
}}
scale.horizontal slider {{
    min-width: 15px;
    min-height: 22px;
    border-radius: 3px;
    background-image: linear-gradient(90deg, #f5f2e9, #c4bdb0, #f5f2e9);
    border: 1px solid #5c5549;
    box-shadow: 0 2px 4px rgba(0,0,0,0.4);
}}
"""

    if style in ("synthwave", "cyber"):
        glow = "rgba(0,245,255,0.35)" if style == "cyber" else "rgba(255,46,147,0.35)"
        glow2 = "rgba(0,245,255,0.45)"
        return f"""
headerbar {{
    border-bottom: 1px solid {acc};
    box-shadow: 0 1px 12px {glow2};
}}
.io-panel, .mixer-card {{
    border: 1px solid {t['border']};
    box-shadow: 0 0 12px {glow}, inset 0 0 8px rgba(0,245,255,0.06);
}}
button.za-btn {{
    border: 1px solid {acc2};
    box-shadow: 0 0 6px {glow};
}}
button.za-btn.applied {{
    border: 1px solid {acc};
    color: {acc};
    box-shadow: 0 0 12px {glow2};
}}
scale highlight {{
    box-shadow: 0 0 8px {glow2};
}}
scale slider {{
    background-color: #ffffff;
    border: 3px solid {acc};
    box-shadow: 0 0 10px {acc}, 0 0 4px #ffffff;
    min-width: 16px;
    min-height: 16px;
}}
switch:checked {{
    background-image: linear-gradient(90deg, {acc}, {acc2});
    box-shadow: 0 0 10px {glow};
}}
"""

    if style == "sumi_e":
        return f"""
window, .background {{
    background-color: #f7f5f0;
    color: #1b1b1b;
    font-family: "Noto Serif", "Liberation Serif", "Georgia", serif;
}}
headerbar {{
    background-color: #f7f5f0;
    border-bottom: 1px solid #dcd6ca;
}}
.topbar {{
    background-color: #f7f5f0;
    border-bottom: 1px solid #dcd6ca;
    padding: 8px 20px;
}}
.bottombar {{
    background-color: #f7f5f0;
    border-top: 1px solid #dcd6ca;
    padding: 10px 20px;
}}
.io-panel, .mixer-card {{
    background-color: #f7f5f0;
    border: none;
    border-top: 1px solid #d9d3c7;
    border-radius: 0px;
    padding: 10px 6px;
    box-shadow: none;
}}
.sumi-col-sep {{
    background-color: #d9d3c7;
    min-width: 1px;
}}
button.za-btn {{
    background-color: transparent;
    border: 1px solid #d4cec2;
    border-radius: 5px;
    color: #1b1b1b;
}}
button.za-btn:hover {{
    background-color: #ede8de;
}}
button.za-btn.applied {{
    background-color: #1c1c1c;
    border-color: #1c1c1c;
    color: #f7f5f0;
    padding: 6px 18px;
    border-radius: 6px;
    font-weight: 700;
}}
dropdown > button {{
    background-color: transparent;
    border: none;
    color: #1b1b1b;
    font-weight: 600;
}}
dropdown > button:hover {{
    background-color: #ede8de;
}}
scale trough {{
    min-width: 3px;
    min-height: 4px;
    background-color: #d6d0c4;
    border-radius: 99px;
}}
scale highlight {{
    background-image: none;
    background-color: #1b1b1b;
    border-radius: 99px;
}}
scale slider {{
    background-color: #d62828;
    border: 2px solid #f7f5f0;
    min-width: 15px;
    min-height: 15px;
    box-shadow: 0 1px 3px rgba(0,0,0,0.28);
}}
switch {{
    background-color: #b8b3a8;
}}
switch:checked {{
    background-color: #d62828;
}}
switch > slider {{
    background-color: #ffffff;
}}
.sumi-seal {{
    background-color: #d62828;
    color: #ffffff;
    border-radius: 4px;
    padding: 2px 7px;
    font-weight: 800;
    font-size: 12px;
}}
"""

    if style == "steampunk":
        return f"""
window, .background {{
    background-image: linear-gradient(90deg, #3b1e10 0px, #592e18 6px, #241208 10px, #1f1b17 11px, #241f1a 50%, #1f1b17 calc(100% - 11px), #241208 calc(100% - 10px), #592e18 calc(100% - 6px), #3b1e10 100%);
}}
headerbar {{
    background-image: linear-gradient(180deg, #473928, #2b2218);
    border-bottom: 2px solid #8c7046;
    box-shadow: inset 0 1px 0 rgba(255,220,160,0.22);
}}
.topbar {{
    background-image: linear-gradient(180deg, #3c3022, #261e15);
    border-bottom: 2px solid #8c7046;
}}
.bottombar {{
    background-image: linear-gradient(180deg, #2d241b, #1d1712);
    border-top: 2px solid #7d623b;
}}
.io-panel, .mixer-card {{
    background-image: linear-gradient(180deg, #24201b, #1a1714);
    border: 2px solid #7d623b;
    box-shadow: inset 0 1px 0 rgba(255,220,150,0.16), 0 2px 6px rgba(0,0,0,0.6);
}}
.eq-deck {{
    background-image: linear-gradient(180deg, #6b583d 0%, #52422d 48%, #3f3322 100%);
    border: 2px solid #967a4e;
    border-radius: 6px;
    padding: 10px 8px;
    box-shadow: inset 0 1px 0 rgba(255,230,175,0.35), 0 2px 8px rgba(0,0,0,0.55);
}}
.eq-deck label {{
    color: #f5e7cb;
}}
button.za-btn, dropdown > button {{
    background-image: linear-gradient(180deg, #4f3e29, #2e2418);
    border: 1px solid #9c7d4d;
    color: #fae8c8;
    box-shadow: inset 0 1px 0 rgba(255,220,150,0.25), 0 2px 4px rgba(0,0,0,0.5);
}}
button.za-btn:hover {{
    background-image: linear-gradient(180deg, #634d33, #3b2e1f);
}}
button.za-btn.applied {{
    border: 2px solid #d4a359;
    color: #ffcf75;
    box-shadow: 0 0 8px rgba(245,158,11,0.35);
}}
scale.vertical trough {{
    min-width: 7px;
    background-color: #14100c;
    border: 1px solid #78603c;
    box-shadow: inset 0 1px 4px rgba(0,0,0,0.9);
}}
scale.vertical highlight {{
    background-image: linear-gradient(0deg, #ff6b00, #ffb84d);
    box-shadow: 0 0 8px rgba(255,140,30,0.7);
}}
scale.vertical slider {{
    min-width: 26px;
    min-height: 18px;
    border-radius: 3px;
    background-image: linear-gradient(180deg, #c7a974 0%, #7d643d 28%, #473720 48%, #c7a974 52%, #7d643d 75%, #4a3922 100%);
    border: 1px solid #241a0e;
    box-shadow: 0 3px 6px rgba(0,0,0,0.75);
}}
scale.horizontal trough {{
    min-height: 6px;
    background-color: #14110e;
    border: 1px solid #59462b;
}}
scale.horizontal highlight {{
    background-image: linear-gradient(90deg, #d96b14, #ffba52);
    box-shadow: 0 0 8px rgba(255,150,40,0.55);
}}
scale.horizontal slider {{
    min-width: 18px;
    min-height: 18px;
    border-radius: 99px;
    background-image: radial-gradient(circle at 35% 35%, #e3c488, #8c6e3f 65%, #47361d);
    border: 1px solid #24190d;
    box-shadow: 0 2px 5px rgba(0,0,0,0.7);
}}
switch:checked {{
    background-image: linear-gradient(90deg, #d96b14, #ffb84d);
    box-shadow: 0 0 12px rgba(255,155,40,0.65);
}}
"""

    if style == "pop_comic":
        return f"""
window, .background {{
    background-color: #fffdf5;
    color: #111111;
    font-family: "Ubuntu", "Inter", sans-serif;
}}
headerbar {{
    background-color: #ffd60a;
    border-bottom: 3px solid #111111;
}}
.comic-panel {{
    background-color: #ffffff;
    border: 2.5px solid #111111;
    border-radius: 3px;
}}
.comic-sep {{
    background-color: #111111;
    min-width: 2px;
    min-height: 2px;
}}
.comic-title {{
    color: #111111;
    font-weight: 900;
    font-size: 13px;
}}
.comic-val {{
    color: #111111;
    font-weight: 800;
    font-size: 14px;
    font-feature-settings: "tnum";
}}
.comic-band-val {{
    color: #111111;
    font-weight: 900;
    font-size: 13px;
    font-feature-settings: "tnum";
}}
.io-panel, .mixer-card {{
    background-color: #ffffff;
    border: 2.5px solid #111111;
    box-shadow: 3px 3px 0px #111111;
}}
button.za-btn, dropdown > button {{
    background-color: #ffffff;
    color: #111111;
    border: 2px solid #111111;
    border-radius: 5px;
    font-weight: 800;
}}
button.za-btn:hover {{
    background-color: #ffe66d;
}}
button.comic-apply {{
    background-color: #e6292e;
    color: #ffffff;
    border: 2.5px solid #111111;
    border-radius: 7px;
    font-weight: 900;
    font-size: 14px;
    padding: 6px 20px;
}}
button.comic-apply:hover {{
    background-color: #ff3b40;
}}
button.mute-btn {{
    background-color: #ffffff;
    color: #111111;
    border: 2px solid #111111;
    border-radius: 5px;
}}
button.mute-btn.muted {{
    background-color: #ffe5e5;
    color: #e6292e;
    border-color: #e6292e;
}}
scale.vertical trough {{
    min-width: 5px;
    background-color: #111111;
    border-radius: 2px;
}}
scale.vertical highlight {{
    background-image: none;
    background-color: #ffd60a;
    border: 1.5px solid #111111;
    min-width: 8px;
}}
scale.vertical slider {{
    min-width: 26px;
    min-height: 14px;
    border-radius: 4px;
    background-color: #fffdf5;
    border: 2.5px solid #111111;
    box-shadow: 0 2px 0 #111111;
}}
scale.horizontal trough {{
    min-height: 7px;
    background-color: #d4d8e0;
    border: 1.5px solid #111111;
    border-radius: 99px;
}}
scale.horizontal highlight {{
    background-image: none;
    background-color: #1755e8;
    border-radius: 99px;
}}
scale.horizontal slider {{
    min-width: 17px;
    min-height: 17px;
    border-radius: 99px;
    background-color: #ffffff;
    border: 2.5px solid #111111;
}}
switch {{
    background-color: #a3a8b0;
    border: 2px solid #111111;
}}
switch:checked {{
    background-color: #ffd60a;
    border: 2px solid #111111;
}}
switch > slider {{
    background-color: #ffffff;
    border: 2px solid #111111;
}}
"""

    if style == "studio76":
        return f"""
window, .background {{
    background-color: #f2ece1;
    color: #162426;
    font-family: "Inter", "Ubuntu", "Cantarell", sans-serif;
}}
headerbar {{
    background-color: #f2ece1;
    border-bottom: 1px solid #cfc5b2;
}}
.topbar {{
    background-color: #f2ece1;
    border-bottom: 1px solid #cfc5b2;
    padding: 8px 18px;
}}
.bottombar {{
    background-color: #f2ece1;
    border-top: 1px solid #cfc5b2;
    padding: 10px 18px;
}}
.s76-sep {{
    background-color: #cfc5b2;
    min-width: 1px;
    min-height: 1px;
}}
.s76-lcd {{
    background-color: #0c353a;
    color: #e8f5f0;
    border-radius: 5px;
    padding: 6px 12px;
    font-size: 18px;
    font-weight: 700;
    font-feature-settings: "tnum";
    box-shadow: inset 0 2px 4px rgba(0,0,0,0.45);
}}
.s76-label {{
    color: #162426;
    font-size: 11px;
    font-weight: 800;
    letter-spacing: 0.5px;
}}
.s76-val {{
    color: #162426;
    font-size: 12px;
    font-weight: 700;
    font-feature-settings: "tnum";
}}
.s76-power {{
    background-image: radial-gradient(circle at 35% 35%, #f5f2eb, #c2bab0 65%, #8f877d);
    border: 2px solid #756e64;
    border-radius: 99px;
    min-width: 36px;
    min-height: 36px;
    color: #1d2626;
    box-shadow: 0 2px 4px rgba(0,0,0,0.28);
}}
.s76-led-on {{
    background-image: radial-gradient(circle at 35% 35%, #a7f3d0, #10b981 60%, #047857);
    border: 1px solid #065f46;
    border-radius: 99px;
    min-width: 11px;
    min-height: 11px;
    box-shadow: 0 0 8px rgba(16,185,129,0.8);
}}
.s76-led-off {{
    background-color: #7d8582;
    border: 1px solid #59615e;
    border-radius: 99px;
    min-width: 11px;
    min-height: 11px;
}}
button.za-btn, dropdown > button {{
    background-image: linear-gradient(180deg, #faf6ee, #e5decf);
    border: 1px solid #b5ab96;
    border-radius: 6px;
    color: #162426;
    font-weight: 700;
    box-shadow: inset 0 1px 0 #ffffff;
}}
button.za-btn:hover {{
    background-image: linear-gradient(180deg, #ffffff, #ece5d8);
}}
button.za-btn.applied {{
    background-image: none;
    background-color: #0c3b40;
    border-color: #092c30;
    color: #f2ece1;
    padding: 6px 18px;
    font-weight: 800;
    letter-spacing: 0.4px;
}}
button.mute-btn {{
    background-image: linear-gradient(180deg, #faf6ee, #e5decf);
    border: 1px solid #b5ab96;
    color: #162426;
}}
button.mute-btn.muted {{
    background-image: none;
    background-color: #d9381e;
    border-color: #b52b14;
    color: #ffffff;
}}
scale.vertical trough {{
    min-width: 4px;
    background-color: #103236;
    border-radius: 2px;
}}
scale.vertical highlight {{
    background-image: none;
    background-color: #103236;
}}
scale.vertical slider {{
    min-width: 26px;
    min-height: 14px;
    border-radius: 3px;
    background-image: linear-gradient(180deg, #ffffff 0%, #f0eadc 42%, #0e4a4f 46%, #0e4a4f 54%, #f0eadc 58%, #d4cbb8 100%);
    border: 1px solid #968c79;
    box-shadow: 0 2px 4px rgba(0,0,0,0.30);
}}
scale.s76-mic trough {{
    min-height: 5px;
    background-color: #d1c8b6;
}}
scale.s76-mic highlight {{
    background-image: none;
    background-color: #d9381e;
}}
scale.s76-mic slider {{
    min-width: 17px;
    min-height: 17px;
    border-radius: 99px;
    background-image: radial-gradient(circle at 35% 35%, #ffffff, #c8c0b2 65%, #8f887b);
    border: 1px solid #756e63;
}}
switch {{
    background-color: #a69f90;
}}
switch:checked {{
    background-color: #d9381e;
}}
switch > slider {{
    background-color: #f7f3eb;
    border: 1px solid #968e7e;
}}
"""
    if style == "nebula":
        return f"""
window, .background {{
    background-color: #130824;
    color: #f5efff;
}}
headerbar {{
    background-color: #130824;
    border-bottom: 1px solid #261442;
}}
.neb-sidebar {{
    background-color: #0e051c;
    border-right: 1px solid #261442;
    padding: 14px 10px;
}}
.neb-nav-btn {{
    background-color: transparent;
    color: #cfc0e8;
    border: none;
    border-radius: 8px;
    padding: 7px 12px;
    font-weight: 600;
}}
.neb-nav-btn:hover {{
    background-color: #21103b;
    color: #ffffff;
}}
.neb-nav-active {{
    background-color: #2f1754;
    color: #ffffff;
    border-left: 3px solid #c084fc;
}}
.neb-sec-lbl {{
    color: #8f77b5;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 1px;
}}
.neb-big-title {{
    font-size: 24px;
    font-weight: 800;
    color: #ffffff;
}}
.neb-sep {{
    background-color: #291647;
    min-width: 1px;
    min-height: 1px;
}}
.neb-val {{
    color: #ffffff;
    font-size: 15px;
    font-weight: 700;
    font-feature-settings: "tnum";
}}
.neb-accent-val {{
    color: #b78bfa;
    font-size: 13px;
    font-weight: 700;
    font-feature-settings: "tnum";
}}
button.za-btn, dropdown > button {{
    background-color: #1b0e30;
    color: #f3ebff;
    border: 1px solid #3c2466;
    border-radius: 8px;
    font-weight: 600;
}}
button.za-btn:hover {{
    background-color: #29164a;
}}
button.neb-apply {{
    background-color: #c88cff;
    color: #130824;
    border: none;
    border-radius: 8px;
    font-weight: 800;
    font-size: 13px;
    padding: 7px 18px;
}}
button.neb-apply:hover {{
    background-color: #d6a6ff;
}}
scale.horizontal trough {{
    min-height: 5px;
    background-color: #2b184a;
    border-radius: 99px;
}}
scale.horizontal highlight {{
    background-image: linear-gradient(90deg, #8b5cf6, #c084fc);
    border-radius: 99px;
}}
scale.horizontal slider {{
    background-color: #ffffff;
    border: 2px solid #c084fc;
    min-width: 15px;
    min-height: 15px;
    border-radius: 99px;
    box-shadow: 0 0 8px rgba(192,132,252,0.7);
}}
switch {{
    background-color: #2d1b4d;
    border: 1px solid #4c317a;
}}
switch:checked {{
    background-image: linear-gradient(90deg, #9333ea, #c084fc);
    box-shadow: 0 0 10px rgba(192,132,252,0.55);
}}
switch > slider {{
    background-color: #ffffff;
}}
"""
    return ""


def build_theme_css(t):
    r = int(t.get("radius", 8))
    bw = int(t.get("border_width", 1))
    hdr_txt = t.get("header_text", t["text"])
    acc = t["accent"]
    acc2 = t.get("accent2", acc)
    is_light = (t.get("mode") == "light")
    applied_bg = acc if is_light else t["btn_bg"]
    applied_fg = "#ffffff" if is_light else acc
    slider_fg = "#ffffff" if not is_light else t["panel_bg"]

    base = f"""
window, .background {{
    background-color: {t['bg']};
    color: {t['text']};
}}
headerbar {{
    background-color: {t['header_bg']};
    color: {hdr_txt};
    border-bottom: {bw}px solid {t['border']};
    min-height: 44px;
}}
headerbar label, headerbar button {{
    color: {hdr_txt};
}}
.topbar {{
    background-color: {t['bar_bg']};
    border-bottom: {bw}px solid {t['border']};
    padding: 8px 18px;
}}
.bottombar {{
    background-color: {t['bar_bg']};
    border-top: {bw}px solid {t['border']};
    padding: 10px 18px;
}}
.eq-title {{
    font-size: 16px;
    font-weight: 700;
    color: {t['text']};
}}
.dim-text {{
    color: {t['text_dim']};
    font-size: 13px;
}}
.db-label {{
    color: {t['text_dim']};
    font-size: 11px;
    font-feature-settings: "tnum";
}}
.freq-label {{
    color: {t['text']};
    font-size: 12px;
    font-weight: 600;
}}
.gr-badge {{
    color: {acc};
    font-size: 12px;
    font-weight: 700;
    font-feature-settings: "tnum";
}}
.gate-open {{
    background-color: #1e3d28;
    color: #6ee794;
    border: 1px solid #2f6b42;
    border-radius: 6px;
    padding: 2px 10px;
    font-weight: 700;
    font-size: 11px;
}}
.gate-closed {{
    background-color: #362626;
    color: #d68585;
    border: 1px solid #593535;
    border-radius: 6px;
    padding: 2px 10px;
    font-weight: 700;
    font-size: 11px;
}}
button.za-btn {{
    background-color: {t['btn_bg']};
    color: {t['text']};
    border: {bw}px solid {t['border']};
    border-radius: {r}px;
    padding: 4px 11px;
    font-weight: 600;
    min-height: 30px;
}}
button.za-btn:hover {{
    background-color: {t['btn_hover']};
}}
button.za-btn.applied {{
    background-color: {applied_bg};
    border-color: {acc};
    color: {applied_fg};
}}
dropdown > button {{
    background-color: {t['btn_bg']};
    border: {bw}px solid {t['border']};
    border-radius: {r}px;
    color: {t['text']};
    min-height: 30px;
}}
switch {{
    background-color: {t['trough']};
    border-radius: 99px;
    min-width: 44px;
    min-height: 24px;
}}
switch:checked {{
    background-color: {acc};
}}
switch > slider {{
    background-color: {slider_fg};
    border-radius: 99px;
    margin: 2px;
    min-width: 20px;
    min-height: 20px;
}}
scale trough {{
    background-color: {t['trough']};
    border-radius: 3px;
    min-width: 4px;
    min-height: 4px;
}}
scale highlight {{
    background-image: linear-gradient(90deg, {acc}, {acc2});
    background-color: {acc};
    border-radius: 3px;
}}
scale.vertical highlight {{
    background-image: linear-gradient(0deg, {acc}, {acc2});
    background-color: {acc};
}}
scale slider {{
    background-color: {acc};
    border: 2px solid {t['panel_bg']};
    border-radius: 99px;
    min-width: 16px;
    min-height: 16px;
    box-shadow: 0 1px 4px rgba(0, 0, 0, 0.45);
}}
scale marks indicator {{
    color: {t['text_dim']};
    min-width: 6px;
    min-height: 1px;
}}
progressbar trough {{
    background-color: {t['trough']};
    border-radius: 4px;
    min-height: 8px;
}}
progressbar progress {{
    background-image: linear-gradient(90deg, {acc}, {acc2});
    border-radius: 4px;
    min-height: 8px;
}}
progressbar.mic-vu progress {{
    background-image: linear-gradient(90deg, #2ecc71, #f1c40f, {acc});
}}
separator.eq-sep {{
    background-color: {t['border']};
    min-height: 1px;
}}
.io-panel {{
    background-color: {t['panel_bg']};
    border: {bw}px solid {t['border']};
    border-radius: {r + 2}px;
    padding: 10px 14px;
}}
.mixer-card {{
    background-color: {t['panel_bg']};
    border: {bw}px solid {t['border']};
    border-radius: {r + 2}px;
    padding: 10px 14px;
}}
button.mute-btn {{
    background-color: {t['btn_bg']};
    color: {t['text']};
    border: {bw}px solid {t['border']};
    border-radius: {r}px;
    min-width: 32px;
    min-height: 30px;
    padding: 2px 6px;
}}
button.mute-btn:hover {{
    background-color: {t['btn_hover']};
}}
button.mute-btn.muted {{
    background-color: {applied_bg};
    border-color: {acc};
    color: {applied_fg};
}}
"""
    return base + _style_specific_css(t.get("style", "modern"), t)
