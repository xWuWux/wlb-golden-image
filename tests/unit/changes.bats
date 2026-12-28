#!/usr/bin/env bats
# Bramkowanie kosztownych etapów 5–6 (ci/changes.sh). Kluczowa zasada #86:
# etap 5 na PR sieci/utwardzenia jest obowiązkowy (#63); pozostałe PR na żądanie (#86).

load helpers

CHANGES="$REPO_ROOT/ci/changes.sh"

# Izolacja: zmienne IN_* (workflow_dispatch) wyciekają z pipeline'u do procesu bats
# (np. globalne IN_PERF=true przy ręcznym „Run pipeline" na GitLabie), co zmieniałoby wynik
# ci/changes.sh. Każdy test ustala wejścia jawnie, więc czyścimy je przed każdym testem.
setup() { unset IN_PERF IN_EPHEMERAL IN_CLOUD; }

# has_line WZORZEC — czy wyjście skryptu zawiera dokładnie taką linię klucz=wartość
has_line() { echo "$output" | grep -qxF "$1"; } # -F: linia klucz=wartość jest literałem (JSON z [ ] nie jest regexem)

# repo_with_base PLIK... — tworzy repo git z bazowym commitem i zmianą podanych plików w HEAD;
# ustawia $BASE na SHA bazy i przechodzi do repo (dla ścieżki push/doc_only).
repo_with_base() {
  local r="$BATS_TEST_TMPDIR/repo"
  rm -rf "$r"
  mkdir -p "$r"
  cd "$r" || return 1
  git init -q
  git config user.email t@example.com
  git config user.name tester
  mkdir -p docs
  echo base >README.md
  echo base >docs/x.md
  git add -A
  git commit -qm base
  BASE=$(git rev-parse HEAD)
  for f in "$@"; do mkdir -p "$(dirname "$f")"; echo zmiana >>"$f"; done
  git add -A
  git commit -qm head
  export BASE
}

# --- PR: domyślnie BEZ etapu 5 (największa oszczędność minut) ---

@test "PR bez etykiet: etap 5/6 pominięty (#86)" {
  repo_with_base docs/x.md
  run env EVENT=pull_request LABELS='[]' bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "image=false"
  has_line "perf=false"
  has_line "ephemeral=false"
  has_line "flavors=[]" # brak etapu 5 -> pusta macierz flavorów (#317/P1-5)
  has_line "cloud_stacks=[]" # 6c tylko na żądanie lub przy zmianie warstwy 6c (#497)
}

@test "PR ze zmianą poza siecią, bez etykiety: bez etapu 5 (#86)" {
  repo_with_base envs/r/renv.lock
  run env EVENT=pull_request LABELS='["dokumentacja"]' bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "image=false"
}

@test "PR z etykietą run-integration: etap 5 na żądanie (#86)" {
  run env EVENT=pull_request LABELS='["run-integration"]' BASE= bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "image=true"
}

@test "PR z etykietą perf: etap 5 + 6a (etap 6 potrzebuje obrazu)" {
  run env EVENT=pull_request LABELS='["perf"]' BASE= bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "image=true"
  has_line "perf=true"
}

@test "PR z etykietą deploy-test: etap 5 + 6b" {
  run env EVENT=pull_request LABELS='["deploy-test"]' BASE= bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "image=true"
  has_line "ephemeral=true"
}

# --- push do main: bramka po-merge ---

@test "push ze zmianą kodu: etap 5 jako bramka po-merge" {
  repo_with_base ansible/roles/tljh/files/wlb-hub-user
  run env EVENT=push bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "image=true"
}

@test "push tylko z dokumentacją: etap 5 pominięty" {
  repo_with_base README.md docs/x.md
  run env EVENT=push bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "image=false"
}

@test "push tylko z CHANGELOG.md: etap 5 pominięty (#84)" {
  repo_with_base CHANGELOG.md
  run env EVENT=push bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "image=false"
}

@test "tekst-w-obrazie: PR/push zmieniający tylko pomoc.md Launchera pomija etap 5 (#84)" {
  repo_with_base ansible/roles/tljh/files/launcher/pomoc.md
  run env EVENT=pull_request LABELS='[]' bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "image=false" # treść walidowana w etapie 4 (test_launcher_help.py), nie na KVM
  run env EVENT=push bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "image=false"
}

@test "tekst-w-obrazie: pomoc.md razem z kodem nadal wyzwala etap 5 (#84)" {
  repo_with_base ansible/roles/tljh/files/launcher/pomoc.md ansible/roles/tljh/tasks/main.yml
  run env EVENT=pull_request LABELS='[]' bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "image=true" # zmiana roli tljh obok tekstu — build wymagany
}

