#!/usr/bin/env bash
# Decyduje, które kosztowne etapy (5–6) uruchomić; wypisuje linie klucz=wartość dla warstwy CI
# (GitHub Actions / GitLab dotenv); format wyjścia jest neutralny platformowo.
#   EVENT    pull_request | merge_group | push | workflow_dispatch | schedule
#   BASE     baza do porównania zmian: PR → base.sha gałęzi docelowej; push → event.before (poprzedni main)
#   LABELS   JSON z etykietami PR, np. ["perf","deploy-test","cloud-test","run-integration"]
#   IN_PERF, IN_EPHEMERAL, IN_CLOUD   wejścia workflow_dispatch (true/false)
#   SCHEDULE wyrażenie cron, które wyzwoliło przebieg (github.event.schedule)
#
# Oszczędność minut CI (#86): ETAP 5 (budowa obrazu na KVM, ~22 min) NIE uruchamia się domyślnie na
# każdym PR — to była największa pozycja kosztu. Ciężką weryfikację robimy rzadziej lub lokalnie:
#   - na żądanie na PR: etykieta "run-integration" (albo "perf"/"deploy-test" — etap 6 potrzebuje obrazu),
#   - jako BRAMKA PO MERGE: push do main buduje obraz, chyba że scalono wyłącznie dokumentację,
#   - w nocnym pełnym buildzie (gdy włączony) oraz ręcznie (workflow_dispatch),
#   - lokalnie zawsze: `make ci` / ci/integration.sh (bez minut GitHuba).
# Zmiany sieci/utwardzenia i ich harnessu wymagają etapu 5 PRZED merge (#63, #16).
set -euo pipefail
EVENT=${EVENT:-push}
LABELS=${LABELS:-[]}
SCHEDULE=${SCHEDULE:-}
BASE=${BASE:-}
# Nocny pełny build (wtorki 03:00 UTC). Przy zmianie
# ustaw tutaj dokładnie ten sam cron, który jest w on.schedule w ci.yml (github.event.schedule zwraca napis crona).
NIGHTLY_CRON="0 3 * * 2"            # wt. nocny pełny build; musi dokładnie zgadzać się ze schedule w ci.yml
INTEGRATION_LABEL="run-integration" # etykieta PR wymuszająca etap 5 na żądanie
CLOUD_LABEL="cloud-test"            # etykieta PR: etap 6c w obu stackach (libvirt potrzebuje obrazu z 5)

# Pliki czysto tekstowe pakowane do obrazu, bez wpływu na jego DZIAŁANIE: strona pomocy Launchera i inne
# .md pod launcher/ (#84/#79). Zmiana samej treści nie wymaga budowy obrazu na KVM (etap 5) — treść tych
# plików waliduje szybki test źródłowy `tests/unit/test_launcher_help.py` (etap 4), więc wyjęcie ich spod
# etapu 5 NIE traci pokrycia #54. Wyłączamy tylko `*.md` (tekst) — konfiguracja launchera (jp_app_launcher.yaml,
# kafelki) nadal wyzwala etap 5, bo zmienia zachowanie. Anchor dokładamy w miejscu użycia.
IMAGE_TEXT_MD='ansible/roles/tljh/files/launcher/[^/]*\.md$'

has_label() { python3 -c 'import json,sys; sys.exit(0 if sys.argv[2] in json.loads(sys.argv[1] or "[]") else 1)' "$LABELS" "$1"; }

# Prawda, gdy WSZYSTKIE pliki zmienione względem $1 to dokumentacja (brak wpływu na obraz).
# Pusta/zerowa baza (np. pierwszy push gałęzi) → nie filtrujemy, budujemy dla bezpieczeństwa.
doc_only() {
  local base=$1
  [[ -z $base || $base == 0000000000000000000000000000000000000000 ]] && return 1
  ! git diff --name-only "$base" HEAD | grep -qvE "^(README\.md|CHANGELOG\.md|przewodnik-vm\.sh|docs/|\.github/dependabot\.yml$|${IMAGE_TEXT_MD})"
}

# network_change BASE: kod 0 oznacza wymaganą integrację. Brak bazy/błąd git
# wymusza walidację; nie pozwalamy uzyskać zielonej bramki przez błąd klasyfikacji.
network_change() {
  local changed
  [[ -n $1 ]] || return 0
  changed=$(git diff --name-only "$1" HEAD) || return 0
  # Pliki tekstowe-w-obrazie (#84) nie liczą się jako zmiana sieci/obrazu — usuwamy je z listy przed
  # klasyfikacją; jeśli zostaną same, końcowy grep nic nie znajdzie i integracja nie jest wymagana.
  changed=$(grep -vE "^${IMAGE_TEXT_MD}" <<<"$changed") || true
  grep -qE '^(ansible/roles/(base|lab_config|tljh)/|cloud-init/|tests/(acceptance|cloud-init/|lib/|proxy_sink\.py)|ci/(changes|integration|ready)\.sh$|\.github/workflows/ci\.yml$)' <<<"$changed"
}

