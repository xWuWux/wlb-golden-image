#!/usr/bin/env bats
# Testy jednostkowe spójnej kopii bazy huba (#8) w piaskownicy.

load helpers

setup() {
  setup_sandbox
  command -v sqlite3 >/dev/null || skip "sqlite3 niedostępne"
  BACKUP="$REPO_ROOT/ansible/roles/tljh/files/wlb-hub-db-backup"
  export HUB_DB="$SANDBOX/workspace/.wlb-hub/jupyterhub.sqlite"
  export BACKUP_DIR="$SANDBOX/workspace/.wlb-hub/backup"
  mkdir -p "$(dirname "$HUB_DB")"
}

make_db() { # make_db PLIK [liczba_kont] — minimalna baza w stylu huba (tabela users)
  local db=$1 n=${2:-3} i
  sqlite3 "$db" "CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT);"
  for ((i = 1; i <= n; i++)); do sqlite3 "$db" "INSERT INTO users(name) VALUES('u$i');"; done
}
copies() { find "$BACKUP_DIR" -maxdepth 1 -type f -name 'jupyterhub-*.sqlite' | sort; }

start_lock_holder() { # db ready hold_seconds — trzyma BEGIN EXCLUSIVE przez hold_seconds
  python3 - "$1" "$2" "$3" <<'PY' &
import sqlite3
import sys
import time

db, ready, hold = sys.argv[1], sys.argv[2], float(sys.argv[3])
conn = sqlite3.connect(db, timeout=0)
conn.execute("BEGIN EXCLUSIVE")
conn.execute("INSERT INTO users(name) VALUES('lock-holder')")
with open(ready, "w", encoding="utf-8") as fh:
    fh.write("ready")
time.sleep(hold)
conn.commit()
conn.close()
PY
  LOCK_HOLDER_PID=$!
}

wait_for_lock_ready() { # ready_file
  local ready=$1 _
  for _ in $(seq 1 50); do
    [[ -f $ready ]] && return 0
    sleep 0.1
  done
  return 1
}

@test "robi spójną kopię działającej bazy, z prawami tylko dla roota" {
  make_db "$HUB_DB" 3
  run "$BACKUP"
  [ "$status" -eq 0 ]
  mapfile -t c < <(copies)
  [ "${#c[@]}" -eq 1 ]
  [ "$(sqlite3 "${c[0]}" 'PRAGMA integrity_check;')" = ok ]
  [ "$(sqlite3 "${c[0]}" 'SELECT count(*) FROM users;')" -eq 3 ]
  [ "$(stat -c %a "${c[0]}")" = 600 ]
  [ "$(stat -c %a "$BACKUP_DIR")" = 700 ]
  [[ $output == *"kopii w rotacji: 1/24"* ]]
}

@test "nie zostaje plik częściowy (.part)" {
  make_db "$HUB_DB" 1
  run "$BACKUP"
  [ "$status" -eq 0 ]
  refute compgen -G "$BACKUP_DIR/*.part"
}

@test "rotacja zostawia KEEP najnowszych kopii" {
  make_db "$HUB_DB" 1
  mkdir -p "$BACKUP_DIR"
  # cztery starsze kopie (nazwy z czasem sortują się chronologicznie)
  for ts in 20260101T000000Z 20260102T000000Z 20260103T000000Z 20260104T000000Z; do
    : >"$BACKUP_DIR/jupyterhub-$ts.sqlite"
  done
  KEEP=3 run "$BACKUP"
  [ "$status" -eq 0 ]
  mapfile -t c < <(copies)
  [ "${#c[@]}" -eq 3 ]
  # najstarsze dwie (0101, 0102) usunięte; 0103 i 0104 zostają obok nowej
  refute test -e "$BACKUP_DIR/jupyterhub-20260101T000000Z.sqlite"
  refute test -e "$BACKUP_DIR/jupyterhub-20260102T000000Z.sqlite"
  [ -e "$BACKUP_DIR/jupyterhub-20260104T000000Z.sqlite" ]
}

@test "brak bazy huba — pomija bez błędu (przed pierwszym logowaniem)" {
  run "$BACKUP"
  [ "$status" -eq 0 ]
  [[ $output == *"jeszcze nie istnieje"* ]]
  refute compgen -G "$BACKUP_DIR/jupyterhub-*.sqlite"
}

@test "uszkodzona baza źródłowa nie psuje istniejących kopii (fail-secure)" {
  make_db "$HUB_DB" 1
  "$BACKUP" # pierwsza dobra kopia
  dobra=$(copies)
  printf 'to nie jest baza danych' >"$HUB_DB" # uszkodzenie źródła
  run "$BACKUP"
  [ "$status" -ne 0 ]
  [ -e "$dobra" ]                        # dobra kopia nietknięta
  refute compgen -G "$BACKUP_DIR/*.part" # bez pliku częściowego
  [[ $output != *"ponawiam"* ]]          # uszkodzenie nie jest błędem blokady
}

@test "nieprawidłowe KEEP przerywa" {
  make_db "$HUB_DB" 1
  KEEP=dużo run "$BACKUP"
  [ "$status" -ne 0 ]
  [[ $output == *"KEEP musi być liczbą"* ]]
}

@test "backup czeka na blokadę zapisu (busy_timeout) i kończy się sukcesem" {
  make_db "$HUB_DB" 3
  ready="$SANDBOX/lock-ready"
  start_lock_holder "$HUB_DB" "$ready" 2
  locker=$LOCK_HOLDER_PID
  wait_for_lock_ready "$ready"
  [ -f "$ready" ]

  BUSY_TIMEOUT_MS=5000 RETRIES=1 run "$BACKUP"
  wait "$locker"

  [ "$status" -eq 0 ]
  mapfile -t c < <(copies)
  [ "${#c[@]}" -eq 1 ]
  [ "$(sqlite3 "${c[0]}" 'SELECT count(*) FROM users;')" -eq 4 ]
}

@test "backup ponawia wyłącznie blokadę z ograniczoną liczbą prób" {
  make_db "$HUB_DB" 3
  ready="$SANDBOX/lock-ready"
  start_lock_holder "$HUB_DB" "$ready" 2
  locker=$LOCK_HOLDER_PID
  wait_for_lock_ready "$ready"
  [ -f "$ready" ]

  BUSY_TIMEOUT_MS=100 RETRIES=5 RETRY_DELAY=1 run "$BACKUP"
  wait "$locker"

  [ "$status" -eq 0 ]
  [[ $output == *"ponawiam"* ]]
  mapfile -t c < <(copies)
  [ "${#c[@]}" -eq 1 ]
}

@test "RETRIES=0 jest odrzucane" {
  make_db "$HUB_DB" 1
  RETRIES=0 run "$BACKUP"
  [ "$status" -ne 0 ]
  [[ $output == *"RETRIES musi być liczbą >= 1"* ]]
}

@test "backup kończy się błędem po wyczerpaniu prób blokady" {
  make_db "$HUB_DB" 1
  ready="$SANDBOX/lock-ready"
  start_lock_holder "$HUB_DB" "$ready" 3
  locker=$LOCK_HOLDER_PID
  wait_for_lock_ready "$ready"
  [ -f "$ready" ]

  BUSY_TIMEOUT_MS=100 RETRIES=2 RETRY_DELAY=0 run "$BACKUP"
  wait "$locker"

  [ "$status" -ne 0 ]
  [[ $output == *"po 2 próbach"* ]]
  refute compgen -G "$BACKUP_DIR/jupyterhub-*.sqlite"
}
