#!/usr/bin/env python3
"""Deterministyczna weryfikacja istnienia ZADEKLAROWANYCH pakietów w oficjalnych rejestrach.

Łapie zmyślone (wyhalucynowane przez LLM) nazwy pakietów w manifestach obrazu WLB, ZANIM
trafią do budowy (etap 5) albo code review. Część kodu/manifestów powstaje z pomocą LLM, a te
potrafią podać nieistniejącą nazwę pakietu — deterministyczne odpytanie rejestru to wychwytuje.

Zasady:
- BRAK zapytań do LLM. Tylko HTTPS do oficjalnych rejestrów. Powtarzalne i bezstanowe (HEAD/GET,
  bez instalacji). fail-closed: nierozwiązany błąd rejestru po ponowieniach = błąd (exit 1).
- Zakres WLB: Python (conda-forge + PyPI z envs/python/environment.yml), R (CRAN wg snapshotu
  Posit + fallback GitHub z envs/r/hades-packages.txt), apt/OS (zadania ansible.builtin.apt/apt
  w ansible/roles/**/tasks/*.yml i ansible/*.yml). Ansible Galaxy NIE jest w WLB używany (brak
  requirements.yml, role lokalne) -> poza zakresem. Pakiety spoza archiwum (PPA/.deb, np.
  DBeaver #271) wyciszamy allowlistą ci/linux-package-allowlist.txt z uzasadnieniem — bez
  fałszywych braków. Sprawdzamy MANIFESTY INTENCJI (pisane ręcznie/LLM), nie wygenerowane locki
  (environment.lock.yml/renv.lock) — tam halucynacja i tak wywaliłaby build.

APT: oracle to oficjalny indeks `Packages.xz` Ubuntu noble (pockets noble/updates/security,
wszystkie komponenty, amd64). Sprawdzamy zbiór nazw — także wirtualnych z pola `Provides:`
(np. mail-transport-agent) — zamiast pojedynczych stron Launchpada, bo przy ~80 pakietach na
PR Launchpad zaczyna ograniczać ruch i pojedyncze zapytania timeoutują. Jednorazowe pobranie
indeksu (~25 MB, dekompresja w pamięci) jest deterministyczne, szybkie i odporne na limity.
URL w raporcie nadal wskazuje stronę Launchpada: człowiek może zweryfikować pakiet klikiem.

CRAN: istnienie sprawdzamy w crandb.r-pkg.org (indeks CRAN, ~0,2 s/pakiet). Strona
packagemanager.posit.co/.../web/packages/{name}/ zwraca 404 dla wszystkich pakietów (także
ggplot2/dplyr), a snapshotowy indeks PACKAGES jest zbyt duży, by pobierać go na każdym PR.
Snapshot z r_cran_snapshot_date pozostaje w raporcie — pokazuje, co realnie instaluje obraz.
"""

from __future__ import annotations

import argparse
import lzma
import re
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, unquote

import yaml

_UA = {"User-Agent": "wlb-package-existence-check"}
_TRANSIENT = {0, 429, 500, 502, 503, 504}  # 0 = błąd transportu/timeout
_PRESENT = {200, 301, 302}
_ABSENT = {404, 410}

# URL = Callable przyjmujący adres i zwracający kod HTTP; wstrzykiwany w testach (offline).
Fetch = Callable[[str], int]

