#!/usr/bin/env bats
# Strażnik zasobów ci/guard.sh: klasyfikacja wyniku, tryb opcjonalny, dziennik guard.jsonl.

load helpers

GUARD="$REPO_ROOT/ci/guard.sh"

setup() {
  export GUARD_LOG_DIR="$BATS_TEST_TMPDIR/logs" GUARD_NO_CGROUP=1
  unset GITHUB_ACTIONS
}

last() { tail -1 "$GUARD_LOG_DIR/guard.jsonl"; }

@test "sukces: kod 0 i wpis OK" {
  run "$GUARD" --name prosty -- true
  [ "$status" -eq 0 ]
  last | grep -q '"name": "prosty", "status": "OK", "exit_code": 0'
}

@test "błąd polecenia: kod przekazany dalej, wpis FAIL, wskazówka z runbooka" {
  run "$GUARD" --name test-a -- bash -c 'exit 3'
  [ "$status" -eq 3 ]
  last | grep -q '"status": "FAIL", "exit_code": 3'
  [[ $output == *"[FAIL: test-a] Kod wyjścia 3"*"docs/ci-runbook.md#test"* ]]
}

@test "przekroczony czas: TIMEOUT (kod 124)" {
  run "$GUARD" --name wolny --timeout 1s -- sleep 5
  [ "$status" -eq 124 ]
  last | grep -q '"status": "TIMEOUT"'
  [[ $output == *"[TIMEOUT: wolny] Przekroczony limit czasu 1s"* ]]
}

@test "opcjonalny krok: błąd raportowany, ale nie przerywa" {
  run "$GUARD" --name raport --optional --timeout 1s -- sleep 5
  [ "$status" -eq 0 ]
  last | grep -q '"status": "TIMEOUT".*"optional": true'
}

@test "SIGKILL bez cgroup to FAIL, nie OOM" {
  run "$GUARD" --name zabity -- bash -c 'kill -9 $$'
  [ "$status" -eq 137 ]
  last | grep -q '"status": "FAIL", "exit_code": 137'
}

@test "SIGKILL z --memory bez systemd to OOM (Docker), nie FAIL" {
  printf '#!/bin/sh\nkill -9 $$\n' >"$BATS_TEST_TMPDIR/sigkill.sh"
  chmod +x "$BATS_TEST_TMPDIR/sigkill.sh"
  GUARD_NO_CGROUP=0 PATH="$BATS_TEST_TMPDIR/nosystemd:$PATH" run bash -c "
    mkdir -p '$BATS_TEST_TMPDIR/nosystemd'
    printf '#!/bin/sh\nexit 1\n' > '$BATS_TEST_TMPDIR/nosystemd/systemd-run'
    printf '#!/bin/sh\nexit 1\n' > '$BATS_TEST_TMPDIR/nosystemd/sudo'
    chmod +x '$BATS_TEST_TMPDIR/nosystemd/'*
    '$GUARD' --name docker-oom --memory 1G -- '$BATS_TEST_TMPDIR/sigkill.sh'"
  [ "$status" -eq 137 ]
  last | grep -q '"status": "OOM"'
  last | grep -q '"category": "OOM"'
  last | grep -q '"cgroup": false'
}

@test "cgroup v2 memory.events: oom_kill rośnie -> OOM" {
  export WLB_CGROUP_ROOT="$BATS_TEST_TMPDIR/cgroup"
  export WLB_CGROUP_PATH="/test"
  mkdir -p "$WLB_CGROUP_ROOT$WLB_CGROUP_PATH"
  printf 'oom_kill 0\n' >"$WLB_CGROUP_ROOT$WLB_CGROUP_PATH/memory.events"
  cat >"$BATS_TEST_TMPDIR/cg-oom.sh" <<EOF
#!/bin/sh
printf 'oom_kill 1\n' >"$WLB_CGROUP_ROOT$WLB_CGROUP_PATH/memory.events"
exit 1
EOF
  chmod +x "$BATS_TEST_TMPDIR/cg-oom.sh"
  GUARD_NO_CGROUP=0 PATH="$BATS_TEST_TMPDIR/nosystemd:$PATH" run bash -c "
    mkdir -p '$BATS_TEST_TMPDIR/nosystemd'
    printf '#!/bin/sh\nexit 1\n' > '$BATS_TEST_TMPDIR/nosystemd/systemd-run'
    printf '#!/bin/sh\nexit 1\n' > '$BATS_TEST_TMPDIR/nosystemd/sudo'
    chmod +x '$BATS_TEST_TMPDIR/nosystemd/'*
    '$GUARD' --name cg-oom --memory 1G -- '$BATS_TEST_TMPDIR/cg-oom.sh'"
  [ "$status" -eq 1 ]
  last | grep -q '"status": "OOM"'
  last | grep -q '"category": "OOM"'
}

@test "adnotacje GitHub w CI" {
  GITHUB_ACTIONS=true run "$GUARD" --name ci-krok -- false
  [[ $output == *"::error title=FAIL%3A ci-krok::Kod wyjścia 1"* ]]
  GITHUB_ACTIONS=true run "$GUARD" --name ci-opc --optional -- false
  [[ $output == *"::warning title=FAIL%3A ci-opc::"* ]]
}

