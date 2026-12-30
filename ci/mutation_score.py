"""Ocena wyniku mutmut dla etapu 4b (ci/mutation.sh) — wydzielona, żeby miała testy.

Dwie metryki, bo jedna liczba miesza dwie różne rzeczy:
- `tested_percent` = killed / (killed + unlisted + timeouts + unknown) — jakość asercji w kodzie,
  który testy w ogóle wykonują;
- `total_percent` = killed / (killed + unlisted + no_tests + timeouts + unknown) — pełne pokrycie
  mutacyjne zakresu, w którym `no tests` NIE może zniknąć z mianownika.

Mutanty z allowlisty są równoważne z definicji, więc nie zaniżają wyniku. `no tests` jest osobnym
błędem, a domyślna zapadka `--max-no-tests=0` nie pozwala mu wystąpić; `total_percent` ma osobną
bramkę (`--total-minimum`, domyślnie 85%), więc nawet dopuszczony dług nie chowa się w raporcie.
Dodatkowo `--file-minimum MODUŁ=PRÓG` (powtarzalna flaga) wymusza per-plikowy floor, aby słaby
moduł nie ukrywał się za średnią globalną (#340); moduł bez żadnego mutanta jest błędem (fail-closed).
Timeout i nieznany status są twardymi błędami. Każdy przeżyty mutant spoza allowlisty to twardy
błąd, a wpis allowlisty bez uzasadnienia po `#` też jest błędem. Nieaktualne wpisy allowlisty są tylko ostrzeżeniem.
"""

from __future__ import annotations

import argparse
import math
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

KNOWN = frozenset({"killed", "survived", "no tests", "timeout"})
# mutmut 3.x: `ci.foo.x_bar__mutmut_1` albo metoda klasy `ci.foo.xǁClsǁmethod__mutmut_1`.
_MUTANT_SUFFIX_RE = re.compile(r"\.[^.]+__mutmut_\d+$")


def parse_results(text: str) -> dict[str, list[str]]:
    """`mutmut results --all true` -> {status: [nazwa mutanta, ...]}."""
    statuses: dict[str, list[str]] = {}
    for line in text.splitlines():
        if ": " not in line:
            continue
        name, status = line.rsplit(": ", 1)
        statuses.setdefault(status.strip(), []).append(name.strip())
    return statuses


def module_of_mutant(name: str, known_modules: Sequence[str] = ()) -> str:
    """Wyznacza moduł źródłowy mutanta z nazwy mutmut 3.x."""
    for mod in sorted(known_modules, key=len, reverse=True):
        if name.startswith(f"{mod}."):
            return mod
    stripped = _MUTANT_SUFFIX_RE.sub("", name)
    return stripped if stripped != name and stripped else "<unknown>"


def parse_file_minimums(items: Sequence[str]) -> tuple[dict[str, float], list[str]]:
    """Parsuje listę `--file-minimum MODUŁ=PRÓG` (0..100) i zbiera błędy konfiguracji."""
    minimums: dict[str, float] = {}
    errors: list[str] = []
    for raw in items:
        mod, sep, pct_raw = raw.partition("=")
        mod = mod.strip()
        pct_raw = pct_raw.strip()
        if not sep or not mod or not pct_raw:
            errors.append(f"Niepoprawny format --file-minimum {raw!r} (oczekiwano MODUŁ=PRÓG)")
            continue
        if mod in minimums:
            errors.append(f"Duplikat --file-minimum dla modułu '{mod}'")
            continue
        try:
            pct = float(pct_raw)
        except ValueError:
            errors.append(f"Niepoprawny próg --file-minimum dla '{mod}': {pct_raw!r}")
            continue
        if not math.isfinite(pct) or not (0.0 <= pct <= 100.0):
            errors.append(f"Próg --file-minimum dla '{mod}' poza zakresem 0..100: {pct!r}")
            continue
        minimums[mod] = pct
    return minimums, errors


def load_allowlist(path: Path) -> tuple[set[str], list[str]]:
    """Wpisy allowlisty + błędy (wpis bez uzasadnienia po `#`)."""
    allowed: set[str] = set()
    errors: list[str] = []
    if not path.is_file():
        return allowed, errors
    for number, raw in enumerate(path.read_text().splitlines(), 1):
        name, _, reason = raw.partition("#")
        name = name.strip()
        if not name:
            continue
        if not reason.strip():
            errors.append(f"{path}:{number}: brak uzasadnienia po #")
        allowed.add(name)
    return allowed, errors


