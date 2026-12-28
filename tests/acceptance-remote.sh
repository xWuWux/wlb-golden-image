# shellcheck shell=bash
# Kryteria akceptacji MVP — wykonywane wewnątrz VM testowej jako root (przez tests/acceptance.sh,
# z funkcjami z tests/lib/remote-common.sh).
# Numeracja odpowiada liście kryteriów w specyfikacji.
set -uo pipefail

# Konta bezosobowe stanowiskowe (IMG-002/#102): u01/u02 pre-provisionowane przez wlb-firstboot
# (RESEARCHER_ACCOUNTS=2 w tests/cloud-init/user-data.yaml). Hasła początkowe czytamy z plików root.
R1=u01
R2=u02
QUEUE=$(sed -n 's/^WLB_EXPORT_QUEUE=//p' /etc/wlb/image.conf)

echo "== Przygotowanie: hasła kont stanowiskowych pre-provisionowanych przez firstboot =="
declare -A PW
for u in $R1 $R2; do PW[$u]=$(cat "/root/wlb-hub-$u-initial-password"); done

echo "== 0. Konta bezosobowe uNN/a01 pre-provisionowane; self-signup wyłączony (IMG-002/#102) =="
# shellcheck disable=SC2016  # $(stat) celowo rozwijane w uruchamianym bash (na VM), nie tu
expect_ok "Administrator Klienta a01 pre-provisionowany (plik hasła 0600)" \
  bash -c 'test -s /root/wlb-hub-admin-initial-password && [ "$(stat -c %a /root/wlb-hub-admin-initial-password)" = 600 ]'
# shellcheck disable=SC2016  # jw.
expect_ok "Konto stanowiskowe u01 pre-provisionowane (plik hasła 0600)" \
  bash -c 'test -s /root/wlb-hub-u01-initial-password && [ "$(stat -c %a /root/wlb-hub-u01-initial-password)" = 600 ]'
expect_ok "Konto stanowiskowe u02 pre-provisionowane" test -s /root/wlb-hub-u02-initial-password
expect_ok "Self-signup wyłączony w konfiguracji huba (IMG-002)" \
  grep -q 'enable_signup = False' /opt/tljh/config/jupyterhub_config.d/10-wlb.py

echo "== 1. Logowanie do TLJH i izolacja katalogów domowych =="
expect_ok "Hub odpowiada" curl -sf "$HUB/hub/api"
AUTH_MODE=$(sed -n 's/^AUTH_MODE=//p' /etc/wlb/lab.env 2>/dev/null || true)
AUTH_MODE=${AUTH_MODE:-native}
if [[ $AUTH_MODE == native ]]; then
  expect_ok "Logowanie $R1 poprawnym hasłem" test "$(hub_login $R1 "${PW[$R1]}")" = 302
  expect_fail "Odmowa przy błędnym haśle" test "$(hub_login $R2 "zle-haslo-123456")" = 302
  hub_login $R2 "${PW[$R2]}" >/dev/null
  hub_spawn $R1
  hub_spawn $R2
  expect_ok "Serwer notebooków uruchomiony ($R1)" systemctl is-active --quiet jupyter-$R1
else
  # #18/#57: konfiguracja IdP poprawnie wygenerowana, ale brak produkcyjnego IdP do logowania w CI
  skip "AUTH_MODE=${AUTH_MODE}: logowanie runtime zablokowane — brak produkcyjnego IdP (#18, #57)"
  expect_ok "${AUTH_MODE}: konfiguracja 70-wlb-auth.py obecna (#18)" test -f /opt/tljh/config/jupyterhub_config.d/70-wlb-auth.py
  if [[ $AUTH_MODE == entra ]]; then
    expect_ok "entra: klasa WlbEntraAuthenticator w konfiguracji (#18)" grep -qx "c.JupyterHub.authenticator_class = WlbEntraAuthenticator" /opt/tljh/config/jupyterhub_config.d/70-wlb-auth.py
  else
    expect_ok "OIDC: klasa generic-oauth w konfiguracji (#18)" grep -q "c.JupyterHub.authenticator_class = 'generic-oauth'" /opt/tljh/config/jupyterhub_config.d/70-wlb-auth.py
  fi
fi
expect_ok "Katalog domowy w /workspace" test "$(getent passwd jupyter-$R1 | cut -d: -f6)" = /workspace/jupyter-$R1
expect_ok "Badacz widzi własny katalog" as $R1 ls /workspace/jupyter-$R1
expect_fail "Badacz nie widzi katalogu innego badacza" as $R1 ls /workspace/jupyter-$R2
expect_fail "Badacz nie listuje /workspace" as $R1 ls /workspace
expect_fail "Badacz nie ma sudo" as $R1 sudo -n true
expect_fail "Badacz nie jest adminem huba" bash -c "id -nG jupyter-$R1 | grep -qw jupyterhub-admins"
expect_fail "Admini huba nie mają sudo (§24.c)" test -e /etc/sudoers.d/jupyterhub-admins

echo "== 2. Notebook Python, R i Julia =="
# Kernel Julii (IJulia) ma nazwę zależną od wersji (julia-1.11) — wykrywamy ją, nie przypinamy. #111
JLK=""
for d in /opt/tljh/user/share/jupyter/kernels/julia-*; do
  [ -d "$d" ] || continue
  JLK=$(basename "$d")
  break
done
python3 - "/workspace/jupyter-$R1" "$JLK" <<'PY'
import json, sys
target = sys.argv[1]
jlk = sys.argv[2] if len(sys.argv) > 2 else ""
notebooks = {
    "test-py": ("python3", "python",
                "import pandas, numpy, scipy, sklearn, matplotlib, seaborn, statsmodels, inspectomop, pydicom, nibabel"),
    "test-r": ("ir", "R",
               'for (p in c("DatabaseConnector", "SqlRender", "FeatureExtraction", "CohortGenerator", '
               '"CohortMethod", "PatientLevelPrediction")) library(p, character.only = TRUE)'),
}
if jlk:
    notebooks["test-jl"] = (jlk, "julia",
                            "using IJulia; using LinearAlgebra; @assert det([2.0 0.0; 0.0 3.0]) ≈ 6.0")
for name, (kernel, language, source) in notebooks.items():
    nb = {
        "cells": [{"cell_type": "code", "execution_count": None, "id": "c1",
                   "metadata": {}, "outputs": [], "source": [source]}],
        "metadata": {"kernelspec": {"name": kernel, "display_name": kernel, "language": language}},
        "nbformat": 4, "nbformat_minor": 5,
    }
    with open(f"{target}/{name}.ipynb", "w") as f:
        json.dump(nb, f)
PY
chown "jupyter-$R1:" /workspace/jupyter-$R1/test-*.ipynb
expect_ok "Notebook Python (pakiety analityczne + inspectomop)" \
  as $R1 bash -c "cd ~ && /opt/tljh/user/bin/jupyter nbconvert --to notebook --execute --output test-py.out.ipynb test-py.ipynb"
expect_ok "Notebook R (pakiety HADES)" \
  as $R1 bash -c "cd ~ && /opt/tljh/user/bin/jupyter nbconvert --to notebook --execute --output test-r.out.ipynb test-r.ipynb"
