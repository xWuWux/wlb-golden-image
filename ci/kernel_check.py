#!/usr/bin/env python3
"""Twarde kryterium etapu 5 (#9): w obrazie jest dokładnie jedno jądro.

Czyta kopię /var/lib/dpkg/status z VM testowej (ci/integration.sh zapisuje ją jako dpkg-status) i
dla każdej rodziny (linux-image/modules/modules-extra/headers/tools) liczy wersje faktycznie
zainstalowanych pakietów. Zwraca kod !=0, gdy:
  (a) dpkg-status jest nieczytelny/brak — fail-closed jak image_sca po #129 (brak artefaktu nie jest
      „pomijam”: bez niego kryterium jest nieweryfikowalne). Nieczytelny = także niepoprawne UTF-8:
      dekodowanie jest ścisłe, bez `errors="replace"`, żeby uszkodzony plik nie wyglądał na poprawny,
  (b) brak zainstalowanego linux-image (0 wersji) — obraz bez jądra albo niepełny dpkg-status,
  (c) którakolwiek rodzina ma więcej niż jedną wersję.
Meta-pakiety bez wersji (linux-image-virtual, linux-tools-common itd.) są pomijane. Pakiety
`linux-image-unsigned-<abi>-<flavour>` są rozpoznawane jak wariant podpisany (rodzina `linux-image`).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

FAMILIES = ("linux-image", "linux-modules", "linux-modules-extra", "linux-headers", "linux-tools")
# linux-image-6.8.0-142-generic / linux-image-unsigned-6.8.0-142-generic / linux-tools-6.8.0-142
# -> rodzina + wersja "6.8.0-142" (wariant modules-extra przed modules; opcjonalny prefiks unsigned-
# dla obrazów, które Canonical publikuje bez podpisu).
VER = re.compile(r"^(linux-(?:image|modules-extra|modules|headers|tools))-(?:unsigned-)?(\d[\d.]*-\d+)(?:-\w+)?$")


def installed_versions(status_text: str) -> dict[str, set[str]]:
    """Mapa rodzina -> zbiór wersji zainstalowanych (Status: install ok installed) pakietów jądra."""
    found: dict[str, set[str]] = {f: set() for f in FAMILIES}
    pkg = ""
    installed = False
    for line in [*status_text.splitlines(), ""]:  # pusta linia na końcu domyka ostatnią stanzę
        if line.startswith("Package:"):
            pkg = line.split(":", 1)[1].strip()
            installed = False
        elif line.startswith("Status:"):
            installed = "install ok installed" in line
        elif line == "":
            if pkg and installed:
                m = VER.match(pkg)
                if m:
                    found[m.group(1)].add(m.group(2))
            pkg = ""
            installed = False
    return found


def check(status_text: str) -> tuple[dict[str, set[str]], list[tuple[str, list[str]]]]:
    """Zwraca (wersje wg rodziny, problemy=[(rodzina, posortowane wersje)] gdzie >1 wersja)."""
    vers = installed_versions(status_text)
    problems = [(f, sorted(v)) for f, v in vers.items() if len(v) > 1]
    return vers, problems


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("użycie: kernel_check.py <dpkg-status>", file=sys.stderr)
        return 2
    try:
        text = Path(argv[1]).read_text(encoding="utf-8")
    except OSError as exc:
        print(f"BŁĄD: brak dpkg-status ({exc.strerror}) — kryterium niemożliwe (#9)", file=sys.stderr)
        return 1
    except UnicodeDecodeError as exc:
        print(
            f"BŁĄD: nieczytelny dpkg-status (UTF-8: {exc.reason} @ bajt {exc.start}) — kryterium niemożliwe (#9)",
            file=sys.stderr,
        )
        return 1
    vers, problems = check(text)
    for fam in FAMILIES:
        v = sorted(vers[fam])
        print(f"{fam}: {', '.join(v) if v else 'brak'}")
    for fam, v in problems:
        print(f"BŁĄD: wiele wersji {fam}: {', '.join(v)}")
    if not vers["linux-image"]:
        print(
            "BŁĄD: brak zainstalowanego linux-image (0 wersji) — obraz bez jądra albo niepełny dpkg-status",
            file=sys.stderr,
        )
        return 1
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