PYPI = "https://pypi.org/pypi/{name}/json"
CONDA = "https://api.anaconda.org/package/conda-forge/{name}"
CRAN_WEB = "https://crandb.r-pkg.org/{name}"
GITHUB = "https://api.github.com/repos/{repo}"
# URL w raporcie (człowiek weryfikuje pakiet klikiem). Samo istnienie sprawdzamy wobec
# indeksu Packages (LINUX_INDEXES) — Launchpad przy ~80 pakietach na PR rate-limituje zapytania.
LINUX = "https://launchpad.net/ubuntu/noble/amd64/{name}"
_LINUX_PREFIX = "https://launchpad.net/ubuntu/noble/amd64/"
_LINUX_ARCHIVE = "https://archive.ubuntu.com/ubuntu"
_LINUX_SECURITY = "https://security.ubuntu.com/ubuntu"
LINUX_INDEXES = tuple(
    f"{base}/dists/{pocket}/{component}/binary-amd64/Packages.xz"
    for pocket, base in (
        ("noble", _LINUX_ARCHIVE),
        ("noble-updates", _LINUX_ARCHIVE),
        ("noble-security", _LINUX_SECURITY),
    )
    for component in ("main", "universe", "restricted", "multiverse")
)

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*")
_APT_MODULES = ("apt", "ansible.builtin.apt")
_TASK_LISTS = ("block", "rescue", "always", "tasks", "pre_tasks", "post_tasks", "handlers")
_APT_NAME = re.compile(r"^(?P<name>[A-Za-z0-9][A-Za-z0-9+.-]*)(?::[A-Za-z0-9-]+)?(?:=.*)?$")
_JINJA_ITEM = re.compile(r"^\s*\{\{\s*item(?:\.([A-Za-z_][A-Za-z0-9_]*))?\s*\}\}\s*$")


@dataclass(frozen=True)
class Pkg:
    ecosystem: str  # "PyPI" | "conda-forge" | "CRAN"
    name: str
    source: str  # plik manifestu
    url: str  # endpoint istnienia w rejestrze głównym
    fallback_url: str | None = None  # np. repo GitHub dla pakietów OHDSI/HADES


@dataclass(frozen=True)
class Finding:
    pkg: Pkg
    reason: str


def default_fetch(url: str, timeout: float = 10.0) -> int:
    """Zwraca kod HTTP (0 = błąd transportu/timeout). Nie czyta treści — tylko istnienie."""
    # API Anaconda dla dużych pakietów (np. pyarrow) odpowiada 20-30 s, a przy obciążeniu
    # przekraczało 45 s — fałszywe "rejestr nieosiągalny" (fail-closed) blokowało PR-y (#317).
    # 90 s pokrywa zmierzony rozrzut (15-30 s) z zapasem na wolniejszy runner CI.
    if "api.anaconda.org" in url:
        timeout = max(timeout, 90.0)
    req = urllib.request.Request(url, method="HEAD", headers=_UA)
    try:
        # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310
            return resp.status
    except urllib.error.HTTPError as err:
        if err.code == 405:  # rejestr nie wspiera HEAD -> spróbuj GET
            try:
                get = urllib.request.Request(url, method="GET", headers=_UA)
                # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
                with urllib.request.urlopen(get, timeout=timeout) as resp:  # nosec B310
                    return resp.status
            except urllib.error.HTTPError as gerr:
                return gerr.code
            except (urllib.error.URLError, TimeoutError, OSError):
                return 0
        return err.code
    except (urllib.error.URLError, TimeoutError, OSError):
        return 0


def exists(url: str, fetch: Fetch, retries: int = 3, backoff: float = 0.5) -> bool | None:
    """True = istnieje; False = 404/410 (brak); None = nierozwiązane po ponowieniach (fail-closed)."""
    for attempt in range(retries):
        code = fetch(url)
        if code in _PRESENT:
            return True
        if code in _ABSENT:
            return False
        if code not in _TRANSIENT:  # nieoczekiwany kod (np. 401/403) — nie zgadujemy, fail-closed
            return None
        if attempt < retries - 1:
            time.sleep(backoff * (2**attempt))
    return None


def _bare(spec: str) -> str:
    """Nazwa pakietu bez ograniczeń wersji/markerów ('urllib3>=2.7.0' -> 'urllib3')."""
    match = _NAME.match(spec.strip())
    return match.group(0) if match else ""