@test "limit pamięci bez systemd: ostrzeżenie i tylko limit czasu" {
  GUARD_NO_CGROUP=0 PATH="$BATS_TEST_TMPDIR/nosystemd:$PATH" run bash -c "
    mkdir -p '$BATS_TEST_TMPDIR/nosystemd'
    printf '#!/bin/sh\nexit 1\n' > '$BATS_TEST_TMPDIR/nosystemd/systemd-run'
    printf '#!/bin/sh\nexit 1\n' > '$BATS_TEST_TMPDIR/nosystemd/sudo'
    chmod +x '$BATS_TEST_TMPDIR/nosystemd/'*
    '$GUARD' --name bez-cgroup --memory 1G -- true"
  [ "$status" -eq 0 ]
  [[ $output == *"bez limitu pamięci"* ]]
  last | grep -q '"category": "OK"'
  last | grep -q '"cgroup": false'
}

@test "--require-cgroup bez systemd: INFRA 75, nie cichy fallback" {
  GUARD_NO_CGROUP=0 PATH="$BATS_TEST_TMPDIR/nosystemd:$PATH" run bash -c "
    mkdir -p '$BATS_TEST_TMPDIR/nosystemd'
    printf '#!/bin/sh\nexit 1\n' > '$BATS_TEST_TMPDIR/nosystemd/systemd-run'
    printf '#!/bin/sh\nexit 1\n' > '$BATS_TEST_TMPDIR/nosystemd/sudo'
    chmod +x '$BATS_TEST_TMPDIR/nosystemd/'*
    '$GUARD' --name require-cg --memory 1G --require-cgroup -- true"
  [ "$status" -eq 75 ]
  [[ $output == *"INFRA: require-cg"* ]]
  last | grep -q '"status": "INFRA"'
  last | grep -q '"category": "INFRA"'
  last | grep -q '"cgroup": false'
  last | grep -q '"infra": true'
}

@test "--infra-exit-code nadpisuje kod INFRA" {
  GUARD_NO_CGROUP=0 PATH="$BATS_TEST_TMPDIR/nosystemd:$PATH" run bash -c "
    mkdir -p '$BATS_TEST_TMPDIR/nosystemd'
    printf '#!/bin/sh\nexit 1\n' > '$BATS_TEST_TMPDIR/nosystemd/systemd-run'
    printf '#!/bin/sh\nexit 1\n' > '$BATS_TEST_TMPDIR/nosystemd/sudo'
    chmod +x '$BATS_TEST_TMPDIR/nosystemd/'*
    '$GUARD' --name require-cg --memory 1G --require-cgroup --infra-exit-code 76 -- true"
  [ "$status" -eq 76 ]
  last | grep -q '"status": "INFRA"'
}

@test "--infra-exit-code musi być liczbą" {
  run "$GUARD" --name x --infra-exit-code abc -- true
  [ "$status" -eq 2 ]
  [[ $output == *"--infra-exit-code musi być liczbą"* ]]
}

@test "--require-cgroup z dostępnym cgroup: OK i cgroup=true (skip bez cgroup)" {
  command -v systemd-run >/dev/null || skip "brak systemd-run"
  systemd-run --user --scope -q -p MemoryMax=64M true 2>/dev/null || skip "brak cgroup użytkownika"

  GUARD_NO_CGROUP=0 run "$GUARD" --name require-ok --memory 64M --require-cgroup -- true
  [ "$status" -eq 0 ]
  last | grep -q '"status": "OK"'
  last | grep -q '"category": "OK"'
  last | grep -q '"cgroup": true'
  last | grep -q '"infra": false'
}

@test "realny OOM: cgroup zabija proces i wpis OOM (skip bez cgroup)" {
  command -v systemd-run >/dev/null || skip "brak systemd-run"
  systemd-run --user --scope -q -p MemoryMax=64M true 2>/dev/null || skip "brak cgroup użytkownika"
  command -v python3 >/dev/null || skip "brak python3"

  GUARD_NO_CGROUP=0 run "$GUARD" --name real-oom --memory 64M --timeout 10s -- \
    python3 -c 'x=bytearray(512*1024*1024)'
  [ "$status" -ne 0 ]
  last | grep -q '"status": "OOM"'
  last | grep -q '"category": "OOM"'
  last | grep -q '"cgroup": true'
}

@test "błędne wywołanie" {
  run "$GUARD" -- true
  [ "$status" -eq 2 ]
  run "$GUARD" --name x --nieznana -- true
  [ "$status" -eq 2 ]
}

@test "--memory auto: pamięć maszyny minus 1 GB" {
  run "$GUARD" --name auto --memory auto -- true
  [ "$status" -eq 0 ]
  expected=$(($(awk '/MemTotal/ {print $2}' /proc/meminfo) / 1024 - 1024))M
  last | grep -q "\"memory\": \"$expected\""
}

@test "--ok-codes: wskazane kody to sukces (np. osv-scanner: 1 = znalezione podatności)" {
  run "$GUARD" --name raport --ok-codes 0,1 -- bash -c 'exit 1'
  [ "$status" -eq 0 ]
  last | grep -q '"status": "OK", "exit_code": 1'
  run "$GUARD" --name raport --ok-codes 0,1 -- bash -c 'exit 2'
  [ "$status" -eq 2 ]
  last | grep -q '"status": "FAIL", "exit_code": 2'
}
