#!/usr/bin/env python3
"""Etap 6c: kontrakt wdrożenia golden image WLB przez Pulumi (#497).

Warstwa 6c stawia ten sam obraz, który Proxmox dostaje z `ip_cmc/infrastructure`, ale przez
program Pulumi w `pulumi/cloud/`. Obraz jest deployment-agnostyczny (`ci/deployment_vars.py`):
wszystko per Laboratorium idzie przez cloud-init → `/etc/wlb/lab.env` → `wlb-firstboot`. Ten moduł
pilnuje, żeby to, co Pulumi wysyła jako user-data, było poprawne ZANIM trafi do chmury:

- stack należy do zamkniętej listy (`STACKS`), a cel nie wygląda na produkcję (wzorzec 6b);
- w szablonie nie zostaje żaden placeholder `__NAZWA__` — inaczej VM dostaje dosłowny tekst
  zamiast certyfikatu i `wlb-firstboot` odrzuca TLS dopiero na maszynie (drogi, późny błąd);
- `lab.env` zawiera wszystkie zmienne wymagane przez `wlb-firstboot`;
- nadpisania per środowisko (`--set`, np. CIDR sieci NAT libvirt) dotyczą tylko zmiennych,
  które obraz naprawdę czyta — literówka nie przechodzi po cichu.

Używany przez `ci/cloud-6c.sh` (render user-data) i program Pulumi (CIDR-y do reguł zapory).
"""

from __future__ import annotations

import argparse
import base64
import re
import sys
from pathlib import Path

import deployment_vars as dv

# Zamknięta lista stacków 6c. aws-emu: konfiguracja AWS na emulatorze (API, bez bootu);
# libvirt: realny boot obrazu na własnym KVM.
STACKS = ("aws-emu", "libvirt")
CLOUD_CONFIG_HEADER = "#cloud-config"
_PLACEHOLDER = re.compile(r"__[A-Z][A-Z0-9_]*__")
_ASSIGNMENT = re.compile(r"^(?P<name>[A-Z][A-Z0-9_]*)=(?P<value>.*)$")


class ContractError(ValueError):
    """Naruszenie kontraktu 6c — błąd konfiguracji, nie awaria chmury."""


def validate_stack(name: str) -> str:
    """Nazwa stacka z zamkniętej listy; wszystko inne (także `*prod*`) jest odrzucane."""
    if name not in STACKS:
        raise ContractError(f"nieznany stack 6c '{name}' (dozwolone: {', '.join(STACKS)})")
    return name


def refuse_production(*targets: str) -> None:
    """Odmowa dla celów wyglądających na produkcyjne (wzorzec `ci/ephemeral-openstack.sh`)."""
    for target in targets:
        if "prod" in target.lower():
            raise ContractError(f"odmowa: etap 6c nie działa na zasobach produkcyjnych ({target})")


def firstboot_contract(root: Path) -> dict[str, str | None]:
    """Zmienne czytane przez `wlb-firstboot`: nazwa -> domyślna (None = wymagana)."""
    return dv.firstboot_vars((root / dv.FIRSTBOOT).read_text(encoding="utf-8"))


def parse_assignments(items: list[str]) -> dict[str, str]:
    """`KLUCZ=wartość` z linii poleceń; zła składnia to błąd, nie cichy pominięty wpis."""
    found: dict[str, str] = {}
    for item in items:
        match = _ASSIGNMENT.match(item)
        if not match:
            raise ContractError(f"niepoprawne przypisanie '{item}' (oczekiwano KLUCZ=wartość)")
        found[match["name"]] = match["value"]
    return found


def override_labenv(content: str, overrides: dict[str, str]) -> str:
    """Podmienia aktywne wpisy `KLUCZ=...` w treści lab.env; brakujące dopisuje na końcu.

    Zakomentowane wzory zostają nietknięte (dokumentują wartość domyślną), a nadpisanie
    zmiennej występującej tylko w komentarzu dopisuje wpis aktywny.
    """
    lines = content.splitlines()
    pending = dict(overrides)
    for index, line in enumerate(lines):
        match = _ASSIGNMENT.match(line.strip())
        if match and match["name"] in pending:
            lines[index] = f"{match['name']}={pending.pop(match['name'])}"
    lines.extend(f"{name}={value}" for name, value in pending.items())
    return "\n".join(lines) + "\n"


def labenv_entry(data: dict) -> dict:
    """Wpis `write_files` z `/etc/wlb/lab.env`; bez niego obraz nie ma czego skonfigurować."""
    for entry in data.get("write_files") or []:
        if isinstance(entry, dict) and entry.get("path") == dv.LAB_ENV_PATH:
            return entry
    raise ContractError(f"user-data nie zapisuje {dv.LAB_ENV_PATH} (write_files) — wlb-firstboot nie ruszy")


