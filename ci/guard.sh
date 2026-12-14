#!/usr/bin/env bash
# Strażnik zasobów: uruchamia polecenie z limitem czasu i pamięci i klasyfikuje wynik.
#
#   ci/guard.sh --name NAZWA [--timeout 30m] [--memory 2G] [--optional] [--ok-codes 0,1]
#                [--require-cgroup] [--infra-exit-code 75] -- POLECENIE...
#
# Po co: proces, który zużyje całą pamięć runnera, zabija też agenta GitHub Actions — job kończy się
# wtedy "The operation was canceled" bez logów i artefaktów (tak było z osv-scanner na dpkg-status).
# Pod strażnikiem OOM zabija tylko to polecenie, a runner dokańcza job i zapisuje logi.
#
# Limit pamięci przez cgroup (systemd-run --scope, w CI przez sudo); bez systemd tylko limit czasu.
# Wynik (dopisywany do build/ci-logs/guard.jsonl i adnotacji GitHub):
#   OK        kod 0
#   FAIL      polecenie zakończyło się błędem (kod != 0) — zwykły błąd testu/narzędzia
#   TIMEOUT   przekroczony limit czasu (kod 124)
#   OOM       zabite przez limit pamięci (kod 137)
#   INFRA     brak wymaganego cgroup (tylko z --require-cgroup, kod 75)
# --memory auto: cała pamięć maszyny minus 1 GB — zapas, który zawsze zostaje dla agenta runnera.
# --optional: błąd nie przerywa (kod 0), ale jest raportowany jako ostrzeżenie.
# --ok-codes: kody wyjścia oznaczające sukces (np. osv-scanner: 1 = znaleziono podatności — dla raportu to OK).
# --require-cgroup: brak cgroup to INFRA (domyślnie kod 75), a nie cichy fallback do samego timeoutu.
#                   Opt-in; domyślnie zachowanie bez zmian.
# --infra-exit-code: kod wyjścia dla INFRA (domyślnie 75; nie koliduje z 124/137).
# guard.jsonl dostaje category oraz cgroup=true/false także bez flagi — to sygnał, czy runner
# faktycznie egzekwuje limit pamięci.
# shellcheck source=ci/common.sh
. "$(dirname "$0")/common.sh"
set +e # common.sh ustawia -e; guard sam klasyfikuje kod wyjścia polecenia
set -uo pipefail

NAME="" TIMEOUT=30m MEMORY="" OPTIONAL=0 OK_CODES=0 REQUIRE_CGROUP=0 INFRA_EXIT_CODE=75
while [[ $# -gt 0 ]]; do
  case $1 in
    --name) NAME=$2 && shift 2 ;;
    --timeout) TIMEOUT=$2 && shift 2 ;;
    --memory) MEMORY=$2 && shift 2 ;;
    --optional) OPTIONAL=1 && shift ;;
    --ok-codes) OK_CODES=$2 && shift 2 ;;
    --require-cgroup) REQUIRE_CGROUP=1 && shift ;;
    --infra-exit-code) INFRA_EXIT_CODE=$2 && shift 2 ;;
    --) shift && break ;;
    *) echo "guard: nieznana opcja $1" >&2 && exit 2 ;;
  esac
