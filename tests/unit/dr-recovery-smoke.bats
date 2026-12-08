#!/usr/bin/env bats
# dr-recovery-smoke.bats — syntetyczne testy dymne kryteriów DR z #288:
#   - P1: journalctl bez jednoczesnego -t i -u (AND w systemd zwracałoby puste wyjście),
#   - P2: verify_dr_event_history fail-closed oraz walidacja DR_PROBE_SKIPPED=1,
#   - P2: obsługa braku API JupyterHub w inspekcji RBAC (exit 3 -> skip [Niezweryfikowane]).

load helpers.bash

bats_require_minimum_version 1.5.0

DR_FRAG="$REPO_ROOT/tests/acceptance.d/99-dr-odtworzenie-bazy.sh"
INTEGRATION="$REPO_ROOT/ci/integration.sh"

setup() {
  setup_sandbox
  mkdir -p "$SANDBOX/bin"
}

@test "DR (#288): weryfikacja journald nie łączy -t wlb-dr-probe z -u jupyterhub (P1)" {
  # Bezpośredni test regresyjny przeciw regresji AND -t/-u w aktywnym kodzie 99-dr
  _has_journalctl_and_filter() {
    grep -Ev '^[[:space:]]*#' "$1" |
      grep -E 'journalctl.*(-t[[:space:]]+wlb-dr-probe.*-u[[:space:]]+jupyterhub|-u[[:space:]]+jupyterhub.*-t[[:space:]]+wlb-dr-probe)'
  }
  run ! _has_journalctl_and_filter "$DR_FRAG"

  # Stub journalctl odwzorowujący semantykę systemd AND: -t ORAZ -u razem = puste wyjście!
  cat >"$SANDBOX/bin/journalctl" <<'EOF'
#!/usr/bin/env bash
has_t=0 has_u=0 tag=""
while (($#)); do
  case $1 in
    -t) has_t=1; tag=$2; shift ;;
    -u) has_u=1; shift ;;
  esac
  shift
done
if ((has_t && has_u)); then
  exit 0
fi
if ((has_t)) && [[ $tag == wlb-dr-probe ]]; then
  printf 'Dec 08 10:00:01 vm wlb-dr-probe[101]: phase=before nonce=test-nonce-1\n'
  printf 'Dec 08 10:00:20 vm wlb-dr-probe[202]: phase=after nonce=test-nonce-1\n'
  exit 0
fi
printf 'Dec 08 10:00:01 vm wlb-dr-probe[101]: phase=before nonce=test-nonce-1\n'
printf 'Dec 08 10:00:10 vm jupyterhub[150]: User logged in: u01\n'
printf 'Dec 08 10:00:20 vm wlb-dr-probe[202]: phase=after nonce=test-nonce-1\n'
EOF
  chmod +x "$SANDBOX/bin/journalctl"

  # Wyciągnięcie i uruchomienie rzeczywistego bloku Pythona z 99-dr-odtworzenie-bazy.sh
  py_script="$BATS_TEST_TMPDIR/check_journal.py"
  sed -n '/Historia zdarzeń VM zachowana/,/^PY$/p' "$DR_FRAG" | sed '1,2d;$d' >"$py_script"
  run env PATH="$SANDBOX/bin:$PATH" python3 "$py_script" "test-nonce-1"
  [ "$status" -eq 0 ]

  # Kontrola negatywna: gdyby w strumieniu zabrakło wpisu po starcie huba, skrypt musi zawieść
  run env PATH="$SANDBOX/bin:$PATH" python3 "$py_script" "brak-takiego-nonce"
  [ "$status" -ne 0 ]
}

@test "DR (#288): verify_dr_event_history przechodzi na poprawnym strumieniu journal + SIEM" {
  # shellcheck disable=SC1090
  source <(sed -n '/^verify_dr_event_history()/,/^}/p' "$INTEGRATION")
  printf 'DR_PROBE_NONCE=uuid-1\nWynik: 5 PASS, 0 FAIL, 0 SKIP\n' >"$BATS_TEST_TMPDIR/acc.log"
  printf 'phase=before nonce=uuid-1\njupyterhub[1]: started\nphase=after nonce=uuid-1\n' >"$BATS_TEST_TMPDIR/journal.log"
  printf '<37>1 2026-12-08T10:00:00Z vm wlb-dr-probe - - - phase=before nonce=uuid-1\n<37>1 2026-12-08T10:00:10Z vm wlb-dr-probe - - - phase=after nonce=uuid-1\n' >"$BATS_TEST_TMPDIR/siem.log"

  run verify_dr_event_history "$BATS_TEST_TMPDIR/acc.log" "$BATS_TEST_TMPDIR/journal.log" "$BATS_TEST_TMPDIR/siem.log"
  [ "$status" -eq 0 ]
  [[ $output == *"nonce=uuid-1"* ]]
}