def render_user_data(
    template: str,
    substitutions: dict[str, str],
    overrides: dict[str, str],
    contract: dict[str, str | None],
) -> str:
    """User-data cloud-init gotowy dla 6c albo `ContractError` z przyczyną."""
    import yaml  # lokalnie, jak w deployment_vars: CLI check-stack działa bez PyYAML

    text = template
    for name, value in substitutions.items():
        text = text.replace(f"__{name}__", value)
    leftover = sorted(set(_PLACEHOLDER.findall(text)))
    if leftover:
        raise ContractError(f"niewypełnione placeholdery w user-data: {', '.join(leftover)}")
    if not text.startswith(CLOUD_CONFIG_HEADER):
        raise ContractError(f"user-data musi zaczynać się od '{CLOUD_CONFIG_HEADER}'")

    unknown = sorted(set(overrides) - set(contract))
    if unknown:
        raise ContractError(f"nadpisania spoza kontraktu wlb-firstboot: {', '.join(unknown)}")

    data = yaml.safe_load(text) or {}
    entry = labenv_entry(data)
    content = str(entry.get("content") or "")
    if overrides:
        content = override_labenv(content, overrides)
        entry["content"] = content
    active = {name for name, item in dv.parse_env(content).items() if not item.commented}
    missing = sorted(name for name, default in contract.items() if default is None and name not in active)
    if missing:
        raise ContractError(f"{dv.LAB_ENV_PATH} bez zmiennych wymaganych przez wlb-firstboot: {', '.join(missing)}")

    if not overrides:
        return text  # bez zmian: oryginał z komentarzami jest czytelniejszy w logu
    body = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, default_flow_style=False, width=4096)
    return f"{CLOUD_CONFIG_HEADER}\n{body}"


def labenv_values(user_data: str) -> dict[str, str]:
    """Aktywne wartości lab.env z gotowego user-data (np. CIDR-y do reguł zapory chmury)."""
    import yaml

    content = str(labenv_entry(yaml.safe_load(user_data) or {}).get("content") or "")
    return {name: item.value for name, item in dv.parse_env(content).items() if not item.commented}


def resolve_image(explicit: str | None, output_dir: Path) -> Path:
    """Obraz do wdrożenia: jawna ścieżka albo najnowszy `*.qcow2` z `output/` (jak 6b)."""
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            raise ContractError(f"brak obrazu {path}")
        return path
    images = sorted(output_dir.rglob("*.qcow2"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not images:
        raise ContractError(f"brak obrazu *.qcow2 w {output_dir} (WLB_CLOUD_IMAGE albo make build)")
    return images[0]


def _read_substitutions(text_items: list[str], b64_items: list[str]) -> dict[str, str]:
    subs = {
        name: Path(path).read_text(encoding="utf-8").strip() for name, path in parse_assignments(text_items).items()
    }
    for name, path in parse_assignments(b64_items).items():
        subs[name] = base64.b64encode(Path(path).read_bytes()).decode("ascii")
    return subs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Kontrakt etapu 6c (Pulumi): stack i user-data.")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check-stack", help="waliduje nazwę stacka i cel (odmowa *prod*)")
    check.add_argument("stack")
    check.add_argument("--target", action="append", default=[], help="np. URI libvirt, endpoint")

    render = sub.add_parser("render", help="render user-data cloud-init dla 6c")
    render.add_argument("--template", type=Path, required=True)
    render.add_argument("--out", type=Path, required=True)
    render.add_argument("--sub", action="append", default=[], help="NAZWA=plik: __NAZWA__ <- treść pliku")
    render.add_argument("--sub-b64", action="append", default=[], help="NAZWA=plik: __NAZWA__ <- base64 pliku")
    render.add_argument("--set", action="append", default=[], help="KLUCZ=wartość: nadpisanie w lab.env")

    image = sub.add_parser("image", help="ścieżka obrazu do wdrożenia")
    image.add_argument("--explicit", default=None)
    image.add_argument("--output-dir", type=Path, default=Path("output"))

    args = parser.parse_args(argv)
    try:
        if args.command == "check-stack":
            refuse_production(args.stack, *args.target)
            print(validate_stack(args.stack))
        elif args.command == "render":
            text = render_user_data(
                args.template.read_text(encoding="utf-8"),
                _read_substitutions(args.sub, args.sub_b64),
                parse_assignments(args.set),
                firstboot_contract(args.root),
            )
            args.out.write_text(text, encoding="utf-8")
            print(f"user-data 6c: {args.out}")
        else:
            print(resolve_image(args.explicit, args.output_dir))
    except ContractError as error:
        print(f"6c: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
