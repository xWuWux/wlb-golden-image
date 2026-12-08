#!/usr/bin/env bash
# Test migracji: nowa VM (nowa wersja obrazu albo odtworzenie po awarii) na istniejącym
# dysku roboczym. Dysk systemowy jest jednorazowy — konta w hubie, UID badaczy
# i ich pliki muszą przetrwać wymianę.
#
#   tests/migration.sh OBRAZ_ŹRÓDŁOWY [OBRAZ_DOCELOWY]   # domyślnie ten sam obraz
set -euo pipefail
# shellcheck source=tests/lib/local-common.sh
. "$(dirname "$0")/lib/local-common.sh"

ROLLBACK=0
positional=()
for a in "$@"; do
  case $a in
    --rollback) ROLLBACK=1 ;;
    *) positional+=("$a") ;;
  esac
done
FROM=${positional[0]:?podaj obraz źródłowy (.qcow2)}
TO=${positional[1]:-$FROM}

echo "== Migracja: $(basename "$FROM") -> $(basename "$TO") =="
"$ROOT/tests/stop-local.sh" >/dev/null
KEEP_WORKSPACE=0 "$ROOT/tests/run-local.sh" "$FROM" >/dev/null

echo "-- VM źródłowa: konto badacza i dane w katalogu domowym"
read -r uid password admin_password < <(remote_run "$ROOT/tests/migration-remote.sh" prepare)
[[ -n ${admin_password:-} ]] || {
  echo "Przygotowanie VM źródłowej nie powiodło się"
  exit 1
}
echo "   jupyter-migrant UID=$uid"

echo "-- Wymiana dysku systemowego (dysk roboczy zostaje)"
mig_rto_max_s=${WLB_DR_RTO_MAX_S:-600}
mig_rto_start_iso=$(date -u +%Y-%m-%dT%H:%M:%SZ)
mig_t0=$(date +%s)
echo "MIGRATION_RTO_START=$mig_rto_start_iso"
KEEP_WORKSPACE=1 "$ROOT/tests/stop-local.sh" >/dev/null
KEEP_WORKSPACE=1 "$ROOT/tests/run-local.sh" "$TO" >/dev/null

echo "-- VM docelowa"
status=0
remote_run "$ROOT/tests/migration-remote.sh" verify "$uid" "$password" "$admin_password" || status=$?
mig_rto_end_iso=$(date -u +%Y-%m-%dT%H:%M:%SZ)
mig_elapsed=$(($(date +%s) - mig_t0))
echo "MIGRATION_RTO_END=$mig_rto_end_iso"
echo "MIGRATION_RTO_SECONDS=$mig_elapsed"
echo "   RTO odbudowy VM (RB-07a): ${mig_elapsed}s (limit ${mig_rto_max_s}s)"
if ((mig_elapsed > mig_rto_max_s)); then
  echo "BŁĄD: RTO odbudowy VM (RB-07a) przekroczyło limit ${mig_rto_max_s}s (${mig_elapsed}s)" >&2
  status=1
fi

# Wycofanie (RB-05, DoD #106/#62): przywróć bazę sprzed migracji i wróć na stary obraz.
# Pełny test schematu wymaga FROM i TO o różnych wersjach JupyterHub; przy tym samym obrazie
# sprawdza samą mechanikę przywrócenia i startu starego obrazu na dysku roboczym.
if [[ $ROLLBACK == 1 ]]; then
  echo "-- Wycofanie: przywrócenie bazy sprzed migracji (pre-<wersja>)"
  remote_run "$ROOT/tests/migration-remote.sh" rollback-prepare || status=$?
  echo "-- Powrót na stary obraz (dysk roboczy zostaje)"
  KEEP_WORKSPACE=1 "$ROOT/tests/stop-local.sh" >/dev/null
  KEEP_WORKSPACE=1 "$ROOT/tests/run-local.sh" "$FROM" >/dev/null
  echo "-- VM po wycofaniu"
  remote_run "$ROOT/tests/migration-remote.sh" verify "$uid" "$password" "$admin_password" || status=$?
fi

"$ROOT/tests/stop-local.sh" >/dev/null
exit $status
