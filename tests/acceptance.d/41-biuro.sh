# shellcheck shell=bash
# Adaptacyjna: standard biurowy pulpitu (#269, #270, #272) — LibreOffice Writer, czytnik PDF (evince),
# notatnik (mousepad) i edytor kodu w stylu Notepad++ (geany) na KAŻDYM flavorze z pulpitem
# (decyzja PO: Opcja A, bez wyjątku). Dotyczy też
# wlb-pediatria (#271): nakłada rolę `desktop`, która dostarcza ten sam zestaw biurowy. wlb-general jest
# headless, więc nie dotyczy.
if grep -qxE 'WLB_IMAGE_NAME=wlb-(memory|radiologia|histologia|pediatria)' /etc/wlb/image-release 2>/dev/null || [ -f /etc/wlb/desktop-contract ]; then
  echo "== Standard biurowy pulpitu: LibreOffice Writer (#269), czytnik PDF (#270) i edytor tekstu (#272) =="
  expect_ok "LibreOffice obecny (binarka)" test -x /usr/bin/libreoffice
  # Kafelek stockowy z libreoffice-common — bez własnego .desktop (jak Calc w 45-memory/47-histologia).
  expect_ok "Kafelek LibreOffice Writer w menu XFCE" test -f /usr/share/applications/libreoffice-writer.desktop
  # Natywny render pod XFCE: plugin VCL GTK3 musi być obecny (bez niego brzydki fallback „gen”).
  expect_ok "Integracja GTK3 LibreOffice (render pod XFCE)" test -f /usr/lib/libreoffice/program/libvclplug_gtk3lo.so

  # Smoke silnika dokumentów: .txt -> .odt (filtr Text) ORAZ .odt -> .docx (MS Word 2007 XML).
  # Mocniejsze niż --version — ładuje rdzeń, filtr dokumentu i zapis ODF/OOXML, a nie tylko binarkę.
  # Wzorzec jak Calc CSV->ODS w 45-memory.sh.
  # shellcheck disable=SC2016  # $d i $$ celowo rozwijane w wewnętrznym bash -c, nie tu
  expect_ok "Writer konwertuje .txt->.odt i .odt->.docx (silnik dokumentów, #269)" bash -c '
    d=$(mktemp -d) || exit 1
    trap "rm -rf \"$d\"" EXIT
    printf "WLB test\n" > "$d/t.txt"
    HOME="$d" timeout --kill-after=10s 150s libreoffice --headless \
      -env:UserInstallation=file://"$d/profile" --convert-to odt --outdir "$d" "$d/t.txt" >/dev/null 2>&1 || exit 1
    test -s "$d/t.odt" || exit 1
    HOME="$d" timeout --kill-after=10s 150s libreoffice --headless \
      -env:UserInstallation=file://"$d/profile" --convert-to "docx:MS Word 2007 XML" --outdir "$d" "$d/t.odt" >/dev/null 2>&1 || exit 1
    test -s "$d/t.docx"
  '

  # Czytnik PDF (evince, #270): binarka, stockowy kafelek XFCE oraz headless smoke renderowania
  expect_ok "Czytnik PDF evince obecny (binarka, #270)" test -x /usr/bin/evince
  expect_ok "Kafelek czytnika PDF w menu XFCE (org.gnome.Evince.desktop, #270)" \
    test -f /usr/share/applications/org.gnome.Evince.desktop

  if command -v evince-thumbnailer >/dev/null; then
    # Profil AppArmor evince-thumbnailer (enforce, CIS 1.6.3) pozwala pisać tylko do
    # /tmp/evince-thumbnailer* i ~/.cache/thumbnails — zwykły mktemp -d kończy się
    # odmową mknod na out.png. Prefiks katalogu jest częścią kontraktu profilu.
    # shellcheck disable=SC2016  # $d celowo rozwijane w wewnętrznym bash -c, nie tu
    expect_ok "evince-thumbnailer renderuje PDF bez X (smoke silnika PDF, #270)" bash -c '
      d=$(mktemp -d /tmp/evince-thumbnailer.XXXXXX) || exit 1
      trap "rm -rf \"$d\"" EXIT
      python3 -c "