# #149: limity śluzy i ich testy wymagają rzeczywistego jądra przed merge.
storage_change() {
  local changed
  [[ -n $BASE ]] || return 0
  changed=$(git diff --name-only "$BASE" HEAD) || return 0
  grep -qE '^(ansible/roles/storage/|ansible/group_vars/all\.yml$|tests/(sluza_resources\.py|acceptance\.sh|acceptance\.d/80-sluza)|ci/changes\.sh$)' <<<"$changed"
}

# #135: zmiana flavora wlb-radiologia (neuro_apps/desktop, radiologia.yml/packer, testy flavora)
# wymaga przebudowy i testu flavora na realnym jądrze — bug instalatora FSL łapie tylko build.
radiologia_change() {
  local changed
  [[ -n $1 ]] || return 0
  changed=$(git diff --name-only "$1" HEAD) || return 0
  grep -qE '^(ansible/roles/(neuro_apps|desktop)/|ansible/radiologia\.yml$|packer/wlb-radiologia\.pkr\.hcl$|tests/acceptance\.d/(40-pulpit|41-biuro|70-radiologia)\.sh$)' <<<"$changed"
}

# #105: zmiana flavora wlb-memory (memory_apps/desktop, desktop.yml/packer, testy flavora) wymaga
# przebudowy i testu flavora (LibreOffice Calc na pulpicie) na realnym obrazie.
memory_change() {
  local changed
  [[ -n $1 ]] || return 0
  changed=$(git diff --name-only "$1" HEAD) || return 0
  grep -qE '^(ansible/roles/(memory_apps|desktop)/|ansible/desktop\.yml$|packer/wlb-memory\.pkr\.hcl$|tests/acceptance\.d/(40-pulpit|41-biuro|45-memory)\.sh$)' <<<"$changed"
}

# #108: zmiana flavora wlb-histologia (office_apps/desktop/rstudio, histologia.yml/packer, testy flavora)
# wymaga przebudowy i testu flavora (Calc + RStudio + jamovi-Flatpak) na realnym obrazie — sandbox
# bwrap/userns jamovi łapie tylko realne jądro, nie test jednostkowy.
histologia_change() {
  local changed
  [[ -n $1 ]] || return 0
  changed=$(git diff --name-only "$1" HEAD) || return 0
  grep -qE '^(ansible/roles/(office_apps|desktop|rstudio)/|ansible/histologia\.yml$|packer/wlb-histologia\.pkr\.hcl$|tests/acceptance\.d/(40-pulpit|41-biuro|47-histologia|48-office-apps)\.sh$)' <<<"$changed"
}

# #271: zmiana flavora wlb-pediatria (postgres/dbeaver/office_apps/desktop, pediatria.yml/packer, testy flavora)
# wymaga przebudowy i testu stosu danych (klaster PG na /workspace, połączenie DBeaver/JDBC) oraz
# biura/statystyki GUI (Calc, jamovi-Flatpak) na realnym obrazie — init klastra, auth przez .pgpass
# i sandbox bwrap/userns jamovi łapie tylko build/akceptacja, nie test jednostkowy.
pediatria_change() {
  local changed
  [[ -n $1 ]] || return 0
  changed=$(git diff --name-only "$1" HEAD) || return 0
  grep -qE '^(ansible/roles/(postgres|dbeaver|office_apps|desktop)/|ansible/pediatria\.yml$|packer/wlb-pediatria\.pkr\.hcl$|tests/acceptance\.d/(40-pulpit|41-biuro|48-office-apps|72-pediatria)\.sh$|tests/dbeaver-gui-smoke\.sh$|tests/lib/WlbJdbcPing\.java$)' <<<"$changed"
}

# #10: zmiana samej APARATURY POMIAROWEJ 6a (skrypt benchmarku, budżety, ewaluator, helpery i ich testy)
# musi ponownie przejść przez etap 6a na realnym obrazie. Bez tego regresja integralności pomiaru (np.
# cicha zmiana walidacji próbek z #381) trafia na main BEZ uruchomienia benchmarku — bramka, którą #381
# wprowadza, nie zadziałałaby na PR dotykającym właśnie tych plików. ZAKRES wąski i świadomy: tylko pliki
# aparatury. Zmiany ZAWARTOŚCI obrazu (packer/base/desktop/tljh) celowo NIE wyzwalają 6a na PR — pokrywa je
# build nocny; szersze bramkowanie przepaliłoby budżet minut (#86). Wymusza image=true (6a mierzy obraz 5a).
# #497: zmiana samej warstwy 6c (program Pulumi, skrypt etapu, kontrakt stacka i jego test) uruchamia
# na PR tani stack aws-emu (emulator API, BEZ obrazu i BEZ KVM). Realny boot (libvirt) — tylko gdy jest
# obraz z etapu 5 (etykieta cloud-test / run-integration, workflow_dispatch, nocny build).
cloud_change() {
  local changed
  [[ -n $1 ]] || return 1
  changed=$(git diff --name-only "$1" HEAD) || return 1
  grep -qE '^(pulumi/cloud/|ci/cloud-6c\.sh$|ci/cloud_stack\.py$|tests/unit/test_cloud_stack\.py$)' <<<"$changed"
}