@test "DR (#288): verify_dr_event_history fail-closed przy braku markera after w journald" {
  # shellcheck disable=SC1090
  source <(sed -n '/^verify_dr_event_history()/,/^}/p' "$INTEGRATION")
  printf 'DR_PROBE_NONCE=uuid-2\nWynik: 5 PASS, 0 FAIL, 0 SKIP\n' >"$BATS_TEST_TMPDIR/acc.log"
  printf 'phase=before nonce=uuid-2\njupyterhub[1]: started\n' >"$BATS_TEST_TMPDIR/journal.log"
  printf 'phase=before nonce=uuid-2\nphase=after nonce=uuid-2\n' >"$BATS_TEST_TMPDIR/siem.log"

  run verify_dr_event_history "$BATS_TEST_TMPDIR/acc.log" "$BATS_TEST_TMPDIR/journal.log" "$BATS_TEST_TMPDIR/siem.log"
  [ "$status" -eq 1 ]
  [[ $output == *"brak ciągłości markerów DR w journal VM"* ]]
}

@test "DR (#288): DR_PROBE_SKIPPED=1 nie maskuje zielonego przebiegu ani utraconego DR" {
  # shellcheck disable=SC1090
  source <(sed -n '/^verify_dr_event_history()/,/^}/p' "$INTEGRATION")

  # Fałszywy SKIP bez wcześniejszego FAIL -> fail-closed!
  printf 'DR_PROBE_SKIPPED=1\n  SKIP  DR: pominięto niszczącą symulację\nWynik: 5 PASS, 0 FAIL, 1 SKIP\n' >"$BATS_TEST_TMPDIR/fake_skip.log"
  run verify_dr_event_history "$BATS_TEST_TMPDIR/fake_skip.log" "$BATS_TEST_TMPDIR/missing" "$BATS_TEST_TMPDIR/missing"
  [ "$status" -eq 1 ]
  [[ $output == *"fail-closed"* ]]

  # Prawdziwy SKIP po wcześniejszym FAIL w bramce -> przechodzi (wcześniejszy FAIL już wywalił acceptance)
  printf '  FAIL  Kopia bazy\nDR_PROBE_SKIPPED=1\n  SKIP  DR: pominięto niszczącą symulację — wcześniejsze asercje nie przeszły\nWynik: 4 PASS, 1 FAIL, 1 SKIP\n' >"$BATS_TEST_TMPDIR/real_skip.log"
  run verify_dr_event_history "$BATS_TEST_TMPDIR/real_skip.log" "$BATS_TEST_TMPDIR/missing" "$BATS_TEST_TMPDIR/missing"
  [ "$status" -eq 0 ]
}

@test "DR (#288): inspekcja RBAC przy braku modułu jupyterhub zwraca kod 3 (skip, nie crash)" {
  py_rbac="$BATS_TEST_TMPDIR/check_rbac.py"
  sed -n '/WLB_HUB_DB=sqlite/,/^PY$/p' "$DR_FRAG" | sed '1d;$d' >"$py_rbac"
  # Wymuś brak modułu jupyterhub także na runnerze, gdzie jest zainstalowany
  # (w CI jupyterhub 5.x jest w venv unit; bez tego test sprawdzałby inny błąd).
  mkdir -p "$BATS_TEST_TMPDIR/jupyterhub"
  printf 'raise ImportError("wymuszony brak jupyterhub w teście")\n' >"$BATS_TEST_TMPDIR/jupyterhub/__init__.py"
  run env WLB_HUB_DB="sqlite:///$BATS_TEST_TMPDIR/empty.sqlite" PYTHONPATH="$BATS_TEST_TMPDIR" python3 "$py_rbac" a01 u01
  [ "$status" -eq 3 ]
  [[ $output == *"API JupyterHub niedostępne"* ]]
}