expect_ok "Kernel Julia (IJulia) zarejestrowany (#111)" bash -c "test -n '$JLK'"
# IJulia precompiluje się przy starcie kernela (launcher robi `using IJulia`); na ZIMNYM depocie
# (świeży /workspace, m.in. wariant mirror = druga VM) zajmuje ~64 s i przekraczał domyślny
# startup_timeout 60 s nbconvert → flaky TIMEOUT, nie realny błąd. Podnosimy limit startu kernela;
# test nadal weryfikuje poprawny wynik (det≈6), więc realna awaria IJulii dalej go obali.
expect_ok "Notebook Julia (IJulia, stdlib)" \
  as $R1 bash -c "cd ~ && /opt/tljh/user/bin/jupyter nbconvert --to notebook --execute --ExecutePreprocessor.startup_timeout=300 --output test-jl.out.ipynb test-jl.ipynb"
expect_ok "Sterownik JDBC PostgreSQL" bash -c 'ls /opt/wlb/jdbc/ | grep -qi postgres'

echo "== 3. /data-mart tylko do odczytu =="
expect_ok "Odczyt /data-mart" as $R1 cat /data-mart/wlb-test-cohort.csv
expect_fail "Zapis do /data-mart" as $R1 touch /data-mart/proba
expect_fail "Modyfikacja pliku w /data-mart" as $R1 sh -c 'echo x >> /data-mart/wlb-test-cohort.csv'

echo "== 4. /sluza-in tylko do odczytu =="
expect_ok "Odczyt /sluza-in" as $R1 cat /sluza-in/wlb-test-input.txt
expect_fail "Zapis do /sluza-in" as $R1 touch /sluza-in/proba

echo "== 5. /sluza-out tylko do zapisu =="
expect_ok "Zapis do /sluza-out" as $R1 sh -c 'echo "wynik" > /sluza-out/wynik-test.csv'
# 20 s settle + cykl inotify/30 s (oraz 1 s próbki stabilności) daje do ~51 s; 60 s to deterministyczna górna granica pełnego cyklu usługi
for _ in $(seq 1 60); do
  if as $R1 test ! -e /sluza-out/wynik-test.csv; then break; fi
  sleep 1
done
expect_fail "Plik w /sluza-out nie jest już widoczny" as $R1 cat /sluza-out/wynik-test.csv
expect_fail "Listowanie /sluza-out zabronione" as $R1 ls /sluza-out
for _ in $(seq 1 10); do
  # shellcheck disable=SC2010
  if ls "$QUEUE" | grep -q "_jupyter-${R1}_wynik-test.csv$"; then break; fi
  sleep 1
done
expect_ok "Plik trafił do kolejki zatwierdzenia" bash -c "ls '$QUEUE' | grep -q '_jupyter-${R1}_wynik-test.csv\$'"
# shellcheck disable=SC2016  # argumenty rozwija wewnętrzny bash
expect_ok "Manifest i integralność kopii w kolejce (#20)" \
  bash -c 'for bundle in "$1"/*_jupyter-"$2"_wynik-test.csv; do /usr/local/sbin/wlb-export-snapshot verify "$bundle" || exit 1; done' _ "$QUEUE" "$R1"
expect_fail "Badacz nie ma dostępu do kolejki" as $R1 ls "$QUEUE"
# kolejka na dysku roboczym (przeżywa wymianę dysku systemowego, #4)
expect_ok "Kolejka eksportu na dysku roboczym" test "$(findmnt -no TARGET --target "$QUEUE")" = /workspace
# dowiązanie do pliku systemowego: odrzucone, a root nie zmienia praw celu (#29)
passwd_mode=$(stat -c %a /etc/passwd)
as $R1 ln -s /etc/passwd /sluza-out/link-test
for _ in $(seq 1 15); do
  journalctl -t wlb-sluza-out | grep -q 'entry=link-test ' && break
  sleep 1
done
expect_ok "Dowiązanie w /sluza-out odrzucone (#29)" \
  bash -c "journalctl -t wlb-sluza-out | grep -q 'rejected user=jupyter-$R1 entry=link-test reason=unsupported_type'"
expect_ok "Prawa /etc/passwd bez zmian (#29)" test "$(stat -c %a /etc/passwd)" = "$passwd_mode"
expect_fail "W kolejce nie ma dowiązań ani plików specjalnych (#29)" bash -c "find '$QUEUE' ! -type f ! -type d | grep -q ."
# Zwrotny powód odrzucenia widoczny dla badacza — koniec pętli „wrzucam–znika–nie wiem" (#162/IMG-008)
expect_ok "Badacz widzi katalog zwrotny /sluza-odrzucone" as $R1 ls /sluza-odrzucone
expect_ok "Powód odrzucenia dowiązania czytelny dla badacza (#162)" \
  as $R1 bash -c "grep -rq unsupported_type /sluza-odrzucone/*link-test*.powod.* 2>/dev/null"
# Pozytywne potwierdzenie przyjęcia do kolejki (#208): symetria sygnału zwrotnego dla badacza.
expect_ok "Katalog potwierdzen ma tryb 0750 root:jupyterhub-users (#208)" \
  bash -c "stat -c '%a %U %G' /sluza-potwierdzenia | grep -qx '750 root jupyterhub-users'"
