#!/usr/bin/env bash
# dbeaver-gui-smoke.sh — smoke GUI DBeavera dla flavoru wlb-pediatria (#271).
#
# Sprawdza, że klient GUI realnie wstaje na pulpicie badacza i rysuje GŁÓWNE okno: prywatny serwer X
# (TigerVNC) + sesja XFCE, wrapper DBeavera uruchomiony JAKO badacz, a okno musi mieć WM_CLASS DBeaver,
# `_NET_WM_PID` należący do procesu DBeavera, `Map State: IsViewable`, normalny typ (nie splash/dialog)
# i sensowną geometrię. Warunkiem wstępnym jest działający PostgreSQL i zapytanie `SELECT 1` z `.pgpass`
# — dzięki temu smoke nie przejdzie z zatrzymaną bazą (kontrola negatywna w 72-pediatria.sh).
#
# To NIE zastępuje testów warstwy łączności (JDBC/.pgpass w 72-pediatria.sh): pikselowe sterowanie
# nawigatorem SWT jest niestabilne i nie nadaje się na bramkę. Test jest RUNTIME (nie obecności pakietów)
# — jak render-smoke #138 — i domyślnie NIE bramkuje.
#
# Uruchamiać JAKO badacz (XFCE pod rootem jest niewspierany):
#   sudo -iu jupyter-u01 /opt/wlb/tests/dbeaver-gui-smoke.sh
#
# Kody wyjścia: 0 = główne okno DBeavera widoczne; 1 = błąd środowiska/startu; 2 = brak okna w deadline;
# 3 = baza niedostępna (PG off / brak .pgpass / brak roli lub bazy); 130/143/129 = przerwanie sygnałem.
#
# Parametry (env):
#   WLB_DBEAVER_SMOKE_TIMEOUT(180)     deadline całego przebiegu w sekundach (30..3600)
#   WLB_DBEAVER_SMOKE_GEOMETRY(1280x800)
#   WLB_DBEAVER_SMOKE_ARTIFACT_DIR     katalog artefaktów (domyślnie ~/.local/state/wlb/dbeaver-smoke)
#   WLB_DBEAVER_BIN(/usr/local/bin/dbeaver)   wrapper uruchamiający DBeaver
#
# Artefakty: result.json, dbeaver.png, dbeaver.log, x.log. Katalog NIE jest czyszczony na końcu.
# Bezpieczeństwo: RFB tylko na prywatnym gnieździe Unix w katalogu 0700, bez TCP (-rfbport -1).
# Cleanup zabija wyłącznie własną grupę procesów (token w środowisku), nigdy cudzy display.
set -euo pipefail
umask 077

TIMEOUT=${WLB_DBEAVER_SMOKE_TIMEOUT:-180}
GEOMETRY=${WLB_DBEAVER_SMOKE_GEOMETRY:-1280x800}
DBEAVER_BIN=${WLB_DBEAVER_BIN:-/usr/local/bin/dbeaver}
ARTIFACT_DIR=${WLB_DBEAVER_SMOKE_ARTIFACT_DIR:-$HOME/.local/state/wlb/dbeaver-smoke}

