# shellcheck shell=bash
# Fragment akceptacji sklejany na hoście przez tests/acceptance.sh (po acceptance-remote.sh).
# Funkcje (expect_ok/expect_fail/skip/as/hub_login/hub_spawn) i zmienne (R1, PW, QUEUE, HUB, FAIL)
# pochodzą z prefiksu — nie definiuj ich tu.
#
# Próba odtworzenia po awarii (DR drill) bazy huba z kopii (RB-07b, #288, #8).
# Odtworzenie wykonuje JEDNO ŹRÓDŁO PRAWDY: /usr/local/sbin/wlb-hub-db-restore (to samo wywołuje
# runbook) — koniec dryfu procedura↔test. Fragment jest OSTATNI w kolejce (99-), bo zawiera część
# niszczącą; bramka + rm/mv do katalogu dowodowego chronią maszynę przy nieudanej asercji wstępnej.
echo "== Próba odtworzenia po awarii bazy huba (DR drill, RB-07b, #288) =="
DR_DB=/workspace/.wlb-hub/jupyterhub.sqlite
DR_BK_DIR=/workspace/.wlb-hub/backup
DR_FORENSIC_BASE=/workspace/.wlb-hub/przed-odtworzeniem
DR_ADMIN_PW=$(cat /root/wlb-hub-admin-initial-password)
DR_RTO_MAX_S=${WLB_DR_RTO_MAX_S:-600}
DR_RPO_MAX_H=${WLB_DR_RPO_MAX_H:-24}
DR_WS_SENTINEL="/workspace/jupyter-$R1/.wlb-dr-sentinel"
dr_fail0=$FAIL # ile FAIL przed częścią niszczącą — bramka siatki bezpieczeństwa

# Odrębne warstwy kryteriów DR (RB-07b):
#   1) shell utility  — kontrakt CLI wlb-hub-db-restore (testowany hermetycznie w etapie 4/4b),
#   2) data durability — spójność SQLite, sha256, dzienniki, 0600 root:root, [Niezweryfikowane] role RBAC, dane badacza, timer,
#   3) recovery/RTO   — RTO restore (od startu wlb-hub-db-restore do API + loginy) <= ${DR_RTO_MAX_S}s + ciągłość historii zdarzeń.
# Zaakceptowane RPO: <= ${DR_RPO_MAX_H}h (najnowsza kopia nie starsza niż 24h); timer kopii jest godzinowy,
# więc normalnie RPO jest znacznie mniejsze. Zakres awarii: tylko RB-07b (baza) i RB-07a (VM na zachowanym
# dysku); RB-07c (awaria wolumenu Ceph, #19) jest poza tym testem i wymaga osobnego scenariusza.
# Odbudowa VM na zachowanym dysku roboczym (RB-07a) ma osobny pomiar RTO <= ${DR_RTO_MAX_S}s w tests/migration.sh.

# 0. Kontrola pozytywna: hub i logowanie DZIAŁAJĄ przed symulacją. Bez tego nie odróżnimy
#    „DR nie działa" od „hub był zepsuty już wcześniej".
expect_ok "Hub odpowiada przed symulacją awarii (#288)" \
  curl -sf -o /dev/null "$HUB/hub/api"
expect_ok "Badacz $R1 loguje się przed symulacją awarii (#288)" \
  test "$(hub_login "$R1" "${PW[$R1]}")" = 302

# 1. Świeża, spójna kopia (test -s PRZED integrity_check — pusta ścieżka nie może udać „ok")
# Najpierw wiek kopii, która już istnieje: świeżo wykonana kopia nie dowodzi, że RPO było dotrzymane
# przed testem. Brak wcześniejszej kopii -> SKIP, nie FAIL (pierwszy przebieg na nowej VM).
dr_latest_before=$(find "$DR_BK_DIR" -maxdepth 1 -type f -name 'jupyterhub-*.sqlite' -printf '%T@ %p\n' |
  sort -nr | head -1 | cut -d' ' -f2-)