def parse_python(root: Path) -> list[Pkg]:
    manifest = root / "envs/python/environment.yml"
    if not manifest.is_file():
        return []
    src = "envs/python/environment.yml"
    try:
        data = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"{src}: niepoprawny YAML: {exc}") from exc
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ValueError(f"{src}: oczekiwano mapy YAML")
    out: list[Pkg] = []
    seen: set[tuple[str, str]] = set()
    for dep in data.get("dependencies", []) or []:
        if isinstance(dep, str):
            name = _bare(dep)
            if not name or name == "pip":  # 'pip' to meta-pakiet conda, nie sprawdzamy
                continue
            if ("conda", name.lower()) in seen:
                continue
            seen.add(("conda", name.lower()))
            out.append(Pkg("conda-forge", name, src, CONDA.format(name=name)))
        elif isinstance(dep, dict) and "pip" in dep:
            for item in dep.get("pip") or []:
                name = _bare(item)
                if not name or ("pypi", name.lower()) in seen:
                    continue
                seen.add(("pypi", name.lower()))
                out.append(Pkg("PyPI", name, src, PYPI.format(name=name)))
    return out


def parse_r(root: Path, _snapshot: str) -> list[Pkg]:
    manifest = root / "envs/r/hades-packages.txt"
    if not manifest.is_file():
        return []
    src = "envs/r/hades-packages.txt"
    out: list[Pkg] = []
    seen: set[str] = set()
    for raw in manifest.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        tokens = line.split()
        name = tokens[0]
        if name in seen:
            continue
        seen.add(name)
        fallback = None
        for tok in tokens[1:]:  # ref zapasowy GitHub: owner/repo@ref
            if "/" in tok:
                repo = tok.split("@", 1)[0]
                fallback = GITHUB.format(repo=repo)
                break
        url = CRAN_WEB.format(name=name)
        out.append(Pkg("CRAN", name, src, url, fallback))
    return out


def _iter_tasks(node: object) -> Iterator[dict[str, object]]:
    """Rekurencyjnie zwraca dict-y zadań (tasks/handlers/block/rescue/always) z playbooka/roli."""
    if isinstance(node, list):
        for item in node:
            yield from _iter_tasks(item)
    elif isinstance(node, dict):
        yield node
        for key in _TASK_LISTS:
            child = node.get(key)
            if child is not None:
                yield from _iter_tasks(child)


def _expand_item(spec: str, loop_items: list[object] | None) -> list[str] | None:
    """Rozwiń wyłącznie literalną pętlę `{{ item }}` / `{{ item.pole }}`; inaczej None (skip)."""
    match = _JINJA_ITEM.fullmatch(spec)
    if match is None or loop_items is None:
        return None
    field = match.group(1)
    values: list[str] = []
    for item in loop_items:
        value: object
        if field is None:
            value = item
        elif isinstance(item, dict) and field in item:
            value = item[field]
        else:
            return None
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            return None
        text = str(value).strip()
        if not text or "{{" in text or "{%" in text:
            return None
        values.append(text)
    return values


def _apt_name(spec: str) -> str:
    """Nazwa pakietu bez pinu wersji i architektury ('pkg:amd64=1.2' -> 'pkg')."""
    match = _APT_NAME.fullmatch(spec.strip())
    return match.group("name") if match else ""


def _read_linux_allowlist(root: Path) -> set[str]:
    """Nazwy z ci/linux-package-allowlist.txt (po jednej w linii, `#` = uzasadnienie)."""
    path = root / "ci/linux-package-allowlist.txt"
    if not path.is_file():
        return set()
    names: set[str] = set()
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            names.add(line.split()[0].lower())
    return names


class LinuxIndexError(Exception):
    """Nie udało się pobrać/odczytać indeksu Ubuntu.

    infra=True (domyślnie): przyczyna TRANSPORTOWA — timeout/connection/sieć/5xx/429 po ponowieniach,
    albo błąd dekompresji — czyli genuine niedostępność mirrora (#409 P1: soft-skip apt, nie blokuj).
    infra=False: serwer ODPOWIEDZIAŁ błędem HTTP 4xx (np. 403/404) — to NIE awaria mirrora, więc
    fail-closed (BLOKUJ); inaczej jeden 4xx na 1 z 12 indeksów przepuszczałby cały apt (dziura #410).
    """

    def __init__(self, message: str, *, infra: bool = True) -> None:
        super().__init__(message)
        self.infra = infra