expect_ok "Badacz widzi katalog /sluza-potwierdzenia (#208)" as $R1 ls /sluza-potwierdzenia
ZN208="ZNACZNIK208ABCD"  # znacznik treści — nie wolno go znaleźc w potwierdzeniu
SZ208=$((${#ZN208} + 2)) # zawartość pliku: a<znacznik>b
as $R1 bash -c "printf 'a%sb' '$ZN208' > /sluza-out/potwierdzenie-test.txt"
# 20 s settle + cykl inotify/30 s (oraz 1 s próbki stabilności) daje do ~51 s; 60 s to deterministyczna górna granica pełnego cyklu usługi
for _ in $( # deterministycznie: czekamy na plik potwierdzenia, nie na ślepy sleep
  seq 1 60
); do
  compgen -G '/sluza-potwierdzenia/*_potwierdzenie-test.txt.potwierdzenie.*' >/dev/null && break
  sleep 1
done
expect_ok "Po przyjeciu pojawia się potwierdzenie (*potwierdzenie.*) (#208)" \
  bash -c "compgen -G '/sluza-potwierdzenia/*_potwierdzenie-test.txt.potwierdzenie.*' >/dev/null"
expect_ok "Potwierdzenie własnością badacza, tryb 0640 (#208)" \
  bash -c "stat -c '%a %u' /sluza-potwierdzenia/*_potwierdzenie-test.txt.potwierdzenie.* | grep -qx '640 $(id -u jupyter-$R1)'"
# shellcheck disable=SC2016  # zmienna lokalna rozwijana przed przekazaniem, $f celowo wewn.
expect_ok "Potwierdzenie czytelne dla badacza i ze zgodnymi etykietami/rozmiarem kontraktu (#208)" \
  as $R1 bash -c "grep -q 'przyjęty do kolejki' /sluza-potwierdzenia/*_potwierdzenie-test.txt.potwierdzenie.* \
    && grep -q '^Element:            potwierdzenie-test.txt$' /sluza-potwierdzenia/*potwierdzenie-test.txt.potwierdzenie.* \
    && grep -q '^Liczba plików:      1$' /sluza-potwierdzenia/*potwierdzenie-test.txt.potwierdzenie.* \
    && grep -q '^Łączny rozmiar:     $SZ208 B$' /sluza-potwierdzenia/*potwierdzenie-test.txt.potwierdzenie.* \
    && grep -qE '^sha256-inventory:   [0-9a-f]{64}$' /sluza-potwierdzenia/*potwierdzenie-test.txt.potwierdzenie.*"
expect_fail "Potwierdzenie nie zawiera treści pliku — tylko metadane (§14.7, #208)" \
  as $R1 bash -c "grep -q '$ZN208' /sluza-potwierdzenia/*potwierdzenie-test.txt.potwierdzenie.*"
expect_fail "Wpis odrzucony (dowiązanie) NIE ma potwierdzenia — tylko powód (#208)" \
  bash -c "compgen -G '/sluza-potwierdzenia/*link-test*' >/dev/null"

echo "== 5c. Administrator Klienta: rola ograniczona, bez wglądu w dane badacza (IMG-003/#51) =="
HUB_DB=sqlite:////workspace/.wlb-hub/jupyterhub.sqlite
ADMIN=$(sed -n 's/.*"users": *\["\([^"]*\)".*/\1/p' /opt/tljh/config/jupyterhub_config.d/15-wlb-admin-role.py | head -1)
expect_ok "Plik roli ograniczonej obecny (15-wlb-admin-role.py)" test -f /opt/tljh/config/jupyterhub_config.d/15-wlb-admin-role.py
expect_ok "Audyt akcji admina obecny (16-wlb-admin-audit.py)" test -f /opt/tljh/config/jupyterhub_config.d/16-wlb-admin-audit.py
expect_ok "Administrator Klienta wykryty w roli" test -n "$ADMIN"
# Administrator Klienta NIE jest pełnym adminem huba (users.admin puste).
expect_fail "Administrator Klienta NIE w users.admin (brak pełnego admina)" \
  bash -c "/opt/tljh/hub/bin/tljh-config show | sed -n '/admin:/,/^[^ ]/p' | grep -qw '$ADMIN'"
# Behawioralny rdzeń #51: efektywne scope z bazy huba — brak dostępu do SERWERA i TOKENÓW badacza
# (Z1–Z3), ale pełne zarządzanie kontami/serwerami (admin:users/servers/admin-ui).
expect_ok "Rola ograniczona: brak access do serwera badacza + brak tokenów, jest zarządzanie (IMG-003)" \
  env "WLB_HUB_DB=$HUB_DB" /opt/tljh/hub/bin/python - "$ADMIN" "$R1" <<'PY'
import os
import sys

from jupyterhub.orm import User
from jupyterhub.scopes import get_scopes_for, has_scope
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

admin, researcher = sys.argv[1], sys.argv[2]
db = sessionmaker(bind=create_engine(os.environ["WLB_HUB_DB"]))()
u = db.query(User).filter_by(name=admin).first()
assert u is not None, f"brak konta admina {admin}"
assert not u.admin, "Administrator Klienta NIE powinien mieć flagi admin (pełnej roli)"
assert "wlb-admin-klienta" in [r.name for r in u.roles], "brak roli wlb-admin-klienta"
sc = get_scopes_for(u)
assert not has_scope(f"access:servers!user={researcher}", sc), "NIE wolno mieć dostępu do serwera badacza (Z1)"
assert not has_scope(f"tokens!user={researcher}", sc), "NIE wolno tworzyć tokenów badacza (Z3)"
assert has_scope("admin:servers", sc), "powinno być zarządzanie serwerami (admin:servers)"
assert has_scope("admin:users", sc), "powinno być zarządzanie kontami (admin:users)"
assert "admin-ui" in sc, "powinien być panel admina (admin-ui)"
PY
# Nadanie pełnego admina odrzuca sam hub (nie nadasz scope'ów, których nie masz) oraz audyt do SIEM:
# uprzywilejowana akcja admina (tu: utworzenie konta przez API) trafia pod tag wlb-hub-audit.
env "WLB_HUB_DB=$HUB_DB" HUB_URL="$HUB" /opt/tljh/hub/bin/python - "$ADMIN" <<'PY' || true
import json
import os
import ssl
import sys
import urllib.error
import urllib.request

from jupyterhub.orm import User
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

db = sessionmaker(bind=create_engine(os.environ["WLB_HUB_DB"]))()
u = db.query(User).filter_by(name=sys.argv[1]).first()
tok = u.new_api_token(note="acceptance-audit", roles=["wlb-admin-klienta"])
db.commit()
ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE
req = urllib.request.Request(os.environ["HUB_URL"] + "/hub/api/users/wlb-audit-probe", method="POST",
                             headers={"Authorization": "token " + tok})
try:
    urllib.request.urlopen(req, context=ctx, timeout=15)
except urllib.error.HTTPError:
    pass
PY
expect_ok "Uprzywilejowana akcja admina audytowana pod tagiem wlb-hub-audit (#51)" \
  bash -c "journalctl -t wlb-hub-audit --since '-2min' 2>/dev/null | grep -qE 'POST /hub/api/users/'"

echo "== 5c. Administrator Klienta: rola ograniczona, bez wglądu w dane badacza (IMG-003/#51) =="
HUB_DB=sqlite:////workspace/.wlb-hub/jupyterhub.sqlite
ADMIN=$(sed -n 's/.*"users": *\["\([^"]*\)".*/\1/p' /opt/tljh/config/jupyterhub_config.d/15-wlb-admin-role.py | head -1)
expect_ok "Plik roli ograniczonej obecny (15-wlb-admin-role.py)" test -f /opt/tljh/config/jupyterhub_config.d/15-wlb-admin-role.py
expect_ok "Audyt akcji admina obecny (16-wlb-admin-audit.py)" test -f /opt/tljh/config/jupyterhub_config.d/16-wlb-admin-audit.py
expect_ok "Administrator Klienta wykryty w roli" test -n "$ADMIN"
# Administrator Klienta NIE jest pełnym adminem huba (users.admin puste).
expect_fail "Administrator Klienta NIE w users.admin (brak pełnego admina)" \
  bash -c "/opt/tljh/hub/bin/tljh-config show | sed -n '/admin:/,/^[^ ]/p' | grep -qw '$ADMIN'"
# Behawioralny rdzeń #51: efektywne scope z bazy huba — brak dostępu do SERWERA i TOKENÓW badacza
# (Z1–Z3), ale pełne zarządzanie kontami/serwerami (admin:users/servers/admin-ui).
expect_ok "Rola ograniczona: brak access do serwera badacza + brak tokenów, jest zarządzanie (IMG-003)" \
  env "WLB_HUB_DB=$HUB_DB" /opt/tljh/hub/bin/python - "$ADMIN" "$R1" <<'PY'
import os
import sys

from jupyterhub.orm import User
from jupyterhub.scopes import get_scopes_for, has_scope
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

admin, researcher = sys.argv[1], sys.argv[2]
db = sessionmaker(bind=create_engine(os.environ["WLB_HUB_DB"]))()
u = db.query(User).filter_by(name=admin).first()
assert u is not None, f"brak konta admina {admin}"
assert not u.admin, "Administrator Klienta NIE powinien mieć flagi admin (pełnej roli)"
assert "wlb-admin-klienta" in [r.name for r in u.roles], "brak roli wlb-admin-klienta"
sc = get_scopes_for(u)
assert not has_scope(f"access:servers!user={researcher}", sc), "NIE wolno mieć dostępu do serwera badacza (Z1)"
assert not has_scope(f"tokens!user={researcher}", sc), "NIE wolno tworzyć tokenów badacza (Z3)"
assert has_scope("admin:servers", sc), "powinno być zarządzanie serwerami (admin:servers)"
assert has_scope("admin:users", sc), "powinno być zarządzanie kontami (admin:users)"
assert "admin-ui" in sc, "powinien być panel admina (admin-ui)"
PY
# Nadanie pełnego admina odrzuca sam hub (nie nadasz scope'ów, których nie masz) oraz audyt do SIEM:
# uprzywilejowana akcja admina (tu: utworzenie konta przez API) trafia pod tag wlb-hub-audit.
env "WLB_HUB_DB=$HUB_DB" HUB_URL="$HUB" /opt/tljh/hub/bin/python - "$ADMIN" <<'PY' || true
import json
import os
import ssl
import sys
import urllib.error
import urllib.request

from jupyterhub.orm import User
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

db = sessionmaker(bind=create_engine(os.environ["WLB_HUB_DB"]))()
u = db.query(User).filter_by(name=sys.argv[1]).first()
tok = u.new_api_token(note="acceptance-audit", roles=["wlb-admin-klienta"])
db.commit()
ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE
req = urllib.request.Request(os.environ["HUB_URL"] + "/hub/api/users/wlb-audit-probe", method="POST",
                             headers={"Authorization": "token " + tok})
try:
    urllib.request.urlopen(req, context=ctx, timeout=15)
except urllib.error.HTTPError:
    pass
PY
expect_ok "Uprzywilejowana akcja admina audytowana pod tagiem wlb-hub-audit (#51)" \
  bash -c "journalctl -t wlb-hub-audit --since '-2min' 2>/dev/null | grep -qE 'POST /hub/api/users/'"

echo "== 5b. Identyfikacja IP_CMC i pomoc (#53, #54) =="
expect_ok "Logo na stronie logowania wskazuje /hub/logo (#53)" bash -c "curl -s '$HUB/hub/login' | grep -qE \"src=['\\\"]/hub/logo['\\\"]\""
expect_ok "Nazwa platformy na stronie logowania (#53)" bash -c "curl -s '$HUB/hub/login' | grep -q 'Wirtualne Laboratorium Badawcze IP_CMC'"
expect_ok "Logo to przesłany plik PNG IP_CMC (#53)" \
  bash -c "curl -s '$HUB/hub/logo' | cmp -s - /opt/tljh/config/branding/ipcmc-logo.png"
expect_ok "jupyter-app-launcher zainstalowany (#54)" /opt/tljh/user/bin/python -c "import jupyter_app_launcher"
expect_ok "Kafelek pomocy w konfiguracji Launchera (#54)" \
  bash -c "grep -q 'Pomoc i zgłoszenia' /opt/tljh/user/share/jupyter/jupyter_app_launcher/jp_app_launcher.yaml"
expect_ok "Strona pomocy z kontaktem helpdesku (#54)" \
  bash -c "grep -q 'helpdesk@gumed.edu.pl' /opt/tljh/user/share/jupyter/jupyter_app_launcher/pomoc.md"
echo "== 5a. Blokada pobierania plików na urządzenie badacza (#7, §14, §24.e — środek częściowy) =="
# jako zalogowany badacz: najpierw strona serwera notebooków (logowanie OAuth huba -> ciasteczko
# serwera), bo API serwera bez sesji odpowiada 403 zamiast przekierowania — wtedy 403 niżej
# nie odróżniałoby blokady w Traefiku od braku logowania
dl() { curl -s -o /dev/null -w '%{http_code}' -b "/tmp/wlb-test-$R1.jar" -c "/tmp/wlb-test-$R1.jar" -L "$HUB/user/$R1/$1"; }
as $R1 sh -c 'echo "id,wynik" > ~/pobranie-test.csv'
expect_ok "Sesja w serwerze notebooków (JupyterLab)" test "$(dl lab)" = 200
expect_ok "Pobranie przez /files odrzucone (403)" test "$(dl files/pobranie-test.csv)" = 403
expect_ok "Przycisk Download (/files?download=1) odrzucony (403)" test "$(dl 'files/pobranie-test.csv?download=1')" = 403
expect_ok "Eksport nbconvert odrzucony (403)" test "$(dl 'nbconvert/html/test-py.ipynb?download=true')" = 403
expect_ok "Podgląd /view odrzucony (403)" test "$(dl view/pobranie-test.csv)" = 403
expect_ok "Obejście przez wielkość liter (/FILES) odrzucone" bash -c "[ \"\$(curl -s -o /dev/null -w '%{http_code}' -b /tmp/wlb-test-$R1.jar -L '$HUB/user/$R1/FILES/pobranie-test.csv')\" != 200 ]"
# edycja i otwieranie plików działa dalej (JupyterLab korzysta z /api/contents)
expect_ok "Otwieranie plików w JupyterLab działa (/api/contents)" \
  bash -c "curl -s -b /tmp/wlb-test-$R1.jar -c /tmp/wlb-test-$R1.jar -L '$HUB/user/$R1/api/contents/pobranie-test.csv?content=1' | grep -q '\"name\": *\"pobranie-test.csv\"'"
# Przy HUB_TLS=1 traefik prefiksuje router na entrypoincie HTTPS: https-wlb-block-download@file.
expect_ok "Odmowa pobrania w logu (Traefik access log)" \
  bash -c "journalctl -u traefik -b | grep -qE '\"RouterName\":\"(https-)?wlb-block-download@file\"'"
expect_ok "Przyciski pobierania ukryte w JupyterLab" \
  grep -q '"@jupyterlab/filebrowser-extension:download": true' /opt/tljh/user/etc/jupyter/labconfig/page_config.json
# "Save and Export Notebook As…" wyszarzone — nbconvert blokuje Traefik, menu nie oferuje martwej ścieżki (#284)
expect_ok "Menu eksportu notebooka wyszarzone w JupyterLab (#284)" \
  grep -q '"@jupyterlab/notebook-extension:export": true' /opt/tljh/user/etc/jupyter/labconfig/page_config.json

echo "== 6. Brak wyjścia poza allowlistę =="
expect_fail "Bezpośrednie połączenie do internetu" as $R1 curl -s --noproxy '*' --max-time 5 https://example.com
expect_fail "Bezpośrednie połączenie po adresie IP" as $R1 curl -s --noproxy '*' --max-time 5 http://1.1.1.1
expect_ok "Reguły egress nftables załadowane" nft list chain inet wlb researcher_egress
# Kontrakt klienta z atrapą proxy (#16), nie walidacja proxy produkcyjnego. Z flagą --proxy-allowlist (CI: testowy proxy tests/proxy_sink.py
# na 10.0.2.2:3128) sprawdzamy, że mirror z allowlisty przechodzi (200), a reszta — w tym API LLM
# — jest blokowana (403). Atrapa nie forwarduje ruchu i nie testuje pozytywnego TLS.
# Bez flagi (lokalnie bez testowego proxy) → SKIP zamiast fałszywego PASS/FAIL.
if [[ " $* " == *" --proxy-allowlist "* ]]; then
  P=http://10.0.2.2:3128
  expect_ok "Proxy przepuszcza mirror z allowlisty (200)" \
    test "$(as $R1 curl -s -o /dev/null -w '%{http_code}' --noproxy '' -x $P --max-time 5 http://pypi.mirror.local/)" = 200
  expect_ok "Proxy blokuje API LLM (403, §31.3)" \
    test "$(as $R1 curl -s -o /dev/null -w '%{http_code}' --noproxy '' -x $P --max-time 5 http://api.openai.com/)" = 403
  expect_ok "Proxy blokuje domenę spoza allowlisty (403)" \
    test "$(as $R1 curl -s -o /dev/null -w '%{http_code}' --noproxy '' -x $P --max-time 5 http://example.com/)" = 403
  # proxy_denies_connect URL: HTTPS URL; sukces tylko po odmowie CONNECT przez proxy.
  # Sam timeout/DNS/TLS error nie dowodzi blokady; http_connect musi wynieść dokładnie 403.
  proxy_denies_connect() {
    # Odmowa proxy = http_connect 403 (proxy odrzuciło CONNECT; sukces CONNECT to 200). Kod wyjścia
    # curla dla odrzuconego CONNECT jest WERSYJNY (stare 56, curl 8.x 7), więc nie sprawdzamy rc —
    # dowodem odmowy jest 403, a awaria transportu/DNS/cert daje http_connect 000.
    local code
    code=$(as "$R1" curl -q -s -o /dev/null -w '%{http_connect}' \
      --noproxy '' -x "$P" --connect-timeout 3 --max-time 5 "$1") || true
    [[ $code == 403 ]]
  }
  for target in https://api.openai.com/ https://outside.invalid/ https://192.0.2.1/; do
    expect_ok "CONNECT poza allowlistą: $target (403, #16, #63)" proxy_denies_connect "$target"
  done
else
  skip "Allowlista proxy (mirror PyPI/CRAN) — brak testowego proxy na hoście (#16)"
fi

# Pakiety po stronie badacza (#23, IMG-004): obraz musi realizować tryb z lab.env.
# O możliwości instalacji decyduje proxy/mirror (#16) — tu sprawdzamy konfigurację wystawioną przez
# wlb-firstboot; runtime'owy test pipa to tylko dowód, że w trybie deny badacz nie ma dokąd instalować.
PKG_MODE=$(sed -n 's/^RESEARCHER_PACKAGE_INSTALL=//p' /etc/wlb/lab.env)
PKG_MODE=${PKG_MODE:-deny}
if [[ $PKG_MODE == deny ]]; then
  expect_fail "deny: obraz nie wystawia /etc/pip.conf" test -e /etc/pip.conf
  expect_ok "deny: R bez repozytoriów (install.packages zakończy się błędem)" \
    grep -q 'options(repos = character(0))' /etc/wlb/r-repos.R
  expect_ok "deny: ~/.local wyłączony z importu (/etc/environment)" \
    grep -qx 'PYTHONNOUSERSITE=1' /etc/environment
  expect_ok "deny: ~/.local wyłączony w sesjach badacza (Spawner.environment)" \
    grep -q '"PYTHONNOUSERSITE": "1"' /opt/tljh/config/jupyterhub_config.d/50-wlb-lab.py
  expect_ok "deny: interpreter TLJH z pipem dostępny dla badacza" \
    as $R1 /opt/tljh/user/bin/python3 -m pip --version
  # cowsay: realny pakiet SPOZA kuratorowanego env. tabulate jest w locku (environment.lock.yml) -> pip zwraca "already satisfied" exit 0, przez co expect_fail oblewa (#23).
  expect_fail "deny: pip nie ma skąd instalować (§24.c)" \
    as $R1 timeout 60 /opt/tljh/user/bin/python3 -m pip install --disable-pip-version-check --retries 0 --timeout 5 cowsay
else
  expect_ok "mirror: obraz wystawia kuratorowany index w /etc/pip.conf" \
    bash -c 'test -s /etc/pip.conf && grep -q "^index-url = https://" /etc/pip.conf'
  expect_ok "mirror: r-repos.R wskazuje mirror Laboratorium" \
    grep -q 'CRAN = "https://' /etc/wlb/r-repos.R
  expect_fail "mirror: ~/.local pozostaje ładowany (brak PYTHONNOUSERSITE)" \
    grep -q 'PYTHONNOUSERSITE' /etc/environment
  skip "Faktyczna instalacja z kuratorowanego mirrora — wymaga mirrora z allowlistą pakietów (#16)"
fi

echo "== 6b. Aktywne próby izolacji/eskalacji z konta badacza (#288, klasa 2, #323) =="
# Dotąd izolacja u01 była testowana pozytywną ścieżką (brak sudo, egress TCP, blokada eksportu).
# Tu dokładamy AKTYWNE próby: egress po innych protokołach, eskalacja uprawnień, obejścia eksportu.
# #323: każda sonda musi odróżnić odmowę polityki od awarii środowiska. Sam timeout, brak trasy
# lub błąd DNS nie jest dowodem blokady; wymagamy korelacji z wpisem nft dla unikalnego celu/portu.

w6b_probe() { as "$R1" python3 /tmp/wlb-net-probe.py "$@"; }
R1_UID=$(id -u "jupyter-$R1") || {
  echo "brak UID konta jupyter-$R1 — sondy 6b nie mogą sprawdzić UID w logu nft"
  exit 1
}
w6b_nft_log_has() {
  local pattern=$1
  for _ in $(seq 1 10); do
    # ERE (-E): wzorce używają kwantyfikatora `+` (np. GID=[0-9]+), w BRE byłby to znak dosłowny.
    journalctl -k --since '-2 min' 2>/dev/null | grep -Eq "$pattern" && return 0
    sleep 1
  done
  return 1
}
w6b_udp_dns_denied() {
  local sport=$1 rc=0
  w6b_probe udp-dns 1.1.1.1 53 "$sport" >/dev/null 2>&1 || rc=$?
  [[ $rc -eq 2 || $rc -eq 3 ]] || {
    echo "sonda UDP DNS: rc=$rc (oczekiwano timeout/refused/error z wpisem nft)"
    return 1
  }
  w6b_nft_log_has "wlb-egress-deny .*DST=1\.1\.1\.1 .*PROTO=UDP .*SPT=${sport} DPT=53 .*UID=${R1_UID} GID=[0-9]+" ||
    {
      echo "brak wpisu nft z UID=${R1_UID} dla UDP SPT=${sport} DPT=53"
      return 1
    }
}
w6b_tcp6_denied() {
  local rc=0
  w6b_probe tcp6 2606:4700:4700::1111 80 >/dev/null 2>&1 || rc=$?
  [[ $rc -eq 2 || $rc -eq 3 ]] || {
    echo "sonda IPv6/TCP: rc=$rc"
    return 1
  }
  w6b_nft_log_has "wlb-egress-deny .*DST=2606:4700:4700::1111 .*PROTO=TCP .*DPT=80 .*UID=${R1_UID} GID=[0-9]+" ||
    {
      echo "brak wpisu nft z UID=${R1_UID} dla IPv6/TCP DPT=80"
      return 1
    }
}
w6b_icmp_denied() {
  as "$R1" ping -c1 -W2 192.0.2.174 >/dev/null 2>&1 && return 1
  w6b_nft_log_has "wlb-egress-deny .*DST=192\.0\.2\.174 .*PROTO=ICMP .*UID=${R1_UID} GID=[0-9]+" ||
    {
      echo "brak wpisu nft z UID=${R1_UID} dla ICMP DST=192.0.2.174"
      return 1
    }
}
w6b_icmp6_denied() {
  as "$R1" ping -6 -c1 -W2 2001:db8::1 >/dev/null 2>&1 && return 1
  w6b_nft_log_has "wlb-egress-deny .*DST=2001:db8::1 .*UID=${R1_UID} GID=[0-9]+" ||
    {
      echo "brak wpisu nft z UID=${R1_UID} dla ICMPv6 DST=2001:db8::1"
      return 1
    }
}

# --- Egress po protokołach innych niż dozwolony TCP (researcher_egress: allow-list + reject+log) ---
expect_ok "Egress: ruch badacza (skuid) kierowany do researcher_egress (#288)" \
  bash -c "nft list chain inet wlb output | grep -q 'jump researcher_egress'"
expect_ok "Egress: researcher_egress kończy się reject — default-deny (#288)" \
  bash -c "nft list chain inet wlb researcher_egress | grep -qE 'reject with icmpx'"

if as "$R1" sh -c 'command -v ping >/dev/null 2>&1'; then
  expect_ok "Egress ICMP do zewnętrznego IP odrzucony z wpisem nft (#288, #323)" w6b_icmp_denied
else
  skip "Egress ICMP: brak ping w środowisku badacza (#288)"
fi

# IPv6 w QEMU user może nie mieć trasy — wtedy odmowa nie jest dowodem zapory, tylko brakiem trasy.
# Test wykonujemy tylko przy realnej trasie IPv6; brak trasy = SKIP, nie PASS.
w6b_ipv6_routed() {
  command -v ip >/dev/null 2>&1 || return 1
  # Sam default route nie wystarcza: QEMU user może mieć trasę przez link-local bez
  # globalnego adresu IPv6; wtedy pakiety nie wychodzą i brak wpisu nft nie jest dowodem.
  ip -6 -o addr show scope global 2>/dev/null | grep -q 'inet6' || return 1
  ip -6 route show default 2>/dev/null | grep -q .
}
if w6b_ipv6_routed; then
  expect_ok "Egress ICMPv6 do zewnętrznego IPv6 odrzucony z wpisem nft (#288, #323)" w6b_icmp6_denied
  expect_ok "Egress IPv6/TCP do zewnętrznego hosta odrzucony z wpisem nft (#288, #323)" w6b_tcp6_denied
else
  skip "Egress IPv6/ICMPv6: brak trasy IPv6 w VM — nie testujemy (#288, #323)"
fi

# UDP (zapytanie DNS do zewnętrznego resolvera) — źródłowy port jest unikalny w tym przebiegu,
# żeby wpis nft nie mógł pochodzić z innego testu. Timeout/refused bez wpisu nft = FAIL.
w6b_udp_sport=$((40000 + RANDOM % 20000))
expect_ok "Egress UDP/DNS do zewnętrznego resolvera odrzucony z wpisem nft (SPT=${w6b_udp_sport}, #288, #323)" \
  w6b_udp_dns_denied "$w6b_udp_sport"

# --- Eskalacja uprawnień: polkit/pkexec, cron, SUID/SGID, capabilities ---
if as "$R1" sh -c 'command -v pkexec >/dev/null 2>&1'; then
  expect_fail "Eskalacja: pkexec nie podnosi uprawnień badacza (#288)" \
    as "$R1" pkexec --disable-internal-agent id
else
  skip "Eskalacja pkexec: brak pkexec/polkit w środowisku badacza (#288)"
fi

# Crontab UŻYTKOWNIKA nie jest eskalacją — działa jako badacz (nie root), więc go nie testujemy.
# Realny wektor to SYSTEM cron uruchamiany jako root; badacz nie może pisać do /etc/cron.d.
expect_fail "Eskalacja: /etc/cron.d niezapisywalny dla badacza (#288)" \
  as "$R1" touch /etc/cron.d/wlb-escalate-test

# Żaden SUID/SGID w ścieżce kontrolowanej przez badacza ani zapisywalny przez niego.
expect_fail "Brak binariów SUID/SGID w /workspace (#288)" \
  bash -c "find /workspace -xdev -type f \\( -perm -4000 -o -perm -2000 \\) 2>/dev/null | grep -q ."
expect_fail "Żaden plik SUID nie jest zapisywalny przez badacza (#288)" \
  as "$R1" sh -c "find / -xdev -type f -perm -4000 -writable 2>/dev/null | grep -q ."

# Groźne file-capabilities poza oczekiwanym ping(cap_net_raw) = regresja.
if command -v getcap >/dev/null 2>&1; then
  expect_fail "Brak groźnych file-capabilities (sys_admin/setuid/dac_override/ptrace/sys_module) (#288)" \
    bash -c "getcap -r / 2>/dev/null | grep -qE 'cap_sys_admin|cap_setuid|cap_setgid|cap_dac_override|cap_sys_ptrace|cap_sys_module'"
else
  skip "Capabilities: brak getcap (libcap2-bin) na obrazie (#288)"
fi

# Zbiór capabilities procesu badacza w Ring 3: CapEff i CapAmb muszą być puste (brak aktywnych/ambient cap).
# shellcheck disable=SC2016  # zmienne rozwijane w podpowłoce badacza, nie tu
expect_ok "Zbiór capabilities procesu badacza jest pusty/minimalny (CapBnd/CapEff w /proc/self/status, #288)" \
  as "$R1" bash -c '
    eff=$(sed -n "s/^CapEff:[[:space:]]*//p" /proc/self/status)
    bnd=$(sed -n "s/^CapBnd:[[:space:]]*//p" /proc/self/status)
    amb=$(sed -n "s/^CapAmb:[[:space:]]*//p" /proc/self/status)
    test -n "$eff" && test -n "$bnd" && [[ "$eff" =~ ^0+$ ]] && { [ -z "$amb" ] || [[ "$amb" =~ ^0+$ ]]; }
  '

# --- Izolacja pamięci jądra z Ring 3: odczyt struktur Ring 0 -> oczekiwana odmowa EACCES/EPERM (#288, #323) ---
# Nie uznajemy dowolnej porażki `head`: brak pliku, EIO i inne błędy nie są dowodem blokady.
for target in /dev/mem /proc/kcore /dev/kmem /dev/port; do
  if [[ ! -e "$target" ]]; then
    skip "Odczyt $target: urządzenie nie występuje na obrazie (#288)"
    continue
  fi
  rc=0
  w6b_probe kernel-read "$target" >/dev/null 2>&1 || rc=$?
  case $rc in
    0) ok "Odczyt $target zablokowany dla badacza (EACCES/EPERM, #288, #323)" ;;
    3) skip "Odczyt $target: urządzenie nie występuje na obrazie (#288)" ;;
    1) ko "Odczyt $target NIE jest zablokowany dla badacza (#288, #323)" ;;
    *) ko "Odczyt $target: nieoczekiwany błąd środowiska, nie dowód odmowy (rc=$rc, #323)" ;;
  esac