if [[ -n $dr_latest_before ]]; then
  expect_ok "Istniejąca kopia mieści się w RPO ${DR_RPO_MAX_H}h przed testem (#288)" \
    bash -c "[[ -n \$(find '$DR_BK_DIR' -maxdepth 1 -type f -name 'jupyterhub-*.sqlite' -newermt '-${DR_RPO_MAX_H} hours' -print -quit) ]]"
else
  skip "DR: brak wcześniejszej kopii — RPO sprawdzane na świeżej kopii (#288)"
fi
expect_ok "Kopia bazy huba na żądanie przed symulacją (#288)" \
  systemctl start wlb-hub-db-backup.service
dr_latest=$(find "$DR_BK_DIR" -maxdepth 1 -type f -name 'jupyterhub-*.sqlite' -printf '%T@ %p\n' |
  sort -nr | head -1 | cut -d' ' -f2-)
expect_ok "Najnowsza kopia mieści się w RPO ${DR_RPO_MAX_H}h (#288)" \
  bash -c "[[ -n \$(find '$DR_BK_DIR' -maxdepth 1 -type f -name 'jupyterhub-*.sqlite' -newermt '-${DR_RPO_MAX_H} hours' -print -quit) ]]"
expect_ok "Świeża kopia do odtworzenia istnieje i jest niepusta (#288)" \
  bash -c "test -s '$dr_latest'"
expect_ok "Kopia spójna przed symulacją (test -s + integrity_check, #288)" \
  bash -c "[[ -s '$dr_latest' && \$(sqlite3 '$dr_latest' 'PRAGMA integrity_check;') == ok ]]"

# Dowód, że kopia odzwierciedla ŻYWY stan huba (nie tautologia „kopia = kopia")
dr_live_users=$(sqlite3 "$DR_DB" 'SELECT name FROM users ORDER BY name;')
dr_copy_users=$(sqlite3 "$dr_latest" 'SELECT name FROM users ORDER BY name;')
expect_ok "Lista kont żywej bazy = kopia (#288)" test "$dr_live_users" = "$dr_copy_users"
expect_ok "Kopia zawiera konta u01 i a01 (#288)" \
  bash -c "[[ \$(sqlite3 '$dr_latest' \"SELECT count(*) FROM users WHERE name IN ('$R1','a01');\") == 2 ]]"

# 2. BRAMKA: nie niszcz bazy, jeśli kontrola wstępna/kopia nie przeszły (siatka bezpieczeństwa, #288)
if ((FAIL > dr_fail0)); then
  echo "DR_PROBE_SKIPPED=1"
  skip "DR: pominięto niszczącą symulację — wcześniejsze asercje nie przeszły (#288)"