STATUS=fail
REASON=init
MESSAGE=""
EXIT_CODE=1
WINDOW_ID=""
WINDOW_TITLE=""
WINDOW_PID=""
WM_CLASS=""
MAP_STATE=""
WINDOW_TYPE=""
WINDOW_X=""
WINDOW_Y=""
WINDOW_WIDTH=""
WINDOW_HEIGHT=""
DB_READY=0
RESULT_WRITTEN=0
CLEANED=0
SESSION_PID=""
VNC_RUN_DIR=""
XLOG=""
DBEAVER_LOG=""
DBEAVER_PID=""
RUN_TOKEN="dbeaver-smoke-$$-${RANDOM}"
DBEAVER_TOKEN="dbeaver-${RUN_TOKEN}"
ROLE=$(id -un)
ROLE=${ROLE#jupyter-}
DB="db_${ROLE}"
export WLB_DBEAVER_SMOKE_RUN_TOKEN="$RUN_TOKEN"

say() { printf 'dbeaver-smoke: %s\n' "$*"; }

[[ $TIMEOUT =~ ^[0-9]+$ ]] || {
  printf 'dbeaver-smoke: BŁĄD — WLB_DBEAVER_SMOKE_TIMEOUT musi być liczbą: %s\n' "$TIMEOUT" >&2
  exit 1
}
((TIMEOUT >= 30 && TIMEOUT <= 3600)) || {
  printf 'dbeaver-smoke: BŁĄD — WLB_DBEAVER_SMOKE_TIMEOUT poza 30..3600: %s\n' "$TIMEOUT" >&2
  exit 1
}
DEADLINE=$(($(date +%s) + TIMEOUT))

fail() {
  REASON=$1
  MESSAGE=$2
  EXIT_CODE=${3:-1}
  STATUS=fail
  say "FAIL — $MESSAGE"
  exit "$EXIT_CODE"
}

# shellcheck disable=SC2329  # wywoływane pośrednio przez trap (on_exit/on_signal)
write_result() {
  ((RESULT_WRITTEN == 0)) || return 0
  RESULT_WRITTEN=1
  [[ -n $ARTIFACT_DIR ]] || return 0
  mkdir -p "$ARTIFACT_DIR" 2>/dev/null || return 0
  local wid_json title_json pid_json geom_json db_json
  wid_json=$([[ -n $WINDOW_ID ]] && printf '"%s"' "$WINDOW_ID" || printf 'null')
  title_json=$(printf '%s' "${WINDOW_TITLE:-}" | jq -Rs . 2>/dev/null || printf 'null')
  pid_json=$([[ ${WINDOW_PID:-} =~ ^[0-9]+$ ]] && printf '%s' "$WINDOW_PID" || printf 'null')
  geom_json=$(jq -n \
    --argjson x "${WINDOW_X:-null}" --argjson y "${WINDOW_Y:-null}" \
    --argjson w "${WINDOW_WIDTH:-null}" --argjson h "${WINDOW_HEIGHT:-null}" \
    '{x:$x,y:$y,width:$w,height:$h}' 2>/dev/null || printf 'null')
  db_json=$(jq -n --arg role "$ROLE" --arg db "$DB" --argjson ready "$DB_READY" \
    '{role:$role,database:$db,ready:($ready==1)}' 2>/dev/null || printf 'null')
  jq -n \
    --arg status "$STATUS" --arg reason "$REASON" --arg message "$MESSAGE" \
    --argjson exit_code "$EXIT_CODE" --argjson window_id "$wid_json" --argjson window_title "$title_json" \
    --argjson window_pid "$pid_json" --arg wm_class "${WM_CLASS:-}" --arg map_state "${MAP_STATE:-}" \
    --arg window_type "${WINDOW_TYPE:-}" --argjson geometry "$geom_json" \
    --argjson dbeaver_pid "${DBEAVER_PID:-null}" --arg display "${DISPLAY_NUM:-}" \
    --argjson timeout "$TIMEOUT" --argjson db "$db_json" \
    '{status:$status, reason:$reason, message:$message, exit_code:$exit_code,
      db:$db, window:{id:$window_id, title:$window_title, pid:$window_pid,
      wm_class:$wm_class, map_state:$map_state, type:$window_type, geometry:$geometry},
      dbeaver_pid:$dbeaver_pid, display:$display, timeout:$timeout}' \
    >"$ARTIFACT_DIR/result.json" 2>/dev/null || true
}

