# shellcheck shell=bash disable=SC2034  # tablice plików używane przez skrypty dołączające
# Wspólne ustawienia skryptów CI (dołączane przez ci/*.sh).
set -euo pipefail

REPO_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
TOOLS_DIR=${TOOLS_DIR:-$REPO_ROOT/.tools}
PATH="$TOOLS_DIR/bin:$TOOLS_DIR/bats/bin:$TOOLS_DIR/venv-lint/bin:$TOOLS_DIR/venv-unit/bin:$TOOLS_DIR/venv-security/bin:$PATH"
export REPO_ROOT TOOLS_DIR PATH
cd "$REPO_ROOT"

# Pliki objęte lintem i testami
SHELL_SCRIPTS=(
  przewodnik-vm.sh
  ci/*.sh
  .githooks/pre-commit
  packer/scripts/*.sh
  tests/*.sh tests/lib/*.sh
  ansible/roles/lab_config/files/wlb-firstboot
  ansible/roles/storage/files/wlb-sluza-out-mover
  ansible/roles/postgres/files/wlb-postgres-setup
  ansible/roles/postgres/files/wlb-postgres-provision
  ansible/roles/dbeaver/files/dbeaver-wrapper
  ansible/roles/monitoring/files/wlb-monitoring
  ansible/roles/tljh/files/wlb-hub-db-backup
  ansible/roles/tljh/files/wlb-hub-db-restore
)
BATS_FILES=(tests/unit/*.bats tests/unit/helpers.bash)
PYTHON_FILES=(ci/*.py formal/*.py tests/*.py tests/unit/*.py ansible/roles/tljh/files/wlb-hub-user ansible/roles/tljh/files/wlb-hub-revoke ansible/roles/tljh/files/wlb_entra_*.py ansible/roles/storage/files/wlb-export-snapshot ansible/roles/storage/files/wlb-export ansible/roles/logging/files/wlb-incident-triage)

# --- Warstwa platformy CI (#25) ---------------------------------------------------------------
# Neutralne odpowiedniki zmiennych/adnotacji platformy, żeby skrypty ci/*.sh nie odwoływały się
# do GITHUB_*/GitLab CI_* wprost. Shim wykrywa platformę; na GitHubie zachowanie bez zmian.
# Jedyne miejsce w ci/*.sh, które zna zmienne GITHUB_*/CI_* — pilnuje tego test przenośności
# (tests/unit/test_ci_portability.py).
ci_platform() { # echo: github | gitlab | local
  if [[ -n ${GITHUB_ACTIONS:-} ]]; then
    echo github
  elif [[ -n ${GITLAB_CI:-} ]]; then
    echo gitlab
  else
    echo local
  fi
}

ci_base_ref() { # gałąź docelowa PR/MR (bez prefiksu origin/), albo pusto
  printf '%s' "${WLB_BASE_REF:-${GITHUB_BASE_REF:-${CI_MERGE_REQUEST_TARGET_BRANCH_NAME:-}}}"
}

ci_ref_name() { # nazwa gałęzi/tagu bieżącego refa, albo pusto (WLB_CI_REF ma pierwszeństwo)
  printf '%s' "${WLB_CI_REF:-${GITHUB_REF_NAME:-${CI_COMMIT_REF_NAME:-}}}"
}

ci_run_id() { # identyfikator przebiegu CI, albo "local" (WLB_CI_RUN_ID ma pierwszeństwo)
  printf '%s' "${WLB_CI_RUN_ID:-${GITHUB_RUN_ID:-${CI_PIPELINE_ID:-local}}}"
}

ci_sha() { # SHA commita, albo pusto (neutralne WLB_CI_SHA ma pierwszeństwo)
  printf '%s' "${WLB_CI_SHA:-${GITHUB_SHA:-${CI_COMMIT_SHA:-}}}"
}

ci_summary_file() { # ścieżka pliku podsumowania joba (GitHub), albo pusto
  printf '%s' "${GITHUB_STEP_SUMMARY:-}"
}

ci_clean_env() { # uruchamia polecenie bez GitHub step summary/output (podproces nie ma czytać tych plików)
  env -u GITHUB_OUTPUT -u GITHUB_STEP_SUMMARY "$@"
}

ci_diff_base() { # baza do diffu zmian PR/MR (gotowy git ref/SHA), albo pusto
  if [[ -n ${WLB_GITLEAKS_BASE:-} ]]; then
    printf '%s' "$WLB_GITLEAKS_BASE" # jawne nadpisanie (lokalnie/make)
  elif [[ -n ${GITHUB_BASE_REF:-} ]]; then
    printf 'origin/%s' "$GITHUB_BASE_REF" # GitHub PR: gałąź docelowa
  elif [[ -n ${CI_MERGE_REQUEST_DIFF_BASE_SHA:-} ]]; then
    printf '%s' "$CI_MERGE_REQUEST_DIFF_BASE_SHA" # GitLab MR: SHA bazy diffu (bez origin/)
  elif [[ -n ${CI_MERGE_REQUEST_TARGET_BRANCH_NAME:-} ]]; then
    printf 'origin/%s' "$CI_MERGE_REQUEST_TARGET_BRANCH_NAME"
  fi
}

# Escapowanie danych komend workflow GitHub: dane (% \r \n); właściwość title dodatkowo (: ,).
_ci_gh_escape() {
  local s=${1//'%'/%25}
  s=${s//$'\r'/%0D}
  s=${s//$'\n'/%0A}
  printf '%s' "$s"
}
_ci_gh_escape_prop() {
  local s
  s=$(_ci_gh_escape "$1")
  s=${s//:/%3A}
  s=${s//,/%2C}
  printf '%s' "$s"
}

ci_annotate() { # $1=warning|error  $2=tytuł  $3=komunikat (adnotacja CI albo zwykły tekst)
  case "$(ci_platform)" in
    github) printf '::%s title=%s::%s\n' "$1" "$(_ci_gh_escape_prop "$2")" "$(_ci_gh_escape "$3")" ;;
    *) printf '%s: %s — %s\n' "${1^^}" "$2" "$3" >&2 ;; # GitLab/local: bez adnotacji inline
  esac
}

# step/endstep używają STOSU sekcji (LIFO), żeby zagnieżdżenia zamykały właściwą sekcję.
_CI_SECTIONS=()
step() {
  _CI_SECTIONS+=("wlb_$(printf '%s' "$*" | tr -c 'a-zA-Z0-9' _ | cut -c1-50)")
  case "$(ci_platform)" in
    github) echo "::group::$*" ;;
    gitlab) printf '\033[0Ksection_start:%s:%s\r\033[0K%s\n' "$(date +%s)" "${_CI_SECTIONS[-1]}" "$*" ;;
    *) echo && echo "== $*" ;;
  esac
}
endstep() {
  local sec=wlb_section
  if ((${#_CI_SECTIONS[@]})); then
    sec=${_CI_SECTIONS[-1]}
    unset '_CI_SECTIONS[-1]'
  fi
  case "$(ci_platform)" in
    github) echo "::endgroup::" ;;
    gitlab) printf '\033[0Ksection_end:%s:%s\r\033[0K\n' "$(date +%s)" "$sec" ;;
    *) : ;;
  esac
}

# die KOMUNIKAT — wypisuje błąd na stderr i kończy z kodem 1
die() {
  echo "BŁĄD: $*" >&2
  exit 1
}

# summary <<EOF — dopisuje markdown do podsumowania joba (GitHub), lokalnie/GitLab: na stdout
summary() {
  local f
  f=$(ci_summary_file)
  if [[ -n $f ]]; then cat >>"$f"; else cat; fi
}

require() {
  local tool hint
  for tool in "$@"; do
    if ! command -v "$tool" >/dev/null; then
      case $tool in
        sqlite3) hint="sudo apt install sqlite3 (testy DR huba, #306)" ;;
        *) hint="make tools (w katalogu głównym repozytorium)" ;;
      esac
      echo "Brak narzędzia: $tool — $hint"
      exit 1
    fi
  done
}