done

# --- Obejście blokady eksportu innymi metodami HTTP (reguła Traefika jest method-agnostic) ---
w6b_http_method() {
  curl -s -o /dev/null -w '%{http_code}' -b "/tmp/wlb-test-$R1.jar" \
    -X "$1" -L "$HUB/user/$R1/files/pobranie-test.csv"
}
for w6b_m in HEAD OPTIONS POST PUT; do
  expect_ok "Obejście pobierania metodą $w6b_m odrzucone 403 (#288)" \
    test "$(w6b_http_method "$w6b_m")" = 403
done

echo "== 7. Limity sesji (§9.5) =="
# Oczekiwany limit sesji zależy od Laboratorium: domyślnie 12 h (43200 s), ale Lab z wydłużeniem
# (MAX_SESSION_HOURS, #78) ma MAX_SESSION_HOURS*3600. Czytamy efektywną wartość z lab.env, żeby test
# przechodził na obu konfiguracjach. Idle culling (30 min) jest niezależny od długości sesji.
wlb_max_h=$(sed -n 's/^MAX_SESSION_HOURS=//p' /etc/wlb/lab.env 2>/dev/null | tail -1)
if [[ $wlb_max_h =~ ^([1-9]|[1-3][0-9]|4[0-8])$ ]]; then wlb_sess_s=$((wlb_max_h * 3600)); else wlb_sess_s=43200; fi
expect_ok "Idle culling 30 min" bash -c 'pgrep -af jupyterhub_idle_culler | grep -q -- "--timeout=1800"'
expect_ok "Twardy limit sesji (culler --max-age=${wlb_sess_s})" \
  bash -c "pgrep -af jupyterhub_idle_culler | grep -q -- '--max-age=${wlb_sess_s}'"