def _default_bytes(url: str, timeout: float = 60.0, retries: int = 4, backoff: float = 2.0) -> bytes:
    """GET całego zasobu (indeks Packages.xz) z ponowieniami na błędy przejściowe; tylko HTTPS do
    archive/security.ubuntu.com. Indeks bywa ~10 MB, a archive.ubuntu.com pod obciążeniem CI
    timeoutuje — pojedyncza próba (30 s, bez retry) dawała fałszywy fail-closed na etapie security
    i blokowała PR-y (#306 i in.). Trwały błąd HTTP (np. 404) nadal fail-closed, bez ślepego retry."""
    req = urllib.request.Request(url, headers=_UA)
    last: Exception = TimeoutError(f"{url}: brak odpowiedzi")
    for attempt in range(retries):
        try:
            # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code not in _TRANSIENT:  # trwały błąd (np. 404/403) — nie zgadujemy
                raise
            last = exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = exc
        if attempt < retries - 1:
            time.sleep(backoff * (2**attempt))
    raise last


def _add_provides(names: set[str], value: str) -> None:
    for item in value.split(","):
        token = item.strip().split("(", 1)[0].split()
        if token:
            names.add(token[0].lower())


def parse_packages_index(text: str) -> set[str]:
    """Nazwy z indeksu Packages: pola Package i Provides (także zawijane kontynuacją)."""
    names: set[str] = set()
    field = ""
    for line in text.splitlines():
        if line.startswith((" ", "\t")):
            if field == "provides":
                _add_provides(names, line.strip())
            continue
        key, sep, value = line.partition(":")
        field = ""
        if not sep:
            continue
        key = key.strip().lower()
        value = value.strip()
        if key == "package" and value:
            names.add(value.lower())
        elif key == "provides":
            field = key
            _add_provides(names, value)
    return names


def load_linux_index(fetch_bytes: Callable[[str], bytes] = _default_bytes) -> set[str]:
    """Pobiera i scala indeksy Packages dla noble/updates/security (fail-closed)."""
    names: set[str] = set()
    for url in LINUX_INDEXES:
        try:
            raw = fetch_bytes(url)
            text = lzma.decompress(raw).decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            # Serwer ODPOWIEDZIAŁ HTTP. 4xx (np. 403/404) nie jest awarią mirrora -> fail-closed;
            # 5xx/429 (w _TRANSIENT) po wyczerpaniu retry traktujemy jak niedostępność -> infra.
            raise LinuxIndexError(f"{url}: {exc}", infra=exc.code in _TRANSIENT) from exc
        except (urllib.error.URLError, TimeoutError, OSError, lzma.LZMAError) as exc:
            # Transport/timeout/sieć/dekompresja -> genuine niedostępność mirrora -> infra (soft-skip).
            raise LinuxIndexError(f"{url}: {exc}") from exc
        names |= parse_packages_index(text)
    return names


def linux_fetch(index: set[str], fallback: Fetch) -> Fetch:
    """Fetch dla Pkg apt: 200/404 z indeksu; pozostałe URL-e deleguje do rejestru."""

    def fetch(url: str) -> int:
        if url.startswith(_LINUX_PREFIX):
            return 200 if unquote(url[len(_LINUX_PREFIX) :]).lower() in index else 404
        return fallback(url)

    return fetch


