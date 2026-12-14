#!/usr/bin/env python3
"""Etap 5 (KVM) w GitLab CI: potok podrzędny z wyników ci/changes.sh.

    python3 ci/gitlab_stage5.py > stage5.yml      # wejście: zmienne z changes.env (dotenv)

GitHub Actions wybiera warianty macierzą z wyjść joba lint; GitLab ocenia `rules:` przy
tworzeniu potoku, zanim istnieje changes.env, więc etap 5 to potok podrzędny generowany
z tych samych flag (image, radiologia, memory, histologia, pediatria):

- image=false: jeden job informacyjny (jak „skipped” na GitHubie), bez budowy,
- image=true: 5a `build-base` + `integration:<wariant>` (general zawsze, pozostałe wg flag),
  te same zmienne co .github/workflows/ci.yml (REUSE_IMAGE, IMAGE_DATE, WLB_BUILD_*, Lynis).

Obraz 5a→5 (qcow2 > 4 GB) idzie przez dysk runnera `kvm` (/ci-images, sprzątane po 2 dniach),
nie przez artefakty GitLaba (limit instancji): wszystkie joby z tagiem kvm chodzą na tej samej
maszynie (ipcmc-cortex-kvm, VM 250). Katalog: /ci-images/wlb-golden-image/<id potoku nadrzędnego>.
"""

from __future__ import annotations

import json
import os
import sys

FLAVORS = ("radiologia", "memory", "histologia", "pediatria")
HANDOFF = "/ci-images/wlb-golden-image/$PARENT_PIPELINE_ID"
# Ta sama wersja co WAZUH_IMAGE w ci/wazuh-logtest.sh i job observability-wazuh (etap 3.5).
WAZUH_IMAGE = "wazuh/wazuh-manager:4.14.9@sha256:dbb337727a6b6b17e24b1ccfe4c6e95fd983286ba0ccbf29d568144aa9527c6b"
# Warianty, których integracja sprawdza dostarczenie zdarzeń do SIEM (siem_wazuh w ci/integration.sh).
SIEM_FLAVORS = ("general",)
APT = (
    "python3 python3-venv make git curl ca-certificates build-essential openssh-client jq openssl "
    "psmisc qemu-system-x86 qemu-utils cloud-image-utils genisoimage"
)


def flag(name: str) -> bool:
    return os.environ.get(name, "false").strip().lower() == "true"


def flavors() -> list[str]:
    return ["general"] + [f for f in FLAVORS if flag(f)]


def common() -> dict:
    return {
        "image": "ubuntu:24.04",
        "tags": ["kvm"],
        "cache": {"key": {"files": ["ci/install-tools.sh", "ci/requirements-lint.txt"]}, "paths": [".tools/"]},
        "before_script": [
            "apt-get update -qq",
            f"apt-get install -yqq --no-install-recommends {APT}",
            'git config --global --add safe.directory "$CI_PROJECT_DIR"',
            # /dev/kvm r/w wystarcza (bez udevd/sudo w kontenerze), jak w kvm-probe
            'test -r /dev/kvm && test -w /dev/kvm || { echo "Brak r/w /dev/kvm — etap 5 wymaga runnera kvm"; exit 1; }',
        ],
    }


