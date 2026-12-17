#!/usr/bin/env python3
"""Wygeneruj PIP_CONSTRAINT z locka Pythona, także dla pakietów z sekcji conda (#421).

Lock conda ma dwa działy: conda (`name=version`) i pip (`name==version`). Bootstrap TLJH
instaluje część pakietów pip-em, więc ograniczenia muszą obejmować OBA działy — inaczej
pakiety migrujące pip<->conda (np. idna, truststore) mogą ominąć pin. Wpis pip ma
pierwszeństwo nad conda dla tej samej nazwy, bo jest bliższy faktycznej instalacji pip.
"""

from __future__ import annotations

import sys
from pathlib import Path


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
                if name and version:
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
                if name and version:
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
