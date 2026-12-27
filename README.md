# Better Call Sound

Égaliseur audio système 10 bandes en temps réel pour **Ubuntu (PipeWire)** avec **mode Dialogues / Anti-Explosions** pour films et séries (Netflix, YouTube, VLC…).

## Fonctionnalités

- **Égaliseur 10 bandes en temps réel** (`31 Hz` à `16 kHz`) + **Preamp** (-12 à +12 dB) — **sans aucune coupure ni mise en pause** lors des réglages (moteur DSP C en mémoire partagée).
- **Mode Anti-Explosions (Limiter / Compresseur dynamique)** : réduit automatiquement les explosions et effets trop forts tout en gardant les dialogues clairs.
- **Visualiseur de spectre 36 bandes** + courbe de réponse EQ animée en direct.
- **Gestion complète de l'audio système** : sélection de la **Sortie** et du **Micro**, curseurs de **Volume général** et **Volume micro** (0–150 %) avec boutons Muet.
- **Préréglages intégrés & personnalisés** : `Dialogues (Netflix)`, `Dialogues forts`, `Mode nuit`, `Bass Boost (Custom)`, `Cinéma équilibré`, `Normal (à plat)` + création/sauvegarde de vos propres presets.
- **Effets supplémentaires** : `Bass Enhancer`, `Stereo Widener`, `Limiter`.
- **Icône dans la barre supérieure Ubuntu (System Tray)** : fermez la fenêtre tout en gardant l'égaliseur actif en arrière-plan.

## Prérequis (Ubuntu)

- PipeWire (`pipewire`, `pw-dump`, `wpctl` — inclus par défaut sur Ubuntu 22.10+)
- Python 3 + GTK 4 + Libadwaita + PyCairo (`python3-gi`, `gir1.2-adw-1`, `python3-cairo`)
- `gcc` (pour compiler automatiquement le moteur DSP natif `zaudio_dsp.so`)

## Installation

```bash
git clone git@github.com:Chrisnox-209/better-call-sound.git
cd better-call-sound
./install.sh
```

Une fois installé, lance **Better Call Sound** depuis le menu des applications Ubuntu ou dans un terminal :

```bash
better-call-sound
```

## Désinstallation

```bash
./uninstall.sh
```
