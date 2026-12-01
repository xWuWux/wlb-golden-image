# shellcheck shell=bash
# Adaptacyjna: standard biurowy pulpitu (#269, #270, #272) — LibreOffice Writer, czytnik PDF (evince),
# notatnik (mousepad) i edytor kodu w stylu Notepad++ (geany) na KAŻDYM flavorze z pulpitem
# (decyzja PO: Opcja A, bez wyjątku). Dotyczy też
# wlb-pediatria (#271): nakłada rolę `desktop`, która dostarcza ten sam zestaw biurowy. wlb-general jest
# headless, więc nie dotyczy.
if grep -qxE 'WLB_IMAGE_NAME=wlb-(memory|radiologia|histologia|pediatria)' /etc/wlb/image-release 2>/dev/null; then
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

  # Edytor kodu w stylu Notepad++ (geany, #272): binarka + stockowy wpis w menu „Applications" XFCE.
  # Bez własnego kafelka (decyzja PO) — stockowy geany.desktop wystarcza. geany daje numerację linii,
  # podświetlanie składni i zakładki, czego mousepad nie ma.
  expect_ok "Edytor kodu geany obecny (binarka, #272)" test -x /usr/bin/geany
  expect_ok "Wpis geany w menu Applications XFCE (geany.desktop, #272)" \
    test -f /usr/share/applications/geany.desktop

  # Hardening: edytor dostaje pliki od badacza, więc nie może być wektorem eskalacji uprawnień.
  expect_ok "geany bez bitu setuid/setgid (#272)" \
    bash -c '! test -u /usr/bin/geany && ! test -g /usr/bin/geany'

  # Anty-eksfiltracja (#272): geany działa JAKO badacz, bez dodatkowych uprawnień, nie jest setuid
  # i nie ma zapisu sieciowego — więc „Save/Save As" podlega prawom plików badacza. Testujemy
  # confinement, który ogranicza KAŻDY zapis edytora (bez sterowania GUI). Kanały śluzy
  # (/sluza-in, /sluza-out) pokrywa powierzchnia desktop w 46-kanaly-eksportu.sh — tu domykamy dane
  # wejściowe /data-mart (tylko-odczyt) i katalogi systemowe. Każda odmowa ma kontrolę pozytywną.
  if [[ -n ${R1:-} ]] && id "jupyter-$R1" >/dev/null 2>&1; then
    # Kontrola: edytor jest użyteczny — zapis w HOME badacza działa.
    # shellcheck disable=SC2016  # $HOME i $$ celowo rozwijane w bashu badacza, nie tu
    expect_ok "geany/badacz: zapis w HOME działa (kontrola użyteczności, #272)" \
      as "$R1" bash -c 'f="$HOME/.wlb-geany-smoke.$$"; : >"$f" && rm -f "$f"'
    # Kontrola: /data-mart czytelny (dane wejściowe) — żeby odmowa zapisu niżej coś znaczyła.
    expect_ok "geany/badacz: /data-mart czytelny (dane wejściowe, kontrola, #272)" \
      as "$R1" test -r /data-mart
    # Odmowa: nie da się wynieść kopii danych — zapis do /data-mart (tylko-odczyt) zabroniony i audytowany.
    expect_fail "geany/badacz: zapis do /data-mart odmówiony — brak eksfiltracji kopii danych (#272)" \
      as "$R1" touch /data-mart/.wlb-geany-exfil
    # Odmowa: zapis poza strefę badacza (katalog systemowy) zabroniony.
    expect_fail "geany/badacz: zapis do /etc odmówiony — brak wynoszenia poza strefę badacza (#272)" \
      as "$R1" touch /etc/.wlb-geany-exfil
  fi
fi