@test "tekst-w-obrazie: konfiguracja Launchera (yaml) NIE jest zwolniona — wyzwala etap 5 (#84)" {
  repo_with_base ansible/roles/tljh/files/launcher/jp_app_launcher.yaml
  run env EVENT=pull_request LABELS='[]' bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "image=true" # kafelki/konfiguracja zmieniają zachowanie — tylko *.md jest tekstem
}

@test "push z pustą/zerową bazą: buduj dla bezpieczeństwa" {
  repo_with_base README.md
  run env EVENT=push BASE=0000000000000000000000000000000000000000 bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "image=true"
}

# --- schedule / workflow_dispatch ---

@test "schedule nocny (NIGHTLY_CRON): pełny build 1–6" {
  run env EVENT=schedule SCHEDULE="0 3 * * 2" bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "image=true"
  has_line "perf=true"
  has_line "radiologia=true"
  has_line "memory=true"
  has_line "histologia=true"
  has_line "pediatria=true"
  has_line 'flavors=["general", "radiologia", "memory", "histologia", "pediatria"]' # pełna macierz (#317/P1-5)
}

@test "ci.yml i changes.sh: NIGHTLY_CRON jest identyczny ze schedule w workflow" {
  local workflow="$REPO_ROOT/.github/workflows/ci.yml"
  local changes_cron
  changes_cron=$(grep '^NIGHTLY_CRON=' "$CHANGES" | cut -d'"' -f2)
  [ -n "$changes_cron" ]
  grep -Fq -- "- cron: \"$changes_cron\"" "$workflow"
}

@test "schedule tygodniowy (inny cron): tylko etapy 1–4" {
  run env EVENT=schedule SCHEDULE="0 5 * * 1" bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "image=false"
}

@test "workflow_dispatch: ręczny pełny build; IN_PERF wyzwala 6a" {
  run env EVENT=workflow_dispatch IN_PERF=true bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "image=true"
  has_line "perf=true"
  has_line "radiologia=true"
  has_line "memory=true"
  has_line "histologia=true"
  has_line "pediatria=true"
}

@test "śluza: PR i merge_group wymagają integracji bez etykiety (#149)" {
  for file in ansible/roles/storage/templates/60-resources.conf.j2 ansible/group_vars/all.yml \
    tests/sluza_resources.py tests/acceptance.sh ci/changes.sh; do
    repo_with_base "$file"
    for event in pull_request merge_group; do
      run env EVENT="$event" LABELS='[]' bash "$CHANGES"
      [ "$status" -eq 0 ]
      has_line "image=true"
    done
  done
}

@test "radiologia: zmiana plików flavora wyzwala build+test radiologii (#135)" {
  for file in ansible/roles/neuro_apps/tasks/main.yml ansible/radiologia.yml \
    packer/wlb-radiologia.pkr.hcl tests/acceptance.d/70-radiologia.sh; do
    repo_with_base "$file"
    run env EVENT=pull_request LABELS='[]' bash "$CHANGES"
    [ "$status" -eq 0 ]
    has_line "radiologia=true"
    has_line "image=true" # radiologia layered na bazie — baza musi się zbudować
  done
}

@test "radiologia: etykieta build-radiologia wyzwala flavor na żądanie (#135)" {
  repo_with_base docs/x.md
  run env EVENT=pull_request LABELS='["build-radiologia"]' bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "radiologia=true"
  has_line "image=true"
  has_line 'flavors=["general", "radiologia"]' # tylko opt-in flavor + general (#317/P1-5)
}

@test "pediatria: zmiana plików flavora wyzwala build+test pediatrii (#271)" {
  for file in ansible/roles/postgres/tasks/main.yml ansible/roles/dbeaver/tasks/main.yml \
    ansible/roles/office_apps/tasks/main.yml \
    ansible/pediatria.yml packer/wlb-pediatria.pkr.hcl tests/acceptance.d/48-office-apps.sh \
    tests/acceptance.d/72-pediatria.sh tests/dbeaver-gui-smoke.sh; do
    repo_with_base "$file"
    run env EVENT=pull_request LABELS='[]' bash "$CHANGES"
    [ "$status" -eq 0 ]
    has_line "pediatria=true"
    has_line "image=true" # pediatria layered na bazie — baza musi się zbudować
  done
}

@test "pediatria: etykieta build-pediatria wyzwala flavor na żądanie (#271)" {
  repo_with_base docs/x.md
  run env EVENT=pull_request LABELS='["build-pediatria"]' bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "pediatria=true"
  has_line "image=true"
  has_line 'flavors=["general", "pediatria"]' # tylko opt-in flavor + general (#317/P1-5)
}

