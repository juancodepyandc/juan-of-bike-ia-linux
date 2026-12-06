#!/usr/bin/env python3
"""Outil Colab (google-colab-cli) sous un PROFIL de compte Google distinct, sans toucher au compte par défaut.

L'outil range un seul jeton (trousseau : service « google-colab-cli », entrée « oauth_token ») et ses réglages sous
~/.config/colab-cli : deux comptes s'écraseraient. Ce lanceur donne à chaque profil sa propre entrée de trousseau
(« oauth_token:<profil> ») et son propre dossier de réglages et de sessions, puis appelle l'outil normalement.

    ~/.venvs/colab-cli/bin/python scripts/colab_profil.py g4 sessions      # première fois : connexion du compte
    ~/.venvs/colab-cli/bin/python scripts/colab_profil.py g4 new --gpu G4

Le profil « defaut » est l'outil sans changement (même jeton que « colab » tout court).
"""
import os
import re
import sys
from pathlib import Path


def main():
    if len(sys.argv) < 2 or not re.fullmatch(r"[a-z0-9_-]{1,32}", sys.argv[1]):
        sys.exit("usage: colab_profil.py PROFIL commande-colab…  (PROFIL en minuscules, chiffres, - ou _)")
    profil = sys.argv.pop(1)
    if profil != "defaut":
        maison = Path.home() / ".config" / "colab-profils" / profil
        (maison / ".config" / "colab-cli").mkdir(parents=True, exist_ok=True, mode=0o700)
        os.environ["HOME"] = str(maison)          # réglages et sessions du profil (expanduser lit HOME)
        from colab_cli import auth
        auth.KEYRING_USERNAME = f"oauth_token:{profil}"
        auth.LEGACY_TOKEN_PATH = str(maison / ".config" / "colab-cli" / "token.json") \
            if hasattr(auth, "LEGACY_TOKEN_PATH") else None
    from colab_cli.cli import main as colab_main
    sys.argv[0] = "colab"
    sys.exit(colab_main())


if __name__ == "__main__":
    main()