import sys
pdf = (
    b\"%PDF-1.4\n\"
    b\"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n\"
    b\"2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n\"
    b\"3 0 obj<</Type/Page/MediaBox[0 0 200 200]/Parent 2 0 R/Resources<<>>>>endobj\n\"
    b\"xref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n0000000052 00000 n \n0000000101 00000 n \n\"
    b\"trailer<</Size 4/Root 1 0 R>>\nstartxref\n178\n%%EOF\n\"
)
with open(sys.argv[1], \"wb\") as f:
    f.write(pdf)
" "$d/sample.pdf" || exit 1
      timeout --kill-after=5s 30s evince-thumbnailer -s 128 "$d/sample.pdf" "$d/out.png" >/dev/null 2>&1 || exit 1
      test -s "$d/out.png"
    '
  fi

  # Lekki edytor tekstu (mousepad, #272): binarka i stockowy kafelek XFCE
  expect_ok "Edytor tekstu mousepad obecny (binarka, #272)" test -x /usr/bin/mousepad
  expect_ok "Kafelek edytora tekstu w menu XFCE (org.xfce.mousepad.desktop, #272)" \
    test -f /usr/share/applications/org.xfce.mousepad.desktop

  # Edytor kodu w stylu Notepad++ (geany, #272): binarka, --version, stockowy wpis w menu
  # „Applications" XFCE i brak setuid/setgid. Bez własnego kafelka — stockowy geany.desktop.
  # geany daje numerację linii, podświetlanie składni i zakładki, czego mousepad nie ma.
  expect_ok "Edytor kodu geany obecny (binarka, #272)" test -x /usr/bin/geany
  expect_ok "Edytor kodu geany uruchamia binarkę (--version, #272)" geany --version
  expect_ok "Wpis geany w menu Applications XFCE (geany.desktop, #272)" \
    test -f /usr/share/applications/geany.desktop

  # Hardening: binarka i wtyczki bez bitu setuid/setgid. Pakiet geany w Ubuntu 24.04 nie ma
  # własnego profilu AppArmor i posiada Build -> Execute — ograniczenie zapisu/eksportu pochodzi
  # od uprawnień badacza, ReadOnlyPaths sesji oraz śluzy (/sluza-out), a nie od konfinmentu apki.
  # shellcheck disable=SC2016  # $(find ...) celowo rozwijane w wewnętrznym bash -c, nie tu
  expect_ok "geany bez bitu setuid/setgid (binarka i wtyczki, #272)" \
    bash -c '! test -u /usr/bin/geany && ! test -g /usr/bin/geany && test -z "$(find /usr -path "*/geany*" -perm /6000 2>/dev/null)"'

  if [ -z "${R1:-}" ] || ! id "jupyter-$R1" >/dev/null 2>&1; then
    skip "geany/sesja #272: brak konta badacza ${R1:-UNSET} (pominięto)"
  else
    # Confinement warstwy sesji (#272): pulpit i geany działają w jednostce systemd jupyter-$R1,
    # która wymusza ReadOnlyPaths=/data-mart (EROFS na poziomie VFS, niezależnie od DAC).
    # Zwykłe `as "$R1" touch` poza jednostką duplikowało acceptance-remote.sh i nie badało przestrzeni
    # montowania sesji — tu wchodzimy w mount namespace żywej jednostki przez nsenter.
    W41_PID=$(systemctl show -p MainPID --value "jupyter-$R1" 2>/dev/null || true)
    if ! systemctl is-active --quiet "jupyter-$R1" || [ -z "$W41_PID" ] || ! [ "$W41_PID" -gt 1 ] 2>/dev/null; then
      skip "sesja: jednostka jupyter-$R1 nieaktywna — brak weryfikacji ReadOnlyPaths /data-mart (#272)"
    else
      expect_ok "sesja: odczyt /data-mart w przestrzeni montowania jednostki (kontrola, #272)" \
        nsenter -t "$W41_PID" -m -- sudo -u "jupyter-$R1" -H test -r /data-mart/wlb-test-cohort.csv
      expect_ok "sesja: /data-mart zamontowany ro (ReadOnlyPaths w jednostce, #272)" \
        bash -c "nsenter -t '$W41_PID' -m -- findmnt -no OPTIONS /data-mart | grep -qE '(^|,)ro(,|\$)'"
      expect_ok "sesja: zapis do /data-mart odrzucony z EROFS (ReadOnlyPaths, #272)" \
        nsenter -t "$W41_PID" -m -- sudo -u "jupyter-$R1" -H python3 -c \
        'import errno, os, sys
p = f"/data-mart/.wlb-ro-probe.{os.getpid()}"
try:
    fd = os.open(p, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600)
except OSError as e:
    sys.exit(0 if e.errno == errno.EROFS else 1)
else:
    os.close(fd)
    try:
        os.unlink(p)
    except OSError:
        pass
    sys.exit(1)'
    fi

    # --- geany GUI-smoke: otwiera i zapisuje plik tekstowy jako badacz (#272) ---
    # Adaptacyjny, domyślnie NIE-bramkujący (wzorzec 46-gui-launch.sh):
    # uruchamia prywatną sesję X/VNC jako badacz z tymczasowym HOME, otwiera plik tekstowy w geany,
    # dopisuje znacznik i zapisuje (Ctrl+S), a następnie weryfikuje treść na dysku i sprząta sesję.
    # Promocja po walidacji KVM: WLB_GEANY_GUI_GATING=1 zamienia wynik niejednoznaczny na FAIL.
    W41_GEANY_GATING=${WLB_GEANY_GUI_GATING:-0}
    w41_geany_verdict() {
      local desc=$1 rc=$2
      if [ "$rc" -eq 0 ]; then
        ok "$desc"
      elif [ "$W41_GEANY_GATING" = 1 ]; then
        ko "$desc"
      else
        skip "$desc — NIE bramkuje (WLB_GEANY_GUI_GATING=1 promuje)"
      fi
    }

    W41_TOOLS_OK=1
    for W41_C in vncserver Xtigervnc xauth xdpyinfo xwininfo wmctrl dbus-launch xfwm4 python3; do
      command -v "$W41_C" >/dev/null 2>&1 || W41_TOOLS_OK=0
    done
    if ! /opt/tljh/user/bin/python -c "import jupyter_remote_desktop_proxy" 2>/dev/null ||
      [ ! -x /opt/wlb/desktop/wlb-desktop-xstartup ]; then
      skip "geany GUI-smoke: brak jupyter-remote-desktop-proxy/wlb-desktop-xstartup (pominięto)"
    elif [ "$W41_TOOLS_OK" -ne 1 ]; then
      skip "geany GUI-smoke: brak narzędzi X/VNC (vncserver/xauth/xwininfo/wmctrl/xfwm4) — test pominięty"
    else
      W41_TMP=$(mktemp -d /tmp/wlb-geany272.XXXXXX 2>/dev/null || true)
      if [ -z "$W41_TMP" ]; then
        skip "geany GUI-smoke: nie można utworzyć katalogu tymczasowego"
      else
        chmod 755 "$W41_TMP"
        W41_HOME=$W41_TMP/home
        mkdir -m 700 "$W41_HOME"
        W41_FILE=$W41_TMP/smoke.txt
        printf 'wlb-init\n' >"$W41_FILE"
        W41_PROBE_ENV=$W41_TMP/probe.env
        W41_GEANY_LOG=$W41_TMP/geany.log
        W41_GEANY_PIDFILE=$W41_TMP/geany.pid
        : >"$W41_PROBE_ENV"
        : >"$W41_GEANY_LOG"

        W41_PROBE=$W41_TMP/probe-xstartup
        cat >"$W41_PROBE" <<EOF
#!/bin/sh
echo "XAUTHORITY=\${XAUTHORITY-UNSET}" >"$W41_PROBE_ENV"
echo "DISPLAY=\${DISPLAY-UNSET}" >>"$W41_PROBE_ENV"
exec dbus-launch --exit-with-session sh -c '
  xfwm4 --daemon >/dev/null 2>&1 || true
  geany --new-instance --no-session "\$1" >"\$2" 2>&1 &
  echo \$! >"\$3"
  exec sleep 120
' sh "$W41_FILE" "$W41_GEANY_LOG" "$W41_GEANY_PIDFILE"
EOF
        chmod 755 "$W41_PROBE"

        W41_PYSTUB=$W41_TMP/tljh-python
        cat >"$W41_PYSTUB" <<EOF
#!/bin/sh
cat >/dev/null
printf '%s\n' "$W41_PROBE"
EOF
        chmod 755 "$W41_PYSTUB"
        chown -R "jupyter-$R1" "$W41_TMP" 2>/dev/null || true

        W41_PROXY_CMD=$(
          as "$R1" env HOME="$W41_HOME" \
            /opt/tljh/user/bin/python - <<'PY' 2>/dev/null
from jupyter_remote_desktop_proxy.setup_websockify import setup_websockify

print(setup_websockify()["command"][-1])
PY
        )

        W41_SOCK=$W41_TMP/rfb.sock
        W41_N=
        W41_VNC_JOB=
        if [ -z "$W41_PROXY_CMD" ]; then
          skip "geany GUI-smoke: nie udało się pobrać komendy startowej jrdp"
        else
          W41_RUN_CMD=${W41_PROXY_CMD//\{unix_socket\}/$W41_SOCK}
          W41_VNC_LOG=$W41_TMP/vnc.log
          as "$R1" env HOME="$W41_HOME" \
            JUPYTER_REMOTE_DESKTOP_PROXY_XSTARTUP=/opt/wlb/desktop/wlb-desktop-xstartup \
            WLB_TLJH_PYTHON="$W41_PYSTUB" \
            bash -c "$W41_RUN_CMD" >"$W41_VNC_LOG" 2>&1 &
          W41_VNC_JOB=$!

          for _ in $(seq 1 80); do
            [ -S "$W41_SOCK" ] && break
            sleep 0.25
          done
          W41_N=$(find "$W41_HOME/.vnc" -maxdepth 1 -name '*.pid' -printf '%f\n' 2>/dev/null |
            sed -n 's/.*:\([0-9][0-9]*\)\.pid$/\1/p' | head -1)
          if [ -z "$W41_N" ]; then
            W41_N=$(as "$R1" env HOME="$W41_HOME" vncserver -list 2>/dev/null |
              awk '$1 ~ /^[0-9]+$/ {print $1; exit}')
          fi

          if [ -z "$W41_N" ] || [ ! -S "$W41_SOCK" ]; then
            w41_geany_verdict "geany GUI-smoke #272: sesja VNC nie wystartowała: $(tail -n1 "$W41_VNC_LOG" 2>/dev/null)" 1
          else
            for _ in $(seq 1 40); do
              [ -s "$W41_PROBE_ENV" ] && break
              sleep 0.25
            done
            W41_XAUTH_VAL=$(sed -n 's/^XAUTHORITY=//p' "$W41_PROBE_ENV" 2>/dev/null | head -1)
            [ -n "$W41_XAUTH_VAL" ] && [ "$W41_XAUTH_VAL" != "UNSET" ] || W41_XAUTH_VAL=$W41_HOME/.Xauthority

            W41_WID=""
            for _ in $(seq 1 60); do
              W41_WID=$(
                as "$R1" env HOME="$W41_HOME" DISPLAY=":$W41_N" XAUTHORITY="$W41_XAUTH_VAL" \
                  xwininfo -root -tree 2>/dev/null |
                  awk '/[0-9]+x[0-9]+\+/ && tolower($0) ~ /(geany|smoke\.txt)/ {print $1; exit}' || true
              )
              [ -n "$W41_WID" ] && break
              if grep -qiE 'Failed to open display|no authorization protocol|Cannot open display' "$W41_GEANY_LOG" 2>/dev/null; then
                break
              fi
              sleep 0.5
            done

            if [ -z "$W41_WID" ]; then
              w41_geany_verdict "geany GUI-smoke #272: okno geany nie zmapowało się w sesji: $(head -n1 "$W41_GEANY_LOG" 2>/dev/null)" 1
            else
              as "$R1" env HOME="$W41_HOME" DISPLAY=":$W41_N" XAUTHORITY="$W41_XAUTH_VAL" \
                wmctrl -i -a "$W41_WID" >/dev/null 2>&1 || true
              sleep 0.5
              # Klik w prawą część okna (obszar Scintilla — omija opcjonalny panel boczny),
              # wpisanie znacznika ASCII i zapis skrótem Ctrl+S przez XTest (bez xdotool).
              W41_COORDS=$(
                as "$R1" env HOME="$W41_HOME" DISPLAY=":$W41_N" XAUTHORITY="$W41_XAUTH_VAL" \
                  xwininfo -id "$W41_WID" 2>/dev/null | awk '
                    /Absolute upper-left X:/ {x=$NF}
                    /Absolute upper-left Y:/ {y=$NF}
                    /Width:/ {w=$NF}
                    /Height:/ {h=$NF}
                    END {if (w+0 > 0 && h+0 > 0) printf "%d %d\n", int(x + (w * 2) / 3), int(y + h / 2)}'
              )
              W41_CX=${W41_COORDS%% *}
              W41_CY=${W41_COORDS##* }
              as "$R1" env HOME="$W41_HOME" DISPLAY=":$W41_N" XAUTHORITY="$W41_XAUTH_VAL" \
                python3 - "${W41_CX:-400}" "${W41_CY:-300}" <<'PY' 2>/dev/null || true
import ctypes, sys, time

cx, cy = int(sys.argv[1]), int(sys.argv[2])
x11 = ctypes.cdll.LoadLibrary("libX11.so.6")
xtst = ctypes.cdll.LoadLibrary("libXtst.so.6")
x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
x11.XOpenDisplay.restype = ctypes.c_void_p
x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
x11.XKeysymToKeycode.restype = ctypes.c_uint8
x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
xtst.XTestFakeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
xtst.XTestFakeButtonEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
xtst.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]

dpy = x11.XOpenDisplay(None)
if not dpy:
    sys.exit(1)
try:
    xtst.XTestFakeMotionEvent(dpy, -1, cx, cy, 0)
    xtst.XTestFakeButtonEvent(dpy, 1, 1, 0)
    xtst.XTestFakeButtonEvent(dpy, 1, 0, 0)
    x11.XSync(dpy, 0)
    time.sleep(0.2)
    for ch in "wlbgeanyok":
        kc = x11.XKeysymToKeycode(dpy, ord(ch))
        if kc:
            xtst.XTestFakeKeyEvent(dpy, kc, 1, 0)
            xtst.XTestFakeKeyEvent(dpy, kc, 0, 0)
            x11.XSync(dpy, 0)
            time.sleep(0.03)
    time.sleep(0.1)
    ctrl = x11.XKeysymToKeycode(dpy, 0xFFE3)  # XK_Control_L
    s_kc = x11.XKeysymToKeycode(dpy, ord("s"))
    if ctrl and s_kc:
        xtst.XTestFakeKeyEvent(dpy, ctrl, 1, 0)
        xtst.XTestFakeKeyEvent(dpy, s_kc, 1, 0)
        xtst.XTestFakeKeyEvent(dpy, s_kc, 0, 0)
        xtst.XTestFakeKeyEvent(dpy, ctrl, 0, 0)
        x11.XSync(dpy, 0)
finally:
    x11.XCloseDisplay(dpy)
PY
              W41_SAVED=0
              for _ in $(seq 1 30); do
                if grep -qF "wlbgeanyok" "$W41_FILE" 2>/dev/null &&
                  grep -qF "wlb-init" "$W41_FILE" 2>/dev/null; then
                  W41_SAVED=1
                  break
                fi
                sleep 0.5
              done
              if [ "$W41_SAVED" -eq 1 ]; then
                ok "geany otwiera i zapisuje plik tekstowy jako badacz (GUI-smoke, #272)"
              else
                w41_geany_verdict "geany GUI-smoke #272: plik nie zawiera zapisanego znacznika w czasie" 1
              fi
            fi
          fi
        fi

        # Sprzątanie wyłącznie procesów tej sondy (po pliku PID i unikalnym katalogu tymczasowym).
        if [ -s "$W41_GEANY_PIDFILE" ]; then
          W41_GPID=$(cat "$W41_GEANY_PIDFILE" 2>/dev/null || true)
          [ -n "$W41_GPID" ] && kill "$W41_GPID" 2>/dev/null || true
        fi
        as "$R1" pkill -u "jupyter-$R1" -f "$W41_TMP" >/dev/null 2>&1 || true
        if [ -n "${W41_N:-}" ]; then
          as "$R1" env HOME="$W41_HOME" vncserver -kill ":$W41_N" >/dev/null 2>&1 || true
          W41_XP=$(pgrep -u "jupyter-$R1" -f "Xtigervnc :$W41_N( |$)" 2>/dev/null | head -1 || true)
          [ -n "$W41_XP" ] && kill "$W41_XP" 2>/dev/null || true
        fi
        if [ -n "${W41_VNC_JOB:-}" ]; then
          kill "$W41_VNC_JOB" 2>/dev/null || true
          wait "$W41_VNC_JOB" 2>/dev/null || true
        fi
        sleep 0.5
        [ -n "${W41_N:-}" ] && rm -f "/tmp/.X$W41_N-lock" "/tmp/.X11-unix/X$W41_N" 2>/dev/null || true
        rm -rf "$W41_TMP"
      fi
    fi
  fi
fi