@dataclass
class Score:
    killed: int = 0
    survived: list[str] = field(default_factory=list)
    allowed: list[str] = field(default_factory=list)
    unlisted: list[str] = field(default_factory=list)
    no_tests: int = 0
    timeouts: int = 0
    unknown: dict[str, int] = field(default_factory=dict)
    stale: list[str] = field(default_factory=list)
    allowlist_errors: list[str] = field(default_factory=list)
    max_no_tests: int = 0
    by_file: dict[str, Score] = field(default_factory=dict)

    @property
    def scored(self) -> int:
        """Mianownik `tested_percent`: bez `no tests` (brak wykonania testów)."""
        return self.killed + len(self.unlisted) + self.timeouts + sum(self.unknown.values())

    @property
    def total_scored(self) -> int:
        """Mianownik `total_percent`: `no tests` jest nieprzetestowanym mutantem i nie znika."""
        return self.scored + self.no_tests

    @property
    def percent(self) -> float:
        return 100.0 * self.killed / self.scored if self.scored else 0.0

    @property
    def total_percent(self) -> float:
        return 100.0 * self.killed / self.total_scored if self.total_scored else 0.0

    def failures(
        self,
        minimum: float,
        total_minimum: float | None = None,
        file_minimums: dict[str, float] | None = None,
    ) -> list[str]:
        out: list[str] = []
        if self.allowlist_errors:
            out.append("Allowlista bez uzasadnienia:\n" + "\n".join(self.allowlist_errors))
        if self.scored == 0:
            out.append("Brak mutantów w zakresie — sprawdź sekcję [mutmut] w setup.cfg")
        if self.no_tests > self.max_no_tests:
            out.append(
                f"{self.no_tests} mutantów bez testów > dopuszczalne {self.max_no_tests} "
                "— nie mogą wypadać z progu ani udawać sukcesu"
            )
        if self.unknown:
            detail = ", ".join(f"{status}={count}" for status, count in sorted(self.unknown.items()))
            out.append(f"Nieznane statusy mutmut ({detail}) — nie mogą po cichu wypadać z progu")
        if self.timeouts:
            out.append(f"{self.timeouts} mutantów przekroczyło timeout — testy się zawieszają")
        if self.unlisted:
            out.append(f"{len(self.unlisted)} przeżyłych mutantów spoza allowlisty — dopisz test albo uzasadnij wpis")
        if self.scored and self.percent < minimum:
            out.append(f"Wynik mutacji {self.percent:.1f}% < {minimum:g}%")
        if total_minimum is not None and self.total_scored and self.total_percent < total_minimum:
            out.append(
                f"Wynik całości (z no tests) {self.total_percent:.1f}% < {total_minimum:g}% "
                "— nieprzetestowane mutanty nie mogą wypadać z progu"
            )
        for mod, floor in sorted((file_minimums or {}).items()):
            file_score = self.by_file.get(mod)
            if file_score is None or file_score.total_scored == 0:
                out.append(f"Próg per-plik '{mod}': brak mutantów w zakresie — sprawdź setup.cfg / nazwę modułu")
                continue
            if file_score.scored and file_score.percent < floor:
                out.append(f"Wynik mutacji [{mod}] {file_score.percent:.1f}% < {floor:g}%")
            if file_score.total_percent < floor:
                out.append(f"Wynik całości [{mod}] (z no tests) {file_score.total_percent:.1f}% < {floor:g}%")
        return out


def evaluate(
    statuses: dict[str, list[str]],
    allowed: set[str],
    allowlist_errors: list[str],
    max_no_tests: int = 0,
    known_modules: Sequence[str] = (),
) -> Score:
    survived = statuses.get("survived", [])
    per_file_statuses: dict[str, dict[str, list[str]]] = {}
    for status, names in statuses.items():
        for name in names:
            mod = module_of_mutant(name, known_modules)
            per_file_statuses.setdefault(mod, {}).setdefault(status, []).append(name)

    by_file: dict[str, Score] = {}
    for mod, mod_statuses in sorted(per_file_statuses.items()):
        mod_survived = mod_statuses.get("survived", [])
        by_file[mod] = Score(
            killed=len(mod_statuses.get("killed", [])),
            survived=mod_survived,
            allowed=[name for name in mod_survived if name in allowed],
            unlisted=[name for name in mod_survived if name not in allowed],
            no_tests=len(mod_statuses.get("no tests", [])),
            timeouts=len(mod_statuses.get("timeout", [])),
            unknown={status: len(names) for status, names in mod_statuses.items() if status not in KNOWN},
        )

    return Score(
        killed=len(statuses.get("killed", [])),
        survived=survived,
        allowed=[name for name in survived if name in allowed],
        unlisted=[name for name in survived if name not in allowed],
        no_tests=len(statuses.get("no tests", [])),
        timeouts=len(statuses.get("timeout", [])),
        unknown={status: len(names) for status, names in statuses.items() if status not in KNOWN},
        stale=sorted(allowed - set(survived)),
        allowlist_errors=allowlist_errors,
        max_no_tests=max_no_tests,
        by_file=by_file,
    )


