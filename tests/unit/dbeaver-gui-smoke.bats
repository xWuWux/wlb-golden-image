#!/usr/bin/env bats
# dbeaver-gui-smoke.bats — deterministyczna kontrola negatywna smoke GUI DBeavera (#406 P1.5).
# Pełny przebieg (VNC + XFCE + JVM) jest testem etapu 5; tutaj zamrażamy kontrakt: bez działającej
# bazy smoke kończy się PRZED startem GUI kodem 3 i reason=db_unavailable.

load helpers.bash

SCRIPT="$REPO_ROOT/tests/dbeaver-gui-smoke.sh"

setup() {
  setup_sandbox
  ART="$BATS_TEST_TMPDIR/art"
  DBEAVER="$BATS_TEST_TMPDIR/dbeaver"
  printf '#!/bin/sh\nexit 0\n' >"$DBEAVER"
  chmod +x "$DBEAVER"
  # Zależności startu GUI — stuby, żeby test nie wymagał pulpitu; nie mogą zostać wywołane.
  for cmd in startxfce4 dbus-launch scrot wmctrl tigervncserver xdpyinfo xprop xwininfo; do
    stub "$cmd"
  done
  stub psql 0
}

run_smoke() {
  run env WLB_DBEAVER_SMOKE_TIMEOUT=30 WLB_DBEAVER_SMOKE_ARTIFACT_DIR="$ART" \
    WLB_DBEAVER_BIN="$DBEAVER" bash "$SCRIPT"
}

@test "db_unavailable: pg_isready off -> exit 3, result.json, bez VNC (#406 P1.5)" {
  stub pg_isready 1
  run_smoke
  [ "$status" -eq 3 ]
  [ -s "$ART/result.json" ]
  [ "$(jq -r .reason "$ART/result.json")" = db_unavailable ]
  [ "$(jq -r .exit_code "$ART/result.json")" -eq 3 ]
  [ "$(jq -r .db.ready "$ART/result.json")" = false ]
  refute called 'tigervncserver' # walidacja bazy jest PRZED startem GUI
}

@test "db_unavailable: brak autoryzacji/SELECT 1 -> exit 3, bez VNC (#406 P1.5)" {
  stub pg_isready 0
  stub psql 1
  run_smoke
  [ "$status" -eq 3 ]
  [ "$(jq -r .reason "$ART/result.json")" = db_unavailable ]
  [[ "$output" == *"SELECT 1"* ]]
  refute called 'tigervncserver'
}