# Zabija WYŁĄCZNIE własną grupę (proces z tokenem w środowisku) — nigdy cudzego VNC.
# shellcheck disable=SC2329  # wywoływane pośrednio przez cleanup (trap)
group_owned() {
  [[ -n ${SESSION_PID:-} ]] || return 1
  local pid
  while read -r pid; do
    [[ -n $pid && -r /proc/$pid/environ ]] || continue
    tr '\0' '\n' <"/proc/$pid/environ" 2>/dev/null |
      grep -qxF "WLB_DBEAVER_SMOKE_RUN_TOKEN=$RUN_TOKEN" && return 0
  done < <(ps -eo pid=,pgid= 2>/dev/null | awk -v pg="$SESSION_PID" '$2 == pg {print $1}')
  return 1
}

# shellcheck disable=SC2329  # wywoływane pośrednio przez on_exit (trap)
cleanup() {
  ((CLEANED == 0)) || return 0
  CLEANED=1
  [[ -n ${SESSION_PID:-} ]] && group_owned && {
    kill -TERM -- "-$SESSION_PID" 2>/dev/null || true
    for _ in $(seq 1 50); do
      kill -0 -- "-$SESSION_PID" 2>/dev/null || break
      sleep 0.1
    done
    kill -KILL -- "-$SESSION_PID" 2>/dev/null || true
  }
  # DBeaver startuje w osobnym setsid, więc nie należy do grupy VNC — bez tego zostawałby
  # uruchomiony po zakończeniu smoke'a. Zabijamy wyłącznie własną grupę (PGID = PID setsid).
  if [[ -n ${DBEAVER_PID:-} ]]; then
    kill -TERM -- "-$DBEAVER_PID" 2>/dev/null || true
    for _ in $(seq 1 30); do
      kill -0 -- "-$DBEAVER_PID" 2>/dev/null || break
      sleep 0.1
    done
    kill -KILL -- "-$DBEAVER_PID" 2>/dev/null || true
  fi
  # Logi sesji ginęły razem z VNC_RUN_DIR — kopiujemy je do artefaktów PO zatrzymaniu procesów
  # (żeby złapać końcówkę logu), ale PRZED usunięciem katalogu (#406 P1.4).
  if [[ -n ${ARTIFACT_DIR:-} ]]; then
    mkdir -p "$ARTIFACT_DIR" 2>/dev/null || true
    [[ -n ${DBEAVER_LOG:-} && -f $DBEAVER_LOG ]] && cp -f "$DBEAVER_LOG" "$ARTIFACT_DIR/dbeaver.log" 2>/dev/null || true
    [[ -n ${XLOG:-} && -f $XLOG ]] && cp -f "$XLOG" "$ARTIFACT_DIR/x.log" 2>/dev/null || true
  fi
  [[ -n ${VNC_RUN_DIR:-} ]] && rm -rf -- "$VNC_RUN_DIR"
  return 0
}

# shellcheck disable=SC2329  # wywoływane przez trap
on_exit() {
  local rc=$?
  if ((RESULT_WRITTEN == 0)); then
    EXIT_CODE=$rc
    if ((rc == 0)); then
      STATUS=pass
      REASON=ok
    fi
    write_result
  fi
  cleanup
  return 0
}
# shellcheck disable=SC2329  # wywoływane przez trap
on_signal() {
  REASON="signal_${1,,}"
  MESSAGE="przerwano sygnałem $1"
  STATUS=fail
  EXIT_CODE=$2
  say "FAIL — $MESSAGE"
  write_result
  exit "$2"
}
trap on_exit EXIT
trap 'on_signal TERM 143' TERM
trap 'on_signal INT 130' INT
trap 'on_signal HUP 129' HUP

# --- Zależności ----------------------------------------------------------------------------
for cmd in startxfce4 dbus-launch scrot wmctrl setsid timeout ps pgrep awk jq \
  pg_isready psql xdpyinfo xprop xwininfo; do
  command -v "$cmd" >/dev/null 2>&1 || fail missing_dependency "brak polecenia: $cmd" 1
