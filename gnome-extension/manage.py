"""Installation facultative du curseur GNOME pour l’utilisateur courant."""
import json
from pathlib import Path
import shutil
import subprocess
import sys

from gi.repository import Gio, GLib

SOURCE = Path(__file__).resolve().parent
METADATA = json.loads((SOURCE / "metadata.json").read_text())
UUID = METADATA["uuid"]
DEST = Path(GLib.get_user_data_dir()) / "gnome-shell" / "extensions" / UUID
FILES = ("extension.js", "metadata.json")


def configure(enabled):
    # GNOME ne découvre les nouvelles extensions locales qu'au chargement du Shell.
    settings = Gio.Settings.new("org.gnome.shell")
    for key in ("disabled-extensions", "enabled-extensions"):
        current = settings.get_strv(key)
        updated = [item for item in current if item != UUID]
        if enabled and key == "enabled-extensions":
            updated.append(UUID)
        if current != updated and not settings.set_strv(key, updated):
            raise SystemExit(f"Impossible de modifier {key}.")
    Gio.Settings.sync()
    if enabled and settings.get_boolean("disable-user-extensions"):
        print("Les extensions utilisateur sont désactivées dans GNOME.")


def install():
    if not shutil.which("gnome-shell"):
        raise SystemExit("GNOME Shell absent. Le menu standard reste disponible.")
    version = subprocess.check_output(["gnome-shell", "--version"], text=True).split()[-1]
    if version.split(".")[0] not in METADATA["shell-version"]:
        raise SystemExit(f"GNOME {version} non testé. Le menu standard reste disponible.")
    DEST.mkdir(parents=True, exist_ok=True)
    for filename in FILES:
        shutil.copyfile(SOURCE / filename, DEST / filename)
    configure(True)
    print("Curseur installé. Déconnectez-vous puis reconnectez-vous pour le charger.")


def remove():
    if not DEST.exists():
        return
    configure(False)
    for filename in FILES:
        (DEST / filename).unlink(missing_ok=True)
    if not any(DEST.iterdir()):
        DEST.rmdir()
    print("Curseur GNOME retiré.")


if __name__ == "__main__":
    if sys.argv[1:] == ["install"]:
        install()
    elif sys.argv[1:] == ["remove"]:
        remove()
    else:
        raise SystemExit("Usage: python3 gnome-extension/manage.py install|remove")
