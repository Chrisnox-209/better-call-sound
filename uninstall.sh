#!/usr/bin/env bash
set -euo pipefail
rm -rf "$HOME/.local/share/zaudio" \
       "$HOME/.local/bin/better-call-sound" \
       "$HOME/.local/bin/zaudio" \
       "$HOME/.local/share/icons/hicolor/256x256/apps/better-call-sound.png" \
       "$HOME/.local/share/icons/hicolor/scalable/apps/zaudio.svg" \
       "$HOME/.local/share/applications/better-call-sound.desktop" \
       "$HOME/.local/share/applications/zaudio.desktop"
update-desktop-database "$HOME/.local/share/applications" || true
gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" 2>/dev/null || true
echo "Better Call Sound désinstallé."
