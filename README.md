<p align="center">
  <img src="logo.png" alt="Better Call Sound" width="320" />
</p>

<h1 align="center">Better Call Sound</h1>

<p align="center">
  <strong>Égaliseur audio système 10 bandes en temps réel pour Ubuntu (PipeWire) avec mode Dialogues / Anti-Explosions et Studio de Thèmes multi-styles.</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Ubuntu-22.10%2B-E95420?style=flat-square&logo=ubuntu&logoColor=white" alt="Ubuntu" />
  <img src="https://img.shields.io/badge/Audio-PipeWire-4A90E2?style=flat-square" alt="PipeWire" />
  <img src="https://img.shields.io/badge/UI-GTK4%20%2F%20Libadwaita-2E7D32?style=flat-square" alt="GTK4" />
  <img src="https://img.shields.io/badge/DSP-C%20%2F%20LADSPA-555555?style=flat-square" alt="C DSP" />
  <a href="https://github.com/Chrisnox-209/better-call-sound/releases/tag/v2.3.0">
    <img src="https://img.shields.io/badge/Release-v2.3.0-E95420?style=flat-square" alt="Release v2.3.0" />
  </a>
</p>

<p align="center">
  <img src="screenshots/app-ubuntu-dark.jpg" alt="Better Call Sound — Ubuntu Dark" width="820" />
</p>

---

## Galerie des thèmes (14 thèmes + Studio de Thèmes)

**Better Call Sound** embarque un **Studio de Thèmes** complet (changement instantané sans coupure audio + créateur de thèmes JSON dans `~/.config/zaudio/themes/`) et **14 thèmes** aux styles visuels dédiés :

| Sumi-e (Encre japonaise) | Studio 76 (Analogique 70s) |
| :---: | :---: |
| ![Sumi-e](screenshots/app-sumi-e.jpg) | ![Studio 76](screenshots/app-studio-76.jpg) |

| Pop Comic | Nébuleuse |
| :---: | :---: |
| ![Pop Comic](screenshots/app-pop-comic.jpg) | ![Nébuleuse](screenshots/app-nebuleuse.jpg) |

| Steampunk Tubes | Winamp CRT Retro |
| :---: | :---: |
| ![Steampunk Tubes](screenshots/app-steampunk-tubes.jpg) | ![Winamp CRT Retro](screenshots/app-winamp-crt-v2.jpg) |

> **Autres thèmes intégrés** : `Ubuntu Dark (Défaut)`, `Gaming Carbon`, `RGB Gamer`, `Cyber Sci-Fi`, `Synthwave Outrun`, `Hi-Fi Vintage`, `Clean Light`, `Windows XP Luna` + création/import/export de thèmes personnalisés (`.json`).

---

## Pourquoi Better Call Sound ?

Sur **Netflix**, **YouTube** ou dans les films d'action, les explosions et la musique sont souvent beaucoup trop fortes par rapport aux dialogues. **Better Call Sound** règle ce problème sur tout votre système Ubuntu grâce à :

- Un **égaliseur 10 bandes en temps réel** (`31 Hz` à `16 kHz`) + **Preamp** (`-12 dB` à `+12 dB`).
- Un **compresseur dynamique / limiteur anti-explosions** intégré (`Limiter`) avec **GR Meter en direct** qui réduit automatiquement les pics trop forts tout en gardant les voix claires et audibles.
- **Zéro coupure, zéro pause** : un moteur DSP natif en C communique en mémoire partagée (`/dev/shm`), donc vos films ne se mettent jamais en pause quand vous ajustez les curseurs.

---

## Fonctionnalités

- **Égaliseur 10 bandes temps réel** : `31 Hz` à `16 kHz` + **édition directe à la souris sur la courbe du spectre**.
- **Anti-Explosions + GR Meter en direct** : curseur d'intensité (`0 %` – `100 %`) et jauge visuelle de réduction de gain (`-dB`) en temps réel.
- **Studio de Thèmes** : 14 thèmes aux interfaces dédiées (VU-mètres à aiguilles, potentiomètres rotatifs alu brossé, tubes à vide, écran CRT, paysage Sumi-e, cases BD, ondes Nébuleuse…) + créateur visuel & import/export `.json`.
- **Contrôle audio complet + Hot-plug automatique** :
  - Sélection de la **Sortie audio** (largeur fixe), **Volume général** (`0 %` – `150 %`), **Muet** et **Balance Gauche / Droite (`G` / `Centre` / `D`)**.
  - Sélection du **Micro**, **Volume micro** (`0 %` – `150 %`) et **Muet**.
  - Détection automatique des périphériques USB / Bluetooth branchés ou débranchés.