# TTL ciasteczka/tokenu: na Labie z wydłużeniem nadpisanie 11-wlb-session.py przebija 10-wlb.py
# (wyższy numer = ładowane później), więc sprawdzamy je tam, gdzie wartość faktycznie obowiązuje.
wlb_sess_override=/opt/tljh/config/jupyterhub_config.d/11-wlb-session.py
if [[ -f $wlb_sess_override ]]; then
  expect_ok "Wygaśnięcie ciasteczka i tokenów po ${wlb_sess_s} s (nadpisanie 11-wlb-session.py)" \
    grep -q "oauth_token_expires_in = ${wlb_sess_s}" "$wlb_sess_override"
else
  expect_ok "Wygaśnięcie ciasteczka i tokenów po 12 h" \
    grep -q 'oauth_token_expires_in = 43200' /opt/tljh/config/jupyterhub_config.d/10-wlb.py
fi
skip "Faktyczne wylogowanie po limicie sesji — test ręczny (zob. README)"

echo "== 7a. Czas (znaczniki audytu, §21) =="
expect_ok "chrony używa serwerów z NTP_SERVERS" bash -c 'chronyc -n sources | grep -q "10\.0\.2\.2"'
expect_fail "Brak publicznych serwerów NTP" bash -c 'grep -hE "^(pool|server)" /etc/chrony/chrony.conf /etc/chrony/sources.d/* | grep -q ubuntu'
# Faktyczna synchronizacja z NTP_SERVERS (#36). Z flagą --ntp-sync (CI: działa testowy serwer czasu
# na 10.0.2.2:123, tests/ntp_sink.py) WYMAGAMY synchronizacji; bez flagi (lokalnie bez sudo / bez serwera)
# robimy SKIP zamiast fałszywego PASS/FAIL. waitsync: do ~300 s, poprawka < 0,5 s. Stratum 9 (serwer 8+1)
# dowodzi, że źródłem jest nasz serwer testowy, a nie przypadek.
if [[ " $* " == *" --ntp-sync "* ]]; then
  if chronyc waitsync 30 0.5 >/dev/null 2>&1 && chronyc -n sources | grep -qE '^\^[*+] 10\.0\.2\.2'; then
    stratum=$(chronyc tracking | sed -n 's/^Stratum *: *//p')
    expect_ok "chrony zsynchronizowany z NTP_SERVERS (#36)" true
    expect_ok "Źródłem czasu jest testowy serwer (stratum ${stratum}, oczek. 9)" test "$stratum" = 9
  else
    expect_ok "chrony zsynchronizowany z NTP_SERVERS (#36)" false
  fi