@test "flavors: etap 5 obowiązkowy bez flavora -> macierz tylko general (#317/P1-5)" {
  repo_with_base ansible/roles/storage/templates/60-resources.conf.j2
  run env EVENT=pull_request LABELS='[]' bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "image=true"
  has_line "radiologia=false"
  has_line "memory=false"
  has_line "histologia=false"
  has_line 'flavors=["general"]' # nieopt-inowe flavory nie są jobem, zamiast przechodzić na pusto
}

@test "radiologia: zmiana spoza flavora nie wyzwala radiologii (#135)" {
  repo_with_base envs/r/renv.lock
  run env EVENT=pull_request LABELS='["dokumentacja"]' bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "radiologia=false"
}

@test "memory: zmiana plików flavora wyzwala build+test memory (#105)" {
  for file in ansible/roles/memory_apps/tasks/main.yml ansible/desktop.yml \
    packer/wlb-memory.pkr.hcl tests/acceptance.d/45-memory.sh; do
    repo_with_base "$file"
    run env EVENT=pull_request LABELS='[]' bash "$CHANGES"
    [ "$status" -eq 0 ]
    has_line "memory=true"
    has_line "image=true" # memory layered na bazie — baza musi się zbudować
  done
}

@test "memory: etykieta build-memory wyzwala flavor na żądanie (#105)" {
  repo_with_base docs/x.md
  run env EVENT=pull_request LABELS='["build-memory"]' bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "memory=true"
  has_line "image=true"
}

@test "memory: zmiana spoza flavora nie wyzwala memory (#105)" {
  repo_with_base envs/r/renv.lock
  run env EVENT=pull_request LABELS='["dokumentacja"]' bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "memory=false"
}

@test "histologia: zmiana plików flavora wyzwala build+test histologii (#108)" {
  for file in ansible/roles/office_apps/tasks/main.yml ansible/histologia.yml \
    packer/wlb-histologia.pkr.hcl tests/acceptance.d/47-histologia.sh \
    tests/acceptance.d/48-office-apps.sh ansible/roles/rstudio/tasks/main.yml; do
    repo_with_base "$file"
    run env EVENT=pull_request LABELS='[]' bash "$CHANGES"
    [ "$status" -eq 0 ]
    has_line "histologia=true"
    has_line "image=true" # histologia layered na bazie — baza musi się zbudować
  done
}

@test "histologia: etykieta build-histologia wyzwala flavor na żądanie (#108)" {
  repo_with_base docs/x.md
  run env EVENT=pull_request LABELS='["build-histologia"]' bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "histologia=true"
  has_line "image=true"
}

@test "histologia: zmiana spoza flavora nie wyzwala histologii (#108)" {
  repo_with_base envs/r/renv.lock
  run env EVENT=pull_request LABELS='["dokumentacja"]' bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "histologia=false"
}

@test "perf: zmiana aparatury pomiarowej wyzwala 6a bez etykiety — bramka #10/#381" {
  for file in ci/perf.sh ci/perf-budget.env ci/perf_summary.py tests/perf-remote.sh \
    tests/lib/local-common.sh tests/lib/remote-common.sh tests/unit/perf-helpers.bats \
    tests/unit/test_perf_integrity.py tests/unit/test_perf_summary.py; do
    repo_with_base "$file"
    for event in pull_request merge_group; do
      run env EVENT="$event" LABELS='[]' bash "$CHANGES"
      [ "$status" -eq 0 ]
      has_line "image=true" # 6a mierzy obraz z etapu 5a — baza musi się zbudować
      has_line "perf=true"
    done
  done
}

@test "perf: zmiana spoza aparatury (dokumentacja) NIE wyzwala 6a (#10/#86)" {
  repo_with_base docs/x.md
  run env EVENT=pull_request LABELS='[]' bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "perf=false"
  has_line "image=false"
}

@test "perf: zmiana zawartości obrazu (rola base) buduje obraz, ale NIE wyzwala 6a na PR (#10/#86)" {
  # Świadome zawężenie: perf_change dotyczy tylko aparatury pomiarowej, nie treści obrazu. Zmiana roli base
  # wymusza image=true (integracja #63), ale 6a na PR zostaje opt-in (etykieta perf) — build nocny i tak
  # mierzy wydajność całego obrazu; szersza bramka na PR przepalałaby minuty (#86).
  repo_with_base ansible/roles/base/tasks/main.yml
  run env EVENT=pull_request LABELS='[]' bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "image=true" # treść obrazu → integracja
  has_line "perf=false" # ale nie benchmark
}

