#!/usr/bin/env bash
# Strażnik zasobów: uruchamia polecenie z limitem czasu i pamięci i klasyfikuje wynik.
#
#   ci/guard.sh --name NAZWA [--timeout 30m] [--memory 2G] [--optional] [--ok-codes 0,1]
#                [--require-cgroup] [--infra-exit-code 75] -- POLECENIE...
#
# Po co: proces, który zużyje całą pamięć runnera, zabija też agenta GitHub Actions — job kończy się
# wtedy "The operation was canceled" bez logów i artefaktów (tak było z osv-scanner na dpkg-status).
# Gdy ginie sam guard lub kontener, wynik trzeba ustalić poza jobem.
#
# Limit pamięci przez cgroup (systemd-run --scope, w CI przez sudo); bez systemd tylko limit czasu.
# Wynik (dopisywany do build/ci-logs/guard.jsonl i adnotacji GitHub):
#   OK        kod 0
#   FAIL      polecenie zakończyło się błędem (kod != 0) — zwykły błąd testu/narzędzia
#   TIMEOUT   przekroczony limit czasu (kod 124)
#   OOM       Result=oom-kill jednostki lub wzrost oom_kill grupy podczas kroku
#   INFRA     brak wymaganego cgroup (tylko z --require-cgroup, kod 75)
# --memory auto: MemTotal minus 1 GiB dla systemd-run. Nie ustawia limitu kontenera.
# --optional: błąd nie przerywa (kod 0), ale jest raportowany jako ostrzeżenie.
# --ok-codes: kody wyjścia oznaczające sukces (np. osv-scanner: 1 = znaleziono podatności — dla raportu to OK).
# --require-cgroup: brak cgroup to INFRA (domyślnie kod 75), a nie cichy fallback do samego timeoutu.
#                   Opt-in; domyślnie zachowanie bez zmian.
# --infra-exit-code: kod wyjścia dla INFRA (domyślnie 75; nie koliduje z 124/137).
# cgroup=true oznacza wybór systemd-run. Limit kontenera ustala runner.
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
[[ $INFRA_EXIT_CODE =~ ^[1-9][0-9]{0,2}$ && $INFRA_EXIT_CODE -le 255 ]] || {
  echo "guard: --infra-exit-code musi być liczbą całkowitą 1–255 bez zer wiodących" >&2
  exit 2
}
if [[ $MEMORY == auto ]]; then
  MEMORY="$(($(awk '/MemTotal/ {print $2}' /proc/meminfo) / 1024 - 1024))M"
fi
LOG_DIR=${GUARD_LOG_DIR:-build/ci-logs}
RUNBOOK=${GUARD_RUNBOOK:-docs/ci-runbook.md}
mkdir -p "$LOG_DIR"

write_log() { # STATUS CODE ELAPSED CATEGORY CGROUP INFRA OOM_EVIDENCE GUARD_EXIT_CODE
  local status=$1 code=$2 elapsed=$3 category=$4 cgroup=$5 infra=$6
  local cgroup_json=false
  [[ $cgroup == 1 ]] && cgroup_json=true
  printf '{"name": "%s", "status": "%s", "exit_code": %d, "seconds": %d, "timeout": "%s", "memory": "%s", "optional": %s, "category": "%s", "cgroup": %s, "infra": %s, "oom_evidence": "%s", "guard_exit_code": %d}\n' \
    "$NAME" "$status" "$code" "$elapsed" "$TIMEOUT" "${MEMORY:-brak}" \
    "$([[ $OPTIONAL == 1 ]] && echo true || echo false)" "$category" "$cgroup_json" "$infra" "$7" "$8" \
    >>"$LOG_DIR/guard.jsonl"
}

annotate() { # annotate POZIOM TYTUŁ TREŚĆ — adnotacja GitHub (lokalnie: stderr)
  if [[ "$(ci_platform)" == github ]]; then
    ci_annotate "$1" "$2" "$3"
  else
    echo "guard: [$2] $3" >&2
  fi
}