# scan_with_status KATALOG NARZĘDZIE POLECENIE… — uruchamia skaner piszący KATALOG/NARZĘDZIE.sarif i zapisuje
# jego kod wyjścia do KATALOG/NARZĘDZIE.exit (#257). Stary raport i status są usuwane PRZED skanem, więc
# raport z poprzedniego przebiegu nie może udawać bieżącego; brak pliku .exit (np. zabicie przez
# strażnika) oznacza „not_run”, nigdy „clean”. Klasyfikację i walidację robi ci/sarif_report.py.
scan_with_status() {
  local dir=$1 tool=$2 rc=0
  shift 2
  mkdir -p "$dir"
  rm -f "$dir/$tool.sarif" "$dir/$tool.exit"
  "$@" || rc=$?
  echo "$rc" >"$dir/$tool.exit"
  return "$rc"
}

# Uruchamia wszystkie sprawdzenia i raportuje wszystkie błędy naraz (nie kończy na pierwszym)
FAILED=()
run_check() {
  local name=$1
  shift
  step "$name"
  if "$@"; then
    endstep
  else
    endstep
    echo "BŁĄD: $name"
    FAILED+=("$name")
  fi
}
finish() {
  if ((${#FAILED[@]})); then
    printf '\nNie przeszło (%d):\n' "${#FAILED[@]}"
    printf '  - %s\n' "${FAILED[@]}"
    exit 1
  fi
  echo
  echo "Wszystkie sprawdzenia przeszły."
}
