"""Kontrolowany, nieszkodliwy fixture do testu adnotacji Code scanning (#257). NIE do scalenia.

Plik nie jest importowany ani wykonywany; istnieje wyłącznie po to, by semgrep zgłosił znalezisko
w zmienionej linii PR i by sprawdzić, czy GitHub pokazuje adnotację w diffie.
"""

import subprocess


def canary(command: str) -> int:
    return subprocess.call(command, shell=True)