cgroup_dir() { # stdout: katalog v2 (string), rc 1 przy braku mapowania
  local root=${WLB_CGROUP_ROOT:-/sys/fs/cgroup} rel=${WLB_CGROUP_PATH:-}
  if [[ -z $rel ]]; then
    rel=$(awk '/^0::/ {print substr($0,4); exit}' /proc/self/cgroup 2>/dev/null) || return 1
  fi
  [[ $rel == /* && $rel/ != */../* ]] || return 1
  printf '%s%s' "$root" "$rel"
}

cgroup_oom_kill_count() { # $1: katalog v2. stdout: uint (do 18 cyfr), rc 1 gdy brak próbki
  local file=$1/memory.events
  [[ -r $file ]] || return 1
  # Tylko jeden poprawny licznik. Braku odczytu nie wolno utożsamiać z zerem.
  awk '$1 == "oom_kill" {
         count++
         if (NF != 2 || $2 !~ /^(0|[1-9][0-9]*)$/ || length($2) > 18) bad=1
         value=$2
       }
       END {if (bad || count != 1) exit 1; print value}' "$file" 2>/dev/null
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
    echo "guard: brak systemd-run — $NAME bez własnego limitu pamięci, możliwy limit kontenera" >&2
  fi
fi

if [[ $REQUIRE_CGROUP == 1 && $cgroup != 1 ]]; then
  echo "guard: INFRA — $NAME wymaga cgroup, ale systemd-run/cgroup jest niedostępny" >&2
  guard_exit_code=$INFRA_EXIT_CODE
  [[ $OPTIONAL == 1 ]] && guard_exit_code=0
  write_log INFRA 0 0 INFRA false true not_checked "$guard_exit_code"
  annotate error "INFRA: $NAME" "Brak cgroup — wymagany limit pamięci nie został ustanowiony. Kod $INFRA_EXIT_CODE. Ścieżka: $RUNBOOK#infra"
  exit "$guard_exit_code"
fi

# Systemd tworzy osobny scope. Wtedy licznik rodzica nie opisuje tego polecenia.
oom_evidence=not_checked
oom_before=""
if [[ -n $MEMORY && $cgroup == 0 && ${GUARD_NO_CGROUP:-0} != 1 ]]; then
  oom_evidence=unavailable
  if events_dir=$(cgroup_dir); then
    oom_before=$(cgroup_oom_kill_count "$events_dir") || oom_before=""
  fi
fi

start=$(date +%s)
"${limiter[@]}" timeout --kill-after=30s "$TIMEOUT" "$@"
code=$?
elapsed=$(($(date +%s) - start))

case $code in
  124) status=TIMEOUT ;;
  *) status=FAIL ;;
esac
[[ ",$OK_CODES," == *",$code,"* ]] && status=OK
if ((${#ctl[@]})); then
  result=$("${ctl[@]}" show -p Result --value "$unit.scope" 2>/dev/null) || result=""
  "${ctl[@]}" reset-failed "$unit.scope" 2>/dev/null
  case $result in
    oom-kill) oom_evidence=systemd ;;
    "") oom_evidence=unavailable ;;
    *) oom_evidence=no_event ;;
  esac
elif [[ -n $oom_before ]] && oom_after=$(cgroup_oom_kill_count "$events_dir"); then
  if ((oom_after > oom_before)); then
    oom_evidence=memory.events
  elif ((oom_after == oom_before)); then
    oom_evidence=no_event
  fi
fi
if [[ $oom_evidence == systemd || $oom_evidence == memory.events ]]; then
  status=OOM
elif [[ $code == 137 ]]; then
  status=FAIL
  oom_evidence=exit_137_only
fi

# exit_code zachowuje wynik polecenia. Obowiązkowy OOM ma blokować także po
# sukcesie rodzica. --optional zmienia wyłącznie wynik zwracany do CI.
guard_exit_code=$code
if [[ $status == OK || $OPTIONAL == 1 ]]; then
  guard_exit_code=0
elif ((code == 0)); then
  guard_exit_code=1
fi
write_log "$status" "$code" "$elapsed" "$status" "$cgroup" false "$oom_evidence" "$guard_exit_code"
level=error
[[ $OPTIONAL == 1 ]] && level=warning
case $status in
  OK) ;;
  TIMEOUT) annotate "$level" "TIMEOUT: $NAME" "Przekroczony limit czasu $TIMEOUT po ${elapsed}s. Ścieżka: $RUNBOOK#timeout" ;;
  OOM) annotate "$level" "OOM: $NAME" "Wykryto OOM w obserwowanej grupie ($oom_evidence). Ścieżka: $RUNBOOK#oom" ;;
  FAIL)
    detail=""
    [[ $code == 137 ]] && detail=" Możliwy SIGKILL, OOM niepotwierdzony."
    annotate "$level" "FAIL: $NAME" "Kod wyjścia $code po ${elapsed}s.$detail Ścieżka: $RUNBOOK#test"
    ;;
esac
exit "$guard_exit_code"