def parse_linux(root: Path, skipped: list[str] | None = None) -> list[Pkg]:
    """Pakiety apt zadeklarowane w Ansible (`name:` jako string/lista/loop).

    Obsługiwane są wyłącznie nazwy deterministyczne. Jinja bez literalnej pętli (np.
    `{{ apt_packages }}`) jest pomijana i raportowana w `skipped` — nie zgadujemy. Pakiety
    spoza archiwum Ubuntu (PPA/.deb) wycisza `ci/linux-package-allowlist.txt`.
    """
    paths = sorted(root.glob("ansible/roles/**/tasks/*.yml"))
    paths += sorted(root.glob("ansible/*.yml"))
    allow = _read_linux_allowlist(root)
    out: list[Pkg] = []
    seen: set[str] = set()
    for path in paths:
        source = path.relative_to(root).as_posix()
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            raise ValueError(f"{source}: niepoprawny YAML: {exc}") from exc
        for task in _iter_tasks(data):
            module = next((task[key] for key in _APT_MODULES if key in task), None)
            if not isinstance(module, dict):
                continue
            raw = module.get("name")
            if raw is None:  # apt: deb/upgrade bez listy pakietów
                continue
            specs = raw if isinstance(raw, list) else [raw]
            loop_raw = task.get("loop", task.get("with_items", task.get("with_list")))
            loop_items = loop_raw if isinstance(loop_raw, list) else None
            for spec in specs:
                if not isinstance(spec, str):
                    if skipped is not None:
                        skipped.append(f"{source}: {spec!r} (nie-string)")
                    continue
                spec = spec.strip()
                if not spec:
                    continue
                if "{{" in spec or "{%" in spec:
                    expanded = _expand_item(spec, loop_items)
                    if expanded is None:
                        if skipped is not None:
                            detail = f"Jinja; loop={loop_raw}" if loop_raw is not None else "Jinja"
                            skipped.append(f"{source}: {spec} ({detail})")
                        continue
                else:
                    expanded = [spec]
                for value in expanded:
                    name = _apt_name(value)
                    if not name:
                        if skipped is not None:
                            skipped.append(f"{source}: {value!r} (nieprawidłowa nazwa)")
                        continue
                    if name.lower() in allow:
                        if skipped is not None:
                            skipped.append(f"{source}: {name} (allowlista)")
                        continue
                    if name.lower() in seen:
                        continue
                    seen.add(name.lower())
                    out.append(Pkg("apt", name, source, LINUX.format(name=quote(name, safe=""))))
    return out


def _retries_for(url: str) -> int:
    """Conda-forge (api.anaconda.org) bywa chwilowo 5xx przy dużych pakietach — jeden retry więcej."""
    return 4 if "api.anaconda.org" in url else 3


def verify(pkgs: list[Pkg], fetch: Fetch) -> list[Finding]:
    findings: list[Finding] = []
    for pkg in pkgs:
        result = exists(pkg.url, fetch, retries=_retries_for(pkg.url))
        if result is True:
            continue
        if result is None:
            # Nierozwiązane po ponowieniach LUB niejednoznaczna odpowiedź serwera (np. 401/403/422 —
            # `exists` zwraca None dla kodów spoza _PRESENT/_ABSENT/_TRANSIENT). fail-closed: BLOKUJEMY.
            # NIE traktujemy tego jak awarii infra — serwer odpowiedział, więc „nie wiemy" nie może
            # przepuszczać potencjalnej halucynacji (regresja #409 P1 wykryta w review #410).
            findings.append(Finding(pkg, "rejestr nieosiągalny/odrzucił po ponowieniach (fail-closed)"))
            continue
        # Brak w rejestrze głównym (404) — zanim uznamy za halucynację, sprawdź fallback (GitHub dla HADES).
        if pkg.fallback_url is not None:
            fb = exists(pkg.fallback_url, fetch)
            if fb is True:
                continue
            # Rejestr główny powiedział 404; fallback NIE potwierdził istnienia (404 albo nieosiągalny).
            # fail-closed: BLOKUJEMY — nie przepuszczamy pakietu nieobecnego u źródła tylko dlatego, że
            # fallback był niedostępny/rate-limitowany (dziura #410 review: CRAN 404 + GitHub 403/429).
            if fb is None:
                findings.append(Finding(pkg, "brak w rejestrze (404), fallback (GitHub) nie potwierdził (fail-closed)"))
                continue
        findings.append(Finding(pkg, "nie istnieje w rejestrze — możliwa halucynacja LLM"))
    return findings


