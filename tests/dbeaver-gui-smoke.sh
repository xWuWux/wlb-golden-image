#!/usr/bin/env bash
# dbeaver-gui-smoke.sh — smoke GUI DBeavera dla flavoru wlb-pediatria (#271).
#
# Domyka lukę: dotąd akceptacja dowodziła WARSTWY ŁĄCZNOŚCI (pgJDBC SELECT, ~/.pgpass, profil
# DBeaver z hasłem), ale NIE tego, że klient GUI realnie wstaje na pulpicie badacza. Ten test
# wstaje z prywatnym serwerem X (TigerVNC) + sesją XFCE, uruchamia wrapper DBeavera JAKO badacz
# i sprawdza, że pojawia się okno DBeavera (wmctrl); zrzut ekranu idzie do artefaktów. Dostęp do
# tabel pozostaje dowiedziony na warstwie łączności (72-pediatria.sh), bo pikselowe sterowanie
# nawigatorem SWT jest niestabilne i nie nadaje się na bramkę. To test RUNTIME (nie obecności
# pakietów) — jak render-smoke #138 — i domyślnie NIE bramkuje.
#
# Uruchamiać JAKO badacz (XFCE pod rootem jest niewspierany):
#   sudo -iu jupyter-u01 /opt/wlb/tests/dbeaver-gui-smoke.sh
#
# Kody wyjścia: 0 = okno DBeavera widoczne; 1 = błąd środowiska/startu; 2 = brak okna w deadline;
# 130/143/129 = przerwanie sygnałem.
#
# Parametry (env):
#   WLB_DBEAVER_SMOKE_TIMEOUT(180)     deadline całego przebiegu w sekundach (30..3600)
#   WLB_DBEAVER_SMOKE_GEOMETRY(1280x800)
#   WLB_DBEAVER_SMOKE_ARTIFACT_DIR     katalog artefaktów (domyślnie ~/.local/state/wlb/dbeaver-smoke)
#   WLB_DBEAVER_BIN(/usr/local/bin/dbeaver)   wrapper uruchamiający DBeaver
#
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
RESULT_WRITTEN=0
CLEANED=0
SESSION_PID=""
VNC_RUN_DIR=""
DBEAVER_PID=""
RUN_TOKEN="dbeaver-smoke-$$-${RANDOM}"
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
  local wid_json title_json
  wid_json=$([[ -n $WINDOW_ID ]] && printf '"%s"' "$WINDOW_ID" || printf 'null')
  title_json=$(printf '%s' "${WINDOW_TITLE:-}" | jq -Rs . 2>/dev/null || printf 'null')
  jq -n \
    --arg status "$STATUS" --arg reason "$REASON" --arg message "$MESSAGE" \
    --argjson exit_code "$EXIT_CODE" --argjson window_id "$wid_json" --argjson window_title "$title_json" \
    '{status:$status, reason:$reason, message:$message, exit_code:$exit_code,
      window:{id:$window_id, title:$window_title}}' \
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
  [[ -n ${VNC_RUN_DIR:-} ]] && rm -rf -- "$VNC_RUN_DIR"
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
for cmd in startxfce4 dbus-launch scrot wmctrl setsid timeout ps awk jq; do
  command -v "$cmd" >/dev/null 2>&1 || fail missing_dependency "brak polecenia: $cmd (rola desktop)" 1
done
VNCSERVER=$(command -v tigervncserver || command -v vncserver || true)
[[ -n $VNCSERVER ]] || fail missing_dependency "brak tigervncserver/vncserver (rola desktop)" 1
[[ -x $DBEAVER_BIN ]] || fail missing_dependency "brak wrappera DBeavera: $DBEAVER_BIN (rola dbeaver)" 1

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

# --- Uruchomienie DBeavera i oczekiwanie na okno ------------------------------------------
say "uruchamiam DBeavera: $DBEAVER_BIN"
setsid "$DBEAVER_BIN" >>"$VNC_RUN_DIR/dbeaver.log" 2>&1 &
DBEAVER_PID=$!

while :; do
  # wmctrl -l: ID DESKTOP HOST TYTUŁ — szukamy okna z „dbeaver" w tytule (odporne na wersję/dialogi).
  line=$(wmctrl -l 2>/dev/null | grep -iE 'dbeaver' | head -n1 || true)
  if [[ -n $line ]]; then
    WINDOW_ID=$(awk '{print $1}' <<<"$line")
    WINDOW_TITLE=$(cut -d' ' -f5- <<<"$line")
    say "okno DBeavera widoczne: $WINDOW_ID — $WINDOW_TITLE"
    break
  fi
  kill -0 "$DBEAVER_PID" 2>/dev/null || fail dbeaver_exited "proces DBeavera zakończył się przed pokazaniem okna (log: $VNC_RUN_DIR/dbeaver.log)" 2
  (($(date +%s) < DEADLINE)) || fail no_window "brak okna DBeavera w deadline ${TIMEOUT}s" 2
  sleep 1
done

# Zrzut ekranu do artefaktu (diagnostyka; brak scrota nie przewraca testu).
mkdir -p "$ARTIFACT_DIR" 2>/dev/null || true
scrot -o "$ARTIFACT_DIR/dbeaver.png" 2>/dev/null || true

STATUS=pass
REASON=ok
say "PASS — GUI DBeavera wstało i wyrenderowało okno w sesji badacza"
exit 0