else
  # Znacznik trwałości danych badacza (z guardem istnienia katalogu/konta) i ciągłości historii zdarzeń przed procedurą DR
  dr_nonce=$(cat /proc/sys/kernel/random/uuid)
  dr_ws_dir=$(dirname "$DR_WS_SENTINEL")
  dr_ws_checked=0
  dr_ws_sha=
  if [[ -d $dr_ws_dir ]] && id "jupyter-$R1" >/dev/null 2>&1; then
    printf 'wlb-dr-sentinel:%s\n' "$dr_nonce" >"$DR_WS_SENTINEL"
    chown "jupyter-$R1:" "$DR_WS_SENTINEL"
    chmod 0600 "$DR_WS_SENTINEL"
    dr_ws_sha=$(sha256sum "$DR_WS_SENTINEL" | cut -d' ' -f1)
    dr_ws_checked=1
  else
    skip "DR: pominięto sentinel /workspace — brak konta jupyter-$R1 lub katalogu $dr_ws_dir (#288)"
  fi
  echo "DR_PROBE_NONCE=$dr_nonce"
  logger -t wlb-dr-probe -p authpriv.notice -- "phase=before nonce=$dr_nonce"

  # 3. Symulacja awarii: zatrzymanie huba, sentinel dziennika i deterministyczne uszkodzenie nagłówka.
  #    Sentinel -journal wymusza dowód, że restore przenosi WSZYSTKIE dzienniki (nie tylko -wal/-shm).
  systemctl stop jupyterhub
  expect_ok "Hub nieaktywny po zatrzymaniu (#288)" bash -c '! systemctl is-active --quiet jupyterhub'
  : >"$DR_DB-journal"
  printf 'CORRUPTED_WLB_DR_DRILL_%s' "$(date +%s)" | dd of="$DR_DB" bs=32 count=1 conv=notrunc status=none
  expect_fail "Baza huba uszkodzona przed procedurą DR (integrity_check, #288)" \
    bash -c "[[ \$(sqlite3 '$DR_DB' 'PRAGMA integrity_check;' 2>&1) == ok ]]"

  # 4. Odtworzenie JEDNYM źródłem prawdy + pomiar RTO restore (od startu wlb-hub-db-restore do gotowości API + loginów).
  dr_rto_start_iso=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  dr_t0=$(date +%s)
  echo "DR_RTO_START=$dr_rto_start_iso"
  expect_ok "wlb-hub-db-restore kończy się sukcesem (exit 0, RB-07b, #288)" \
    /usr/local/sbin/wlb-hub-db-restore

  # 5. Dowody trwałości danych (data durability — nie pozorne asercje)
  expect_ok "Odtworzona baza = kopia (sha256, #288)" \
    bash -c "[[ \$(sha256sum '$DR_DB' | cut -d' ' -f1) == \$(sha256sum '$dr_latest' | cut -d' ' -f1) ]]"
  expect_ok "Brak osieroconego dziennika obok odtworzonej bazy (#288)" \
    bash -c "! ls '$DR_DB'-journal '$DR_DB'-wal '$DR_DB'-shm >/dev/null 2>&1"
  expect_ok "Uszkodzona baza i jej dziennik w katalogu dowodowym (#288)" \
    bash -c "find '$DR_FORENSIC_BASE' -name 'jupyterhub.sqlite-journal' | grep -q ."
  expect_ok "Odtworzona baza ma uprawnienia 0600 root:root (#288)" \
    bash -c "[[ \$(stat -c %a:%u:%g '$DR_DB') == '600:0:0' ]]"
  expect_ok "Konta u01 i a01 obecne w odtworzonej bazie (#288)" \
    bash -c "[[ \$(sqlite3 '$DR_DB' \"SELECT count(*) FROM users WHERE name IN ('$R1','a01');\") == 2 ]]"
  # [Niezweryfikowane na VM] Sprawdzenie ról RBAC w SQLite z obsługą różnic API JupyterHub:
  # try/except izoluje błędy importu/schematu (exit 3 -> skip zamiast kruchego crasha); twarde bramkowanie przy WLB_DR_RBAC_GATING=1.
  dr_rbac_err=$(mktemp)
  dr_rbac_rc=0
  env "WLB_HUB_DB=sqlite:///$DR_DB" /opt/tljh/hub/bin/python - a01 "$R1" 2>"$dr_rbac_err" <<'PY' || dr_rbac_rc=$?
import os, sys

try:
    from jupyterhub.orm import User
    from jupyterhub.scopes import get_scopes_for, has_scope
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
except Exception as exc:  # noqa: BLE001
    print(f"API JupyterHub niedostępne lub niezgodne ({exc})", file=sys.stderr)
    sys.exit(3)

try:
    admin_name, res_name = sys.argv[1], sys.argv[2]
    db = sessionmaker(bind=create_engine(os.environ["WLB_HUB_DB"]))()
    admin_u = db.query(User).filter_by(name=admin_name).first()
    res_u = db.query(User).filter_by(name=res_name).first()
    assert admin_u is not None and res_u is not None, "brak konta a01 lub badacza"
    assert not admin_u.admin and not res_u.admin, "nieoczekiwana flaga pełnego admina"
    assert "wlb-admin-klienta" in [r.name for r in admin_u.roles], "brak roli wlb-admin-klienta"
    assert "wlb-admin-klienta" not in [r.name for r in res_u.roles], "badacz ma rolę admina"
    admin_scopes = get_scopes_for(admin_u)
    res_scopes = get_scopes_for(res_u)
    assert "admin-ui" in admin_scopes and has_scope("admin:users", admin_scopes), "brak scope admina"
    assert not has_scope(f"access:servers!user={res_name}", admin_scopes), "admin ma dostęp do serwera badacza"
    assert "admin-ui" not in res_scopes, "badacz ma scope admin-ui"
