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

# Izolacja od systemd i liczników komputera uruchamiającego test.
docker_fixture() {
  export GUARD_NO_CGROUP=0 WLB_CGROUP_ROOT="$BATS_TEST_TMPDIR/cgroup" WLB_CGROUP_PATH="/job"
  export EVENTS="$WLB_CGROUP_ROOT$WLB_CGROUP_PATH/memory.events"
  mkdir -p "$WLB_CGROUP_ROOT$WLB_CGROUP_PATH" "$BATS_TEST_TMPDIR/bin"
  printf '#!/bin/sh\nexit 1\n' >"$BATS_TEST_TMPDIR/bin/systemd-run"
  cp "$BATS_TEST_TMPDIR/bin/systemd-run" "$BATS_TEST_TMPDIR/bin/sudo"
  cat >"$BATS_TEST_TMPDIR/bin/emit-events" <<'EOF'
#!/bin/bash
if [[ $1 == remove ]]; then
  rm "$EVENTS"
else
  echo "oom_kill $1" >"$EVENTS"
fi
exit "$2"
EOF
  chmod +x "$BATS_TEST_TMPDIR/bin/"*
  export PATH="$BATS_TEST_TMPDIR/bin:$PATH"
}

@test "137 bez dowodu OOM pozostaje błędem także z --memory" {
  docker_fixture
  printf 'oom_kill 4\n' >"$EVENTS"
  run "$GUARD" --name signal --memory 1G -- bash -c 'kill -9 $$'
  [ "$status" -eq 137 ]
  last | grep -q '"category": "FAIL"'
  last | grep -q '"oom_evidence": "exit_137_only"'
  rm "$EVENTS"
  run "$GUARD" --name explicit --memory 1G -- bash -c 'exit 137'
  [ "$status" -eq 137 ]
  last | grep -q '"category": "FAIL"'
  [[ $output != *"Przekroczony limit pamięci"* ]]
}

@test "wzrost oom_kill blokuje krok obowiązkowy nawet gdy rodzic zwraca 0" {
  docker_fixture
  for rc in 0 1 2 137; do
    printf 'oom_kill 4\n' >"$EVENTS"
    run "$GUARD" --name docker --memory 1G --ok-codes 0,1 -- \
      emit-events 5 "$rc"
    [ "$status" -ne 0 ]
    last | jq -e --argjson rc "$rc" '.status == "OOM" and .exit_code == $rc'
    last | grep -q '"category": "OOM", "cgroup": false'
    last | grep -q '"oom_evidence": "memory.events"'
    last | jq -e --argjson rc "$status" '.guard_exit_code == $rc'
  done
}

@test "opcjonalny OOM pozostaje w logu, ale guard zwraca 0" {
  docker_fixture
  echo 'oom_kill 0' >"$EVENTS"
  run "$GUARD" --name soft --optional --memory 1G -- emit-events 1 2
  [ "$status" -eq 0 ]
  last | grep -q '"optional": true, "category": "OOM"'
  last | grep -q '"guard_exit_code": 0'
}

@test "niepełne lub błędne próbki nie tworzą przyrostu od zera" {
  docker_fixture
  for bad in missing 'oom 4' 'oom_kill invalid' 'oom_kill 7 extra' 'oom_kill -1' $'oom_kill 2\noom_kill 4'; do
    if [[ $bad == missing ]]; then rm -f "$EVENTS"; else echo "$bad" >"$EVENTS"; fi
    run "$GUARD" --name bad --memory 1G -- emit-events 9 3
    [ "$status" -eq 3 ]
    last | grep -q '"status": "FAIL"'
    last | grep -q '"oom_evidence": "unavailable"'
  done
}

@test "brak drugiej próbki lub reset licznika oznacza brak danych" {
  docker_fixture
  for action in remove 1; do
    echo 'oom_kill 5' >"$EVENTS"
    run "$GUARD" --name reset --memory 1G -- emit-events "$action" 0
    [ "$status" -eq 0 ]
    last | grep -q '"oom_evidence": "unavailable"'
  done
}

@test "osobna jednostka systemd nie dziedziczy OOM z grupy wywołującej" {
  docker_fixture
  cat >"$BATS_TEST_TMPDIR/bin/systemd-run" <<'EOF'
#!/bin/bash
while (($#)) && [[ $1 != timeout && $1 != true ]]; do shift; done
exec "$@"
EOF
  printf '#!/bin/sh\necho success\n' >"$BATS_TEST_TMPDIR/bin/systemctl"
  chmod +x "$BATS_TEST_TMPDIR/bin/systemctl"
  echo 'oom_kill 0' >"$EVENTS"
  run "$GUARD" --name scoped --memory 1G -- emit-events 1 0
  [ "$status" -eq 0 ]
  last | grep -q '"category": "OK", "cgroup": true'
  printf '#!/bin/sh\necho oom-kill\n' >"$BATS_TEST_TMPDIR/bin/systemctl"
  run "$GUARD" --name scoped --memory 1G -- true
  [ "$status" -ne 0 ]
  last | grep -q '"oom_evidence": "systemd"'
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
  [[ $output == *"bez własnego limitu pamięci"* ]]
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

@test "--infra-exit-code odrzuca zera, liczby poza zakresem oraz błędny format" {
  for code in abc 0 00 08 256 512 -1; do
    run "$GUARD" --name x --require-cgroup --infra-exit-code "$code" -- true
    [ "$status" -eq 2 ]
    [[ $output == *"--infra-exit-code musi być liczbą"* ]]
  done
}

@test "INFRA zapisuje rzeczywisty wynik także dla --optional" {
  run "$GUARD" --name required --require-cgroup --infra-exit-code 255 -- true
  [ "$status" -eq 255 ]
  last | jq -e '.category == "INFRA" and .guard_exit_code == 255'
  run "$GUARD" --name soft --require-cgroup --optional -- true
  [ "$status" -eq 0 ]
  last | jq -e '.category == "INFRA" and .guard_exit_code == 0'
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