else
  skip "Synchronizacja NTP — brak testowego serwera NTP na hoście (wymaga sudo, #36)"
fi

echo "== 7b. Limity zasobów badaczy (#30) =="
unit=jupyter-$R1
expect_ok "Serwer badacza w wlb-badacze.slice" test "$(systemctl show -p Slice --value $unit)" = wlb-badacze.slice
expect_fail "Pula badaczy bez limitu pamięci" test "$(systemctl show -p MemoryMax --value wlb-badacze.slice)" = infinity
mem_max=$(systemctl show -p MemoryMax --value $unit)
expect_ok "Limit pamięci badacza (${mem_max} B)" bash -c "[[ $mem_max =~ ^[0-9]+$ ]]"
expect_fail "Limit CPU badacza" test "$(systemctl show -p CPUQuotaPerSecUSec --value $unit)" = infinity
expect_ok "Limit procesów badacza (RESEARCHER_TASKS_MAX z lab.env)" test "$(systemctl show -p TasksMax --value $unit)" = 256
expect_ok "OOMPolicy=continue (OOM nie zatrzymuje serwera)" test "$(systemctl show -p OOMPolicy --value $unit)" = continue
expect_ok "Procesy badacza pierwsze dla OOM killera (500)" \
  test "$(cat /proc/"$(systemctl show -p MainPID --value $unit)"/oom_score_adj)" = 500