@test "PR i merge_group: sieć i harness wymagają KVM bez etykiety (#63, #16)" {
  for file in ansible/roles/base/tasks/main.yml ansible/roles/lab_config/files/wlb-firstboot \
    ansible/roles/tljh/templates/config.j2 cloud-init/lab.env.example tests/proxy_sink.py \
    tests/acceptance.d/30-sysctl-coredump.sh ci/integration.sh ci/changes.sh ci/ready.sh \
    .github/workflows/ci.yml; do
    repo_with_base "$file"
    for event in pull_request merge_group; do
      run env EVENT="$event" LABELS='[]' bash "$CHANGES"
      [ "$status" -eq 0 ]
      has_line "image=true"
    done
  done
}

@test "PR: brak albo błędna baza nie omija integracji (#63)" {
  for base in '' invalid-ref; do
    run env EVENT=pull_request BASE="$base" LABELS='[]' bash "$CHANGES"
    [ "$status" -eq 0 ]
    has_line "image=true"
  done
}

@test "dowody wydania: zmiana konsumenta, katalogu lub dowodu wymaga 4d (#352)" {
  for path in formal/Release.lean ansible/roles/storage/tasks/main.yml release/image-catalog.json \
    ci/verify_platform_images.py ci/release.sh .github/workflows/release.yml tests/unit/platform_image_cases.py tests/unit/test_formal_adapter.py; do
    repo_with_base "$path"
    run env EVENT=merge_group bash "$CHANGES"
    [ "$status" -eq 0 ]
    has_line "formal=true"
  done
}

@test "dowody wydania: dokumentacja pomija 4d, nieznana baza i harmonogram go wymagają (#352)" {
  repo_with_base docs/x.md
  run env EVENT=pull_request bash "$CHANGES"
  has_line "formal=false"
  run env EVENT=pull_request BASE=missing-revision bash "$CHANGES"
  has_line "formal=true"
  run env EVENT=schedule bash "$CHANGES"
  has_line "formal=true"
}

@test "pulpit biuro: zmiana tests/acceptance.d/41-biuro.sh wyzwala wszystkie flavory pulpitu (#272)" {
  repo_with_base tests/acceptance.d/41-biuro.sh
  run env EVENT=pull_request LABELS='[]' bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "image=true"
  has_line "radiologia=true"
  has_line "memory=true"
  has_line "histologia=true"
  has_line "pediatria=true"
}

# 4d: lista ścieżek jest w ci/formal-paths.txt (wspólna z formal-logic.rules:changes). Brak pliku
# = fail-closed (exit 2), by nie policzyć formal=false bez rzetelnej listy. Kopia skryptu bez
# sąsiedniego formal-paths.txt => $(dirname $0)/formal-paths.txt nieczytelny.
@test "4d: brak ci/formal-paths.txt => fail-closed (exit 2)" {
  repo_with_base formal/model.lean
  cp "$CHANGES" "$BATS_TEST_TMPDIR/changes-noformal.sh"
  run env EVENT=pull_request LABELS='[]' bash "$BATS_TEST_TMPDIR/changes-noformal.sh"
  [ "$status" -eq 2 ]
  echo "$output" | grep -q "formal-paths.txt"
}

# --- Etap 6c (#497): macierz stacków Pulumi, report-only ---

@test "6c: zmiana warstwy Pulumi na PR — tylko aws-emu, bez obrazu (#497)" {
  repo_with_base pulumi/cloud/__main__.py
  run env EVENT=pull_request LABELS='[]' bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "image=false"
  has_line 'cloud_stacks=["aws-emu"]'
}

@test "6c: zmiana ci/cloud_stack.py lub ci/cloud-6c.sh na PR — aws-emu (#497)" {
  repo_with_base ci/cloud_stack.py ci/cloud-6c.sh
  run env EVENT=pull_request LABELS='[]' bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line 'cloud_stacks=["aws-emu"]'
}

@test "6c: etykieta cloud-test — obraz z etapu 5 i oba stacki (#497)" {
  repo_with_base docs/x.md
  run env EVENT=pull_request LABELS='["cloud-test"]' bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "image=true"
  has_line 'cloud_stacks=["aws-emu", "libvirt"]'
}

@test "6c: workflow_dispatch z IN_CLOUD=true — oba stacki; bez wejścia — brak (#497)" {
  run env EVENT=workflow_dispatch IN_CLOUD=true BASE= bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line 'cloud_stacks=["aws-emu", "libvirt"]'
  run env EVENT=workflow_dispatch BASE= bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "cloud_stacks=[]"
}

@test "6c: nocny pełny build — oba stacki; push do main — brak (#497)" {
  run env EVENT=schedule SCHEDULE="0 3 * * 2" bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line 'cloud_stacks=["aws-emu", "libvirt"]'
  repo_with_base ansible/roles/base/tasks/main.yml
  run env EVENT=push bash "$CHANGES"
  [ "$status" -eq 0 ]
  has_line "cloud_stacks=[]"
}