done
[[ -n $NAME && $# -gt 0 ]] || {
  echo "użycie: ci/guard.sh --name NAZWA [--timeout 30m] [--memory 2G] [--optional] [--require-cgroup] [--infra-exit-code 75] -- POLECENIE..." >&2
  exit 2
}
[[ $INFRA_EXIT_CODE =~ ^[0-9]+$ ]] || {
  echo "guard: --infra-exit-code musi być liczbą całkowitą" >&2
  exit 2
}
if [[ $MEMORY == auto ]]; then
  MEMORY="$(($(awk '/MemTotal/ {print $2}' /proc/meminfo) / 1024 - 1024))M"
fi
LOG_DIR=${GUARD_LOG_DIR:-build/ci-logs}
RUNBOOK=${GUARD_RUNBOOK:-docs/ci-runbook.md}
mkdir -p "$LOG_DIR"

write_log() { # write_log STATUS CODE ELAPSED CATEGORY CGROUP INFRA
  local status=$1 code=$2 elapsed=$3 category=$4 cgroup=$5 infra=$6
  local cgroup_json=false
  [[ $cgroup == 1 ]] && cgroup_json=true
  printf '{"name": "%s", "status": "%s", "exit_code": %d, "seconds": %d, "timeout": "%s", "memory": "%s", "optional": %s, "category": "%s", "cgroup": %s, "infra": %s}\n' \
    "$NAME" "$status" "$code" "$elapsed" "$TIMEOUT" "${MEMORY:-brak}" \
    "$([[ $OPTIONAL == 1 ]] && echo true || echo false)" "$category" "$cgroup_json" "$infra" \
    >>"$LOG_DIR/guard.jsonl"
}

annotate() { # annotate POZIOM TYTUŁ TREŚĆ — adnotacja GitHub (lokalnie: stderr)
  if [[ "$(ci_platform)" == github ]]; then
    ci_annotate "$1" "$2" "$3"
  else
    echo "guard: [$2] $3" >&2
  fi
}

cgroup_dir() { # własny cgroup v2 (root + ścieżka z /proc/self/cgroup); WLB_CGROUP_* do testów
  local root=${WLB_CGROUP_ROOT:-/sys/fs/cgroup}
  local rel=${WLB_CGROUP_PATH:-}
  if [[ -z $rel ]]; then
    rel=$(awk -F: '$1 == "0" {print $3; exit}' /proc/self/cgroup 2>/dev/null || true)
  fi
  printf '%s%s' "$root" "$rel"
}

cgroup_oom_kill_count() { # licznik oom_kill z memory.events; brak pliku = 0
  local dir
  dir=$(cgroup_dir)
  [[ -r $dir/memory.events ]] || {
    echo 0
    return 0
  }
  awk '$1 == "oom_kill" {print $2; found=1} END {if (!found) print 0}' "$dir/memory.events"
}

# Limit pamięci: cgroup przez systemd-run (użytkownika albo przez sudo, jak na runnerach GitHub).
# Jednostka ma nazwę, żeby po zakończeniu odczytać jej wynik: OOM rozpoznajemy po Result=oom-kill,
# bo po zabiciu procesu systemd dobija resztę SIGTERM i kod wyjścia bywa 143, a nie 137.
limiter=() ctl=() cgroup=0
unit="guard-$$-$RANDOM"
if [[ -n $MEMORY && ${GUARD_NO_CGROUP:-0} != 1 ]]; then
  if systemd-run --user --scope -q -p MemoryMax=64M true 2>/dev/null; then
    limiter=(systemd-run --user --scope -q --unit="$unit" -p "MemoryMax=$MEMORY" -p MemorySwapMax=0)
    ctl=(systemctl --user)
    cgroup=1
  elif sudo -n systemd-run --scope -q -p MemoryMax=64M true 2>/dev/null; then
    # sudo czyści PATH/HOME i zawsze usuwa LD_* (Python z setup-python potrzebuje LD_LIBRARY_PATH) —
    # przekazujemy je jawnie i wracamy do bieżącego użytkownika
    ctl=(sudo -n systemctl)
    limiter=(sudo -n --preserve-env systemd-run --scope -q --unit="$unit" -p "MemoryMax=$MEMORY" -p MemorySwapMax=0
      --uid="$(id -u)" --gid="$(id -g)" env "PATH=$PATH" "HOME=$HOME"
      ${LD_LIBRARY_PATH:+"LD_LIBRARY_PATH=$LD_LIBRARY_PATH"})
    cgroup=1
  else
    echo "guard: brak cgroup (systemd-run) — $NAME bez limitu pamięci, tylko limit czasu" >&2
  fi
fi

if [[ $REQUIRE_CGROUP == 1 && $cgroup != 1 ]]; then
  echo "guard: INFRA — $NAME wymaga cgroup, ale systemd-run/cgroup jest niedostępny" >&2
  write_log INFRA 0 0 INFRA false true
  annotate error "INFRA: $NAME" "Brak cgroup — wymagany limit pamięci nie został ustanowiony. Kod $INFRA_EXIT_CODE. Ścieżka: $RUNBOOK#infra"
  [[ $OPTIONAL == 1 ]] && exit 0
  exit "$INFRA_EXIT_CODE"
fi

oom_before=0
if [[ -n $MEMORY && ${GUARD_NO_CGROUP:-0} != 1 ]]; then
  oom_before=$(cgroup_oom_kill_count)
fi

start=$(date +%s)
"${limiter[@]}" timeout --kill-after=30s "$TIMEOUT" "$@"
code=$?
elapsed=$(($(date +%s) - start))

case $code in
  124) status=TIMEOUT ;;
  137) status=OOM ;; # SIGKILL: OOM killer cgroup (albo timeout --kill-after)
  *) status=FAIL ;;
esac
[[ ",$OK_CODES," == *",$code,"* ]] && status=OK
# Docker job ma limit pamięci na kontenerze: OOM-kill kontenera = exit 137, bez systemd-run.
# Bez zadeklarowanego --memory 137 nadal nie jest dowodem OOM (może to być zwykły SIGKILL).
[[ $status == OOM && -z ${limiter[*]} && -z $MEMORY ]] && status=FAIL
# Gdy nie ma limitera systemd, własny cgroup v2 (kontener) nadal może raportować oom_kill.
if [[ -n $MEMORY && ${GUARD_NO_CGROUP:-0} != 1 ]]; then
  oom_after=$(cgroup_oom_kill_count)
  ((oom_after > oom_before)) && status=OOM
fi
if ((${#ctl[@]})); then
  result=$("${ctl[@]}" show -p Result --value "$unit.scope" 2>/dev/null)
  "${ctl[@]}" reset-failed "$unit.scope" 2>/dev/null
  [[ $result == oom-kill ]] && status=OOM
fi

category=$status
infra=false
[[ $status == INFRA ]] && infra=true
write_log "$status" "$code" "$elapsed" "$category" "$cgroup" "$infra"
level=error
[[ $OPTIONAL == 1 ]] && level=warning
case $status in
  OK) exit 0 ;; # także kody z --ok-codes
  TIMEOUT) annotate "$level" "TIMEOUT: $NAME" "Przekroczony limit czasu $TIMEOUT po ${elapsed}s. Ścieżka: $RUNBOOK#timeout" ;;
  OOM) annotate "$level" "OOM: $NAME" "Przekroczony limit pamięci $MEMORY — proces zabity, runner działa dalej. Ścieżka: $RUNBOOK#oom" ;;
  FAIL) annotate "$level" "FAIL: $NAME" "Kod wyjścia $code po ${elapsed}s. Ścieżka: $RUNBOOK#test" ;;
esac
[[ $OPTIONAL == 1 ]] && exit 0
exit "$code"
