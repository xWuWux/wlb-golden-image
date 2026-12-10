#!/usr/bin/env python3
"""Walidator halucynacji identyfikatorów i symboli w dokumentacji (#367).

Weryfikuje odwołania do symboli (funkcje bash, zmienne HCL Packera, zmienne Ansible,
ścieżki plików) w dokumentacji Markdown (zakres docs/architektura/*.md).
Wykrywa nieistniejące symbole opisane jako istniejące w repozytorium (przypadek #366:
verify_audit_ready, wlb_build_profile).

Zasady:
- Deterministyczny, offline, bez zapytań do sieci i LLM.
- per-kind detekcja DEFINICJI (komentarz / string / heredoc != definicja).
- Symbole ze znacznikiem planu ((#NNN), propozycja, niezrealizowane) -> status planned (PASS).
- Jawna allowlista nie-symboli (true/false, adresy IP, narzędzia systemowe, ścieżki VM).
- Domyślnie tryb raportowy (exit 0; bramkuje kodem 1 przy --gate lub WLB_SYMBOL_REFS_GATING=1).
- Błąd konfiguracji / parsera -> kod 2.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import yaml

# --- Allowlista jawnych nie-symboli i standardowych pojęć --------------------

ALLOWLIST_BOOLEANS = {
    "true",
    "false",
    "yes",
    "no",
    "null",
    "none",
    "nil",
}

ALLOWLIST_NETWORKING = {
    "127.0.0.1",
    "0.0.0.0",  # noqa: S104  # nosec B104
    "::1",
    "localhost",
    "5432",
    "8000",
    "8080",
    "22",
    "80",
    "443",
    "HUB_ALLOWED_CIDR",
    "RESEARCHERS_PER_VM",
}

ALLOWLIST_PERMISSIONS = {
    "0600",
    "0640",
    "0644",
    "0700",
    "0711",
    "0750",
    "0755",
    "1730",
    "2770",
}

ALLOWLIST_SYSTEM_TOOLS = {
    "actionlint",
    "ansible",
    "ansible-lint",
    "ansible-playbook",
    "auditctl",
    "augenrules",
    "ausearch",
    "awk",
    "bandit",
    "bash",
    "bats",
    "cat",
    "checkov",
    "chmod",
    "chown",
    "cp",
    "curl",
    "cut",
    "find",
    "fuser",
    "git",
    "gitleaks",
    "grep",
    "gzip",
    "initdb",
    "inotify",
    "iptables",
    "journalctl",
    "kcov",
    "kill",
    "ln",
    "ls",
    "lynis",
    "make",
    "mermaid-cli",
    "mkdir",
    "mktemp",
    "mutmut",
    "mv",
    "nft",
    "nftables",
    "osv-scanner",
    "packer",
    "pg_createcluster",
    "pip",
    "psql",
    "pytest",
    "python",
    "python3",
    "rm",
    "ruff",
    "sed",
    "semgrep",
    "sh",
    "shellcheck",
    "shfmt",
    "sqlite3",
    "ssh",
    "sshd",
    "su",
    "sudo",
    "systemctl",
    "tar",
    "terraform",
    "test",
    "trap",
    "uuidgen",
    "wget",
    "yamllint",
}

# Ścieżki w środowisku uruchomieniowym VM (nie w repozytorium git)
ALLOWLIST_VM_PATHS = {
    "/data-mart",
    "/dev/kvm",
    "/dev/null",
    "/dev/vdb",
    "/docs",
    "/etc/audit/rules.d/50-wlb.rules",
    "/etc/wlb/image-release",
    "/etc/wlb/lab.env",
    "/opt/tljh/state",
    "/projekt",
    "/run",
    "/sluza-in",
    "/sluza-odrzucone",
    "/sluza-out",
    "/sluza-potwierdzenia",
    "/tmp",  # noqa: S108  # nosec B108
    "/usr/local/bin/dbeaver",
    "/usr/local/sbin/wlb-sluza-out-mover",
    "/var/lib/wlb/firstboot.done",
    "/var/log",
    "/var/spool/rsyslog",
    "/workspace",
    "/workspace/.wlb-export-queue",
    "/workspace/.wlb-hub",
    "/workspace/pgdata",
    "~/.local/share/DBeaverData",
    "~/.pgpass",
}

ALLOWLIST_GENERIC = {
    ".incoming",
    "A",
    "AU",
    "B",
    "FB",
    "HEAD",
    "HUB",
    "JSON",
    "K",
    "M",
    "MD5",
    "NFT",
    "OP",
    "Q",
    "SCRAM",
    "SHA-256",
    "SHA256",
    "SN",
    "SO",
    "UUID",
    "UUID v4",
    "YAML",
    "a01",
    "attrib",
    "bool",
    "classDiagram",
    "close_write",
    "create",
    "delete",
    "dev",
    "dict",
    "die",
    "erDiagram",
    "exit 0",
    "exit 1",
    "flowchart",
    "int",
    "json",
    "jupyter",
    "jupyterhub-users",
    "list",
    "main",
    "master",
    "md5",
    "moved_to",
    "nobody",
    "origin",
    "pending_review",
    "pie",
    "production",
    "receipt_notice",
    "reject_notice",
    "rename",
    "request_id",
    "return 0",
    "return 1",
    "root",
    "scram-sha-256",
    "sequenceDiagram",
    "sha256",
    "stateDiagram",
    "status",
    "string",
    "sync",
    "u01",
    "u02",
    "ubuntu",
    "uid",
    "uuid",
    "verify",
    "wlb-sluza-out",
    "yaml",
}

ALLOWLIST_SYSTEMD_SERVICES = {
    "auditd.service",
    "jupyterhub.service",
    "postgresql@16-main.service",
    "rsyslog.service",
    "traefik.service",
    "wlb-audit-rules.service",
    "wlb-firstboot.service",
    "wlb-monitoring.service",
    "wlb-postgres-provision.service",
    "wlb-postgres-provision.path",
    "wlb-postgres-setup.service",
    "wlb-sluza-out.service",
}

ALLOWLIST_DOMAIN_CONCEPTS = {
    "export_request",
    "hardlink",
    "limit",
    "manifest.json",
    "mixed_owner",
    "queued_as",
    "source_changed",
    "unsupported_type",
    "wlb-export-queue",
}

# Słownik CI / obrazu / wdrożenia (#366): nazwy jobów ci.yml, artefaktów, zmiennych wdrożenia, flavorów,
# ról i słów kluczowych Ansible, usług i kont administratora — realne, stabilne pojęcia projektu opisywane
# w docs/architektura, których walidator nie wyprowadzi z kodu (job to nie funkcja bash, flavor to nie
# plik, WLB_IMAGE_* to zmienna lab.env, nie zmienna ansible). Nowy flavor/job dopisać tutaj.
ALLOWLIST_CI = {
    # joby etapów ci.yml
    "lint",
    "build-check",
    "security",
    "security-report",
    "observability",
    "observability-vnc",
    "observability-wazuh",
    "unit",
    "mutation",
    "build-base",
    "integration",
    "perf",
    "ephemeral",
    "ready",
    "flaky-detect",
    "formal-logic",
    "net-preflight",
    # artefakty CI
    "test-reports",
    "image-sca",
    "flaky.json",
    "result.json",
    "code-scanning-sarif",
    # flavory / obrazy i repozytorium
    "wlb-general",
    "wlb-memory",
    "wlb-histologia",
    "wlb-radiologia",
    "wlb-pediatria",
    "wlb-golden-image",
    "wlb-hub",
    "wlb-session",
    # zmienne wdrożenia (cloud-init/lab.env, image.conf)
    "WLB_IMAGE_NAME",
    "WLB_IMAGE_VERSION",
    "WLB_IMAGE_DATE",
    # role i słowa kluczowe Ansible, zmienne wdrożenia w diagramach
    "lab_config",
    "python_env",
    "r_env",
    "julia_env",
    "post_tasks",
    "deployment_vars",
    "metrics_check",
    "jupyterhub_cookie_secret",
    # usługa audytu, konto administratora platformy (cloud-init), runnery i klucze workflow
    "wlb-audit-rules",
    "wlbadmin",
    "continue-on-error",
    "deploy-test",
    "workflow_dispatch",
    "merge_group",
    "ipcmc-cortex-kvm",
    "ipcmc-cortex-builder",
    "openssh-client",
    "mirror-control",
}

RE_ISSUE_CHAIN = re.compile(r"^#\d+(?:/#\d+)+$")
RE_CIDR_OR_MASK = re.compile(r"^(?:/\d{1,2}|(?:\d{1,3}\.){3}\d{1,3}/\d{1,2})$")
RE_CLI_FLAG = re.compile(r"^--?[a-zA-Z0-9][a-zA-Z0-9._-]*$")
RE_URL_TOKEN = re.compile(r"^https?://", re.IGNORECASE)
RE_PURE_PLACEHOLDER = re.compile(r"^<[^>]+>$")
RE_TEMPLATE_PLACEHOLDER = re.compile(
    r"^(?:/ci-images/|wlb-(?:general|memory|histologia|radiologia|pediatria)-|jupyter-|pre-)"
    r".*(?:(?<=[-_/.])<[^<>]+>|(?<=[-_/.])<[a-zA-Z_][a-zA-Z0-9_-]*$|\.\.\.)"
)
ALLOWLIST_VM_RUNTIME_PREFIXES = ("/workspace", "/sluza", "/etc")
ALLOWLIST_VM_SCRIPTS_PREFIXES = ("/usr/local/sbin/", "/usr/local/bin/", "/opt/wlb/bin/")

ALLOWLIST: set[str] = (
    ALLOWLIST_BOOLEANS
    | ALLOWLIST_NETWORKING
    | ALLOWLIST_PERMISSIONS
    | ALLOWLIST_SYSTEM_TOOLS
    | ALLOWLIST_VM_PATHS
    | ALLOWLIST_GENERIC
    | ALLOWLIST_SYSTEMD_SERVICES
    | ALLOWLIST_DOMAIN_CONCEPTS
    | ALLOWLIST_CI
)

# Znaczniki planowanych / przyszłych elementów (samo #NNN nie wystarcza — #367)
PLANNED_LINE_KEYWORDS = (
    "propozycja",
    "propozycje",
    "proponowan",
    "proponuje",
    "niezrealizowan",
    "niezaimplementowan",
    "planowan",
    "w planach",
    "w planie",
    "plan:",
    "do wdrożenia",
    "nie w main",
    "niezrealizowane w main",
    "brak w main",
    "niezaimplementowana w main",
    "todo",
    "future",
)

RE_PLANNED_WORD = re.compile(r"\bplan\b")
RE_HEX_SHA = re.compile(r"^[0-9a-f]{7,40}$", re.IGNORECASE)


@dataclass(frozen=True)
class Span:
    """Odwołanie do kodu lub symbolu wyodrębnione z dokumentu Markdown."""

    token: str
    line: int
    kind_hint: str  # "path", "bash_func", "hcl_var", "ansible_var", "symbol", "unknown"
    raw: str = ""
    is_planned: bool = False
    file_path: str = ""


@dataclass(frozen=True)
class Resolution:
    """Wynik weryfikacji istnienia symbolu."""

    status: str  # "defined" | "undefined" | "planned"
    kind: str
    location: str | None = None
    reason: str | None = None


@dataclass
class SymbolIndex:
    """Indeks definicji symboli w repozytorium."""

    root: Path
    files: set[str]
    file_basenames: dict[str, list[str]]
    bash_funcs: dict[str, str]
    hcl_vars: dict[str, str]
    ansible_vars: dict[str, str]
    bash_vars: dict[str, str] = field(default_factory=dict)
    make_targets: dict[str, str] = field(default_factory=dict)
    ansible_roles: dict[str, str] = field(default_factory=dict)
    deployment_vars: dict[str, str] = field(default_factory=dict)


# --- Ekstrakcja definicji z kodu repozytorium ---------------------------------


def extract_bash_functions(file_path: Path) -> set[str]:
    """Wyszukuje nazwy funkcji bash zdefiniowanych w pliku.

    Ignoruje komentarze (#), stringi oraz bloki heredoc (<<EOF).
    """
    funcs: set[str] = set()
    try:
        text = file_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return funcs

    in_heredoc: str | None = None
    heredoc_pattern = re.compile(r"<<-?\s*['\"]?([A-Za-z0-9_]+)['\"]?")
    func_pattern1 = re.compile(r"^\s*([a-zA-Z_][a-zA-Z0-9_-]*)\s*\(\)\s*\{?")
    func_pattern2 = re.compile(r"^\s*function\s+([a-zA-Z_][a-zA-Z0-9_-]+)(?:\s*\(\))?\s*\{?")

    for line in text.splitlines():
        stripped = line.strip()

        if in_heredoc:
            if stripped == in_heredoc:
                in_heredoc = None
            continue

        if stripped.startswith("#"):
            continue

        m_hd = heredoc_pattern.search(line)
        if m_hd:
            delim = m_hd.group(1)
            if delim not in ("0", "1", "2"):
                in_heredoc = delim

        m1 = func_pattern1.match(line)
        if m1:
            name = m1.group(1)
            if name not in ("if", "then", "else", "elif", "fi", "case", "esac"):
                funcs.add(name)
            continue

        m2 = func_pattern2.match(line)
        if m2:
            funcs.add(m2.group(1))

    return funcs


def extract_hcl_variables(file_path: Path) -> set[str]:
    """Wyszukuje zmienne HCL: variable \"name\" {...}.

    Ignoruje komentarze (#, //, /* ... */) i stringi.
    """
    vars_set: set[str] = set()
    try:
        text = file_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return vars_set

    hcl_pattern = re.compile(r'^\s*variable\s+"([a-zA-Z0-9_-]+)"\s*\{')
    in_block_comment = False
    for line in text.splitlines():
        stripped = line.strip()
        if in_block_comment:
            if "*/" in line:
                in_block_comment = False
            continue
        if stripped.startswith("#") or stripped.startswith("//"):
            continue
        if "/*" in line:
            # Komentarz blokowy może zaczynać się i kończyć w tej samej linii;
            # definicja po nim nie jest już analizowana.
            if "*/" not in line.split("/*", 1)[1]:
                in_block_comment = True
            continue
        m = hcl_pattern.match(line)
        if m:
            vars_set.add(m.group(1))
    return vars_set


def extract_ansible_variables(file_path: Path) -> set[str]:
    """Wyszukuje definicje zmiennych Ansible z plików YAML (group_vars, defaults, vars)."""
    vars_set: set[str] = set()
    try:
        content = file_path.read_text(encoding="utf-8", errors="replace")
        data = yaml.safe_load(content)
    except Exception:
        return vars_set

    if isinstance(data, dict):
        for key in data:
            if isinstance(key, str):
                vars_set.add(key)
    return vars_set


def extract_bash_variables(file_path: Path) -> set[str]:
    """Wyszukuje nazwy zmiennych przypisywanych w skrypcie bash (poza komentarzami i heredoc).

    Obsługuje przypisania `VAR=`, `VAR+=`, `export`, `readonly`, `local`, `declare` i `typeset`.
    """
    vars_set: set[str] = set()
    try:
        text = file_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return vars_set

    in_heredoc: str | None = None
    heredoc_pattern = re.compile(r"<<-?\s*['\"]?([A-Za-z0-9_]+)['\"]?")
    var_pattern = re.compile(
        r"^\s*(?:(?:export|readonly|local|declare|typeset)(?:\s+-[a-zA-Z]+)*\s+)*([A-Za-z_][A-Za-z0-9_]*)\+?="
    )

    for line in text.splitlines():
        stripped = line.strip()
        if in_heredoc:
            if stripped == in_heredoc:
                in_heredoc = None
            continue
        if stripped.startswith("#"):
            continue

        m_hd = heredoc_pattern.search(line)
        if m_hd:
            delim = m_hd.group(1)
            if delim not in ("0", "1", "2"):
                in_heredoc = delim

        m_var = var_pattern.match(line)
        if m_var:
            vars_set.add(m_var.group(1))

    return vars_set


def extract_makefile_targets(file_path: Path) -> set[str]:
    """Wyszukuje nazwy celów z pliku Makefile (poza `.PHONY` i przypisaniami zmiennych)."""
    targets: set[str] = set()
    if not file_path.is_file():
        return targets
    try:
        text = file_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return targets
    pat = re.compile(r"^([a-zA-Z0-9][a-zA-Z0-9._-]*):(?!=)")
    for line in text.splitlines():
        m = pat.match(line)
        if m:
            targets.add(m.group(1))
    return targets


def extract_deployment_env_vars(file_path: Path) -> set[str]:
    """Wyszukuje nazwy zmiennych wdrożeniowych z `cloud-init/lab.env.example` (aktywne i #VAR=...)."""
    vars_set: set[str] = set()
    if not file_path.is_file():
        return vars_set
    try:
        text = file_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return vars_set
    pat = re.compile(r"^[ \t]*#?([A-Z][A-Z0-9_]{2,})=")
    for line in text.splitlines():
        m = pat.match(line)
        if m:
            vars_set.add(m.group(1))
    return vars_set


def build_symbol_index(root: Path) -> SymbolIndex:
    """Skanuje repozytorium i indeksuje pliki, funkcje/zmienne bash, HCL, Ansible, Makefile i role."""
    files: set[str] = set()
    file_basenames: dict[str, list[str]] = {}
    bash_funcs: dict[str, str] = {}
    bash_vars: dict[str, str] = {}
    hcl_vars: dict[str, str] = {}
    ansible_vars: dict[str, str] = {}
    make_targets: dict[str, str] = {}
    ansible_roles: dict[str, str] = {}
    deployment_vars: dict[str, str] = {}

    for target in extract_makefile_targets(root / "Makefile"):
        make_targets[target] = "Makefile"
    for dvar in extract_deployment_env_vars(root / "cloud-init" / "lab.env.example"):
        deployment_vars[dvar] = "cloud-init/lab.env.example"
    roles_dir = root / "ansible" / "roles"
    if roles_dir.is_dir():
        for entry in sorted(roles_dir.iterdir()):
            if entry.is_dir() and not entry.name.startswith("."):
                ansible_roles[entry.name] = f"ansible/roles/{entry.name}"

    ignored_dirs = {".git", ".tools", "__pycache__", ".venv", "venv", ".pytest_cache", "build", "output", "dist"}

    binary_extensions = {
        ".qcow2",
        ".img",
        ".iso",
        ".bin",
        ".tar",
        ".gz",
        ".xz",
        ".zip",
        ".jar",
        ".class",
        ".png",
        ".jpg",
        ".pdf",
        ".whl",
        ".deb",
    }

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in ignored_dirs]
        rel_dir = Path(dirpath).relative_to(root)
        if str(rel_dir) != ".":
            files.add(str(rel_dir))

        for fname in filenames:
            fpath = Path(dirpath) / fname
            rel = str(fpath.relative_to(root))
            files.add(rel)
            file_basenames.setdefault(fname, []).append(rel)

            # Ignoruj pliki binarne oraz pliki > 2 MB
            if fpath.suffix in binary_extensions:
                continue
            try:
                if fpath.stat().st_size > 2_000_000:
                    continue
            except OSError:
                continue

            # Bash scripts & files
            if (
                fpath.suffix in (".sh", ".bash", ".bats")
                or (rel.startswith("packer/scripts/") and not fpath.suffix)
                or (rel.startswith("ci/") and fpath.suffix in (".sh", ""))
                or (rel.startswith("tests/") and fpath.suffix in (".sh", ".bash", ".bats", ""))
                or ("ansible/roles" in rel and "files" in rel and not fpath.suffix)
            ):
                for func in extract_bash_functions(fpath):
                    bash_funcs[func] = rel
                if not rel.startswith("tests/"):
                    for var in extract_bash_variables(fpath):
                        bash_vars.setdefault(var, rel)

            # Packer / Terraform HCL
            if fpath.suffix == ".hcl" or rel.startswith("packer/"):
                for var in extract_hcl_variables(fpath):
                    hcl_vars[var] = rel

            # Ansible group_vars & defaults
            if ("group_vars" in rel or "defaults" in rel or "vars" in rel) and (fpath.suffix in (".yml", ".yaml")):
                for var in extract_ansible_variables(fpath):
                    ansible_vars[var] = rel

    return SymbolIndex(
        root=root,
        files=files,
        file_basenames=file_basenames,
        bash_funcs=bash_funcs,
        hcl_vars=hcl_vars,
        ansible_vars=ansible_vars,
        bash_vars=bash_vars,
        make_targets=make_targets,
        ansible_roles=ansible_roles,
        deployment_vars=deployment_vars,
    )


# --- Parsowanie dokumentów Markdown i code-spanów ----------------------------


def _strip_code_and_links(text: str, token: str, full_line: str) -> str:
    """Usuwa inline code-spany i linki Markdown, aby słowo w tokenie/etykiecie nie omijało bramki."""
    cleaned = re.sub(r"`+[^`]*`+", " ", text)
    cleaned = re.sub(
        r"!?\[(?:[^\[\]]|!?\[[^\]]*\](?:\([^)]*\))?)*\]\((?:<[^>]*>|[^)]*)\)",
        " ",
        cleaned,
    )
    cleaned = re.sub(r"!?\[[^\]]*\]\[[^\]]*\]", " ", cleaned)
    if token and text == full_line == token:
        cleaned = re.sub(rf"(?<!\w){re.escape(token)}(?!\w)", " ", cleaned)
    return cleaned


def _has_planned_keyword(text: str, token: str, full_line: str) -> bool:
    cleaned = _strip_code_and_links(text, token, full_line).lower()
    if any(kw in cleaned for kw in PLANNED_LINE_KEYWORDS):
        return True
    return bool(RE_PLANNED_WORD.search(cleaned))


def check_planned_marker(line: str, token: str) -> bool:
    """Sprawdza, czy obok tokenu znajduje się jawny znacznik planu/propozycji.

    Samo odwołanie #NNN lub PR #NNN nie wystarcza (#367) — wymagane jest jawne słowo
    wskazujące na status planowany/niezrealizowany poza samym tokenem i etykietami linków.
    """
    if "|" in line and token:
        cells = [c for c in line.split("|") if token in c]
        if cells:
            return any(_has_planned_keyword(cell, token, line) for cell in cells)

    return _has_planned_keyword(line, token, line)


def _classify_token(token: str) -> str:
    """Pomocnicza klasyfikacja wstępna tokenu."""
    if "/" in token or token.endswith(
        (
            ".sh",
            ".yml",
            ".yaml",
            ".hcl",
            ".bats",
            ".py",
            ".md",
            ".json",
            ".conf",
            ".service",
            ".rules",
            ".env",
        )
    ):
        return "path"
    if token.endswith("()"):
        return "bash_func"
    if token.startswith("wlb_"):
        return "symbol"
    return "unknown"


def _mask_html_comments_in_line(line: str, in_comment: bool) -> tuple[str, bool]:
    """Zastępuje komentarze HTML `<!-- ... -->` spacjami (z zachowaniem trybu wieloliniowego)."""
    if not in_comment and "<!--" not in line:
        return line, False

    out: list[str] = []
    i = 0
    n = len(line)
    while i < n:
        if in_comment:
            end = line.find("-->", i)
            if end == -1:
                out.append(" " * (n - i))
                break
            out.append(" " * (end + 3 - i))
            i = end + 3
            in_comment = False
        else:
            start = line.find("<!--", i)
            if start == -1:
                out.append(line[i:])
                break
            out.append(line[i:start])
            i = start
            in_comment = True
    return "".join(out), in_comment


def _normalize_md_target(raw_target: str) -> str:
    """Normalizuje cel linku Markdown (`<path>`, #anchor, ?query); puste/URL/kotwice -> ''."""
    target = raw_target.strip()
    if target.startswith("<") and target.endswith(">"):
        target = target[1:-1].strip()
    if not target or target.startswith("#") or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target):
        return ""
    return target.split("#", 1)[0].split("?", 1)[0].strip()


def _extract_inline_md_targets(line: str, backtick_ranges: list[tuple[int, int]]) -> list[str]:
    """Wyodrębnia cele linków `[tekst](cel)` w tym zagnieżdżonych `[![alt](img)](cel)` i `<cel z spacją>`."""
    targets: list[str] = []
    n = len(line)
    i = 0
    while i < n:
        if any(start <= i < end for start, end in backtick_ranges):
            i += 1
            continue
        if line[i] != "[":
            i += 1
            continue

        # Zbalansowane wyszukiwanie zamykającego `]` dla `[...]` (ze wsparciem zagnieżdżonych `[alt]`)
        depth = 1
        j = i + 1
        while j < n and depth > 0:
            if line[j] == "\\" and j + 1 < n:
                j += 2
                continue
            if line[j] == "[":
                depth += 1
            elif line[j] == "]":
                depth -= 1
            j += 1
        if depth != 0:
            i += 1
            continue

        if j < n and line[j] == "(":
            # Parsuj zawartość `(...)`: `<ścieżka ze spacjami>` lub `ścieżka ("tytuł")`
            p = j + 1
            while p < n and line[p].isspace():
                p += 1
            raw_target = ""
            if p < n and line[p] == "<":
                gt = line.find(">", p + 1)
                if gt != -1:
                    raw_target = line[p : gt + 1]
                    close_paren = line.find(")", gt + 1)
                else:
                    close_paren = -1
            else:
                tp = p
                paren_depth = 0
                while tp < n:
                    ch = line[tp]
                    if ch == "\\" and tp + 1 < n:
                        tp += 2
                        continue
                    if ch == "(":
                        paren_depth += 1
                    elif ch == ")":
                        if paren_depth == 0:
                            break
                        paren_depth -= 1
                    elif ch.isspace() and paren_depth == 0:
                        break
                    tp += 1
                raw_target = line[p:tp]
                # Znajdź zamykający nawias `)` po ewentualnym tytule
                close_paren = tp
                while close_paren < n and line[close_paren] != ")":
                    close_paren += 1

            if close_paren < n and line[close_paren] == ")":
                norm = _normalize_md_target(raw_target)
                if norm:
                    targets.append(norm)
        # Skanuj dalej również wnętrze `[...]` (obsługuje `[![alt](img.png)](missing.md)`)
        i += 1
    return targets


def extract_code_spans(text: str, file_path: str = "") -> list[Span]:
    """Wyodrębnia code-spany z backticków, bloków fenced code oraz cele linków Markdown."""
    spans: list[Span] = []
    in_fenced_block = False
    in_html_comment = False
    fence_info = ""

    backtick_pattern = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")
    identifier_pattern = re.compile(r"\b[a-zA-Z_][a-zA-Z0-9_-]*\b")
    ref_def_pattern = re.compile(
        r'^[ ]{0,3}\[([^\]]+)\]:[ \t]+(<[^>]+>|\S+)(?:[ \t]+(?:"[^"]*"|\'[^\']*\'|\([^)]*\)))?\s*$'
    )

    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        stripped = raw_line.strip()

        # Fenced code block (```lang ... ```)
        if stripped.startswith("```"):
            if not in_fenced_block:
                in_fenced_block = True
                fence_info = stripped[3:].strip().lower()
            else:
                in_fenced_block = False
                fence_info = ""
            continue

        if in_fenced_block:
            # W blokach diagramów (mermaid) lub skryptów szukamy identyfikatorów
            if fence_info in ("mermaid", "bash", "sh", "shell", ""):
                line_planned = check_planned_marker(raw_line, "")
                # Ignoruj linie komentarzy wewnątrz bloku kodu
                if stripped.startswith("#"):
                    continue

                for m in identifier_pattern.finditer(raw_line):
                    word = m.group(0)
                    # Ignoruj przypisania zmiennych lokalnych w powłoce (np. local var=..., typeset var=..., var=...)
                    if re.search(rf"\b(local|typeset)\s+{re.escape(word)}\b", raw_line):
                        continue
                    if re.search(rf"^\s*{re.escape(word)}=", raw_line):
                        continue

                    # W blokach fenced filtrujemy zmienne lokalne z przykładów:
                    # sprawdzamy tylko symbole projektowe (wlb_*, wlb-*, WLB_*)
                    # lub jawne wywołania funkcji bash/sh (token przed nawiasem '(').
                    is_wlb_token = word.startswith("wlb-") or word.startswith("wlb_") or word.startswith("WLB_")
                    is_func_call = fence_info in ("bash", "sh", "shell") and bool(
                        re.search(rf"\b{re.escape(word)}\s*\(\s*\)", raw_line)
                    )

                    if is_wlb_token or is_func_call:
                        spans.append(
                            Span(
                                token=word,
                                line=line_no,
                                kind_hint="bash_func" if is_func_call else _classify_token(word),
                                raw=raw_line,
                                is_planned=line_planned or check_planned_marker(raw_line, word),
                                file_path=file_path,
                            )
                        )
            continue

        # Poza blokami fenced: maskujemy komentarze HTML <!-- ... -->
        clean_line, in_html_comment = _mask_html_comments_in_line(raw_line, in_html_comment)

        # Inline backticki
        backtick_ranges: list[tuple[int, int]] = []
        for m in backtick_pattern.finditer(clean_line):
            backtick_ranges.append((m.start(), m.end()))
            code = m.group(2).strip()
            if not code:
                continue

            # Jeżeli całe wyrażenie jest na allowliście
            if code in ALLOWLIST:
                spans.append(
                    Span(
                        token=code,
                        line=line_no,
                        kind_hint="allowlist",
                        raw=raw_line,
                        is_planned=False,
                        file_path=file_path,
                    )
                )
                continue

            # Przykłady składni linków Markdown wewnątrz backticków (np. `[x](missing.md)`) to nie symbole
            if re.fullmatch(r"!?\[[^\]]*\]\([^)]*\)", code):
                continue

            # Pojedynczy token w backtickach (zdejmujemy wyłącznie sufiks wywołania `()`)
            clean_token = code[:-2].strip() if code.endswith("()") else code.strip()
            if " " not in clean_token and "\t" not in clean_token:
                is_planned = check_planned_marker(raw_line, clean_token)
                spans.append(
                    Span(
                        token=clean_token,
                        line=line_no,
                        kind_hint=_classify_token(code),
                        raw=raw_line,
                        is_planned=is_planned,
                        file_path=file_path,
                    )
                )
            else:
                # Wyrażenie wielowyrazowe w backtickach — wyodrębniamy kandydatów na symbole
                for sub in code.split():
                    sub_clean = sub.strip("(),;:`'\"")
                    if (
                        "/" in sub_clean
                        or "_" in sub_clean
                        or sub_clean.startswith("wlb-")
                        or sub_clean.endswith((".sh", ".yml", ".hcl", ".pkr.hcl"))
                    ):
                        spans.append(
                            Span(
                                token=sub_clean,
                                line=line_no,
                                kind_hint=_classify_token(sub_clean),
                                raw=raw_line,
                                is_planned=check_planned_marker(raw_line, sub_clean),
                                file_path=file_path,
                            )
                        )

        # Linki Markdown [etykieta](cel#kotwica), zagnieżdżone [![](img)](cel) i definicje referencji [id]: cel
        for path_part in _extract_inline_md_targets(clean_line, backtick_ranges):
            spans.append(
                Span(
                    token=path_part,
                    line=line_no,
                    kind_hint="md_link",
                    raw=clean_line,
                    is_planned=check_planned_marker(clean_line, path_part),
                    file_path=file_path,
                )
            )
        ref_match = ref_def_pattern.match(clean_line)
        if ref_match:
            ref_target = _normalize_md_target(ref_match.group(2))
            if ref_target:
                spans.append(
                    Span(
                        token=ref_target,
                        line=line_no,
                        kind_hint="md_link",
                        raw=clean_line,
                        is_planned=check_planned_marker(clean_line, ref_target),
                        file_path=file_path,
                    )
                )

    return spans


# --- Rezolwer definicji (resolve) --------------------------------------------


def resolve(
    token: str | Span,
    root_or_index: Path | SymbolIndex,
    context: str = "",
) -> Resolution:
    """Weryfikuje status definicji tokenu: defined, undefined lub planned."""
    if isinstance(token, Span):
        token_str = token.token
        kind_hint = token.kind_hint
        is_planned = token.is_planned
        file_path = token.file_path
        context_str = token.raw or context
    else:
        token_str = str(token).strip()
        kind_hint = _classify_token(token_str)
        is_planned = check_planned_marker(context or token_str, token_str)
        file_path = ""
        context_str = context

    index = build_symbol_index(root_or_index) if isinstance(root_or_index, Path) else root_or_index

    # 1. Jawny znacznik planowanego / niezrealizowanego symbolu
    if is_planned or check_planned_marker(context_str, token_str):
        return Resolution(
            status="planned",
            kind=kind_hint,
            reason="oznaczony jako planowany / niezrealizowany",
        )

    # 2. Allowlista jawnych nie-symboli i składni niebędących nazwą definicji (nie dla md_link!)
    if kind_hint != "md_link" and (
        token_str in ALLOWLIST
        or RE_HEX_SHA.match(token_str)
        or RE_ISSUE_CHAIN.match(token_str)
        or RE_CIDR_OR_MASK.match(token_str)
        or RE_CLI_FLAG.match(token_str)
        or RE_URL_TOKEN.match(token_str)
        or RE_PURE_PLACEHOLDER.match(token_str)
        or RE_TEMPLATE_PLACEHOLDER.match(token_str)
        or "*" in token_str
        or "~" in token_str
    ):
        return Resolution(
            status="defined",
            kind="allowlist",
            reason="na allowliście nie-symboli / wzorzec ogólny",
        )

    # 2.5. Cel linku Markdown [tekst](ścieżka) — weryfikacja wyłącznie względem pliku dokumentu lub root
    # (musi być przed dopasowaniem po jednoznacznym basename, żeby link do pliku w innym katalogu nie przeszedł)
    if kind_hint == "md_link":
        root_resolved = index.root.resolve()
        if token_str.startswith("/"):
            candidate = index.root / token_str.lstrip("/")
        elif file_path:
            candidate = (index.root / file_path).parent / token_str
        else:
            candidate = index.root / token_str
        try:
            resolved_candidate = candidate.resolve()
        except OSError:
            resolved_candidate = candidate
        if resolved_candidate.is_relative_to(root_resolved) and candidate.exists():
            return Resolution(
                status="defined",
                kind="md_link",
                location=str(resolved_candidate.relative_to(root_resolved)),
            )
        return Resolution(
            status="undefined",
            kind="md_link",
            reason=f"cel linku Markdown '{token_str}' nie istnieje w repozytorium",
        )

    # 2.6. Pliki w repozytorium dopasowane po jednoznacznej nazwie (np. wlb-sluza-out-mover).
    # Token ze ścieżką musi przejść przez weryfikację ścieżki poniżej, a nie przez basename.
    if "/" not in token_str:
        basename_matches = index.file_basenames.get(token_str, [])
        if len(basename_matches) == 1:
            return Resolution(
                status="defined",
                kind="file",
                location=basename_matches[0],
            )

    # 3. Weryfikacja ścieżki pliku (path)
    if (
        kind_hint == "path"
        or "/" in token_str
        or token_str.endswith((".sh", ".yml", ".yaml", ".hcl", ".bats", ".py", ".md", ".json", ".conf", ".service"))
    ):
        norm_path = token_str.removeprefix("./")

        # Ścieżka VM z allowlisty lub zainstalowanego skryptu repo (np. /usr/local/sbin/wlb-hub-db-restore)
        if token_str in ALLOWLIST_VM_PATHS or any(token_str.startswith(vm) for vm in ALLOWLIST_VM_RUNTIME_PREFIXES):
            return Resolution(
                status="defined",
                kind="path",
                reason="ścieżka środowiska uruchomieniowego VM",
            )
        if any(token_str.startswith(sp) for sp in ALLOWLIST_VM_SCRIPTS_PREFIXES):
            script_name = Path(token_str).name
            if script_name in index.file_basenames:
                return Resolution(
                    status="defined",
                    kind="path",
                    location=index.file_basenames[script_name][0],
                )
        if norm_path.startswith((".tools/", ".tools", "build/", "output/")):
            return Resolution(
                status="defined",
                kind="path",
                reason="ścieżka katalogu narzędzi/artefaktów CI",
            )

        # Względna ścieżka do pliku w repozytorium
        if norm_path in index.files or (index.root / norm_path).exists():
            return Resolution(
                status="defined",
                kind="path",
                location=norm_path,
            )

        # Względna ścieżka względem katalogu dokumentu
        if file_path:
            doc_dir = (index.root / file_path).parent
            if (doc_dir / norm_path).exists():
                return Resolution(
                    status="defined",
                    kind="path",
                    location=str((doc_dir / norm_path).relative_to(index.root)),
                )

        # Lista alternatyw A/B (bez wiodącego ./ ani / i bez rozszerzenia pliku)
        if (
            not token_str.startswith(("/", "./"))
            and "/" in norm_path
            and not norm_path.endswith(
                (".sh", ".yml", ".yaml", ".hcl", ".bats", ".py", ".md", ".json", ".conf", ".service")
            )
        ):
            parts = [p for p in norm_path.split("/") if p]
            if len(parts) >= 2:
                part_results = [resolve(Span(token=p, line=0, kind_hint=_classify_token(p)), index) for p in parts]
                if all(r.status in ("defined", "planned") and r.kind != "prose_token" for r in part_results):
                    return Resolution(
                        status="defined",
                        kind="alternatives",
                        reason="wszystkie alternatywy zdefiniowane w repozytorium",
                    )

        # Dopasowanie po jednoznacznej nazwie pliku tylko dla tokenu bez ścieżki.
        if "/" not in norm_path:
            basename_matches = index.file_basenames.get(norm_path, [])
            if len(basename_matches) == 1:
                return Resolution(
                    status="defined",
                    kind="path",
                    location=basename_matches[0],
                )

        return Resolution(
            status="undefined",
            kind="path",
            reason=f"ścieżka '{token_str}' nie istnieje w repozytorium",
        )

    # 4. Zmienne HCL Packera
    if token_str in index.hcl_vars:
        return Resolution(
            status="defined",
            kind="hcl_var",
            location=index.hcl_vars[token_str],
        )

    # 5. Zmienne Ansible
    if token_str in index.ansible_vars:
        return Resolution(
            status="defined",
            kind="ansible_var",
            location=index.ansible_vars[token_str],
        )

    # 6. Funkcje Bash
    if token_str in index.bash_funcs:
        return Resolution(
            status="defined",
            kind="bash_func",
            location=index.bash_funcs[token_str],
        )

    # 6.5. Zmienne Bash (także przypisania VAR=wartość w dokumentacji, np. HUB_OPENED=1)
    if token_str in index.bash_vars:
        return Resolution(
            status="defined",
            kind="bash_var",
            location=index.bash_vars[token_str],
        )
    if "=" in token_str and "/" not in token_str:
        var_name = token_str.partition("=")[0]
        if var_name in index.bash_vars:
            return Resolution(
                status="defined",
                kind="bash_var",
                location=index.bash_vars[var_name],
            )
        if var_name in index.hcl_vars:
            return Resolution(
                status="defined",
                kind="hcl_var",
                location=index.hcl_vars[var_name],
            )
        if var_name in index.ansible_vars:
            return Resolution(
                status="defined",
                kind="ansible_var",
                location=index.ansible_vars[var_name],
            )

    # 6.6. Cele Makefile, role Ansible i zmienne wdrożeniowe z lab.env.example
    if token_str in index.make_targets:
        return Resolution(
            status="defined",
            kind="make_target",
            location=index.make_targets[token_str],
        )
    if token_str in index.ansible_roles:
        return Resolution(
            status="defined",
            kind="ansible_role",
            location=index.ansible_roles[token_str],
        )
    check_dep_name = token_str.partition("=")[0] if ("=" in token_str and "/" not in token_str) else token_str
    if check_dep_name in index.deployment_vars:
        return Resolution(
            status="defined",
            kind="deployment_var",
            location=index.deployment_vars[check_dep_name],
        )

    # 7. Słowa generyczne bez podkreśleń ani myślników (np. nagłówki, proza w backtickach).
    # Wyjątek: jawne wywołanie funkcji bez definicji jest halucynacją, nie prozą.
    if kind_hint != "bash_func" and "_" not in token_str and "-" not in token_str and not token_str.startswith("wlb"):
        return Resolution(
            status="defined",
            kind="prose_token",
            reason="pojęcie ogólne / tekst prozy",
        )

    # 8. Brak definicji — symbol nie został znaleziony
    return Resolution(
        status="undefined",
        kind=kind_hint if kind_hint != "unknown" else "symbol",
        reason=f"symbol '{token_str}' nie posiada definicji w repozytorium (brak w bash, HCL i Ansible)",
    )


# --- Skanowanie dokumentacji i CLI --------------------------------------------


def scan_documents(root: Path | str, scope: str = "docs") -> list[tuple[Span, Resolution]]:
    """Skanuje pliki Markdown w zadanym zakresie i zwraca listę (Span, Resolution)."""
    root_path = Path(root)
    index = build_symbol_index(root_path)
    results: list[tuple[Span, Resolution]] = []

    if scope == "docs":
        doc_dir = root_path / "docs" / "architektura"
        if not doc_dir.is_dir():
            raise FileNotFoundError(f"Katalog zakresu docs nie istnieje: {doc_dir}")
        md_files = sorted(doc_dir.glob("*.md"))
    elif scope == "docs-all":
        doc_dir = root_path / "docs"
        if not doc_dir.is_dir():
            raise FileNotFoundError(f"Katalog zakresu docs-all nie istnieje: {doc_dir}")
        md_files = sorted(doc_dir.rglob("*.md"))
    else:
        target = root_path / scope
        if target.is_file():
            md_files = [target]
        elif target.is_dir():
            md_files = sorted(target.glob("*.md"))
        else:
            raise FileNotFoundError(f"Zakres nie został znaleziony: {target}")

    for md_file in md_files:
        rel_path = str(md_file.relative_to(root_path))
        text = md_file.read_text(encoding="utf-8", errors="replace")
        spans = extract_code_spans(text, file_path=rel_path)
        for span in spans:
            res = resolve(span, index)
            results.append((span, res))

    return results


def main(argv: Sequence[str] | None = None) -> int:
    """Główny punkt wejścia CLI walidatora."""
    parser = argparse.ArgumentParser(
        description="Weryfikuje odwołania do symboli i identyfikatorów w dokumentacji WLB (#367)."
    )
    parser.add_argument(
        "--root",
        default=".",
        help="Ścieżka do głównego katalogu repozytorium (domyślnie: .)",
    )
    parser.add_argument(
        "--scope",
        default="docs",
        help="Zakres sprawdzanych dokumentów (docs -> docs/architektura/*.md, docs-all -> docs/**/*.md)",
    )
    parser.add_argument(
        "--gate",
        action="store_true",
        help="Włącza tryb bramkujący (kod 1 przy znalezieniu nieistniejących symboli)",
    )

    try:
        args = parser.parse_args(argv)
    except SystemExit:
        return 2

    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"BŁĄD: Katalog repozytorium nie istnieje: {root}", file=sys.stderr)
        return 2

    is_gating = args.gate or os.environ.get("WLB_SYMBOL_REFS_GATING", "0") == "1"

    try:
        results = scan_documents(root, scope=args.scope)
    except Exception as exc:
        print(f"BŁĄD: Błąd konfiguracji lub parsera: {exc}", file=sys.stderr)
        return 2

    findings = [(span, res) for span, res in results if res.status == "undefined"]

    if findings:
        print(f"\nZnaleziono {len(findings)} nieistniejących symboli:")
        for span, res in findings:
            print(f"{span.file_path}:{span.line}:{span.token}:{res.reason}")

        if is_gating:
            print(
                "\n### BRAMKA symbol_refs — FAIL (wykryto nieistniejące symbole opisane jako istniejące)",
                file=sys.stderr,
            )
            return 1

        print(
            "\n### RAPORT symbol_refs — znaleziono naruszenia (tryb report-only; "
            "ustaw WLB_SYMBOL_REFS_GATING=1 lub dodaj --gate, aby bramkować)."
        )
        return 0

    checked_count = len(results)
    print(f"symbol_refs: sprawdzono {checked_count} odwołań — wszystkie są zdefiniowane lub zaplanowane (PASS).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
