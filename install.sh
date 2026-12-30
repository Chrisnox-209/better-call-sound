#!/usr/bin/env bash
set -euo pipefail

SRC_DIR="$(cd "$(dirname "$0")" && pwd)"
if (( $# > 1 )) || { (( $# == 1 )) && [[ "$1" != "--gnome-volume" ]]; }; then
    echo "Usage: ./install.sh [--gnome-volume]" >&2
    exit 2
fi
APP_DIR="$HOME/.local/share/zaudio"
BIN_DIR="$HOME/.local/bin"
ICON_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
DESKTOP_DIR="$HOME/.local/share/applications"

echo "1/4 Compilation du moteur DSP temps réel..."
gcc -O2 -shared -fPIC "$SRC_DIR/zaudio_dsp.c" -o "$SRC_DIR/zaudio_dsp.so" -lm

echo "2/4 Copie des fichiers dans $APP_DIR..."
mkdir -p "$APP_DIR" "$BIN_DIR" "$ICON_DIR" "$DESKTOP_DIR"
cp "$SRC_DIR/zaudio.py" "$APP_DIR/zaudio.py"
cp "$SRC_DIR/themes.py" "$APP_DIR/themes.py"
cp "$SRC_DIR/zaudio_dsp.so" "$APP_DIR/zaudio_dsp.so"
cp "$SRC_DIR/logo.png" "$APP_DIR/logo.png"
cp "$SRC_DIR/sumi_bg.png" "$APP_DIR/sumi_bg.png"
cp "$SRC_DIR/comic_cat.png" "$APP_DIR/comic_cat.png"
cp "$SRC_DIR/steampunk_tubes_bg.png" "$APP_DIR/steampunk_tubes_bg.png"
cp "$SRC_DIR/winamp_logo.png" "$APP_DIR/winamp_logo.png"
cp "$SRC_DIR/zaudio.svg" "$APP_DIR/better-call-sound.svg"
chmod +x "$APP_DIR/zaudio.py"

cat > "$BIN_DIR/better-call-sound" <<'EOF'
#!/usr/bin/env bash
exec python3 "$HOME/.local/share/zaudio/zaudio.py" "$@"
EOF
chmod +x "$BIN_DIR/better-call-sound"
ln -sf "$BIN_DIR/better-call-sound" "$BIN_DIR/zaudio"

echo "3/4 Installation de l'icône et du lanceur Ubuntu..."
rm -f "$HOME/.local/share/icons/hicolor/256x256/apps/better-call-sound.png" "$APP_DIR/better-call-sound.png"
cp "$SRC_DIR/zaudio.svg" "$ICON_DIR/better-call-sound.svg"
rm -f "$DESKTOP_DIR/zaudio.desktop"

cat > "$DESKTOP_DIR/better-call-sound.desktop" <<EOF
[Desktop Entry]
Version=1.0
Name=Better Call Sound
GenericName=Égaliseur Audio
Comment=Égaliseur audio 10 bandes et mode Dialogues anti-explosions pour Ubuntu
Exec=$BIN_DIR/better-call-sound
Icon=better-call-sound
Terminal=false
Type=Application
Categories=AudioVideo;Audio;Mixer;
Keywords=audio;son;equalizer;egaliseur;netflix;dialogues;volume;graves;aigus;better;call;sound;
StartupWMClass=local.bettercallsound.eq
EOF

cp "$DESKTOP_DIR/better-call-sound.desktop" "$SRC_DIR/better-call-sound.desktop"

echo "4/4 Mise à jour du cache Ubuntu..."
desktop-file-validate "$DESKTOP_DIR/better-call-sound.desktop"
update-desktop-database "$DESKTOP_DIR" || true
gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" 2>/dev/null || true

if [[ "${1:-}" == "--gnome-volume" ]]; then
    python3 "$SRC_DIR/gnome-extension/manage.py" install
fi

echo "Installation terminée ! Vous pouvez lancer Better Call Sound depuis le menu Ubuntu ou via 'better-call-sound'."