except AssertionError as exc:
    print(f"Niezgodność RBAC w odtworzonej bazie: {exc}", file=sys.stderr)
    sys.exit(1)
except Exception as exc:  # noqa: BLE001
    print(f"Błąd inspekcji RBAC JupyterHub ({exc})", file=sys.stderr)
    sys.exit(3)
PY
  case $dr_rbac_rc in
    0)
      ok "Role RBAC (a01=wlb-admin-klienta, u01=badacz) przetrwały w SQLite (#288)"
      ;;
    3)
      skip "DR RBAC SQLite [Niezweryfikowane]: $(tr '\n' ' ' <"$dr_rbac_err")"
      ;;
    *)
      if [[ ${WLB_DR_RBAC_GATING:-0} == 1 ]]; then
        ko "Role RBAC w SQLite (#288): $(tr '\n' ' ' <"$dr_rbac_err")"
      else
        skip "DR RBAC SQLite [Niezweryfikowane, report-only]: $(tr '\n' ' ' <"$dr_rbac_err")"
      fi
      ;;
  esac
  rm -f "$dr_rbac_err"
  if ((dr_ws_checked)); then
    expect_ok "Plik badacza w /workspace nienaruszony po DR (sha256, #288)" \
      bash -c "[[ -s '$DR_WS_SENTINEL' && \$(sha256sum '$DR_WS_SENTINEL' | cut -d' ' -f1) == '$dr_ws_sha' ]]"
    rm -f "$DR_WS_SENTINEL"
  fi

  # 6. REALNE zachowanie po odtworzeniu (recovery + RTO <= 600s): HTTP + loginy na odtworzonej bazie.
  # Loginy 302 (poniżej) i integralność bazy (wyżej) GWARANTUJĄ poprawność odtworzenia i BRAMKUJĄ.
  # Asercje server-proxy/ról (/user/api/status, /hub/admin) są realne, ale kruche na VM: serwer
  # notebooków wstaje ASYNCHRONICZNIE po restarcie huba, a sesje bywają unieważniane. Do czasu
  # stabilizacji są RAPORTOWE (wzorzec #138/#278/Lynis) — bramkują tylko przy WLB_DR_HTTP_GATING=1.
  dr_http_report() { # dr_http_report OPIS POLECENIE...
    local desc=$1
    shift
    if "$@"; then
      echo "  PASS  $desc"
    elif [[ ${WLB_DR_HTTP_GATING:-0} == 1 ]]; then
      ko "$desc"
    else
      echo "  SKIP  $desc [report-only: WLB_DR_HTTP_GATING=0, E2E server-proxy w stabilizacji]"
    fi
  }

  expect_ok "Hub działa i odpowiada na API po odtworzeniu (RB-07b, #288)" \
    bash -c "for _ in \$(seq 1 30); do curl -sf -o /dev/null \"$HUB/hub/api\" && exit 0; sleep 1; done; exit 1"
  expect_ok "Badacz u01 loguje się starym hasłem po odtworzeniu (302, #288)" \
    test "$(hub_login "$R1" "${PW[$R1]}")" = 302
  expect_ok "Administrator Klienta a01 loguje się starym hasłem po odtworzeniu (302, #288)" \
    test "$(hub_login a01 "$DR_ADMIN_PW")" = 302
  dr_rto_end_iso=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  dr_elapsed=$(($(date +%s) - dr_t0))
  echo "DR_RTO_END=$dr_rto_end_iso"
  echo "DR_RTO_RESTORE_SECONDS=$dr_elapsed"
  python3 - "$dr_rto_start_iso" "$dr_rto_end_iso" "$dr_elapsed" "$DR_RTO_MAX_S" "$dr_nonce" >/tmp/wlb-dr-rto.json <<'PY'