def pipeline() -> dict:
    variables = {
        "GIT_DEPTH": "0",
        "TOOLS_DIR": "$CI_PROJECT_DIR/.tools",
        "DEBIAN_FRONTEND": "noninteractive",
        "IMAGE_VERSION": "0.0.0-ci.$PARENT_PIPELINE_ID",
    }
    if not flag("image"):
        return {
            "variables": variables,
            "etap-5-pominiety": {
                "image": "alpine:3",
                "tags": ["kvm"],
                "script": ['echo "Etap 5 pominięty: ci/changes.sh dał image=false (bez zmian w obrazie)."'],
            },
        }
    build_flags = {f"WLB_BUILD_{f.upper()}": "1" if flag(f) else "0" for f in FLAVORS}
    doc: dict = {"stages": ["baza", "integracja"], "variables": variables}
    doc["build-base"] = {
        **common(),
        "stage": "baza",
        "timeout": "90m",
        # Tylko porażka. Udana baza nie przekazuje swojego guard.jsonl do integracji.
        "artifacts": {"when": "on_failure", "expire_in": "7 days", "paths": ["build/ci-logs/guard.jsonl"]},
        "script": [
            "ci/install-tools.sh lint security",
            "export IMAGE_DATE=$(date +%Y%m%d)",
            'ci/guard.sh --name "5a. Budowa bazy" --timeout 70m --memory auto -- ci/integration.sh build-base',
            # przekazanie do 5: obraz, artefakty budowy i data (nazwa obrazu ją zawiera)
            f'rm -rf "{HANDOFF}" && mkdir -p "{HANDOFF}"',
            f'cp -a output build/artifacts "{HANDOFF}/" && printf "%s\\n" "$IMAGE_DATE" > "{HANDOFF}/image_date"',
            f'du -sh "{HANDOFF}"',
        ],
    }
    for flavor in flavors():
        doc[f"integration:{flavor}"] = {
            **common(),
            "stage": "integracja",
            "needs": ["build-base"],
            "timeout": "180m",
            "variables": {
                "REUSE_IMAGE": "1",
                "WLB_FLAVOR": flavor,
                # sonda Wazuh (#17) na logu SIEM idzie osobnym jobem wazuh-siem:<wariant>
                "WLB_PROBES": "jobs",
                **build_flags,
                # wartości domyślne jak vars.* w ci.yml; zmienne CI/CD projektu mają pierwszeństwo
                "WLB_LYNIS_GATING": "0",
                "WLB_LYNIS_BASELINE": "72",
                "WLB_CHANNEL_GATING": "0",
            },
            "script": [
                f'test -s "{HANDOFF}/image_date" || {{ echo "Brak obrazu z 5a w {HANDOFF}"; exit 1; }}',
                f'mkdir -p build && cp -a "{HANDOFF}/output" . && cp -a "{HANDOFF}/artifacts" build/',
                f'export IMAGE_DATE=$(cat "{HANDOFF}/image_date")',
                "ci/install-tools.sh lint security e2e",
                f'ci/guard.sh --name "5. Integracja ({flavor})" --timeout 150m --memory auto -- ci/integration.sh',
                "ci/integration.sh image-sca",
            ],
            "artifacts": {
                "when": "always",
                "expire_in": "30 days",
                "paths": [
                    "build/ci-logs/",
                    "build/artifacts/",
                    "build/sca/",
                    "output/*/*.sha256",
                    "output/*/packer-manifest.json",
                ],
            },
        }
    for flavor in [f for f in flavors() if f in SIEM_FLAVORS]:
        # #17 na prawdziwym strumieniu z VM: menedżer Wazuh w obrazie joba (bez dockera), log z artefaktów
        doc[f"wazuh-siem:{flavor}"] = {
            "stage": "integracja",
            "needs": [{"job": f"integration:{flavor}", "artifacts": True}],
            "image": {"name": WAZUH_IMAGE, "entrypoint": [""]},
            "tags": ["image-build"],
            "variables": {"WAZUH_IN_IMAGE": "1"},
            "script": [
                'test -s build/ci-logs/siem.log || { echo "Brak build/ci-logs/siem.log z integracji"; exit 1; }',
                "ci/wazuh-logtest.sh build/ci-logs/siem.log --expect-untrusted sluza_out.export_request",
            ],
            "artifacts": {"when": "always", "expire_in": "30 days", "paths": ["build/wazuh/"]},
        }
    return doc


def main() -> int:
    # JSON jest poprawnym YAML-em — bez zależności od PyYAML w jobie generującym.
    json.dump(pipeline(), sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
