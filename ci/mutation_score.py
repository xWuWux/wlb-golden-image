"""Ocena wyniku mutmut dla etapu 4b (ci/mutation.sh) — wydzielona, żeby miała testy.

Dwie metryki, bo jedna liczba miesza dwie różne rzeczy:
- `tested_percent` = killed / (killed + unlisted + timeouts + unknown) — jakość asercji w kodzie,
  który testy w ogóle wykonują;
- `total_percent` = killed / (killed + unlisted + no_tests + timeouts + unknown) — pełne pokrycie
  mutacyjne zakresu, w którym `no tests` NIE może zniknąć z mianownika.

Mutanty z allowlisty są równoważne z definicji, więc nie zaniżają wyniku. `no tests` jest osobnym
błędem, a domyślna zapadka `--max-no-tests=0` nie pozwala mu wystąpić; `total_percent` ma osobną
bramkę (`--total-minimum`, domyślnie 85%), więc nawet dopuszczony dług nie chowa się w raporcie.
Timeout i nieznany status są twardymi błędami. Każdy przeżyty mutant spoza allowlisty to twardy
błąd, a wpis allowlisty bez uzasadnienia po `#` też jest błędem. Nieaktualne wpisy allowlisty są tylko ostrzeżeniem.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from pathlib import Path

KNOWN = frozenset({"killed", "survived", "no tests", "timeout"})


def parse_results(text: str) -> dict[str, list[str]]:
    """`mutmut results --all true` -> {status: [nazwa mutanta, ...]}."""
    statuses: dict[str, list[str]] = {}
    for line in text.splitlines():
        if ": " not in line:
            continue
        name, status = line.rsplit(": ", 1)
        statuses.setdefault(status.strip(), []).append(name.strip())
    return statuses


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

    def failures(self, minimum: float, total_minimum: float | None = None) -> list[str]:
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
        return out


def evaluate(
    statuses: dict[str, list[str]],
    allowed: set[str],
    allowlist_errors: list[str],
    max_no_tests: int = 0,
) -> Score:
    survived = statuses.get("survived", [])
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
    )


def render(score: Score, minimum: float, total_minimum: float | None = None) -> str:
    lines = [
        "### Mutacje Pythona (mutmut, `ci/verify_platform_images.py`)",
        "",
        "| Zabite | Przeżyły | z allowlisty | spoza allowlisty | Bez testów | Timeout | "
        "Pokryte % | Całość % | Próg | Próg całości | Max no-tests |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
        f"| {score.killed} | {len(score.survived)} | {len(score.allowed)} | {len(score.unlisted)} | "
        f"{score.no_tests} | {score.timeouts} | **{score.percent:.1f}%** | {score.total_percent:.1f}% | "
        f"{minimum:g}% | {f'{total_minimum:g}%' if total_minimum is not None else '—'} | {score.max_no_tests} |",
        "",
    ]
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
    parser.add_argument("--summary", type=Path, help="zapisz markdown tutaj")
    args = parser.parse_args(argv)

    allowed, allowlist_errors = load_allowlist(args.allowlist)
    score = evaluate(parse_results(args.results.read_text()), allowed, allowlist_errors, args.max_no_tests)
    text = render(score, args.minimum, args.total_minimum)
    print(text)
    if args.summary:
        args.summary.write_text(text)
    failures = score.failures(args.minimum, args.total_minimum)
    for message in failures:
        print(f"BŁĄD: {message}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
