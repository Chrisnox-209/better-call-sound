<p align="center">
  <img src="logo.png" alt="Better Call Sound" width="320" />
</p>

<h1 align="center">Better Call Sound</h1>

<p align="center">
  <strong>Égaliseur audio système 10 bandes en temps réel pour Ubuntu (PipeWire) avec mode Dialogues / Anti-Explosions.</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Ubuntu-22.10%2B-E95420?style=flat-square&logo=ubuntu&logoColor=white" alt="Ubuntu" />
  <img src="https://img.shields.io/badge/Audio-PipeWire-4A90E2?style=flat-square" alt="PipeWire" />
  <img src="https://img.shields.io/badge/UI-GTK4%20%2F%20Libadwaita-2E7D32?style=flat-square" alt="GTK4" />
  <img src="https://img.shields.io/badge/DSP-C%20%2F%20LADSPA-555555?style=flat-square" alt="C DSP" />
  <a href="https://github.com/Chrisnox-209/better-call-sound/releases/tag/v1.0.0">
    <img src="https://img.shields.io/badge/Release-v1.0.0-E95420?style=flat-square" alt="Release v1.0.0" />
  </a>
</p>

---

## Pourquoi Better Call Sound ?

Sur **Netflix**, **YouTube** ou dans les films d'action, les explosions et la musique sont souvent beaucoup trop fortes par rapport aux dialogues. **Better Call Sound** règle ce problème sur tout votre système Ubuntu grâce à :

- Un **égaliseur 10 bandes en temps réel** (`31 Hz` à `16 kHz`) + **Preamp** (`-12 dB` à `+12 dB`).
- Un **compresseur dynamique / limiteur anti-explosions** intégré (`Limiter`) qui réduit automatiquement les pics trop forts tout en gardant les voix claires et audibles.
- **Zéro coupure, zéro pause** : un moteur DSP natif en C communique en mémoire partagée (`/dev/shm`), donc vos films ne se mettent jamais en pause quand vous ajustez les curseurs.

---

## Fonctionnalités

- **Égaliseur 10 bandes temps réel** : `31 Hz`, `63 Hz`, `125 Hz`, `250 Hz`, `500 Hz`, `1 kHz`, `2 kHz`, `4 kHz`, `8 kHz`, `16 kHz`.
- **Visualiseur de spectre 36 bandes** + courbe EQ lisse animée en direct (dégradé orange → violet).
- **Contrôle audio complet** :
  - Sélection de la **Sortie audio** + curseur **Volume général** (`0 %` – `150 %`) + bouton **Muet**.
  - Sélection du **Micro (Entrée)** + curseur **Volume micro** (`0 %` – `150 %`) + bouton **Muet**.
- **Préréglages prêts à l'emploi + personnalisés** :
  - `Dialogues (Netflix)`, `Dialogues forts`, `Mode nuit`, `Bass Boost (Custom)`, `Cinéma équilibré`, `Normal (à plat)`.
  - Boutons **Save** et **Add Preset** pour créer vos propres profils.
- **Effets intégrés** : `Bass Enhancer`, `Stereo Widener`, `Limiter` (Anti-Explosions).
- **Icône dans la barre supérieure Ubuntu (System Tray)** : fermez la fenêtre tout en gardant le son traité en arrière-plan, et changez de préréglage ou quittez l'app depuis la barre supérieure.

---

## Prérequis (Ubuntu)

- **PipeWire** (`pipewire`, `pw-dump`, `wpctl` — inclus par défaut sur Ubuntu 22.10+)
- **Python 3** avec GTK 4, Libadwaita et PyCairo :
  ```bash
  sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 python3-cairo gcc
  ```

---

## Installation

### Option 1 — Depuis le dépôt Git

```bash
git clone https://github.com/Chrisnox-209/better-call-sound.git
cd better-call-sound
./install.sh
```

### Option 2 — Depuis la Release

Téléchargez l'archive [`better-call-sound-v1.0.0-ubuntu.tar.gz`](https://github.com/Chrisnox-209/better-call-sound/releases/tag/v1.0.0), puis :

```bash
tar -xzf better-call-sound-v1.0.0-ubuntu.tar.gz
./install.sh
```

Une fois installé, ouvrez **Better Call Sound** depuis le menu des applications Ubuntu ou via :

```bash
better-call-sound
```

---

## Structure du projet

| Fichier | Rôle |
| --- | --- |
| `zaudio_dsp.c` | Moteur DSP temps réel en C (plugin LADSPA : EQ 10 bandes, compresseur/limiteur, FFT 36 bandes, mémoire partagée) |
| `zaudio.py` | Interface GTK4 / Libadwaita, visualiseur Cairo, contrôle PipeWire/WirePlumber et icône barre supérieure Ubuntu |
| `install.sh` | Compile le moteur DSP et installe l'application, l'icône et le lanceur `.desktop` dans `~/.local/` |
| `uninstall.sh` | Supprime proprement l'application et le lanceur |
| `logo.png` / `zaudio.svg` | Logo de l'interface et icône Ubuntu |

---

## Désinstallation

```bash
./uninstall.sh
```