def render(
    score: Score,
    minimum: float,
    total_minimum: float | None = None,
    file_minimums: dict[str, float] | None = None,
) -> str:
    modules = sorted(score.by_file) if score.by_file else []
    scope_label = ", ".join(f"`{m}`" for m in modules) if modules else "`setup.cfg`"
    lines = [
        f"### Mutacje Pythona (mutmut, {scope_label})",
        "",
        "| Zabite | Przeżyły | z allowlisty | spoza allowlisty | Bez testów | Timeout | "
        "Pokryte % | Całość % | Próg | Próg całości | Max no-tests |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
        f"| {score.killed} | {len(score.survived)} | {len(score.allowed)} | {len(score.unlisted)} | "
        f"{score.no_tests} | {score.timeouts} | **{score.percent:.1f}%** | {score.total_percent:.1f}% | "
        f"{minimum:g}% | {f'{total_minimum:g}%' if total_minimum is not None else '—'} | {score.max_no_tests} |",
        "",
    ]
    if score.by_file:
        floors = file_minimums or {}
        lines += [
            "#### Wynik per plik",
            "",
            "| Moduł | Zabite | z allowlisty | spoza allowlisty | Bez testów | Pokryte % | Całość % | Próg |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for mod, fs in sorted(score.by_file.items()):
            floor_text = f"{floors[mod]:g}%" if mod in floors else "—"
            lines.append(
                f"| `{mod}` | {fs.killed} | {len(fs.allowed)} | {len(fs.unlisted)} | {fs.no_tests} | "
                f"{fs.percent:.1f}% | {fs.total_percent:.1f}% | {floor_text} |"
            )
        lines.append("")
    if score.unlisted:
        lines += ["Przeżyłe mutanty **spoza allowlisty** (dopisz test albo uzasadnij w allowliście):", ""]
        lines += [f"- `{name}`" for name in score.unlisted]
        lines.append("")
    if score.allowed:
        lines += ["Przeżyłe mutanty z allowlisty (równoważne):", ""]
        lines += [f"- `{name}`" for name in score.allowed]
        lines.append("")
    if score.stale:
        lines += ["Allowlista nieaktualna — te mutanty już nie przeżywają (usuń wpisy):", ""]
        lines += [f"- `{name}`" for name in score.stale]
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True, help="wyjście mutmut results --all true")
    parser.add_argument("--allowlist", type=Path, required=True)
    parser.add_argument("--minimum", type=float, default=85.0)
    parser.add_argument(
        "--total-minimum",
        type=float,
        default=85.0,
        help="Osobny próg total_percent (no tests w mianowniku); domyślnie 85%%",
    )
    parser.add_argument(
        "--max-no-tests",
        type=int,
        default=0,
        help="Dopuszczalna liczba mutantów 'no tests' (zapadka; 0 = twardy zakaz)",
    )
    parser.add_argument(
        "--file-minimum",
        action="append",
        default=[],
        metavar="MODUŁ=PRÓG",
        help="Per-plikowy próg mutacji (np. ci.deployment_vars=85); można powtarzać",
    )
    parser.add_argument("--summary", type=Path, help="zapisz markdown tutaj")
    args = parser.parse_args(argv)

    file_minimums, floor_errors = parse_file_minimums(args.file_minimum)
    if floor_errors:
        for message in floor_errors:
            print(f"BŁĄD: {message}", file=sys.stderr)
        return 2

    allowed, allowlist_errors = load_allowlist(args.allowlist)
    score = evaluate(
        parse_results(args.results.read_text()),
        allowed,
        allowlist_errors,
        args.max_no_tests,
        known_modules=tuple(file_minimums),
    )
    text = render(score, args.minimum, args.total_minimum, file_minimums=file_minimums)
    print(text)
    if args.summary:
        args.summary.write_text(text)
    failures = score.failures(args.minimum, args.total_minimum, file_minimums=file_minimums)
    for message in failures:
        print(f"BŁĄD: {message}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