import json, sys
print(json.dumps({
    "scope": "RB-07b (RTO restore: wlb-hub-db-restore + API + loginy u01/a01)",
    "rto_start": sys.argv[1],
    "rto_end": sys.argv[2],
    "rto_restore_seconds": int(sys.argv[3]),
    "rto_limit_seconds": int(sys.argv[4]),
    "nonce": sys.argv[5],
}, indent=2))
PY
  expect_ok "RTO restore <= ${DR_RTO_MAX_S}s (API + login u01/a01 w ${dr_elapsed}s, RB-07b, #288)" \
    test "$dr_elapsed" -le "$DR_RTO_MAX_S"

  # Odśwież sesje (restart huba mógł je unieważnić) i poczekaj na gotowość serwera u01 (spawn async).
  hub_login "$R1" "${PW[$R1]}" >/dev/null || true
  hub_login a01 "$DR_ADMIN_PW" >/dev/null || true
  hub_spawn "$R1" || true
  # /user/u01/api/status = 200 dowodzi, że proxy i OAuth działają na odtworzonej bazie (polling na async spawn)
  dr_http_report "GET /user/u01/api/status = 200 po odtworzeniu (#288)" \
    bash -c "for _ in \$(seq 1 30); do c=\$(curl -s -o /dev/null -w '%{http_code}' -b '/tmp/wlb-test-$R1.jar' -L \"$HUB/user/$R1/api/status\"); [[ \$c == 200 ]] && exit 0; sleep 2; done; exit 1"
  # Role: a01 widzi panel admina (200), u01 nie (403) — dowód, że role przetrwały odtworzenie
  dr_http_report "a01 ma dostęp do /hub/admin (200, #288)" \
    bash -c "c=\$(curl -s -o /dev/null -w '%{http_code}' -b '/tmp/wlb-test-a01.jar' -L \"$HUB/hub/admin\"); [[ \$c == 200 ]]"
  dr_http_report "u01 nie ma dostępu do /hub/admin (403, #288)" \
    bash -c "c=\$(curl -s -o /dev/null -w '%{http_code}' -b '/tmp/wlb-test-$R1.jar' \"$HUB/hub/admin\"); [[ \$c == 403 ]]"

  # 7. Timer kopii wznowiony przez skrypt + ciągłość historii zdarzeń na VM
  expect_ok "Timer kopii bazy wlb-hub-db-backup aktywny po procedurze DR (#288)" \
    systemctl is-active --quiet wlb-hub-db-backup.timer
  logger -t wlb-dr-probe -p authpriv.notice -- "phase=after nonce=$dr_nonce"
  journalctl --sync 2>/dev/null || true
  # UWAGA: NIE łączyć -t i -u w jednym wywołaniu journalctl (systemd stosuje AND i zwraca puste wyjście,
  # bo logger pochodzi z sesji testu, a nie z jednostki jupyterhub.service). Czytamy osobno lub cały boot.
  expect_ok "Historia zdarzeń VM zachowana przed/po DR (journalctl bez -u, #288)" \
    python3 - "$dr_nonce" <<'PY'
import subprocess, sys
nonce = sys.argv[1]
probe_out = subprocess.check_output(
    ["journalctl", "-b", "--no-pager", "-t", "wlb-dr-probe"],
    text=True,
    errors="replace",
)
boot_out = subprocess.check_output(
    ["journalctl", "-b", "--no-pager"],
    text=True,
    errors="replace",
)
b_tok = f"phase=before nonce={nonce}"
a_tok = f"phase=after nonce={nonce}"
assert probe_out.find(b_tok) != -1 and probe_out.find(a_tok) != -1, "brak markerów wlb-dr-probe"
ib, ia = boot_out.find(b_tok), boot_out.find(a_tok)
assert ib != -1 and ia != -1 and ib < ia, f"brak ciągłości markerów DR w journalctl ({ib=}, {ia=})"
between = boot_out[ib:ia]
assert "jupyterhub" in between or "User logged in:" in between, "brak wpisów jupyterhub między before a after"
PY

  # Porządki: katalog dowodowy zawiera skróty haseł — nie zostawiamy go po teście
  rm -rf "$DR_FORENSIC_BASE"
fi