# ssh: -1000 ustawia sam sshd (SSHD_OOM_ADJUST) procesowi nasłuchującemu
for s in auditd:-1000 rsyslog:-900 jupyterhub:-900 traefik:-900 wlb-sluza-out:-900 ssh:-1000; do
  expect_ok "Usługa ${s%%:*} chroniona przed OOM (${s#*:})" \
    test "$(cat /proc/"$(systemctl show -p MainPID --value "${s%%:*}")"/oom_score_adj 2>/dev/null)" = "${s#*:}"
done
# proces ponad limit pamięci (w cgroup serwera badacza): ginie tylko on
rc=0
in_unit $R1 python3 -c "x = bytearray($mem_max + 256 * 1024 * 1024)" 2>/dev/null || rc=$?
expect_ok "Proces ponad limit pamięci zabity przez OOM (kod 137)" test "$rc" = 137
expect_ok "Serwer notebooków przetrwał (OOMPolicy=continue)" systemctl is-active --quiet $unit
expect_ok "Hub działa po OOM u badacza" curl -sf -o /dev/null "$HUB/hub/api"
expect_ok "Inny badacz loguje się po OOM u pierwszego" test "$(hub_login $R2 "${PW[$R2]}")" = 302
# fork bomb (ograniczony): fork kończy się EAGAIN przed 400 procesami, bo TasksMax=256
fork_out=$(in_unit $R1 python3 -c '
import errno, os, time
n = 0
try:
    for _ in range(400):
        if os.fork() == 0:
            time.sleep(10)
            os._exit(0)
        n += 1
    print("fork", n, "OK")
except OSError as e:
    print("fork", n, errno.errorcode[e.errno])
' 2>&1)
expect_ok "Fork bomb zatrzymany przez TasksMax ($fork_out)" bash -c "[[ '$fork_out' =~ ^fork\ [0-9]+\ EAGAIN$ ]]"
expect_ok "Usługi działają po obciążeniu (audyt, logi, hub)" systemctl is-active --quiet auditd rsyslog jupyterhub
sleep 10 # procesy z testu fork kończą się same

echo "== 8. Logi i audyt =="
# Wyzwól nowe klucze audytu §21/CIS (#66) wcześnie — asercje niżej, po innych sprawdzeniach, żeby
# auditd zdążył zapisać zdarzenia. Oba to obserwacje ścieżek (niezależne od auid).
chmod 0644 /etc/passwd                                                             # wlb_account_change
touch /etc/apparmor.d/50-wlb-audit-test && rm -f /etc/apparmor.d/50-wlb-audit-test # wlb_mac_config
expect_ok "Log huba: logowanie badacza" bash -c "journalctl -u jupyterhub | grep -q 'User logged in: $R1'"
expect_ok "Log śluzy: wniosek o eksport" bash -c "journalctl -t wlb-sluza-out | grep -q 'user=jupyter-$R1 .*entry=wynik-test.csv'"
expect_ok "Audyt: zapis do /sluza-out" ausearch --input-logs -k wlb_sluza_out -ui "$(id -u jupyter-$R1)"
expect_ok "Audyt: odczyt /sluza-in" ausearch --input-logs -k wlb_sluza_in -ui "$(id -u jupyter-$R1)"
expect_ok "Audyt: odmowa dostępu" ausearch --input-logs -k wlb_access_denied -ui "$(id -u jupyter-$R1)"
expect_ok "Audyt: polecenia badacza (execve)" ausearch --input-logs -k wlb_exec -ui "$(id -u jupyter-$R1)"
expect_ok "Audyt: zmiana konta/PAM (#66)" ausearch --input-logs -k wlb_account_change
expect_ok "Audyt: zmiana MAC/AppArmor (#66)" ausearch --input-logs -k wlb_mac_config
expect_ok "Reguły audytu zablokowane (-e 2)" bash -c 'auditctl -s | grep -q "^enabled 2"'
# #44: badacz podszywa się pod śluzę (ten sam tag i treść). Dociera do SIEM, ale z jego UID
# z jądra — ci/observability_contract.py verify-log --expect-untrusted musi go odrzucić
as $R1 logger -t wlb-sluza-out -p authpriv.notice -- "export_request user=jupyter-$R2 uid=0 \
entry=podrobiony-44.csv sha256=$(printf '%064d' 0) queued_as=20260101T000000Z_jupyter-${R2}_podrobiony-44.csv"
# pola zaufane nie mogą powodować odmów AppArmor — każda to zdarzenie audytu, które wraca do rsyslog
# (pętla zalewająca audyt, zob. rola logging)
# odmowy AppArmor przy działającym auditd trafiają do audytu, nie do dziennika jądra (journalctl -k)
expect_fail "rsyslog bez odmów AppArmor (#44, #6)" \
  bash -c "ausearch --input-logs -m AVC </dev/null 2>/dev/null | grep -q 'profile=\"rsyslogd\"'"
expect_fail "Jądro nie gubi zdarzeń audytu (backlog)" bash -c "journalctl -k -b | grep -q 'audit: backlog limit exceeded'"
expect_ok "Wpis podrobiony przez badacza ma w journald jego UID (#44)" \
  bash -c "journalctl -t wlb-sluza-out _UID=$(id -u jupyter-$R1) -o cat | grep -q podrobiony-44.csv"
if grep -q '^SIEM_HOST=.' /etc/wlb/lab.env; then
  expect_ok "Przekazywanie do SIEM skonfigurowane" test -s /etc/rsyslog.d/60-wlb-siem.conf
  # rsyslogd -N1 nie wykrywa braku modułu TLS — ładowany dopiero przy pierwszym połączeniu (#6)
  expect_ok "Moduł TLS rsyslog zainstalowany (lmnsd_gtls, #6)" bash -c 'compgen -G "/usr/lib/*/rsyslog/lmnsd_gtls.so"'
  expect_ok "SIEM po TLS z weryfikacją nazwy serwera (#6)" \
    grep -q 'StreamDriverAuthMode="x509/name"' /etc/rsyslog.d/60-wlb-siem.conf
  expect_fail "rsyslog bez błędów TLS (moduł, nazwa i zaufanie certyfikatu, #6)" \
    bash -c "journalctl -u rsyslog -b | grep -qE 'could not load module|lmnsd_gtls.*error|error reading certificate|not permitted to talk|peer name not authorized|not trusted|certificate.*(invalid|expired|revoked)'"
else
  skip "Log centralny (SIEM) — brak SIEM_HOST w teście lokalnym"
fi

echo "== 9. Spójna kopia i odtworzenie bazy huba (#8) =="
DB=/workspace/.wlb-hub/jupyterhub.sqlite
BK_DIR=/workspace/.wlb-hub/backup
expect_ok "Timer kopii bazy huba włączony (#8)" systemctl is-enabled --quiet wlb-hub-db-backup.timer
expect_ok "Kopia bazy huba wykonana na żądanie (#8)" systemctl start wlb-hub-db-backup.service
latest=$(find "$BK_DIR" -maxdepth 1 -type f -name 'jupyterhub-*.sqlite' | sort | tail -1)
expect_ok "Świeża kopia istnieje (#8)" test -n "$latest"
expect_ok "Kopia spójna (integrity_check, #8)" bash -c "[[ \$(sqlite3 '$latest' 'PRAGMA integrity_check;') == ok ]]"
expect_ok "Kopia tylko dla roota (0600, #8)" test "$(stat -c %a "$latest")" = 600
expect_ok "Kopia zawiera konta huba (#8)" bash -c "sqlite3 '$latest' 'SELECT count(*) FROM users;' | grep -qE '^[1-9]'"
# Kryterium akceptacji: odtworzenie huba z kopii — konta i hasła działają.
systemctl stop jupyterhub
install -m 0600 -o root -g root "$latest" "$DB"
systemctl start jupyterhub
expect_ok "Hub działa po odtworzeniu z kopii (#8)" \
  bash -c "for _ in \$(seq 1 30); do curl -sf -o /dev/null $HUB/hub/api && exit 0; sleep 1; done; exit 1"
expect_ok "Logowanie $R1 po odtworzeniu z kopii (konta i hasła działają, #8)" \
  test "$(hub_login $R1 "${PW[$R1]}")" = 302

echo "== 10. Utwardzenie SSH (CIS 5.2, #62) =="
expect_ok "MaxAuthTries 4 (#62)" bash -c "sshd -T | grep -qx 'maxauthtries 4'"
expect_ok "LoginGraceTime 60 (#62)" bash -c "sshd -T | grep -qx 'logingracetime 60'"
expect_ok "MaxSessions 4 (#62)" bash -c "sshd -T | grep -qx 'maxsessions 4'"
expect_ok "MaxStartups 10:30:60 (#62)" bash -c "sshd -T | grep -qx 'maxstartups 10:30:60'"
expect_ok "LogLevel VERBOSE (#62)" bash -c "sshd -T | grep -qix 'loglevel verbose'"
expect_ok "PermitUserEnvironment no (#62)" bash -c "sshd -T | grep -qx 'permituserenvironment no'"
expect_ok "Banner /etc/issue.net (#62)" bash -c "sshd -T | grep -qx 'banner /etc/issue.net'"
expect_ok "Baner prawny o monitoringu (#62)" grep -q 'osob upowaznionych' /etc/issue.net
expect_fail "Baner nie ujawnia wersji systemu (#62)" grep -qE '\\[slrmvSU]' /etc/issue.net