done
VNCSERVER=$(command -v tigervncserver || command -v vncserver || true)
[[ -n $VNCSERVER ]] || fail missing_dependency "brak tigervncserver/vncserver (rola desktop)" 1
[[ -x $DBEAVER_BIN ]] || fail missing_dependency "brak wrappera DBeavera: $DBEAVER_BIN (rola dbeaver)" 1

# --- Warunek wstępny: baza naprawdę działa (kontrola negatywna PG off) ----------------------
# pg_isready sam nie sprawdza roli/bazy/.pgpass, dlatego dodatkowo wykonujemy SELECT 1 jako badacz.
# -w: nigdy nie pytaj o hasło (brak .pgpass = natychmiastowy błąd, nie zawieszenie).
pg_isready -h 127.0.0.1 -p 5432 -q ||
  fail db_unavailable "PostgreSQL nie przyjmuje połączeń na 127.0.0.1:5432" 3
PGCONNECT_TIMEOUT=5 timeout 15 psql -w -h 127.0.0.1 -p 5432 -U "$ROLE" -d "$DB" -tAc 'SELECT 1' >/dev/null 2>&1 ||
  fail db_unavailable "badacz $ROLE nie może wykonać SELECT 1 na $DB (auth/.pgpass/rola/baza)" 3
DB_READY=1
say "baza OK: $DB (rola $ROLE, SELECT 1 przez TCP/SCRAM)"

# --- Prywatny serwer X (TigerVNC, tylko gniazdo Unix) --------------------------------------
display_busy() { [[ -e "/tmp/.X${1#:}-lock" || -e "/tmp/.X11-unix/X${1#:}" ]]; }
pick_free_display() {
  local n
  for ((n = 99; n <= 199; n++)); do display_busy ":$n" || {
    printf ':%s\n' "$n"
    return 0
  }; done
  return 1
}
DISPLAY_NUM=$(pick_free_display) || fail no_display "brak wolnego numeru X w zakresie :99..:199" 1

VNC_RUN_DIR=$(mktemp -d "${TMPDIR:-/tmp}/wlb-dbsmoke.XXXXXX") || fail runtime_dir "nie można utworzyć katalogu gniazda VNC" 1
chmod 0700 "$VNC_RUN_DIR"
XSTART="$VNC_RUN_DIR/xstartup"
PIDFILE="$VNC_RUN_DIR/session.pid"
XLOG="$VNC_RUN_DIR/x.log"
DBEAVER_LOG="$VNC_RUN_DIR/dbeaver.log"
VNC_SOCKET="$VNC_RUN_DIR/vnc.sock"
cat >"$XSTART" <<'EOF'
#!/bin/sh
exec dbus-launch --exit-with-session startxfce4
EOF
chmod 0700 "$XSTART"

say "start TigerVNC na $DISPLAY_NUM (RFB tylko gniazdo Unix, bez TCP)"
# $$ i "$@" mają się rozwinąć w wewnętrznym bashu, nie tutaj.
# shellcheck disable=SC2016
setsid bash -c 'printf "%s\n" "$$" >"$1"; shift; exec "$@"' _ "$PIDFILE" \
  "$VNCSERVER" "$DISPLAY_NUM" -geometry "$GEOMETRY" -depth 24 \
  -SecurityTypes None -localhost yes \
  -rfbunixpath "$VNC_SOCKET" -rfbunixmode 0600 -rfbport -1 \
  -xstartup "$XSTART" -fg >>"$XLOG" 2>&1 &
for _ in $(seq 1 50); do
  [[ -s $PIDFILE ]] && break
  (($(date +%s) < DEADLINE)) || fail vnc_start "TigerVNC nie zapisał PID w deadline (log: $XLOG)" 1
  sleep 0.1
done
[[ -s $PIDFILE ]] || fail vnc_start "TigerVNC nie wystartował (log: $XLOG)" 1
SESSION_PID=$(head -n1 "$PIDFILE")
[[ $SESSION_PID =~ ^[0-9]+$ ]] || fail vnc_start "nieprawidłowy PID sesji VNC" 1
export DISPLAY="$DISPLAY_NUM"