def read_snapshot(root: Path) -> str:
    group_vars = root / "ansible/group_vars/all.yml"
    if group_vars.is_file():
        match = re.search(
            r'^r_cran_snapshot_date:\s*"?(\d{4}-\d{2}-\d{2})"?',
            group_vars.read_text(encoding="utf-8"),
            re.MULTILINE,
        )
        if match:
            return match.group(1)
    return "latest"


def _norm_pypi_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _iter_req_file(
    path: Path,
    root: Path,
    root_resolved: Path,
    visited: set[Path],
    seen: set[str],
    out: list[Pkg],
) -> None:
    resolved = path.resolve()
    if resolved in visited:
        return
    if not resolved.is_relative_to(root_resolved):
        raise ValueError(f"{path}: ścieżka -r wychodzi poza root repozytorium")
    visited.add(resolved)
    try:
        content = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"{path}: nie można odczytać pliku wymagań: {exc}") from exc

    src = resolved.relative_to(root_resolved).as_posix()
    buf = ""
    for raw in content.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        buf = f"{buf} {line}".strip() if buf else line
        if buf.endswith("\\"):
            buf = buf[:-1].strip()
            continue
        entry, buf = buf, ""
        # Rekurencyjnie rozwijaj `-r <plik>` / `--requirement <plik>` / `-r<plik>` / `--requirement=<plik>`
        req_target: str | None = None
        if entry.startswith("--requirement="):
            req_target = entry.split("=", 1)[1].strip()
        elif entry.startswith(("--requirement ", "-r ")):
            req_target = entry.split(None, 1)[1].strip()
        elif entry.startswith("-r") and len(entry) > 2:
            req_target = entry[2:].strip()
        if req_target is not None:
            inc_path = (path.parent / req_target).resolve()
            if not inc_path.is_file():
                raise ValueError(f"{src}: brak pliku wskazanego przez -r: {req_target}")
            _iter_req_file(inc_path, root, root_resolved, visited, seen, out)
            continue

        if entry.startswith("-"):
            continue
        entry = entry.split(" --", 1)[0].split("#", 1)[0].split(";", 1)[0].strip()
        name = _bare(entry)
        if not name:
            continue
        norm = _norm_pypi_name(name)
        if norm in seen:
            continue
        seen.add(norm)
        out.append(Pkg("PyPI", name, src, PYPI.format(name=name)))


def parse_requirements(root: Path, *, include_locks: bool = False) -> list[Pkg]:
    """Pakiety PyPI z manifestów intencji `ci/requirements-*.in` (z rozwijaniem `-r`).

    Wygenerowane locki `ci/requirements-*.txt` są pomijane domyślnie (zgodnie z zasadą manifestów
    intencji); można je dołączyć przez `include_locks=True` / `--include-ci-locks`.
    """
    out: list[Pkg] = []
    seen: set[str] = set()
    visited: set[Path] = set()
    root_resolved = root.resolve()
    paths = sorted(root.glob("ci/requirements-*.in"))
    if include_locks:
        paths += sorted(root.glob("ci/requirements-*.txt"))
    for path in paths:
        _iter_req_file(path, root, root_resolved, visited, seen, out)
    return out