- **Mixeur par application** (onglet **Mixeur**) : volume indépendant (`0 %` – `150 %`) et muet pour chaque application en lecture (Brave, Discord, Spotify, VLC…).
- **Traitement Micro en temps réel** (onglet **Micro**) : **Noise Gate** (seuil réglable), **Filtre vocal** (anti-souffle 85 Hz + clarté voix), **Gain vocal**, **VU-mètre en direct** et **Retour micro / Sidetone** (`S'écouter en direct`).
- **Paramètres (`⚙`)** : **Démarrage automatique avec Ubuntu** (`--minimized`) et **Profils automatiques par application** (ex. VLC → `Dialogues (Netflix)`, Spotify → `Bass Boost`).
- **Préréglages intégrés & personnalisés** : `Dialogues (Netflix)`, `Dialogues forts`, `Mode nuit`, `Bass Boost (Custom)`, `Cinéma équilibré`, `Normal (à plat)` + **Ajouter / Renommer / Supprimer / Importer / Exporter (`.json`)**.
- **Effets intégrés** : `Bass Enhancer`, `Stereo Widener`, `Limiter`.
- **Icône dans la barre supérieure Ubuntu** — Un clic droit permet de choisir la **Sortie audio** et la **Source micro**. Les noms sont abrégés dans le menu pour conserver sa largeur. Les noms complets restent disponibles dans les listes de la fenêtre principale. Juste sous **Source micro**, la commande **Régler le volume…** affiche le pourcentage actuel et ouvre un petit panneau avec un curseur de 0 à 150 % et un bouton **Muet**. Un clic ailleurs ou la touche Échap le referme. La molette sur l’icône ajuste le volume point par point. Ces commandes restent disponibles quand la fenêtre est masquée.

---

## Prérequis (Ubuntu)

- **PipeWire** (`pipewire`, `pw-dump`, `wpctl`, `pw-loopback` — inclus par défaut sur Ubuntu 22.10+)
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

### Option 2 — Depuis la dernière version stable

Téléchargez l'archive [`better-call-sound-v2.3.0-ubuntu.tar.gz`](https://github.com/Chrisnox-209/better-call-sound/releases/tag/v2.3.0), puis :

```bash
tar -xzf better-call-sound-v2.3.0-ubuntu.tar.gz
./install.sh
```

Une fois installé, ouvrez **Better Call Sound** depuis le menu des applications Ubuntu ou via :

```bash
better-call-sound
```

---

## Curseur dans le menu Ubuntu (facultatif)

Avec **GNOME Shell 50** et **Ubuntu AppIndicators**, le curseur de la sortie sélectionnée apparaît juste sous **Source micro** dans le menu du clic droit. Faites-le glisser pour régler le volume de 0 à 150 %. Le menu reste ouvert et la zone au-delà de 100 % correspond à une amplification.

Pour installer l’application et le curseur depuis le dossier contenant `gnome-extension/`, utilisez la commande suivante.

```bash
./install.sh --gnome-volume
```

Vérifiez que l’interrupteur général de l’application **Extensions** est activé, puis déconnectez-vous et reconnectez-vous pour charger **Better Call Sound — Volume**. L’installation standard avec `./install.sh` ne modifie pas les extensions GNOME. Si le curseur est absent, **Régler le volume…** ouvre le petit panneau de volume.

Pour retirer uniquement le curseur et conserver l’application, lancez `python3 gnome-extension/manage.py remove`. La désinstallation complète avec `./uninstall.sh` retire aussi l’extension.

---

## Structure du projet

| Fichier | Rôle |
| --- | --- |
| `zaudio_dsp.c` | Moteur DSP temps réel en C (plugin LADSPA dual : EQ 10 bandes, balance L/R, compresseur/GR Meter, FFT 36 bandes + Noise Gate & filtre vocal micro) |
| `zaudio.py` | Interface GTK4 / Libadwaita, vues dédiées par thème, VU-mètres/potentiomètres Cairo, mixeur, micro, autostart et icône barre supérieure |
| `themes.py` | Moteur de thèmes multi-styles (14 thèmes intégrés + gestion JSON dans `~/.config/zaudio/themes/`) |
| `gnome-extension/` | Curseur facultatif dans le menu Ubuntu et script d’installation pour l’utilisateur courant |
| `install.sh` / `uninstall.sh` | Compilation du DSP et installation/désinstallation complète sur Ubuntu (`~/.local/`) |
| `screenshots/` | Captures d'écran des différents thèmes pour la documentation |

---

## Désinstallation

```bash
./uninstall.sh
```