# Gotowość X: xdpyinfo odpowiada.
until timeout 5 xdpyinfo >/dev/null 2>&1; do
  (($(date +%s) < DEADLINE)) || fail x_not_ready "serwer X nie odpowiada w deadline" 1
  sleep 0.3
done

# Gotowość WM: bez menedżera okien wmctrl nie widzi okien (XFCE startuje asynchronicznie).
wm_ready() {
  local out id
  out=$(timeout 5 xprop -display "$DISPLAY_NUM" -root _NET_SUPPORTING_WM_CHECK 2>/dev/null) || return 1
  id=$(awk -F'# ' '/window id #/ {print $2; exit}' <<<"$out")
  [[ $id =~ ^0x[0-9a-fA-F]+$ && $id != 0x0 ]] || return 1
  timeout 5 xprop -display "$DISPLAY_NUM" -id "$id" _NET_WM_NAME 2>/dev/null | grep -q '"'
}
until wm_ready; do
  (($(date +%s) < DEADLINE)) || fail wm_not_ready "brak menedżera okien (XFCE) w deadline" 1
  sleep 0.3
done
say "WM gotowy (XFCE) na $DISPLAY_NUM"

# --- Uruchomienie DBeavera i oczekiwanie na GŁÓWNE okno ------------------------------------
# Osobny token tylko dla DBeavera: pozwala odróżnić jego procesy od VNC/XFCE i sprawdzić
# `_NET_WM_PID` okna oraz to, czy DBeaver jeszcze żyje.
say "uruchamiam DBeavera: $DBEAVER_BIN"
WLB_DBEAVER_SMOKE_DBEAVER_TOKEN="$DBEAVER_TOKEN" setsid "$DBEAVER_BIN" >>"$DBEAVER_LOG" 2>&1 &
DBEAVER_PID=$!
DBEAVER_START=$(date +%s)

dbeaver_alive() {
  local pid
  while read -r pid; do
    [[ -n $pid && -r /proc/$pid/environ ]] || continue
    tr '\0' '\n' <"/proc/$pid/environ" 2>/dev/null |
      grep -qxF "WLB_DBEAVER_SMOKE_DBEAVER_TOKEN=$DBEAVER_TOKEN" && return 0
  done < <(pgrep -u "$(id -u)" 2>/dev/null || true)
  return 1
}

# PID okna musi być procesem DBeavera: w drzewie procesów wrappera ALBO dziedziczyć jego token.
pid_belongs_to_run() {
  local pid=$1 cur=$1
  [[ $pid =~ ^[0-9]+$ ]] || return 1
  for _ in $(seq 1 20); do
    [[ $cur == "$DBEAVER_PID" ]] && return 0
    [[ $cur =~ ^[0-9]+$ && $cur -gt 1 ]] || break
    cur=$(ps -o ppid= -p "$cur" 2>/dev/null | tr -d ' ')
    [[ -n $cur ]] || break
  done
  [[ -r /proc/$pid/environ ]] || return 1
  tr '\0' '\n' <"/proc/$pid/environ" 2>/dev/null |
    grep -qxF "WLB_DBEAVER_SMOKE_DBEAVER_TOKEN=$DBEAVER_TOKEN"
}