def collect(
    root: Path,
    ecosystems: set[str],
    snapshot: str,
    skipped: list[str] | None = None,
    *,
    include_ci_locks: bool = False,
) -> list[Pkg]:
    pkgs: list[Pkg] = []
    if "python" in ecosystems:
        pkgs += parse_python(root)
    if "ci-pip" in ecosystems:
        pkgs += parse_requirements(root, include_locks=include_ci_locks)
    if "r" in ecosystems:
        pkgs += parse_r(root, snapshot)
    if "linux" in ecosystems:
        pkgs += parse_linux(root, skipped)
    return pkgs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Anty-halucynacja: istnienie pakietów w rejestrach.")
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument(
        "--ecosystems",
        default="python,r,linux",
        help="rozdzielone przecinkami: python,r,linux,ci-pip",
    )
    parser.add_argument(
        "--include-ci-locks",
        action="store_true",
        help="w trybie ci-pip skanuj także wygenerowane locki ci/requirements-*.txt",
    )
    parser.add_argument("--snapshot-date", default=None, help="data snapshotu CRAN (domyślnie z group_vars)")
    args = parser.parse_args(argv)

    ecosystems = {e.strip() for e in args.ecosystems.split(",") if e.strip()}
    snapshot = args.snapshot_date or read_snapshot(args.root)
    skipped: list[str] = []
    try:
        pkgs = collect(args.root, ecosystems, snapshot, skipped, include_ci_locks=args.include_ci_locks)
    except ValueError as exc:
        print(f"BŁĄD: {exc}", file=sys.stderr)
        return 1
    if skipped:
        print(f"Pominięto {len(skipped)} nazw (Jinja/allowlista/nieprawidłowe):", file=sys.stderr)
        for item in skipped[:20]:
            print(f"  - {item}", file=sys.stderr)
        if len(skipped) > 20:
            print(f"  ... i {len(skipped) - 20} więcej", file=sys.stderr)
    if not pkgs:
        print("Brak zadeklarowanych pakietów do sprawdzenia (sprawdź --root/--ecosystems).", file=sys.stderr)
        return 1
    fetch: Fetch = default_fetch
    infra_notes: list[str] = []
    apt_pkgs = [p for p in pkgs if p.ecosystem == "apt"]
    if apt_pkgs:
        try:
            index = load_linux_index()
            fetch = linux_fetch(index, default_fetch)
        except LinuxIndexError as exc:
            if not exc.infra:
                # HTTP 4xx na indeksie — serwer ODPOWIEDZIAŁ, to NIE awaria mirrora. fail-closed:
                # jeden 403/404 na 1 z 12 indeksów nie może wyłączyć całej weryfikacji apt (dziura #410).
                print(
                    f"BŁĄD: indeks Ubuntu odrzucił żądanie HTTP ({exc}) — blokuję (fail-closed, nie awaria mirrora).",
                    file=sys.stderr,
                )
                return 1
            # JEDYNY soft-skip (#409 P1): indeks genuine niedostępny transportowo (timeout/connection/5xx
            # po retry) — decyzja właściciela „na razie niech przechodzi". python/r sprawdzamy dalej.
            infra_notes.append(f"indeks Ubuntu nieosiągalny ({exc}) — pominięto {len(apt_pkgs)} pakietów apt")
            pkgs = [p for p in pkgs if p.ecosystem != "apt"]
    findings = verify(pkgs, fetch)

    eco_str = ", ".join(sorted(ecosystems))
    crans = f"; snapshot CRAN={snapshot}" if "r" in ecosystems else ""
    print(f"Sprawdzono {len(pkgs)} zadeklarowanych pakietów ({eco_str}){crans}")
    for finding in findings:
        print(
            f"  BŁĄD [{finding.pkg.ecosystem}] {finding.pkg.name} ({finding.pkg.source}): {finding.reason}",
            file=sys.stderr,
        )
    if findings:
        # Każdy finding z verify() = fail-closed (brak / odrzucony / niepotwierdzony fallback) — blokujemy.
        print(f"Nieistniejące/nierozwiązane pakiety: {len(findings)} — blokuję (fail-closed).", file=sys.stderr)
        return 1
    if infra_notes:
        # Soft-skip tylko dla genuine niedostępnego indeksu apt (transport). Reszta ekosystemów — OK.
        notes = "; ".join(infra_notes)
        print(
            f"OSTRZEŻENIE (#409 P1): {notes} (awaria mirrora, NIE halucynacja). NIE blokuję.",
            file=sys.stderr,
        )
        return 0
    print("Wszystkie zadeklarowane pakiety istnieją w rejestrach.")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