perf_change() {
  local changed
  [[ -n $1 ]] || return 0
  changed=$(git diff --name-only "$1" HEAD) || return 0
  grep -qE '^(ci/perf\.sh$|ci/perf-budget\.env$|ci/perf_summary\.py$|tests/perf-remote\.sh$|tests/lib/(local|remote)-common\.sh$|tests/unit/perf-helpers\.bats$|tests/unit/test_perf_(integrity|summary)\.py$)' <<<"$changed"
}

# Etap 5: domyślnie NIE (oszczędność minut). Wyjątki wg zdarzenia poniżej.
image=false
case $EVENT in
  pull_request | merge_group)
    # Sieć/utwardzenie (#63/#16) oraz limity śluzy (#149) zawsze; pozostałe zmiany na etykietę (#86).
    if network_change "$BASE" || storage_change || perf_change "$BASE" || has_label "$INTEGRATION_LABEL" || has_label perf || has_label deploy-test || has_label "$CLOUD_LABEL"; then
      image=true
    fi
    ;;
  push)
    # Bramka po-merge na main: pełna integracja, chyba że scalono wyłącznie dokumentację.
    doc_only "$BASE" || image=true
    ;;
  schedule)
    # nocny pełny build: etapy 1–6 niezależnie od zakresu zmian (regresje spoza repo).
    # cotygodniowo (pon.): tylko etapy 1–4b (nowe CVE w lockach, zmiany licencji) → image=false.
    [[ $SCHEDULE == "$NIGHTLY_CRON" ]] && image=true
    ;;
  workflow_dispatch)
    image=true # ręczny pełny build (świadome uruchomienie)
    ;;
esac

# Radiologia (flavor neuro): opt-in etykietą build-radiologia albo zmiana plików flavora na PR; nocny
# build też go obejmuje. Buduje się na obrazie bazowym, więc wymusza image=true (etap 5 zbuduje bazę). #135
radiologia=false
case $EVENT in
  pull_request | merge_group)
    { has_label build-radiologia || radiologia_change "$BASE"; } && radiologia=true
    ;;
  schedule)
    [[ $SCHEDULE == "$NIGHTLY_CRON" ]] && radiologia=true
    ;;
  workflow_dispatch)
    radiologia=true # ręczny pełny matrix flavorów (#288)
    ;;
esac
[[ $radiologia == true ]] && image=true

# Memory (flavor pulpit+GUI): opt-in etykietą build-memory albo zmiana plików flavora na PR; nocny
# build też go obejmuje. Buduje się na obrazie bazowym, więc wymusza image=true (etap 5 zbuduje bazę). #105
memory=false
case $EVENT in
  pull_request | merge_group)
    { has_label build-memory || memory_change "$BASE"; } && memory=true
    ;;
  schedule)
    [[ $SCHEDULE == "$NIGHTLY_CRON" ]] && memory=true
    ;;
  workflow_dispatch)
    memory=true # ręczny pełny matrix flavorów (#288)
    ;;
esac
[[ $memory == true ]] && image=true

# Histologia (flavor pulpit+Calc+RStudio+jamovi): opt-in etykietą build-histologia albo zmiana plików
# flavora na PR; nocny build też go obejmuje. Buduje się na obrazie bazowym, więc wymusza image=true. #108
histologia=false
case $EVENT in
  pull_request | merge_group)
    { has_label build-histologia || histologia_change "$BASE"; } && histologia=true
    ;;
  schedule)
    [[ $SCHEDULE == "$NIGHTLY_CRON" ]] && histologia=true
    ;;
  workflow_dispatch)
    histologia=true # ręczny pełny matrix flavorów (#288)
    ;;
esac
[[ $histologia == true ]] && image=true

# Pediatria (flavor stosu danych: pulpit+PostgreSQL+DBeaver): opt-in etykietą build-pediatria albo
# zmiana plików flavora na PR; nocny build też go obejmuje. Buduje się na obrazie bazowym -> image=true. #271
pediatria=false
case $EVENT in
  pull_request | merge_group)
    { has_label build-pediatria || pediatria_change "$BASE"; } && pediatria=true
    ;;
  schedule)
    [[ $SCHEDULE == "$NIGHTLY_CRON" ]] && pediatria=true
    ;;
  workflow_dispatch)
    pediatria=true # ręczny pełny matrix flavorów (#288)
    ;;
