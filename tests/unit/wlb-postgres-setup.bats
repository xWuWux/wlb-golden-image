#!/usr/bin/env bats
# wlb-postgres-setup.bats — testy jednostkowe tworzenia i ADOPCJI klastra PG (#271/#406).
# Krytyczne: wymiana dysku systemowego NIE może wywołać initdb na istniejących danych, a adopcja
# istniejącego datadir musi przejść przez realny kontrakt pg_createcluster (move_conffile wymaga
# postgresql.conf/pg_hba.conf/pg_ident.conf W PGDATA). Stubujemy install/chown/logger oraz
# pg_createcluster, który modeluje move_conffile i zapisuje, jakie pliki widział.

load helpers.bash

SCRIPT="$REPO_ROOT/ansible/roles/postgres/files/wlb-postgres-setup"

# install emuluje prawdziwe kopiowanie: -d tworzy katalog, plik kopiuje (albo tworzy pusty dla /dev/null).
install_stub() {
  cat >"$STUBS/install" <<'EOF'
#!/usr/bin/env bash
echo "install $*" >>"$CALLS"
args=()
dir=0
while (($#)); do
  case $1 in
    -d) dir=1; shift ;;
    -m|-o|-g) shift 2 ;;
    -*) shift ;;
    *) args+=("$1"); shift ;;
  esac
done
if ((dir)); then
  mkdir -p "${args[@]}"
else
  src=${args[0]} dst=${args[1]}
  mkdir -p "$(dirname "$dst")"
  if [[ $src == /dev/null ]]; then : >"$dst"; else cp "$src" "$dst"; fi
fi
EOF
  chmod +x "$STUBS/install"
}

# pg_createcluster modeluje /usr/bin/pg_createcluster:
# - nowy klaster: tworzy CONFDIR/postgresql.conf (data_directory + include_dir),
# - adopcja (PG_VERSION istnieje): wymaga trzech plików w PGDATA i przenosi je do CONFDIR
#   (move_conffile), dopisując data_directory. Brak pliku = błąd, jak w prawdziwym narzędziu.
pg_createcluster_stub() {
  cat >"$STUBS/pg_createcluster" <<'EOF'
#!/usr/bin/env bash
echo "pg_createcluster $*" >>"$CALLS"
pgdata=${WLB_PG_DATA_DIR}
confdir=${WLB_PG_CONF_DIR}
mkdir -p "$confdir"
if [[ -f $pgdata/PG_VERSION ]]; then
  for f in postgresql.conf pg_hba.conf pg_ident.conf; do
    if [[ ! -e $pgdata/$f ]]; then
      echo "move_conffile: required configuration file $pgdata/$f does not exist" >&2
      exit 1
    fi
  done
  echo "adoption: seed config present in PGDATA" >>"$CALLS"
  for f in postgresql.conf pg_hba.conf pg_ident.conf; do mv "$pgdata/$f" "$confdir/$f"; done
  printf "data_directory = '%s'\n" "$pgdata" >>"$confdir/postgresql.conf"
else
  printf "data_directory = '%s'\ninclude_dir = 'conf.d'\n" "$pgdata" >"$confdir/postgresql.conf"
  printf "hba\n" >"$confdir/pg_hba.conf"
  printf "ident\n" >"$confdir/pg_ident.conf"
fi
EOF
  chmod +x "$STUBS/pg_createcluster"
}

setup() {
  setup_sandbox
  PGDATA="$SANDBOX/workspace/pgdata"
  STAGE="$SANDBOX/stage"
  CONFDIR="$SANDBOX/confdir"
  mkdir -p "$SANDBOX/workspace" "$STAGE" "$CONFDIR"
  printf 'conf\n' >"$STAGE/50-wlb.conf"
  printf 'hba\n' >"$STAGE/pg_hba.conf"
  printf 'ident\n' >"$STAGE/pg_ident.conf"
  install_stub
  pg_createcluster_stub
  stub chown
  stub logger
  export WLB_PG_DATA_DIR="$PGDATA" WLB_PG_STAGE_DIR="$STAGE" WLB_PG_CONF_DIR="$CONFDIR"
}

@test "setup: brak klastra -> pg_createcluster z --datadir na /workspace (#271)" {
  run bash "$SCRIPT"
  [ "$status" -eq 0 ]
  calls | grep -qE "pg_createcluster 16 main --datadir=$PGDATA"
  [ -f "$CONFDIR/postgresql.conf" ]
  grep -qx "include_dir = 'conf.d'" "$CONFDIR/postgresql.conf"
}

@test "setup: istniejący klaster (wymiana dysku) NIE wywołuje pg_createcluster (#271)" {
  mkdir -p "$PGDATA"
  printf '16\n' >"$PGDATA/PG_VERSION"
  run bash "$SCRIPT"
  [ "$status" -eq 0 ]
  refute called 'pg_createcluster'                  # dane istnieją + CONFDIR obecny -> bez initdb/adopcji
  [[ "$output" == *"konfiguracja WLB nałożona"* ]]
}

@test "setup: istniejący klaster — nakłada konfigurację gdy CONFDIR istnieje (#271)" {
  mkdir -p "$PGDATA"
  printf '16\n' >"$PGDATA/PG_VERSION"
  run bash "$SCRIPT"
  [ "$status" -eq 0 ]
  # install wywołany na plikach konfiguracji WLB (conf.d / pg_hba / pg_ident)
  calls | grep -q "install.*50-wlb.conf"
  calls | grep -q "install.*pg_hba.conf"
}

