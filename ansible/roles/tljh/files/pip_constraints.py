#!/usr/bin/env python3
"""Wygeneruj wąski PIP_CONSTRAINT dla realnie dryfujących pakietów TLJH (#421).

Szeroki constraint z całej sekcji conda zawiera pakiety conda-only/systemowe
(`_libgcc_mutex`, `python`, `pip`, ...), których pip nie potrafi sparsować jako
requirements. Dlatego pinujemy TYLKO znane tranzytywne pakiety z PyPI, które
dryfowały między TLJH a lockiem: idna, truststore, httpcore(2), httpx(2).

Lock ma dwa działy: conda (`name=version`) i pip (`name==version`). Dla allowlisty
czytamy oba; wpis pip ma pierwszeństwo nad conda dla tej samej nazwy.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Pakiety, które bootstrap TLJH potrafi wciągnąć z PyPI w wersji spoza locka.
DRIFT_ALLOWLIST = frozenset({"httpcore", "httpcore2", "httpx", "httpx2", "idna", "truststore"})


def constraints(text: str) -> list[str]:
    pins: dict[str, str] = {}
    in_pip = False
    for raw in text.splitlines():
        line = raw.rstrip()
        if line.startswith("  - pip:"):
            in_pip = True
            continue
        if line.startswith("  - "):
            in_pip = False
            entry = line[4:].strip()
            if not entry or entry.startswith("#"):
                continue
            name, sep, version = entry.partition("=")
            if sep and version:
                name = name.strip()
                version = version.split("=")[0].strip()
                if name.lower() in DRIFT_ALLOWLIST and version:
                    pins[name] = f"{name}=={version}"
            continue
        if in_pip and line.startswith("      - "):
            entry = line[8:].strip()
            if not entry or entry.startswith("#"):
                continue
            name, sep, version = entry.partition("==")
            if sep and version:
                name = name.strip()
                version = version.strip()
                if name.lower() in DRIFT_ALLOWLIST and version:
                    pins[name] = f"{name}=={version}"
    return [pins[name] for name in sorted(pins)]


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("użycie: pip_constraints.py LOCK OUTPUT", file=sys.stderr)
        return 2
    source, destination = Path(argv[1]), Path(argv[2])
    destination.write_text("\n".join(constraints(source.read_text(encoding="utf-8"))) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