window_ok() { # $1=id $2=pid z wmctrl (może być 0)
  local id=$1 pid=$2 info x y w h sw sh
  info=$(timeout 5 xwininfo -id "$id" 2>/dev/null) || return 1
  grep -q 'Map State: IsViewable' <<<"$info" || return 1
  MAP_STATE=$(sed -n 's/^[[:space:]]*Map State:[[:space:]]*//p' <<<"$info" | head -n1)
  x=$(awk -F: '/Absolute upper-left X/ {gsub(/ /, "", $2); print $2}' <<<"$info")
  y=$(awk -F: '/Absolute upper-left Y/ {gsub(/ /, "", $2); print $2}' <<<"$info")
  w=$(awk -F: '/^[[:space:]]*Width:/ {gsub(/ /, "", $2); print $2}' <<<"$info")
  h=$(awk -F: '/^[[:space:]]*Height:/ {gsub(/ /, "", $2); print $2}' <<<"$info")
  [[ $x =~ ^-?[0-9]+$ && $y =~ ^-?[0-9]+$ && $w =~ ^[0-9]+$ && $h =~ ^[0-9]+$ ]] || return 1
  # Główne okno, nie splash (mały) i nie dialog. 800x600 to dolna granica sensownego GUI.
  ((w >= 800 && h >= 600)) || return 1
  sw=$(xwininfo -root 2>/dev/null | awk '/Width:/ {print $2; exit}')
  sh=$(xwininfo -root 2>/dev/null | awk '/Height:/ {print $2; exit}')
  [[ $sw =~ ^[0-9]+$ && $sh =~ ^[0-9]+$ ]] || return 1
  ((x + w > 0 && y + h > 0 && x < sw && y < sh)) || return 1

  WM_CLASS=$(timeout 5 xprop -id "$id" WM_CLASS 2>/dev/null || true)
  grep -qi 'dbeaver' <<<"$WM_CLASS" || return 1

  WINDOW_TYPE=$(timeout 5 xprop -id "$id" _NET_WM_WINDOW_TYPE 2>/dev/null || true)
  case $WINDOW_TYPE in
    *_NET_WM_WINDOW_TYPE_DIALOG* | *_NET_WM_WINDOW_TYPE_SPLASH* | *_NET_WM_WINDOW_TYPE_UTILITY* | \
      *_NET_WM_WINDOW_TYPE_POPUP_MENU* | *_NET_WM_WINDOW_TYPE_DROPDOWN_MENU* | *_NET_WM_WINDOW_TYPE_TOOLTIP*)
      return 1
      ;;
  esac

  if [[ $pid == 0 || -z $pid ]]; then
    pid=$(timeout 5 xprop -id "$id" _NET_WM_PID 2>/dev/null | awk -F' = ' '{print $2}')
  fi
  pid_belongs_to_run "$pid" || return 1

  WINDOW_PID=$pid
  WINDOW_X=$x WINDOW_Y=$y WINDOW_WIDTH=$w WINDOW_HEIGHT=$h
  return 0
}

while :; do
  while read -r id _desktop pid _host title; do
    [[ ${title,,} == *dbeaver* ]] || continue
    if window_ok "$id" "$pid"; then
      WINDOW_ID=$id
      WINDOW_TITLE=$title
      say "główne okno DBeavera widoczne: $WINDOW_ID (PID $WINDOW_PID, ${WINDOW_WIDTH}x${WINDOW_HEIGHT}, $MAP_STATE)"
      break 2
    fi
  done < <(wmctrl -lp 2>/dev/null || true)
  if (($(date +%s) - DBEAVER_START >= 5)) && ! dbeaver_alive; then
    fail dbeaver_exited "proces DBeavera zakończył się przed pokazaniem okna (log: $DBEAVER_LOG)" 2
  fi
  (($(date +%s) < DEADLINE)) || fail no_window "brak GŁÓWNEGO okna DBeavera w deadline ${TIMEOUT}s (log: $DBEAVER_LOG)" 2
  sleep 0.5
done

# Zrzut ekranu do artefaktu (diagnostyka; brak scrota nie przewraca testu).
mkdir -p "$ARTIFACT_DIR" 2>/dev/null || true
scrot -o "$ARTIFACT_DIR/dbeaver.png" 2>/dev/null || true

STATUS=pass
REASON=ok
say "PASS — GUI DBeavera wstało i wyrenderowało GŁÓWNE okno w sesji badacza"
exit 0