esac
[[ $pediatria == true ]] && image=true

# Dynamiczna macierz flavorów etapu 5: tylko warianty, które REALNIE się zbudują i przetestują.
# general jest zawsze (gdy image=true — bazowa akceptacja MVP); memory/histologia/radiologia dołączają
# wyłącznie przy opt-in. Dzięki temu job w macierzy = job, który faktycznie buduje — brak fałszywego
# zielonego z gałęzi „pominięto" (#317/P1-5). Nieopt-inowy flavor NIE istnieje jako job, zamiast przechodzić
# na pusto — i nie obciąża budżetu GitHub Actions.
flavors_list=()
[[ $image == true ]] && flavors_list+=(general)
[[ $radiologia == true ]] && flavors_list+=(radiologia)
[[ $memory == true ]] && flavors_list+=(memory)
[[ $histologia == true ]] && flavors_list+=(histologia)
[[ $pediatria == true ]] && flavors_list+=(pediatria)
# JSON budujemy w czystym bashu (bez zależności od pythona — spójny format ", " jak json.dumps);
# nazwy flavorów to kontrolowane literały [a-z], więc nie trzeba escapować.
flavors_json="["
for _f in "${flavors_list[@]}"; do
  [[ $flavors_json == "[" ]] && flavors_json+="\"$_f\"" || flavors_json+=", \"$_f\""
done
flavors_json+="]"

perf=false
{ has_label perf || [[ ${IN_PERF:-false} == true ]]; } && perf=true
# zmiana aparatury pomiarowej na PR/merge_group wymusza 6a — bramka integralności pomiaru (#10/#381)
[[ $EVENT == pull_request || $EVENT == merge_group ]] && perf_change "$BASE" && perf=true
# nocny build obejmuje też benchmarki wydajności (wczesne wykrycie regresji wydajności)
[[ $EVENT == schedule && $SCHEDULE == "$NIGHTLY_CRON" ]] && perf=true
ephemeral=false
{ has_label deploy-test || [[ ${IN_EPHEMERAL:-false} == true ]]; } && ephemeral=true
# etap 6 potrzebuje obrazu z etapu 5
[[ $image == true ]] || perf=false ephemeral=false

# Etap 6c (#497, report-only): macierz stacków jak flavors (JSON). aws-emu nie potrzebuje obrazu; libvirt —
# tak (boot qcow2 z 5a). Na żądanie (etykieta/workflow_dispatch) i w nocnym buildzie oba; zmiana kodu 6c
# na PR — co najmniej aws-emu.
cloud_aws=false cloud_libvirt=false
if has_label "$CLOUD_LABEL" || [[ ${IN_CLOUD:-false} == true ]] || [[ $EVENT == schedule && $SCHEDULE == "$NIGHTLY_CRON" ]]; then
  cloud_aws=true
  [[ $image == true ]] && cloud_libvirt=true
fi
[[ $EVENT == pull_request || $EVENT == merge_group ]] && cloud_change "$BASE" && cloud_aws=true
cloud_stacks="[]"
if [[ $cloud_aws == true && $cloud_libvirt == true ]]; then
  cloud_stacks='["aws-emu", "libvirt"]'
elif [[ $cloud_aws == true ]]; then
  cloud_stacks='["aws-emu"]'
fi

# 4d checks release and export decision contracts. A failed diff requires the proof.
# Lista ścieżek 4d: ci/formal-paths.txt — WSPÓLNE źródło z formal-logic.rules:changes w
# .gitlab-ci.yml (kontrakt sprawdza tests/unit/test_gitlab_ci_contract.py). Brak pliku = fail-closed.
formal=true
formal_paths_file="$(dirname "$0")/formal-paths.txt"
if [[ ! -r $formal_paths_file ]]; then
  echo "changes.sh: brak ci/formal-paths.txt (lista ścieżek 4d)" >&2
  exit 2
fi
mapfile -t formal_paths < <(grep -vE '^[[:space:]]*$' "$formal_paths_file")
if [[ -n $BASE && $EVENT != schedule && $EVENT != workflow_dispatch ]] &&
  git diff --quiet "$BASE" HEAD -- "${formal_paths[@]}"; then
  formal=false
fi

echo "formal=$formal"
echo "image=$image"
echo "radiologia=$radiologia"
echo "memory=$memory"
echo "histologia=$histologia"
echo "pediatria=$pediatria"
echo "flavors=$flavors_json"
echo "perf=$perf"
echo "ephemeral=$ephemeral"
echo "cloud_stacks=$cloud_stacks"