@test "setup: adopcja bez CONFDIR seeduje config do PGDATA PRZED pg_createcluster (#406 P1.1)" {
  # Po wymianie dysku systemowego dane są (PG_VERSION), ale CONFDIR zniknął. pg_createcluster
  # adoptuje datadir BEZ initdb, lecz move_conffile wymaga trzech plików W PGDATA — Debian trzyma
  # je normalnie w CONFDIR. Bez seedu adopcja kończy się „required configuration file ... does not exist".
  rm -rf "$CONFDIR"
  mkdir -p "$PGDATA"
  printf '16\n' >"$PGDATA/PG_VERSION"
  run bash "$SCRIPT"
  [ "$status" -eq 0 ]
  calls | grep -qx "adoption: seed config present in PGDATA" # stub zobaczył komplet w PGDATA
  calls | grep -qE "pg_createcluster 16 main --datadir=$PGDATA"
  # Po adopcji CONFDIR ma pełną konfigurację i wskazuje na trwałe dane.
  grep -qx "data_directory = '$PGDATA'" "$CONFDIR/postgresql.conf"
  grep -qx "include_dir = 'conf.d'" "$CONFDIR/postgresql.conf"
  grep -qx "hba_file = '$CONFDIR/pg_hba.conf'" "$CONFDIR/postgresql.conf"
  grep -qx "ident_file = '$CONFDIR/pg_ident.conf'" "$CONFDIR/postgresql.conf"
  [ -f "$CONFDIR/conf.d/50-wlb.conf" ]
  [ ! -e "$PGDATA/postgresql.conf" ] # move_conffile przeniósł seed do CONFDIR
}

@test "setup: adopcja bez stagingu pg_hba/pg_ident kończy się fail-closed (#406 P1.1)" {
  rm -rf "$CONFDIR"
  rm -f "$STAGE/pg_hba.conf"
  mkdir -p "$PGDATA"
  printf '16\n' >"$PGDATA/PG_VERSION"
  run bash "$SCRIPT"
  [ "$status" -ne 0 ]
  [[ "$output" == *"nie mogę adoptować klastra"* ]]
  refute called 'pg_createcluster' # nie ruszamy danych bez kompletnego seedu
}

@test "setup: częściowy CONFDIR (brak postgresql.conf) jest odtwarzany, bez adopcji (#406 P1.1)" {
  mkdir -p "$PGDATA"
  printf '16\n' >"$PGDATA/PG_VERSION"
  rm -f "$CONFDIR/postgresql.conf" # np. przerwany pg_createcluster
  run bash "$SCRIPT"
  [ "$status" -eq 0 ]
  refute called 'pg_createcluster'
  grep -qx "data_directory = '$PGDATA'" "$CONFDIR/postgresql.conf"
  grep -qx "include_dir = 'conf.d'" "$CONFDIR/postgresql.conf"
  [ -f "$CONFDIR/conf.d/50-wlb.conf" ]
}

@test "setup: brak include_dir w postgresql.conf jest naprawiany (conf.d nie może być cichy, #406 P1.1)" {
  mkdir -p "$PGDATA"
  printf '16\n' >"$PGDATA/PG_VERSION"
  printf "data_directory = '%s'\n" "$PGDATA" >"$CONFDIR/postgresql.conf"
  run bash "$SCRIPT"
  [ "$status" -eq 0 ]
  [ "$(grep -cx "include_dir = 'conf.d'" "$CONFDIR/postgresql.conf")" -eq 1 ]
  grep -qx "hba_file = '$CONFDIR/pg_hba.conf'" "$CONFDIR/postgresql.conf"
  grep -qx "ident_file = '$CONFDIR/pg_ident.conf'" "$CONFDIR/postgresql.conf"
}

@test "setup: istniejący include_dir nie jest dublowany (#406 P1.1)" {
  mkdir -p "$PGDATA"
  printf '16\n' >"$PGDATA/PG_VERSION"
  printf "data_directory = '%s'\ninclude_dir = 'conf.d'\n" "$PGDATA" >"$CONFDIR/postgresql.conf"
  run bash "$SCRIPT"
  [ "$status" -eq 0 ]
  [ "$(grep -cx "include_dir = 'conf.d'" "$CONFDIR/postgresql.conf")" -eq 1 ]
}

@test "setup: data_directory wskazujący na obce dane -> die, bez pg_createcluster (#406 P1.1)" {
  # CONFDIR może pochodzić z innej instalacji — nie wolno po cichu podłączyć PG do obcych danych.
  mkdir -p "$PGDATA"
  printf '16\n' >"$PGDATA/PG_VERSION"
  printf "data_directory = '/var/lib/postgresql/16/main'\n" >"$CONFDIR/postgresql.conf"
  run bash "$SCRIPT"
  [ "$status" -ne 0 ]
  [[ "$output" == *"nie ruszam obcych danych"* ]]
  refute called 'pg_createcluster'
}

@test "setup: katalog roboczy niezamontowany -> die, bez pg_createcluster (#271)" {
  export WLB_PG_DATA_DIR="$SANDBOX/niezamontowany/pgdata" # rodzic nie istnieje
  run bash "$SCRIPT"
  [ "$status" -ne 0 ]
  [[ "$output" == *"nie jest zamontowany"* ]]
  refute called 'pg_createcluster'
}
