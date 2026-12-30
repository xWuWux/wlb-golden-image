#!/usr/bin/env bats
# Testy jednostkowe wlb-firstboot w piaskownicy (WLB_ROOT) z atrapami poleceń systemowych.

load helpers

# fake_hub_user — atrapa wlb-hub-user ze stanem: konto to plik $HUBDB/<login> z hasłem. Obsługuje tryby
# używane przez firstboot (--check, --verify, --if-missing --password-stdin) z kodami narzędzia
# (3: brak konta, 4: inne hasło). Plik $STUBS/wlb-hub-user.fail z loginem symuluje przerwanie po
# zapisie konta w bazie: konto powstaje, a narzędzie kończy się błędem (#102).
fake_hub_user() {
  HUBDB="$BATS_TEST_TMPDIR/hubdb"
  mkdir -p "$HUBDB"
  cat >"$STUBS/wlb-hub-user" <<EOF
#!/usr/bin/env bash
echo "wlb-hub-user \$*" >>"\$CALLS"
mode="" login=""
for a in "\$@"; do
  case \$a in --check | --verify | --if-missing) mode=\$a ;; --password-stdin) ;; *) login=\$a ;; esac
done
account="$HUBDB/\$login"
case \$mode in
  --check) [[ -f \$account ]] || exit 3 ;;
  --verify)
    IFS= read -r pw
    [[ -f \$account ]] || exit 3
    [[ \$(cat "\$account") == "\$pw" ]] || exit 4
    ;;
  --if-missing)
    IFS= read -r pw
    [[ -f \$account ]] || printf '%s\n' "\$pw" >"\$account"
    [[ -f "$STUBS/wlb-hub-user.fail" && \$(cat "$STUBS/wlb-hub-user.fail") == "\$login" ]] && exit 1
    ;;
  *) exit 1 ;;
esac
exit 0
EOF
  chmod +x "$STUBS/wlb-hub-user"
}

hub_password() { cat "$HUBDB/$1"; }

# fake_wlb_monitoring — atrapa narzędzia #22: firstboot tylko stosuje stan z lab.env, a włączanie
# i wyłączanie na czynnej VM idzie przez wlb-monitoring (testy narzędzia: wlb-monitoring.bats).
fake_wlb_monitoring() {
  cat >"$STUBS/wlb-monitoring" <<EOF
#!/usr/bin/env bash
echo "wlb-monitoring \$*" >>"\$CALLS"
[[ -f "$SANDBOX/wlb-monitoring.fail" ]] && exit 1
exit 0
EOF
  chmod +x "$STUBS/wlb-monitoring"
  export WLB_MONITORING="$STUBS/wlb-monitoring"
}

setup() {
  setup_sandbox
  cat >"$SANDBOX/etc/wlb/image.conf" <<'EOF'
WLB_RESEARCHER_UID_MIN=10000
WLB_RESEARCHER_UID_MAX=59999
WLB_RESEARCHER_GROUP=jupyterhub-users
WLB_TLJH_ADMIN_SUDO=0
WLB_DEFAULT_SESSION_SECONDS=43200
EOF
  cat >"$SANDBOX/etc/wlb/directories.conf" <<'EOF'
# ścieżka właściciel grupa tryb
/workspace root root 0711
/workspace/.wlb-hub root root 0700
/sluza-in root jupyterhub-users 0750
/sluza-out root jupyterhub-users 1730
/data-mart root jupyterhub-users 0750
EOF
  cat >"$SANDBOX/etc/wlb/lab.env" <<'EOF'
LAB_NAME=lab-unit01
HUB_ADMIN_USER=a01
PROXY_URL=http://10.20.0.10:3128
RESEARCHER_PACKAGE_INSTALL=mirror
PYPI_INDEX_URL=https://pypi.wlb.local/simple
CRAN_MIRROR_URL=https://cran.wlb.local
EGRESS_ALLOW="10.20.0.10:3128 10.30.0.0/24:5432"
NTP_SERVERS="10.10.0.2 ntp.wlb.local"
ADMIN_SSH_CIDR=10.10.0.0/24
HUB_ALLOWED_CIDR=10.10.1.0/24
SIEM_HOST=10.40.0.20
SIEM_TLS_NAME=siem.wlb.local
EOF
  mkdir -p "$SANDBOX/etc/sudoers.d"
  touch "$SANDBOX/etc/sudoers.d/jupyterhub-admins"
  for cmd in logger systemctl nft rsyslogd chown curl groupadd useradd sleep chronyc; do stub "$cmd"; done
  # openssl (atrapa): spójne niepuste wyjście, by walidacja TLS huba (#18) i SIEM CA (#6) przeszły
  # happy-path. Kontrola pary klucz–cert porównuje skróty — przy tej samej treści dla certu i klucza
  # obie strony są równe. Testy negatywne re-stubują openssl (kod 1). Realny TLS sprawdza E2E na VM.
  stub openssl 0 "wlb-tls-pubkey-der-digest"
  # TLS do SIEM (#6): moduł rsyslog i CA z cloud-init; TLS huba (#18): cert i klucz (klucz 0600)
  mkdir -p "$SANDBOX/usr/lib/x86_64-linux-gnu/rsyslog"
  touch "$SANDBOX/usr/lib/x86_64-linux-gnu/rsyslog/lmnsd_gtls.so" "$SANDBOX/etc/wlb/siem-ca.pem"
  touch "$SANDBOX/etc/wlb/hub-tls.crt" "$SANDBOX/etc/wlb/hub-tls.key"
  chmod 0600 "$SANDBOX/etc/wlb/hub-tls.key"
  stub getent 2
  stub tljh-config 0 "users:"
  fake_hub_user
  fake_wlb_monitoring
  export WLB_TLJH_CONFIG="$STUBS/tljh-config" WLB_HUB_USER_TOOL="$STUBS/wlb-hub-user" WLB_HUB_WAIT_SECONDS=4
  stub wlb-hub-revoke 0 # odwołanie poświadczeń przy zmianie AUTH_MODE (#18)
  export WLB_HUB_REVOKE_TOOL="$STUBS/wlb-hub-revoke"
  export WLB_HUB_USER_RETRY_SLEEP=0 # ponowienia narzędzia kont (#31) bez czekania
  # Konsola szeregowa znaczników faz (#400) kierowana do pliku piaskownicy — jedno miejsce
  # eksportu (jak reszta WLB_*), więc shellcheck nie zgłasza SC2030/SC2031 między @test.
  export WLB_CONSOLE="$BATS_TEST_TMPDIR/console.log"
  # zasoby VM (#30): domyślnie 16 GiB RAM, 8 vCPU
  meminfo 16384
  stub nproc 0 8
  export WLB_MEMINFO="$SANDBOX/proc/meminfo"
  # audyt potwierdzony w jądrze (#268 kryt. #2): plik reguł WLB = źródło oczekiwanych kluczy;
  # happy-path ma enabled 2 i KOMPLET tych kluczy w auditctl -l. Testy negatywne re-stubują.
  AUDIT_RULES_FILE="$SANDBOX/50-wlb.rules"
  cat >"$AUDIT_RULES_FILE" <<'RULES'
-w /sluza-in -p wa -k wlb_sluza_in
-a always,exit -F arch=b64 -S execve -k wlb_exec
-w /etc/wlb -p wa -k wlb_config
RULES
  export WLB_AUDIT_RULES="$AUDIT_RULES_FILE"
  stub_auditctl "enabled 2" "-w /sluza-in -p wa -k wlb_sluza_in
-a always,exit -F arch=b64 -S execve -k wlb_exec
-w /etc/wlb -p wa -k wlb_config"
}

# stub_auditctl ENABLED_LINE RULES_OUTPUT [RC] — atrapa auditctl rozróżniająca -s (status) i -l (reguły)
stub_auditctl() {
  cat >"$STUBS/auditctl" <<EOF
#!/usr/bin/env bash
echo "auditctl \$*" >>"\$CALLS"
case "\$1" in
  -s) printf '%s\n' "$1" ;;
  -l) printf '%s\n' "$2" ;;
esac
exit ${3:-0}
EOF
  chmod +x "$STUBS/auditctl"
}

@test "brak lab.env kończy się błędem" {
  rm "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"brak $SANDBOX/etc/wlb/lab.env"* ]]
}

@test "brak LAB_NAME kończy się błędem" {
  sed -i '/^LAB_NAME=/d' "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -ne 0 ]
  [[ $output == *"LAB_NAME jest wymagane"* ]]
}

@test "HUB_ADMIN_USER o nieprawidłowym formacie jest odrzucany (#51)" {
  # login trafia do pliku roli huba (15-wlb-admin-role.py) -> chronimy przed wstrzyknięciem do Pythona;
  # wielkie litery łamią format loginu (^[a-z0-9]...), a są bezpieczne dla sourcowania lab.env
  sed -i 's/^HUB_ADMIN_USER=.*/HUB_ADMIN_USER=Admin-Klienta/' "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -ne 0 ]
  [[ $output == *"HUB_ADMIN_USER ma nieprawidłowy format"* ]]
}

@test "HUB_ADMIN_USER nie może używać przestrzeni kont badaczy, nawet poza aktualną pulą (#102)" {
  lab_env RESEARCHER_ACCOUNTS=0
  for login in u01 u09 u10 u64 u65 u99; do
    sed -i "s/^HUB_ADMIN_USER=.*/HUB_ADMIN_USER=$login/" "$SANDBOX/etc/wlb/lab.env"
    run "$FIRSTBOOT"
    [ "$status" -ne 0 ]
    [[ $output == *"koliduje z przestrzenią kont badaczy"* ]]
    refute called 'wlb-hub-user'
    refute called 'systemctl restart'
    [ ! -e "$SANDBOX/var/lib/wlb/firstboot.done" ]
  done
}

@test "pre-provisioning kont stanowiskowych uNN wg RESEARCHER_ACCOUNTS (IMG-002/#102)" {
  lab_env RESEARCHER_ACCOUNTS=3
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  for n in u01 u02 u03; do
    calls | grep -qx "wlb-hub-user --if-missing --password-stdin $n"
    [ "$(cat "$SANDBOX/root/wlb-hub-$n-initial-password")" = "$(hub_password "$n")" ]
    [ ! -e "$SANDBOX/root/wlb-hub-$n-initial-password.pending" ]
    [ "$(stat -c %a "$SANDBOX/root/wlb-hub-$n-initial-password")" = 600 ]
  done
  [ ! -e "$SANDBOX/root/wlb-hub-u04-initial-password" ]  # nie tworzymy ponad limit
}

@test "RESEARCHER_ACCOUNTS=0: tylko admin, zero kont badaczy (IMG-002)" {
  lab_env RESEARCHER_ACCOUNTS=0
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  [ ! -e "$SANDBOX/root/wlb-hub-u01-initial-password" ]
  refute called -E 'wlb-hub-user .*u01$'
}

@test "RESEARCHER_ACCOUNTS spoza zakresu 0–64 jest odrzucane (IMG-002)" {
  lab_env RESEARCHER_ACCOUNTS=65
  run "$FIRSTBOOT"
  [ "$status" -ne 0 ]
  [[ $output == *"RESEARCHER_ACCOUNTS musi być liczbą 0–64"* ]]
}

@test "pełna konfiguracja Laboratorium" {
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  [[ $output == *"Laboratorium lab-unit01 skonfigurowane"* ]]

  # katalogi i prawa
  [ -d "$SANDBOX/sluza-out" ] && [ -d "$SANDBOX/workspace/.wlb-hub" ]
  [ "$(stat -c %a "$SANDBOX/sluza-out")" = 1730 ]
  calls | grep -q "chown root:jupyterhub-users $SANDBOX/sluza-in"

  # proxy i mirrory
  grep -qx 'https_proxy=http://10.20.0.10:3128' "$SANDBOX/etc/environment"
  grep -qx 'no_proxy=localhost,127.0.0.1' "$SANDBOX/etc/environment"
  grep -qx 'index-url = https://pypi.wlb.local/simple' "$SANDBOX/etc/pip.conf"
  grep -q 'CRAN = "https://cran.wlb.local"' "$SANDBOX/etc/wlb/r-repos.R"
  # tryb mirror (IMG-004): pakiety użytkownika ładowane, zasady w /docs/pakiety.md
  refute grep -q 'PYTHONNOUSERSITE' "$SANDBOX/etc/environment"
  refute grep -q 'PYTHONNOUSERSITE' "$SANDBOX/opt/tljh/config/jupyterhub_config.d/50-wlb-lab.py"
  grep -q 'kuratorowany mirror' "$SANDBOX/docs/pakiety.md"

  # środowisko serwerów notebooków to poprawny Python z proxy
  hubcfg="$SANDBOX/opt/tljh/config/jupyterhub_config.d/50-wlb-lab.py"
  python3 -m py_compile "$hubcfg"
  grep -q '"WLB_LAB_NAME": "lab-unit01"' "$hubcfg"
  grep -q '"HTTPS_PROXY": "http://10.20.0.10:3128"' "$hubcfg"

  # zapora
  nftcfg="$SANDBOX/etc/nftables.conf"
  grep -q 'ip daddr 10.20.0.10 tcp dport 3128 accept' "$nftcfg"
  grep -q 'ip daddr 10.30.0.0/24 tcp dport 5432 accept' "$nftcfg"
  grep -q 'meta skuid 10000-59999 jump researcher_egress' "$nftcfg"
  grep -q 'ip saddr 10.10.0.0/24 tcp dport 22 accept' "$nftcfg"
  # Hub otwierany na realny HUB_ALLOWED_CIDR (nigdy 0.0.0.0/0) i dopiero w fazie 2, po potwierdzeniu TLS (#18)
  grep -q 'ip saddr 10.10.1.0/24 tcp dport { 80, 443 } accept' "$nftcfg"
  calls | grep -q "nft -c -f $nftcfg"

  # SIEM
  grep -q 'target="10.40.0.20" port="6514" protocol="tcp"' "$SANDBOX/etc/rsyslog.d/60-wlb-siem.conf"
  # TLS z weryfikacją nazwy serwera (#6)
  grep -q 'StreamDriver="gtls" StreamDriverMode="1" StreamDriverAuthMode="x509/name"' "$SANDBOX/etc/rsyslog.d/60-wlb-siem.conf"
  grep -q 'StreamDriverPermittedPeers="siem.wlb.local" streamDriver.CAFile="/etc/wlb/siem-ca.pem"' "$SANDBOX/etc/rsyslog.d/60-wlb-siem.conf"
  calls | grep -q "openssl x509 -noout -in $SANDBOX/etc/wlb/siem-ca.pem"
  [[ $output == *"logi przekazywane do 10.40.0.20:6514/tcp (TLS, serwer siem.wlb.local)"* ]]
  # pola zaufane nadawcy w każdym wpisie (#44)
  grep -q 'template="WLB_SyslogProtocol23Trusted"' "$SANDBOX/etc/rsyslog.d/60-wlb-siem.conf"
  grep -qF '[wlb@32473 input=\"%inputname%\" uid=\"%$!uid%\" gid=\"%$!gid%\" pid=\"%$!pid%\"]' "$SANDBOX/etc/rsyslog.d/60-wlb-siem.conf"
  # IMG-007/#32: pełna kolejka SIEM odrzuca od razu zamiast blokować lokalne logowanie
  grep -q 'queue.timeoutEnqueue="0"' "$SANDBOX/etc/rsyslog.d/60-wlb-siem.conf"

  # NTP (#5): źródła z lab.env, przeładowanie chrony
  grep -qx 'server 10.10.0.2 iburst' "$SANDBOX/etc/chrony/sources.d/wlb.sources"
  grep -qx 'server ntp.wlb.local iburst' "$SANDBOX/etc/chrony/sources.d/wlb.sources"
  calls | grep -qx 'chronyc reload sources'

  # śluza wyjściowa restartowana po montowaniach (#4)
  calls | grep -qx 'systemctl restart wlb-sluza-out.service'

  # hub: rola OGRANICZONA zamiast pełnego admina (IMG-003/#51), brak sudo, hasło tylko dla roota
  refute called 'add-item users.admin'
  grep -q 'wlb-admin-klienta' "$SANDBOX/opt/tljh/config/jupyterhub_config.d/15-wlb-admin-role.py"
  grep -q '"a01"' "$SANDBOX/opt/tljh/config/jupyterhub_config.d/15-wlb-admin-role.py"
  calls | grep -qx 'tljh-config reload hub'
  [ ! -e "$SANDBOX/etc/sudoers.d/jupyterhub-admins" ]
  [ "$(cat "$SANDBOX/root/wlb-hub-admin-initial-password")" = "$(hub_password a01)" ]
  [ "$(stat -c %a "$SANDBOX/root/wlb-hub-admin-initial-password")" = 600 ]
  # pre-provisioning kont stanowiskowych uNN (IMG-002/#102); RESEARCHER_ACCOUNTS domyślnie = RESEARCHERS_PER_VM (1)
  calls | grep -qx 'wlb-hub-user --if-missing --password-stdin u01'
  [ "$(cat "$SANDBOX/root/wlb-hub-u01-initial-password")" = "$(hub_password u01)" ]
  # hasła początkowe nie trafiają do logu (SIEM)
  refute grep -qF "$(hub_password u01)" <<<"$output"
  [ "$(stat -c %a "$SANDBOX/root/wlb-hub-u01-initial-password")" = 600 ]

  # koniec: znacznik i reguły audytu
  [ -s "$SANDBOX/var/lib/wlb/firstboot.done" ]
  calls | grep -qx 'systemctl start wlb-audit-rules.service'
  # dane testowe tylko w LOCAL_TEST_MODE
  [ ! -e "$SANDBOX/data-mart/wlb-test-cohort.csv" ]
}

# --- #18: dostęp (CIDR fail-secure, TLS huba) ---------------------------------------

@test "#18 dostęp: HUB_TLS domyślnie 1 — HTTPS włączone, cert i klucz ustawione" {
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  calls | grep -qx 'tljh-config set https.enabled true'
  calls | grep -qx 'tljh-config set https.tls.cert /etc/wlb/hub-tls.crt'
  calls | grep -qx 'tljh-config set https.tls.key /etc/wlb/hub-tls.key'
}

@test "#18 dostęp: HUB_TLS=0 — hub tylko po HTTP (port 80, bez 443), z ostrzeżeniem" {
  echo 'HUB_TLS=0' >>"$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  # kontrole $output/calls PRZED kolejnym `run` (run nadpisuje $output/$status)
  [[ $output == *"OSTRZEŻENIE: HUB_TLS=0"* ]]
  calls | grep -qx 'tljh-config set https.enabled false'
  nftcfg="$SANDBOX/etc/nftables.conf"
  grep -q 'ip saddr 10.10.1.0/24 tcp dport 80 accept' "$nftcfg"
  run grep -q '443' "$nftcfg"
  [ "$status" -ne 0 ]
}

@test "#18 fail-secure: błąd TLS huba nie otwiera portu huba ani nie kończy firstboot" {
  rm "$SANDBOX/etc/wlb/hub-tls.crt"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"brak certyfikatu huba"* ]]
  # przerwanie nastąpiło przed otwarciem portu huba: reguła portu huba nie została zapisana
  nftcfg="$SANDBOX/etc/nftables.conf"
  [ ! -e "$nftcfg" ] || ! grep -qE 'tcp dport (80|\{ 80, 443 \}) accept' "$nftcfg"
  [ ! -e "$SANDBOX/var/lib/wlb/firstboot.done" ]
}

@test "#268 audyt: enabled!=2 w jądrze nie otwiera bramki huba (runtime, nie kod systemctl; kryt. #2)" {
  # augenrules/-e 2 pominięte przez ConditionPathExists -> systemctl start zwraca 0, ale audyt NIE
  # jest aktywny (enabled 0). verify_audit_ready musi to wykryć i zostawić hub zamknięty (fail-closed).
  stub_auditctl "enabled 0" ""
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"audyt niepotwierdzony"* ]]
  nftcfg="$SANDBOX/etc/nftables.conf"
  [ ! -e "$nftcfg" ] || ! grep -qE 'tcp dport (80|\{ 80, 443 \}) accept' "$nftcfg"
  [ ! -e "$SANDBOX/var/lib/wlb/firstboot.done" ]
}

@test "#268 audyt: błąd auditctl nie otwiera bramki huba (fail-closed)" {
  stub_auditctl "" "" 1
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"audyt niepotwierdzony"* ]]
  nftcfg="$SANDBOX/etc/nftables.conf"
  [ ! -e "$nftcfg" ] || ! grep -qE 'tcp dport (80|\{ 80, 443 \}) accept' "$nftcfg"
  [ ! -e "$SANDBOX/var/lib/wlb/firstboot.done" ]
}

@test "#268 audyt: enabled 2 ale 'No rules' (usługa pominięta) nie otwiera huba (#365 review P2)" {
  # systemctl start zwrócił 0, auditd aktywny (enabled 2), ale reguł NIE załadowano (ConditionPathExists).
  stub_auditctl "enabled 2" "No rules"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"audyt niepotwierdzony"* ]]
  [ ! -e "$SANDBOX/var/lib/wlb/firstboot.done" ]
}

@test "#268 audyt: NIEKOMPLETNE reguły WLB (brak klucza) nie otwierają huba (#365 review P1)" {
  # enabled 2 + jest JAKAŚ reguła, ale brak kompletu kluczy WLB (wlb_exec/wlb_config) — za luźny parser
  # by to przepuścił; verify_audit_ready musi wymagać KAŻDEGO klucza z pliku reguł.
  stub_auditctl "enabled 2" "-w /sluza-in -p wa -k wlb_sluza_in"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"audyt niepotwierdzony"* ]]
  [ ! -e "$SANDBOX/var/lib/wlb/firstboot.done" ]
}

@test "#18 TLS: klucz huba o zbyt szerokich prawach jest odrzucany" {
  chmod 0644 "$SANDBOX/etc/wlb/hub-tls.key"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"zbyt szerokie prawa"* ]]
}

@test "#18 TLS: certyfikat i klucz nie są parą — odrzucone" {
  # openssl rozróżnia klucz publiczny certu (CERTPUB) od publicznego klucza prywatnego (KEYPUB),
  # dgst/pkey -pubin przepuszczają wejście — skróty się różnią, więc para nie pasuje.
  cat >"$STUBS/openssl" <<'OS'
#!/usr/bin/env bash
echo "openssl $*" >>"$CALLS"
case "$*" in
  *-pubkey*) echo CERTPUB ;;
  *-pubout*) echo KEYPUB ;;
  *-pubin*)  cat ;;
  *dgst*)    cat ;;
  *)         : ;;
esac
exit 0
OS
  chmod +x "$STUBS/openssl"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"certyfikat i klucz nie są parą"* ]]
}

@test "#18 CIDR: HUB_ALLOWED_CIDR=0.0.0.0/0 jest odrzucane (/0)" {
  sed -i 's#^HUB_ALLOWED_CIDR=.*#HUB_ALLOWED_CIDR=0.0.0.0/0#' "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"prefiks musi być 1–32"* ]]
}

@test "#18 CIDR: końcowa spacja w HUB_ALLOWED_CIDR jest odrzucana" {
  sed -i 's#^HUB_ALLOWED_CIDR=.*#HUB_ALLOWED_CIDR="10.10.1.0/24 "#' "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"pojedynczej sieci IPv4"* ]]
}

@test "#18 CIDR: lista adresów w ADMIN_SSH_CIDR jest odrzucana" {
  sed -i 's#^ADMIN_SSH_CIDR=.*#ADMIN_SSH_CIDR=10.10.0.0/24,10.20.0.0/24#' "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"pojedynczej sieci IPv4"* ]]
}

@test "#18 CIDR: prefiks > 32 jest odrzucany" {
  sed -i 's#^ADMIN_SSH_CIDR=.*#ADMIN_SSH_CIDR=10.10.0.0/33#' "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"prefiks musi być 1–32"* ]]
}

@test "#18 CIDR: brak HUB_ALLOWED_CIDR przerywa konfigurację" {
  sed -i '/^HUB_ALLOWED_CIDR=/d' "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"HUB_ALLOWED_CIDR jest wymagane"* ]]
}

@test "drugie uruchomienie nic nie robi" {
  "$FIRSTBOOT" >/dev/null
  : >"$CALLS"
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  [[ $output == *"już wykonane"* ]]
  refute called tljh-config
}

@test "--force nie dubluje admina i nie nadpisuje hasła" {
  "$FIRSTBOOT" >/dev/null
  before=$(cat "$SANDBOX/root/wlb-hub-admin-initial-password")
  stub tljh-config 0 $'users:\n  admin:\n  - a01'
  : >"$CALLS"
  run "$FIRSTBOOT" --force
  [ "$status" -eq 0 ]
  refute called add-item
  # konto było wcześniej pełnym adminem (stub users.admin) -> firstboot je degraduje (IMG-003/#51)
  calls | grep -q 'remove-item users.admin a01'
  refute called 'wlb-hub-user --if-missing'
  [ "$(cat "$SANDBOX/root/wlb-hub-admin-initial-password")" = "$before" ]
  [ "$(hub_password a01)" = "$before" ]
}

@test "ponowne uruchomienie usuwa stare ustawienia proxy" {
  "$FIRSTBOOT" >/dev/null
  sed -i '/^PROXY_URL=/d' "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT" --force
  [ "$status" -eq 0 ]
  refute grep -q proxy "$SANDBOX/etc/environment"
  refute grep -q PROXY "$SANDBOX/opt/tljh/config/jupyterhub_config.d/50-wlb-lab.py"
}

@test "nieprawidłowy wpis EGRESS_ALLOW przerywa konfigurację" {
  sed -i 's/^EGRESS_ALLOW=.*/EGRESS_ALLOW="10.20.0.10"/' "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"nieprawidłowy wpis EGRESS_ALLOW: '10.20.0.10'"* ]]
  [ ! -e "$SANDBOX/var/lib/wlb/firstboot.done" ]
}

@test "błędne reguły nftables przerywają konfigurację" {
  stub nft 1
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"błędne reguły nftables"* ]]
}

@test "bez NTP_SERVERS: ostrzeżenie i brak źródeł z obrazu" {
  mkdir -p "$SANDBOX/etc/chrony/sources.d"
  touch "$SANDBOX/etc/chrony/sources.d/wlb.sources"
  sed -i '/^NTP_SERVERS=/d' "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  [ ! -e "$SANDBOX/etc/chrony/sources.d/wlb.sources" ]
  [[ $output == *"NTP_SERVERS nie ustawione"* ]]
}

@test "nieprawidłowy serwer NTP przerywa konfigurację" {
  sed -i 's/^NTP_SERVERS=.*/NTP_SERVERS="10.10.0.2 ;rm"/' "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"nieprawidłowy serwer w NTP_SERVERS: ';rm'"* ]]
  [ ! -e "$SANDBOX/etc/chrony/sources.d/wlb.sources" ] # bez połowicznego pliku
}

@test "chronyc niedostępny: restart usługi chrony z przyczyną w logu" {
  stub chronyc 1 "506 Cannot talk to daemon"
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  calls | grep -qx 'systemctl restart chrony'
  calls | grep -q 'logger -t wlb-firstboot -- chronyc reload sources nieudane (506 Cannot talk to daemon) — restart usługi chrony'
}

@test "NTP_SERVERS: nazwy hostów, IPv4 i IPv6 są przyjmowane" {
  sed -i 's/^NTP_SERVERS=.*/NTP_SERVERS="ntp.example.com 10.0.0.1 2001:db8::1 ::ffff:10.0.0.1 ntp-1"/' "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  for s in ntp.example.com 10.0.0.1 2001:db8::1 ::ffff:10.0.0.1 ntp-1; do
    grep -qx "server $s iburst" "$SANDBOX/etc/chrony/sources.d/wlb.sources"
  done
}

@test "NTP_SERVERS: zapis host:port jest odrzucany z wyjaśnieniem" {
  for s in 10.0.0.1:123 ntp.example.com:123; do
    sed -i "s/^NTP_SERVERS=.*/NTP_SERVERS=\"$s\"/" "$SANDBOX/etc/wlb/lab.env"
    run "$FIRSTBOOT"
    [ "$status" -eq 1 ]
    [[ $output == *"'$s' — zapis host:port nie jest obsługiwany"* ]]
    [ ! -e "$SANDBOX/etc/chrony/sources.d/wlb.sources" ]
  done
}

@test "NTP_SERVERS: niepoprawne nazwy są odrzucane" {
  for s in -ntp.example ntp..example ntp_1 2001:db8::zz; do
    sed -i "s/^NTP_SERVERS=.*/NTP_SERVERS=\"$s\"/" "$SANDBOX/etc/wlb/lab.env"
    run "$FIRSTBOOT"
    [ "$status" -eq 1 ]
    [[ $output == *"nieprawidłowy serwer w NTP_SERVERS: '$s'"* ]]
  done
}

@test "bez SIEM_HOST logi zostają lokalnie" {
  mkdir -p "$SANDBOX/etc/rsyslog.d"
  touch "$SANDBOX/etc/rsyslog.d/60-wlb-siem.conf"
  sed -i '/^SIEM_HOST=/d' "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  [ ! -e "$SANDBOX/etc/rsyslog.d/60-wlb-siem.conf" ]
  [[ $output == *"SIEM_HOST nie ustawiony"* ]]
}

@test "błędna konfiguracja rsyslog przerywa konfigurację" {
  stub rsyslogd 1
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"błędna konfiguracja rsyslog"* ]]
}

@test "konto admina z dysku roboczego — hasło bez zmian" {
  printf 'haslo-z-dysku-roboczego\n' >"$HUBDB/a01"
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  calls | grep -qx 'wlb-hub-user --check a01'
  refute called 'wlb-hub-user --if-missing --password-stdin a01'
  [ ! -e "$SANDBOX/root/wlb-hub-admin-initial-password" ]
  [ ! -e "$SANDBOX/root/wlb-hub-admin-initial-password.pending" ]
  [ "$(hub_password a01)" = haslo-z-dysku-roboczego ]
  [[ $output == *"a01 już istnieje (dysk roboczy)"* ]]
}

# --- Przerwanie provisioningu kont (#102) ------------------------------------------------------

@test "przerwanie po zapisie konta, przed plikiem hasła — ponowienie odzyskuje hasło (#102)" {
  echo u01 >"$STUBS/wlb-hub-user.fail"
  run "$FIRSTBOOT"
  [ "$status" -ne 0 ]
  [ -e "$HUBDB/u01" ] # konto zapisane w bazie
  [ ! -e "$SANDBOX/root/wlb-hub-u01-initial-password" ]
  [ "$(stat -c %a "$SANDBOX/root/wlb-hub-u01-initial-password.pending")" = 600 ]
  [ ! -e "$SANDBOX/var/lib/wlb/firstboot.done" ]
  rm "$STUBS/wlb-hub-user.fail"
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  [ "$(cat "$SANDBOX/root/wlb-hub-u01-initial-password")" = "$(hub_password u01)" ]
  [ "$(stat -c %a "$SANDBOX/root/wlb-hub-u01-initial-password")" = 600 ]
  [ ! -e "$SANDBOX/root/wlb-hub-u01-initial-password.pending" ]
}

@test "plik oczekujący bez konta (przerwanie przed zapisem w bazie) — konto z hasłem z pliku (#102)" {
  mkdir -p "$SANDBOX/root"
  (umask 077 && printf 'haslo-oczekujace-123\n' >"$SANDBOX/root/wlb-hub-u01-initial-password.pending")
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  [ "$(hub_password u01)" = haslo-oczekujace-123 ]
  [ "$(cat "$SANDBOX/root/wlb-hub-u01-initial-password")" = haslo-oczekujace-123 ]
  [ ! -e "$SANDBOX/root/wlb-hub-u01-initial-password.pending" ]
}

@test "plik oczekujący, konto z dysku roboczego ma inne hasło — hasło bez zmian (#102)" {
  mkdir -p "$SANDBOX/root"
  (umask 077 && printf 'haslo-z-przerwanego-startu\n' >"$SANDBOX/root/wlb-hub-u01-initial-password.pending")
  printf 'haslo-z-dysku-roboczego\n' >"$HUBDB/u01"
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  [ "$(hub_password u01)" = haslo-z-dysku-roboczego ]
  [ ! -e "$SANDBOX/root/wlb-hub-u01-initial-password" ]
  [ ! -e "$SANDBOX/root/wlb-hub-u01-initial-password.pending" ]
  [[ $output == *"u01 już istnieje (dysk roboczy)"* ]]
}

@test "plik hasła bez konta — konto nie jest odtwarzane, ostrzeżenie (#102)" {
  mkdir -p "$SANDBOX/root"
  (umask 077 && printf 'haslo-odebranego-konta\n' >"$SANDBOX/root/wlb-hub-u01-initial-password")
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  [ ! -e "$HUBDB/u01" ]
  refute called 'wlb-hub-user --if-missing --password-stdin u01'
  [[ $output == *"brak konta huba u01 mimo pliku hasła"* ]]
}

@test "WLB_TLJH_ADMIN_SUDO=1 zostawia sudo adminom huba" {
  sed -i 's/^WLB_TLJH_ADMIN_SUDO=0/WLB_TLJH_ADMIN_SUDO=1/' "$SANDBOX/etc/wlb/image.conf"
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  [ -e "$SANDBOX/etc/sudoers.d/jupyterhub-admins" ]
}

@test "hub nie odpowiada — błąd" {
  stub curl 7
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"JupyterHub nie odpowiada"* ]]
  calls | grep -q '^sleep 2'
}

@test "nie da się ustawić praw katalogu — ostrzeżenie, bez przerywania" {
  stub chown 1
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  [[ $output == *"nie można ustawić praw /sluza-in"* ]]
}

@test "LOCAL_TEST_MODE zasiewa dane przykładowe" {
  echo LOCAL_TEST_MODE=1 >>"$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  head -1 "$SANDBOX/data-mart/wlb-test-cohort.csv" | grep -q person_id
  [ -s "$SANDBOX/sluza-in/wlb-test-input.txt" ]
}

@test "odtwarza konta badaczy z dysku roboczego z tym samym UID" {
  # właścicielem katalogu w piaskownicy jest bieżący użytkownik — ustawiamy zakres UID pod niego
  me=$(id -u)
  sed -i "s/^WLB_RESEARCHER_UID_MIN=.*/WLB_RESEARCHER_UID_MIN=$me/" "$SANDBOX/etc/wlb/image.conf"
  mkdir -p "$SANDBOX/workspace/jupyter-anna"
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  calls | grep -qx "groupadd -g $(id -g) jupyter-anna"
  calls | grep -qx "useradd -u $me -g jupyter-anna -G jupyterhub-users -d /workspace/jupyter-anna -M -s /bin/bash jupyter-anna"
  [[ $output == *"odtworzono konto jupyter-anna (UID $me)"* ]]
}

@test "GID katalogu domowego zajęty — grupa badacza z nowym GID" {
  me=$(id -u)
  sed -i "s/^WLB_RESEARCHER_UID_MIN=.*/WLB_RESEARCHER_UID_MIN=$me/" "$SANDBOX/etc/wlb/image.conf"
  mkdir -p "$SANDBOX/workspace/jupyter-anna"
  # getent passwd/group po nazwie -> brak; getent group <GID> -> zajęty
  cat >"$STUBS/getent" <<'EOF'
#!/usr/bin/env bash
echo "getent $*" >>"$CALLS"
[[ $1 == group && $2 =~ ^[0-9]+$ ]]
EOF
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  calls | grep -qx "groupadd jupyter-anna"
  called "useradd -u $me -g jupyter-anna"
  [[ $output == *"GID $(id -g)"*"jest zajęty"* ]]
}

@test "istniejące konto badacza nie jest zakładane ponownie" {
  mkdir -p "$SANDBOX/workspace/jupyter-anna"
  stub getent 0
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  refute called useradd
}

@test "katalog domowy z UID spoza zakresu badaczy jest pomijany" {
  sed -i 's/^WLB_RESEARCHER_UID_MIN=.*/WLB_RESEARCHER_UID_MIN=4000000000/' "$SANDBOX/etc/wlb/image.conf"
  mkdir -p "$SANDBOX/workspace/jupyter-obcy"
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  [[ $output == *"spoza zakresu badaczy"* ]]
  refute called useradd
}

@test "UID zajęty przez inne konto — pomijany" {
  me=$(id -u)
  sed -i "s/^WLB_RESEARCHER_UID_MIN=.*/WLB_RESEARCHER_UID_MIN=$me/" "$SANDBOX/etc/wlb/image.conf"
  mkdir -p "$SANDBOX/workspace/jupyter-anna"
  # getent passwd jupyter-anna -> brak; getent passwd <UID> -> istnieje
  cat >"$STUBS/getent" <<'EOF'
#!/usr/bin/env bash
echo "getent $*" >>"$CALLS"
[[ $2 =~ ^[0-9]+$ ]]
EOF
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  [[ $output == *"jest zajęty przez inne konto"* ]]
  refute called useradd
}

@test "konto huba: trwała blokada bazy przerywa firstboot czytelnym błędem (#31)" {
  stub wlb-hub-user 1 # narzędzie zawsze zawodzi (np. baza huba stale zablokowana)
  run "$FIRSTBOOT"
  [ "$status" -ne 0 ]
  [[ $output == *"nie udało się założyć konta huba"* ]]
  [ ! -e "$SANDBOX/var/lib/wlb/firstboot.done" ]
  [ ! -e "$SANDBOX/var/lib/wlb/audit-config.requested" ]
  refute grep -Fq 'ip saddr 10.10.1.0/24 tcp dport' "$SANDBOX/etc/nftables.conf"
}

@test "awaria finalizacji audytu nie otwiera portu huba ani nie publikuje firstboot.done (#251)" {
  cat >"$STUBS/systemctl" <<'EOF'
#!/usr/bin/env bash
echo "systemctl $*" >>"$CALLS"
[[ $* != "start wlb-audit-rules.service" ]]
EOF
  run "$FIRSTBOOT"
  [ "$status" -ne 0 ]
  [[ $output == *"nie udało się uruchomić finalizacji audytu"* ]]
  [ -s "$SANDBOX/var/lib/wlb/audit-config.requested" ]
  [ ! -e "$SANDBOX/var/lib/wlb/firstboot.done" ]
  refute grep -Fq 'ip saddr 10.10.1.0/24 tcp dport' "$SANDBOX/etc/nftables.conf"
}

@test "firstboot otwiera hub po gotowości kont i finalizacji audytu (#251)" {
  cat >"$STUBS/systemctl" <<'EOF'
#!/usr/bin/env bash
echo "systemctl $*" >>"$CALLS"
if [[ $* == "restart nftables" ]] && grep -Fq 'ip saddr 10.10.1.0/24 tcp dport' "$WLB_ROOT/etc/nftables.conf"; then
  audit_line=$(grep -nE 'systemctl start wlb-audit-rules\.service' "$CALLS" | head -1 | cut -d: -f1)
  verify_line=$(grep -nE 'wlb-hub-user.*--verify' "$CALLS" | head -1 | cut -d: -f1)
  # Kolejność z $CALLS, nie dokładny literał wywołania: konto musi powstać PRZED finalizacją audytu.
  [[ -n $audit_line && -n $verify_line ]] || exit 1
  [[ $verify_line -lt $audit_line ]] || exit 1
  echo 'hub-firewall-open' >>"$CALLS"
fi
EOF
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  called -x 'hub-firewall-open'
  [ -s "$SANDBOX/var/lib/wlb/firstboot.done" ]
}

contract_rollback() { # TLS: awaria drugiego restartu nftables
  echo "HUB_TLS=$1" >>"$SANDBOX/etc/wlb/lab.env"
  cat >"$STUBS/systemctl" <<'EOF'
#!/usr/bin/env bash
echo "systemctl $*" >>"$CALLS"
# restart zawodzi TYLKO przy próbie otwarcia (reguła huba obecna w pliku);
# zamknięcie w trap EXIT (bez reguły) ma się udać.
if [[ $* == "restart nftables" ]] && grep -Fq 'ip saddr 10.10.1.0/24 tcp dport' "$WLB_ROOT/etc/nftables.conf"; then
  echo attempted-open >>"$CALLS"
  exit 1
fi
EOF
  chmod +x "$STUBS/systemctl"
  if "$FIRSTBOOT"; then return 1; fi
  called -x attempted-open
  [ -s "$SANDBOX/etc/nftables.conf" ]
  refute grep -Fq 'ip saddr 10.10.1.0/24 tcp dport' "$SANDBOX/etc/nftables.conf" || { echo 'contract:rollback'; return 1; }
  [ ! -e "$SANDBOX/var/lib/wlb/firstboot.done" ]
}

@test "wycofanie reguły firstboot HTTP" {
  # #251, #340
  contract_rollback 0
}

@test "wycofanie reguły firstboot HTTPS" {
  # #251, #340
  contract_rollback 1
}

@test "awaria po otwarciu huba, przed firstboot.done, zamyka bramkę (trap, #251)" {
  cat >"$STUBS/date" <<EOF
#!/usr/bin/env bash
n=\$(cat "$BATS_TEST_TMPDIR/date-calls" 2>/dev/null || echo 0)
n=\$((n + 1))
echo "\$n" >"$BATS_TEST_TMPDIR/date-calls"
# 1. wywołanie: marker audytu; 2. (przed firstboot.done): wymuszamy błąd zapisu
[[ \$n -eq 2 ]] && exit 1
exec /bin/date "\$@"
EOF
  chmod +x "$STUBS/date"
  run "$FIRSTBOOT"
  [ "$status" -ne 0 ]
  refute grep -Fq 'ip saddr 10.10.1.0/24 tcp dport' "$SANDBOX/etc/nftables.conf"
  [ ! -e "$SANDBOX/var/lib/wlb/firstboot.done" ]
}

# --- TLS do SIEM (#6) ------------------------------------------------------------------------

siem_env() { # siem_env KLUCZ=WARTOŚĆ... — nadpisuje lub dopisuje zmienne w lab.env
  local kv
  for kv in "$@"; do
    sed -i "/^${kv%%=*}=/d" "$SANDBOX/etc/wlb/lab.env"
    echo "$kv" >>"$SANDBOX/etc/wlb/lab.env"
  done
}

@test "SIEM TLS: brak certyfikatu CA przerywa konfigurację (fail-secure)" {
  rm "$SANDBOX/etc/wlb/siem-ca.pem"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"brak certyfikatu CA SIEM /etc/wlb/siem-ca.pem"* ]]
  [ ! -e "$SANDBOX/etc/rsyslog.d/60-wlb-siem.conf" ]
}

@test "SIEM TLS: certyfikat CA poza /etc/wlb/*.pem jest odrzucany (AppArmor rsyslogd)" {
  mkdir -p "$SANDBOX/etc/ssl"
  touch "$SANDBOX/etc/ssl/siem-ca.pem"
  siem_env SIEM_CA_CERT=/etc/ssl/siem-ca.pem
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"certyfikat CA musi leżeć w /etc/wlb/*.pem (AppArmor rsyslogd)"* ]]
}

@test "SIEM TLS: nieczytelny certyfikat CA przerywa konfigurację" {
  # HUB_TLS=0, by openssl 1 trafiał w ścieżkę SIEM CA, nie w wcześniejszą walidację certu huba (#18)
  echo 'HUB_TLS=0' >>"$SANDBOX/etc/wlb/lab.env"
  stub openssl 1
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"SIEM_TLS=1: /etc/wlb/siem-ca.pem nie jest poprawnym certyfikatem PEM"* ]]
}

@test "SIEM TLS: brak modułu lmnsd_gtls przerywa konfigurację" {
  rm "$SANDBOX/usr/lib/x86_64-linux-gnu/rsyslog/lmnsd_gtls.so"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"brak modułu TLS rsyslog (lmnsd_gtls.so, pakiet rsyslog-gnutls)"* ]]
}

@test "SIEM TLS: adres IP bez SIEM_TLS_NAME przerywa konfigurację" {
  sed -i '/^SIEM_TLS_NAME=/d' "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"SIEM_HOST=10.40.0.20 to adres IP — ustaw SIEM_TLS_NAME"* ]]
}

@test "SIEM TLS: nazwa serwera domyślnie z SIEM_HOST, gdy to nazwa DNS" {
  sed -i '/^SIEM_TLS_NAME=/d' "$SANDBOX/etc/wlb/lab.env"
  siem_env SIEM_HOST=siem.gumed.local
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  grep -q 'StreamDriverPermittedPeers="siem.gumed.local"' "$SANDBOX/etc/rsyslog.d/60-wlb-siem.conf"
}

@test "SIEM TLS: nieprawidłowa nazwa serwera i UDP są odrzucane" {
  siem_env 'SIEM_TLS_NAME="siem.local\" x=\"1"'
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"nieprawidłowe SIEM_TLS_NAME"* ]]
  siem_env SIEM_TLS_NAME=siem.wlb.local SIEM_PROTOCOL=udp
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"SIEM_TLS=1 wymaga SIEM_PROTOCOL=tcp"* ]]
}

@test "SIEM_TLS=0: bez TLS, port 514 i wyraźne ostrzeżenie" {
  siem_env SIEM_TLS=0
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  grep -q 'target="10.40.0.20" port="514" protocol="tcp"' "$SANDBOX/etc/rsyslog.d/60-wlb-siem.conf"
  refute grep -q StreamDriver "$SANDBOX/etc/rsyslog.d/60-wlb-siem.conf"
  [[ $output == *"uwaga: SIEM_TLS=0 — logi (polecenia badaczy, loginy, eksporty) idą do SIEM otwartym tekstem"* ]]
  calls | grep -q "logger -t wlb-firstboot -- uwaga: SIEM_TLS=0"
}

@test "SIEM_TLS: wartość inna niż 0/1 jest odrzucana" {
  siem_env SIEM_TLS=tak
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"SIEM_TLS musi być 0 albo 1, jest 'tak'"* ]]
}

# --- Limity zasobów badaczy (#30) --------------------------------------------------------------

meminfo() { # meminfo MiB — MemTotal w piaskownicy
  mkdir -p "$SANDBOX/proc"
  printf 'MemTotal:       %d kB\nMemFree:        1000 kB\n' $(($1 * 1024)) >"$SANDBOX/proc/meminfo"
}
limits() { cat "$SANDBOX/opt/tljh/config/jupyterhub_config.d/60-wlb-limits.py"; }
slice_conf() { cat "$SANDBOX/etc/systemd/system/wlb-badacze.slice.d/50-wlb-limits.conf"; }
session_override() { cat "$SANDBOX/opt/tljh/config/jupyterhub_config.d/11-wlb-session.py"; }
lab_env() { # lab_env KLUCZ=WARTOŚĆ...
  local kv
  for kv in "$@"; do echo "$kv" >>"$SANDBOX/etc/wlb/lab.env"; done
}

@test "limity: 16 GiB / 8 vCPU, jeden badacz (domyślnie) — rezerwa 3 GiB, cała pula i wszystkie vCPU" {
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  slice_conf | grep -qx 'MemoryMax=13312M'
  limits | grep -qx 'c.SystemdSpawner.mem_limit = "13312M"'
  limits | grep -qx 'c.SystemdSpawner.cpu_limit = float("8")'
  limits | grep -q '"TasksMax": "2048"'
  limits | grep -q '"OOMScoreAdjust": "500"'
  limits | grep -q '"OOMPolicy": "continue"'
  calls | grep -qx 'systemctl daemon-reload'
  [[ $output == *"limity: RAM 16384 MiB, rezerwa 3072 MiB, badacze razem 13312 MiB (1 równolegle); na badacza 13312 MiB, CPU 8, procesy 2048"* ]]
  python3 -c "import ast,sys; ast.parse(open(sys.argv[1]).read())" "$SANDBOX/opt/tljh/config/jupyterhub_config.d/60-wlb-limits.py"
}

@test "limit sesji: MAX_SESSION_HOURS=48 -> cull.max_age + TTL ciasteczka/tokenu spojnie (#78)" {
  lab_env MAX_SESSION_HOURS=48
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  calls | grep -qx 'tljh-config set services.cull.max_age 172800'
  session_override | grep -qx 'c.JupyterHub.oauth_token_expires_in = 172800'
  session_override | grep -qx 'c.JupyterHub.cookie_max_age_days = 2.000000'
  [[ $output == *"limit sesji: 48 h (172800 s)"* ]]
  python3 -c "import ast,sys; ast.parse(open(sys.argv[1]).read())" "$SANDBOX/opt/tljh/config/jupyterhub_config.d/11-wlb-session.py"
}

@test "limit sesji: domyslnie (bez MAX_SESSION_HOURS) brak override i ZADNEGO set cull.max_age (#78)" {
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  [ ! -e "$SANDBOX/opt/tljh/config/jupyterhub_config.d/11-wlb-session.py" ]
  # na pierwszym starcie bez wydłużenia firstboot nie dotyka cull.max_age w ogóle (nie tylko ≠172800)
  refute called 'services\.cull\.max_age'
}

@test "limit sesji: MAX_SESSION_HOURS niepoprawne (zakres, zera wiodące, nieliczba) -> blad firstboot (#78)" {
  # 0/49/99 poza zakresem; 012/08 zera wiodące (wcześniej 012 przechodziło jako ósemkowe 10 h!);
  # abc/48h nieliczba. Każde MUSI zostać odrzucone czytelnym die, przed modyfikacją systemu.
  for bad in 0 49 99 012 08 abc 48h; do
    sed -i '/^MAX_SESSION_HOURS=/d' "$SANDBOX/etc/wlb/lab.env"
    echo "MAX_SESSION_HOURS=$bad" >>"$SANDBOX/etc/wlb/lab.env"
    run "$FIRSTBOOT"
    [ "$status" -ne 0 ] || {
      echo "NIE odrzucono wartości: '$bad'"
      false
    }
    [[ $output == *"MAX_SESSION_HOURS musi być liczbą 1–48"* ]] || {
      echo "zły komunikat dla '$bad': $output"
      false
    }
  done
}

@test "limit sesji: --force po usunięciu MAX_SESSION_HOURS cofa wydłużenie do domyślnego (#78)" {
  SESSION_D=$SANDBOX/opt/tljh/config/jupyterhub_config.d/11-wlb-session.py
  lab_env MAX_SESSION_HOURS=48
  "$FIRSTBOOT" >/dev/null
  [ -e "$SESSION_D" ]
  calls | grep -qx 'tljh-config set services.cull.max_age 172800'
  # badacz kończy wniosek: administrator usuwa wydłużenie z lab.env i odpala firstboot --force
  sed -i '/^MAX_SESSION_HOURS=/d' "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT" --force
  [ "$status" -eq 0 ]
  [ ! -e "$SESSION_D" ]                                                # nadpisanie TTL skasowane
  calls | grep -qx 'tljh-config set services.cull.max_age 43200'      # cull.max_age wrócił do domyślnego
  [[ $output == *"cofnięto wydłużenie"* ]]                            # ślad w logu
}

@test "limity: duża VM — rezerwa 10% RAM" {
  meminfo 65536
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  slice_conf | grep -qx 'MemoryMax=58983M'
  limits | grep -qx 'c.SystemdSpawner.mem_limit = "58983M"'
}

@test "limity: kilku badaczy na VM (RESEARCHERS_PER_VM) dzieli pulę i vCPU" {
  lab_env RESEARCHERS_PER_VM=4
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  slice_conf | grep -qx 'MemoryMax=13312M'
  limits | grep -qx 'c.SystemdSpawner.mem_limit = "3328M"'
  limits | grep -qx 'c.SystemdSpawner.cpu_limit = float("2")'
  [[ $output == *"(4 równolegle); na badacza 3328 MiB, CPU 2"* ]]
}

@test "limity: 1 vCPU — co najmniej jeden rdzeń na badacza" {
  stub nproc 0 1
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  limits | grep -qx 'c.SystemdSpawner.cpu_limit = float("1")'
}

@test "limity: nadpisania z lab.env" {
  lab_env SYSTEM_MEM_RESERVE=4G RESEARCHER_MEM_LIMIT=8192M RESEARCHER_CPU_LIMIT=1.5 RESEARCHER_TASKS_MAX=512
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  slice_conf | grep -qx 'MemoryMax=12288M'
  limits | grep -qx 'c.SystemdSpawner.mem_limit = "8192M"'
  limits | grep -qx 'c.SystemdSpawner.cpu_limit = float("1.5")'
  limits | grep -q '"TasksMax": "512"'
}

@test "limity: za mała VM przerywa konfigurację" {
  meminfo 3584
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"za mało pamięci dla badaczy: 3584 MiB RAM, rezerwa 3072 MiB"* ]]
}

@test "limity: nieprawidłowe wartości w lab.env są odrzucane" {
  lab_env RESEARCHER_MEM_LIMIT=8GB
  run "$FIRSTBOOT"
  [ "$status" -ne 0 ]
  [[ $output == *"RESEARCHER_MEM_LIMIT: nieprawidłowy rozmiar '8GB'"* ]]
  sed -i '/^RESEARCHER_MEM_LIMIT=/d' "$SANDBOX/etc/wlb/lab.env"

  lab_env RESEARCHER_MEM_LIMIT=20G
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"RESEARCHER_MEM_LIMIT=20G większe niż pula badaczy (13312 MiB)"* ]]
  sed -i '/^RESEARCHER_MEM_LIMIT=/d' "$SANDBOX/etc/wlb/lab.env"

  lab_env RESEARCHER_CPU_LIMIT=dwa
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"nieprawidłowe RESEARCHER_CPU_LIMIT: 'dwa'"* ]]
  sed -i '/^RESEARCHER_CPU_LIMIT=/d' "$SANDBOX/etc/wlb/lab.env"

  lab_env RESEARCHER_TASKS_MAX=10
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"RESEARCHER_TASKS_MAX musi być liczbą >= 64, jest '10'"* ]]
  sed -i '/^RESEARCHER_TASKS_MAX=/d' "$SANDBOX/etc/wlb/lab.env"

  lab_env RESEARCHERS_PER_VM=0
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"RESEARCHERS_PER_VM musi być liczbą 1–64, jest '0'"* ]]
}

# --- Uwierzytelnianie: native / OIDC (#18) ---------------------------------------------------

oidc_env() {
  cat >>"$SANDBOX/etc/wlb/lab.env" <<EOF
AUTH_MODE=oidc
OIDC_CLIENT_ID=klient-wlb
OIDC_CLIENT_SECRET=sekret-123
OIDC_AUTHORIZE_URL=https://login.example.com/oauth2/authorize
OIDC_TOKEN_URL=https://login.example.com/oauth2/token
OIDC_USERDATA_URL=https://login.example.com/oauth2/userinfo
OIDC_CALLBACK_URL=https://portal.wlb.local/hub/oauth_callback
OIDC_ALLOWED_GROUPS=wlb-lab01
EOF
}
authconf() { cat "$SANDBOX/opt/tljh/config/jupyterhub_config.d/70-wlb-auth.py"; }

@test "AUTH_MODE native (domyślnie): bez pliku OIDC" {
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  [ ! -e "$SANDBOX/opt/tljh/config/jupyterhub_config.d/70-wlb-auth.py" ]
  [[ $output == *"uwierzytelnianie: native"* ]]
}

@test "AUTH_MODE oidc: poprawny config GenericOAuthenticator (grupy, bez allow_all)" {
  oidc_env
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  python3 -m py_compile "$SANDBOX/opt/tljh/config/jupyterhub_config.d/70-wlb-auth.py"
  authconf | grep -qx "c.JupyterHub.authenticator_class = 'generic-oauth'"
  authconf | grep -qx "c.GenericOAuthenticator.client_id = 'klient-wlb'"
  authconf | grep -qx "c.GenericOAuthenticator.authorize_url = 'https://login.example.com/oauth2/authorize'"
  authconf | grep -qx "c.GenericOAuthenticator.oauth_callback_url = 'https://portal.wlb.local/hub/oauth_callback'"
  authconf | grep -qxF "c.GenericOAuthenticator.scope = ['openid', 'email', 'profile']"
  authconf | grep -qx "c.GenericOAuthenticator.username_claim = 'preferred_username'"
  authconf | grep -qx "c.GenericOAuthenticator.allow_all = False"
  authconf | grep -qxF "c.GenericOAuthenticator.allowed_groups = ['wlb-lab01']"
  # oauthenticator 17: grupy wymagają manage_groups; claim_groups_key przestarzały (#18)
  authconf | grep -qx "c.GenericOAuthenticator.manage_groups = True"
  authconf | grep -qx "c.GenericOAuthenticator.auth_state_groups_key = 'oauth_user.groups'"
  refute grep -q "claim_groups_key" "$SANDBOX/opt/tljh/config/jupyterhub_config.d/70-wlb-auth.py"
  [ "$(stat -c %a "$SANDBOX/opt/tljh/config/jupyterhub_config.d/70-wlb-auth.py")" = 600 ]
  [[ $output == *"uwierzytelnianie: OIDC"* ]]
}

@test "AUTH_MODE oidc: grupy IdP zamiast allow_all" {
  oidc_env
  cat >>"$SANDBOX/etc/wlb/lab.env" <<'EOF'
OIDC_ALLOWED_GROUPS="wlb-lab01, wlb-wszyscy"
OIDC_ADMIN_GROUPS=wlb-admini
OIDC_USERNAME_CLAIM=email
EOF
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  authconf | grep -qxF "c.GenericOAuthenticator.allowed_groups = ['wlb-lab01', 'wlb-wszyscy']"
  authconf | grep -qxF "c.GenericOAuthenticator.admin_groups = ['wlb-admini']"
  authconf | grep -qx "c.GenericOAuthenticator.username_claim = 'email'"
  refute grep -q "allow_all = True" "$SANDBOX/opt/tljh/config/jupyterhub_config.d/70-wlb-auth.py"
}

@test "AUTH_MODE oidc: brak lub puste grupy przerywa przed zmianą (P0 z audytu #18)" {
  local groups
  for groups in "" " , ,  " ","; do
    oidc_env
    echo "OIDC_ALLOWED_GROUPS=\"$groups\"" >>"$SANDBOX/etc/wlb/lab.env"
    run "$FIRSTBOOT"
    [ "$status" -eq 1 ]
    [[ $output == *"wymagane niepuste OIDC_ALLOWED_GROUPS"* ]]
    [ ! -e "$SANDBOX/opt/tljh/config/jupyterhub_config.d/70-wlb-auth.py" ]
    # walidacja przed zmianą zapory i huba (fail-secure)
    refute grep -q "^nft" "$CALLS"
  done
}

@test "AUTH_MODE oidc: wygenerowany config ładuje się w oauthenticator 17 (#18)" {
  python3 -c 'import oauthenticator' 2>/dev/null || skip "brak oauthenticator (ci/requirements-unit.txt)"
  oidc_env
  echo "OIDC_ADMIN_GROUPS=wlb-admini" >>"$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  run python3 - "$SANDBOX/opt/tljh/config/jupyterhub_config.d/70-wlb-auth.py" <<'PY'
import sys
from traitlets.config import Config
from oauthenticator.generic import GenericOAuthenticator
c = Config()
exec(open(sys.argv[1]).read(), {"get_config": lambda: c})
a = GenericOAuthenticator(config=c)
assert a.allow_all is False and a.allowed_groups == {"wlb-lab01"} and a.manage_groups
print("OK", a.auth_state_groups_key)
PY
  [ "$status" -eq 0 ]
  [[ $output == *"OK oauth_user.groups"* ]]
}

@test "AUTH_MODE oidc: brak wymaganej zmiennej przerywa (fail-secure)" {
  oidc_env
  sed -i '/^OIDC_CLIENT_SECRET=/d' "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"brak wymaganej zmiennej OIDC_CLIENT_SECRET"* ]]
  [ ! -e "$SANDBOX/opt/tljh/config/jupyterhub_config.d/70-wlb-auth.py" ]
}

@test "AUTH_MODE oidc: punkty końcowe i callback muszą być https" {
  oidc_env
  sed -i 's#^OIDC_AUTHORIZE_URL=.*#OIDC_AUTHORIZE_URL=http://login.example.com/oauth2/authorize#' "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"punkty końcowe OIDC muszą być https"* ]]
  sed -i 's#^OIDC_AUTHORIZE_URL=.*#OIDC_AUTHORIZE_URL=https://login.example.com/oauth2/authorize#' "$SANDBOX/etc/wlb/lab.env"
  sed -i 's#^OIDC_CALLBACK_URL=.*#OIDC_CALLBACK_URL=http://portal.wlb.local/hub/oauth_callback#' "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"OIDC_CALLBACK_URL musi być https"* ]]
}

@test "AUTH_MODE oidc: discovery /.well-known/openid-configuration uzupełnia endpointy i generuje config (#288)" {
  stub curl 0 '{"authorization_endpoint": "https://auth.example.com/oauth2/v2.0/auth", "token_endpoint": "https://auth.example.com/oauth2/v2.0/token", "userinfo_endpoint": "https://auth.example.com/oidc/userinfo"}'
  cat >>"$SANDBOX/etc/wlb/lab.env" <<EOF
AUTH_MODE=oidc
OIDC_CLIENT_ID=klient-wlb
OIDC_CLIENT_SECRET=sekret-123
OIDC_DISCOVERY_URL=https://login.microsoftonline.com/tenant/v2.0/.well-known/openid-configuration
OIDC_CALLBACK_URL=https://portal.wlb.local/hub/oauth_callback
OIDC_ALLOWED_GROUPS=wlb-lab01
EOF
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  authconf | grep -qx "c.GenericOAuthenticator.authorize_url = 'https://auth.example.com/oauth2/v2.0/auth'"
  authconf | grep -qx "c.GenericOAuthenticator.token_url = 'https://auth.example.com/oauth2/v2.0/token'"
  authconf | grep -qx "c.GenericOAuthenticator.userdata_url = 'https://auth.example.com/oidc/userinfo'"
}

@test "AUTH_MODE oidc: discovery wymaga https (fail-secure, #288)" {
  cat >>"$SANDBOX/etc/wlb/lab.env" <<EOF
AUTH_MODE=oidc
OIDC_CLIENT_ID=klient-wlb
OIDC_CLIENT_SECRET=sekret-123
OIDC_DISCOVERY_URL=http://insecure.example.com/.well-known/openid-configuration
OIDC_CALLBACK_URL=https://portal.wlb.local/hub/oauth_callback
OIDC_ALLOWED_GROUPS=wlb-lab01
EOF
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"OIDC_DISCOVERY_URL musi być https"* ]]
}

@test "AUTH_MODE oidc: błąd pobierania discovery przerywa konfigurację (fail-secure, #288)" {
  stub curl 1 ""
  cat >>"$SANDBOX/etc/wlb/lab.env" <<EOF
AUTH_MODE=oidc
OIDC_CLIENT_ID=klient-wlb
OIDC_CLIENT_SECRET=sekret-123
OIDC_DISCOVERY_URL=https://login.microsoftonline.com/tenant/v2.0/.well-known/openid-configuration
OIDC_CALLBACK_URL=https://portal.wlb.local/hub/oauth_callback
OIDC_ALLOWED_GROUPS=wlb-lab01
EOF
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"błąd pobierania OIDC discovery"* ]]
}

@test "AUTH_MODE: wartość inna niż native/entra/oidc jest odrzucana" {
  echo "AUTH_MODE=ldap" >>"$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"AUTH_MODE musi być native, entra albo oidc, jest 'ldap'"* ]]
}

# --- AUTH_MODE=entra: Entra ID, login z rejestru (tid, oid) -> konto, rola aplikacji (#18) ---------
ENTRA_TID=3f1c2b4a-0000-4000-8000-000000000001

entra_env() {
  install -d "$SANDBOX/etc/wlb"
  cat >"$SANDBOX/etc/wlb/entra-accounts" <<EOF
# tid oid konto
$ENTRA_TID 9a8b7c6d-0000-4000-8000-0000000000a1 u01
$ENTRA_TID 9a8b7c6d-0000-4000-8000-0000000000a2 a01
EOF
  chmod 0600 "$SANDBOX/etc/wlb/entra-accounts"
  cat >>"$SANDBOX/etc/wlb/lab.env" <<EOF
AUTH_MODE=entra
ENTRA_TENANT_ID=$ENTRA_TID
ENTRA_REQUIRED_ROLE=WLB.Lab.lab-test01
OIDC_CLIENT_ID=6c3e2f10-0000-4000-8000-0000000000c1
OIDC_CLIENT_SECRET=sekret-123
OIDC_CALLBACK_URL=https://portal.wlb.local/hub/oauth_callback
EOF
  export WLB_ENTRA_ACCOUNTS_TOOL="$BATS_TEST_DIRNAME/../../ansible/roles/tljh/files/wlb_entra_accounts.py"
  WLB_ENTRA_ACCOUNTS_OWNER=$(id -u)
  export WLB_ENTRA_ACCOUNTS_OWNER
}

@test "AUTH_MODE entra: config WlbEntraAuthenticator, konta i hasła Native bez zmian" {
  fake_hub_user
  entra_env
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  python3 -m py_compile "$SANDBOX/opt/tljh/config/jupyterhub_config.d/70-wlb-auth.py"
  authconf | grep -qx "sys.path.insert(0, '/opt/wlb/hub')"
  authconf | grep -qx "c.JupyterHub.authenticator_class = WlbEntraAuthenticator"
  authconf | grep -qx "c.WlbEntraAuthenticator.tenant_id = '$ENTRA_TID'"
  authconf | grep -qx "c.WlbEntraAuthenticator.required_role = 'WLB.Lab.lab-test01'"
  authconf | grep -qx "c.WlbEntraAuthenticator.accounts_file = '/etc/wlb/entra-accounts'"
  authconf | grep -qx "c.WlbEntraAuthenticator.allow_all = False"
  refute grep -qE "username_claim|allowed_users|admin_groups" "$SANDBOX/opt/tljh/config/jupyterhub_config.d/70-wlb-auth.py"
  [ "$(stat -c %a "$SANDBOX/opt/tljh/config/jupyterhub_config.d/70-wlb-auth.py")" = 600 ]
  [[ $output == *"uwierzytelnianie: Entra ID (tenant $ENTRA_TID, rola WLB.Lab.lab-test01)"* ]]
  # nieinwazyjnie: konta stanowiskowe dalej zakładane tym samym narzędziem (hasła Native = droga powrotu)
  [ -e "$HUBDB/a01" ]
  [ -e "$HUBDB/u01" ]
}

@test "AUTH_MODE entra: wygenerowany config ładuje WlbEntraAuthenticator (oauthenticator 17)" {
  python3 -c 'import oauthenticator' 2>/dev/null || skip "brak oauthenticator (ci/requirements-unit.txt)"
  entra_env
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  local mods="$BATS_TEST_DIRNAME/../../ansible/roles/tljh/files"
  run python3 - "$SANDBOX/opt/tljh/config/jupyterhub_config.d/70-wlb-auth.py" "$mods" <<'PY'
import sys
from traitlets.config import Config
src = open(sys.argv[1]).read().replace("/opt/wlb/hub", sys.argv[2])
c = Config()
ns = {"get_config": lambda: c}
exec(src, ns)
a = c.JupyterHub.authenticator_class(config=c)
assert a.allow_all is False and a.manage_groups is False and a.refresh_pre_spawn
print("OK", a.authorize_url)
PY
  [ "$status" -eq 0 ]
  [[ $output == *"OK https://login.microsoftonline.com/$ENTRA_TID/oauth2/v2.0/authorize"* ]]
}

@test "AUTH_MODE entra: brak wymaganej zmiennej przerywa przed zmianą" {
  local v
  for v in ENTRA_TENANT_ID ENTRA_REQUIRED_ROLE OIDC_CLIENT_ID OIDC_CLIENT_SECRET OIDC_CALLBACK_URL; do
    entra_env
    sed -i "/^${v}=/d" "$SANDBOX/etc/wlb/lab.env"
    run "$FIRSTBOOT"
    [ "$status" -eq 1 ]
    [[ $output == *"AUTH_MODE=entra: brak wymaganej zmiennej ${v}"* ]]
    [ ! -e "$SANDBOX/opt/tljh/config/jupyterhub_config.d/70-wlb-auth.py" ]
    refute grep -q "^nft" "$CALLS"
  done
}

@test "AUTH_MODE entra: walidacja tenantu, roli i callbacku" {
  entra_env
  sed -i 's/^ENTRA_TENANT_ID=.*/ENTRA_TENANT_ID=gumed.onmicrosoft.com/' "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"ENTRA_TENANT_ID musi być identyfikatorem GUID"* ]]
  sed -i "s/^ENTRA_TENANT_ID=.*/ENTRA_TENANT_ID=$ENTRA_TID/; s/^ENTRA_REQUIRED_ROLE=.*/ENTRA_REQUIRED_ROLE='rola; rm -rf'/" "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"ENTRA_REQUIRED_ROLE musi być wartością roli aplikacji"* ]]
  sed -i "s/^ENTRA_REQUIRED_ROLE=.*/ENTRA_REQUIRED_ROLE=WLB.Lab.lab-test01/; s#^OIDC_CALLBACK_URL=.*#OIDC_CALLBACK_URL=http://portal.wlb.local/hub/oauth_callback#" "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"OIDC_CALLBACK_URL musi mieć postać https://<portal>/hub/oauth_callback"* ]]
  sed -i "s#^OIDC_CALLBACK_URL=.*#OIDC_CALLBACK_URL=https://a.example/x?/hub/oauth_callback#" "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"OIDC_CALLBACK_URL musi mieć postać"* ]]
}

@test "AUTH_MODE entra: rejestr brakujący, zbyt szeroko dostępny albo błędny przerywa" {
  entra_env
  chmod 0644 "$SANDBOX/etc/wlb/entra-accounts"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"rejestr /etc/wlb/entra-accounts ma zbyt szerokie prawa (644)"* ]]
  chmod 0600 "$SANDBOX/etc/wlb/entra-accounts"
  # oczekiwany właściciel inny niż faktyczny (testy w CI biegną jako root, lokalnie jako użytkownik)
  WLB_ENTRA_ACCOUNTS_OWNER=$(($(id -u) + 1)) run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"rejestr /etc/wlb/entra-accounts musi należeć do root"* ]]
  echo "3f1c2b4a-0000-4000-8000-000000000002 9a8b7c6d-0000-4000-8000-0000000000a3 u02" >>"$SANDBOX/etc/wlb/entra-accounts"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"wiersz 4: tid spoza tenantu"* ]]
  [[ $output == *"rejestr przypisań /etc/wlb/entra-accounts niepoprawny"* ]]
  rm "$SANDBOX/etc/wlb/entra-accounts"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"brak rejestru przypisań /etc/wlb/entra-accounts"* ]]
  [ ! -e "$SANDBOX/opt/tljh/config/jupyterhub_config.d/70-wlb-auth.py" ]
}

@test "AUTH_MODE entra -> native: powrót usuwa config Entra (rollback, RB-entra)" {
  entra_env
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  [ -e "$SANDBOX/opt/tljh/config/jupyterhub_config.d/70-wlb-auth.py" ]
  sed -i 's/^AUTH_MODE=entra/AUTH_MODE=native/' "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT" --force
  [ "$status" -eq 0 ]
  [ ! -e "$SANDBOX/opt/tljh/config/jupyterhub_config.d/70-wlb-auth.py" ]
  [[ $output == *"uwierzytelnianie: native"* ]]
}

# --- Zmiana AUTH_MODE: odwołanie poświadczeń i powiązania kont (przegląd #330) -------------------
bindings() { echo "$SANDBOX/workspace/.wlb-hub/entra-bindings"; }

@test "AUTH_MODE native bez zmiany: bez odwołania poświadczeń, stan zapisany" {
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  refute grep -q "wlb-hub-revoke" "$CALLS"
  [ "$(cat "$SANDBOX/workspace/.wlb-hub/auth-mode")" = native ]
  [ ! -e "$(bindings)" ]
}

@test "native -> entra: odwołanie wszystkich poświadczeń i pusty plik powiązań przed otwarciem huba" {
  entra_env
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  grep -qx "wlb-hub-revoke --all" "$CALLS"
  [[ $output == *"zmiana native -> entra — odwołano ciasteczka i tokeny"* ]]
  [ "$(cat "$(bindings)")" = "{}" ]
  [ "$(stat -c %a "$(bindings)")" = 600 ]
  [ "$(cat "$SANDBOX/workspace/.wlb-hub/auth-mode")" = entra ]
  # odwołanie przed otwarciem portu huba (ostatnie ładowanie zapory)
  revoke_line=$(grep -n "wlb-hub-revoke" "$CALLS" | head -1 | cut -d: -f1)
  open_line=$(grep -n "^nft" "$CALLS" | tail -1 | cut -d: -f1)
  [ "$revoke_line" -lt "$open_line" ]
}

@test "entra -> entra (--force): bez ponownego odwołania, powiązania zachowane" {
  entra_env
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  echo '{"u01": "t o"}' >"$(bindings)"
  : >"$CALLS"
  run "$FIRSTBOOT" --force
  [ "$status" -eq 0 ]
  refute grep -q "wlb-hub-revoke" "$CALLS"
  [ "$(cat "$(bindings)")" = '{"u01": "t o"}' ]
}

@test "entra bez pliku powiązań po wcześniejszym entra przerywa przed zmianą (utrata/niepełne odtworzenie)" {
  entra_env
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  rm "$(bindings)"
  : >"$CALLS"
  run "$FIRSTBOOT" --force
  [ "$status" -eq 1 ]
  [[ $output == *"brak /workspace/.wlb-hub/entra-bindings — odtwórz go z kopii razem z bazą huba albo zainicjuj świadomie"* ]]
  [ ! -e "$(bindings)" ]
  refute grep -q "wlb-hub-revoke" "$CALLS"
  refute grep -q "^nft" "$CALLS"
}

@test "WLB_ENTRA_REINIT=1: odwołanie, nowy pusty plik, stary zachowany jako dowód" {
  entra_env
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  echo '{"u01": "t a"}' >"$(bindings)"
  : >"$CALLS"
  WLB_ENTRA_REINIT=1 run "$FIRSTBOOT" --force
  [ "$status" -eq 0 ]
  grep -qx "wlb-hub-revoke --all" "$CALLS"
  [ "$(cat "$(bindings)")" = "{}" ]
  grep -q '"u01": "t a"' "$(bindings)".przed-reinit-*
}

@test "entra -> native (rollback): odwołanie sesji Entra, powiązania zostają na powrót" {
  entra_env
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  echo '{"u01": "t a"}' >"$(bindings)"
  sed -i 's/^AUTH_MODE=entra/AUTH_MODE=native/' "$SANDBOX/etc/wlb/lab.env"
  : >"$CALLS"
  run "$FIRSTBOOT" --force
  [ "$status" -eq 0 ]
  grep -qx "wlb-hub-revoke --all" "$CALLS"
  [ "$(cat "$SANDBOX/workspace/.wlb-hub/auth-mode")" = native ]
  [ "$(cat "$(bindings)")" = '{"u01": "t a"}' ]
}

@test "błąd odwołania poświadczeń przerywa firstboot, hub nie zostaje otwarty, stan bez zmiany" {
  entra_env
  stub wlb-hub-revoke 1
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"nie udało się odwołać poświadczeń sprzed zmiany — hub zatrzymany"* ]]
  [ ! -e "$SANDBOX/workspace/.wlb-hub/auth-mode" ]
  refute grep -Fq 'ip saddr 10.10.1.0/24 tcp dport' "$SANDBOX/etc/nftables.conf"
}

# --- Instalacja pakietów przez badacza (#23, IMG-004) ---------------------------------------

pkg_mode() { # pkg_mode deny|mirror|'' — ustawia (lub usuwa) przełącznik w lab.env
  sed -i '/^RESEARCHER_PACKAGE_INSTALL=/d' "$SANDBOX/etc/wlb/lab.env"
  [[ -n ${1:-} ]] && echo "RESEARCHER_PACKAGE_INSTALL=$1" >>"$SANDBOX/etc/wlb/lab.env"
  return 0
}
hub_env() { cat "$SANDBOX/opt/tljh/config/jupyterhub_config.d/50-wlb-lab.py"; }

@test "RESEARCHER_PACKAGE_INSTALL: wartość inna niż deny/mirror jest odrzucana" {
  pkg_mode zgoda
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"RESEARCHER_PACKAGE_INSTALL musi być deny albo mirror, jest 'zgoda' (IMG-004)"* ]]
  [ ! -e "$SANDBOX/etc/pip.conf" ]
  [ ! -e "$SANDBOX/var/lib/wlb/firstboot.done" ]
}

@test "deny bez przełącznika (domyślnie): obraz realizuje zakaz z §24.c" {
  pkg_mode ''
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  [ ! -e "$SANDBOX/etc/pip.conf" ]
  grep -q 'options(repos = character(0))' "$SANDBOX/etc/wlb/r-repos.R"
  grep -qx 'PYTHONNOUSERSITE=1' "$SANDBOX/etc/environment"
  hub_env | grep -q '"PYTHONNOUSERSITE": "1"'
  grep -q 'Tryb: \*\*zakaz\*\*' "$SANDBOX/docs/pakiety.md"
  [[ $output == *"instalacja pakietów przez badacza: deny (IMG-004)"* ]]
}

@test "deny sygnalizuje sprzeczności w lab.env: mirrory ustawione i proxy w EGRESS_ALLOW" {
  pkg_mode deny
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  [[ $output == *"deny, ale lab.env ustawia PYPI_INDEX_URL/CRAN_MIRROR_URL — mirrory będą zignorowane"* ]]
  [[ $output == *"tryb deny, ale proxy pozostaje w EGRESS_ALLOW"* ]]
}

@test "mirror bez adresu mirrora przerywa konfigurację (fail-secure, IMG-004)" {
  pkg_mode mirror
  sed -i '/^PYPI_INDEX_URL=/d' "$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"mirror wymaga kuratorowanego PYPI_INDEX_URL (IMG-004)"* ]]
  [ ! -e "$SANDBOX/etc/pip.conf" ]
  sed -i '/^CRAN_MIRROR_URL=/d' "$SANDBOX/etc/wlb/lab.env"
  echo 'PYPI_INDEX_URL=https://pypi.wlb.local/simple' >>"$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -eq 1 ]
  [[ $output == *"mirror wymaga kuratorowanego CRAN_MIRROR_URL (IMG-004)"* ]]
  [ ! -e "$SANDBOX/etc/wlb/r-repos.R" ] || grep -q 'character(0)' "$SANDBOX/etc/wlb/r-repos.R"
}

@test "--force mirror -> deny sprząta po trybie lustrzanym" {
  "$FIRSTBOOT" >/dev/null # mirror z setupu
  [ -e "$SANDBOX/etc/pip.conf" ]
  pkg_mode deny
  run "$FIRSTBOOT" --force
  [ "$status" -eq 0 ]
  [ ! -e "$SANDBOX/etc/pip.conf" ]
  grep -q 'options(repos = character(0))' "$SANDBOX/etc/wlb/r-repos.R"
  grep -qx 'PYTHONNOUSERSITE=1' "$SANDBOX/etc/environment"
  hub_env | grep -q '"PYTHONNOUSERSITE": "1"'
}

@test "--force deny -> mirror przywraca ładowanie ~/.local" {
  pkg_mode deny
  "$FIRSTBOOT" >/dev/null
  grep -qx 'PYTHONNOUSERSITE=1' "$SANDBOX/etc/environment"
  pkg_mode mirror
  run "$FIRSTBOOT" --force
  [ "$status" -eq 0 ]
  grep -qx 'index-url = https://pypi.wlb.local/simple' "$SANDBOX/etc/pip.conf"
  refute grep -q 'PYTHONNOUSERSITE' "$SANDBOX/etc/environment"
  hub_env | grep -q '"https_proxy"'
  refute grep -q 'PYTHONNOUSERSITE' "$SANDBOX/opt/tljh/config/jupyterhub_config.d/50-wlb-lab.py"
}

@test "RESEARCHER_ACCOUNTS: błędny zapis i przepełnienie są odrzucane przed provisioningiem (#102)" {
  local value
  for value in 08 064 18446744073709551616 -1 abc; do
    lab_env RESEARCHER_ACCOUNTS="$value"
    : >"$CALLS"
    run "$FIRSTBOOT"
    [ "$status" -ne 0 ]
    [[ $output == *"RESEARCHER_ACCOUNTS musi być liczbą 0–64"* ]]
    refute called 'wlb-hub-user'
  done
}

# --- Metryki VM dla sieci monitoringu (#22) ---------------------------------------------------

@test "#22 metryki: MONITORING_CIDR=/32 stosuje ekspozycję dopiero po otwarciu portu huba" {
  lab_env MONITORING_CIDR=172.16.25.58/32
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  calls | grep -qx 'wlb-monitoring apply 172.16.25.58/32'
  # reguła portu 9100 żyje w osobnym pliku włączanym przez include — nie w głównym rulesecie
  grep -qF "include \"$SANDBOX/etc/nftables.d/*-wlb-*.nft\"" "$SANDBOX/etc/nftables.conf"
  grep -q '        jump monitoring_in' "$SANDBOX/etc/nftables.conf"
  grep -q 'chain monitoring_in {' "$SANDBOX/etc/nftables.conf"
  refute grep -q 'dport 9100' "$SANDBOX/etc/nftables.conf"
  [ -d "$SANDBOX/etc/nftables.d" ]
  # ekspozycja PO fazie 2: żaden restart zapory nie następuje po włączeniu nasłuchu
  local last_nft last_mon
  last_nft=$(grep -n 'systemctl restart nftables' "$CALLS" | tail -1 | cut -d: -f1)
  last_mon=$(grep -n 'wlb-monitoring apply' "$CALLS" | tail -1 | cut -d: -f1)
  ((last_nft < last_mon))
  # hub był już otwarty, gdy włączaliśmy metryki (błąd eksportera nie zabiera dostępu badaczom)
  grep -q 'ip saddr 10.10.1.0/24 tcp dport { 80, 443 } accept' "$SANDBOX/etc/nftables.conf"
}

@test "#22 metryki: bez MONITORING_CIDR nic się nie zmienia (żadnego wywołania)" {
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  refute called 'wlb-monitoring'
  [ ! -e "$SANDBOX/etc/nftables.d/50-wlb-monitoring.nft" ]
  [ ! -e "$SANDBOX/etc/systemd/system/prometheus-node-exporter.service.d/20-wlb-monitoring.conf" ]
  refute grep -q 'dport 9100' "$SANDBOX/etc/nftables.conf"
}

@test "#22 metryki: --force po usunięciu MONITORING_CIDR wyłącza pozostałą ekspozycję" {
  mkdir -p "$SANDBOX/etc/nftables.d" "$SANDBOX/etc/systemd/system/prometheus-node-exporter.service.d"
  echo 'add rule inet wlb monitoring_in ip saddr 172.16.25.58/32 tcp dport 9100 accept' \
    >"$SANDBOX/etc/nftables.d/50-wlb-monitoring.nft"
  touch "$SANDBOX/etc/systemd/system/prometheus-node-exporter.service.d/20-wlb-monitoring.conf"
  : >"$CALLS"
  run "$FIRSTBOOT" --force
  [ "$status" -eq 0 ]
  calls | grep -qx 'wlb-monitoring disable'
}

@test "#22 metryki: błąd wlb-monitoring nie zamyka huba i nie pomija reguł audytu" {
  touch "$SANDBOX/wlb-monitoring.fail"
  lab_env MONITORING_CIDR=172.16.25.58/32
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  [[ $output == *"BŁĄD: nie udało się wystawić metryk dla 172.16.25.58/32"* ]]
  # faza 2 zapory wykonała się przed ekspozycją metryk — dostęp do huba nie został zamknięty
  grep -q 'ip saddr 10.10.1.0/24 tcp dport { 80, 443 } accept' "$SANDBOX/etc/nftables.conf"
  # reguły audytu i znacznik zakończenia mimo błędu metryk (stan bezpieczny: tylko pętla)
  calls | grep -qx 'systemctl start wlb-audit-rules.service'
  [ -s "$SANDBOX/var/lib/wlb/firstboot.done" ]
}

@test "#22 metryki: niekanoniczny MONITORING_CIDR przerywa przed zmianą zapory" {
  local value
  for value in 0.0.0.0/1 192.0.2.58/24 010.000.000.001/32 172.16.25.58 172.16.25.0/33 \
    0.0.0.0/32 172.16.25.58/32,10.0.0.0/8; do
    sed -i '/^MONITORING_CIDR=/d' "$SANDBOX/etc/wlb/lab.env"
    lab_env MONITORING_CIDR="$value"
    : >"$CALLS"
    run "$FIRSTBOOT"
    [ "$status" -ne 0 ]
    [[ $output == *"MONITORING_CIDR='${value}'"* ]]
    [[ $output == *"kanonicznego adresu IPv4 z prefiksem /32"* || $output == *"0.0.0.0 nie identyfikuje"* ]]
    [ ! -e "$SANDBOX/etc/nftables.conf" ]
    [ ! -e "$SANDBOX/var/lib/wlb/firstboot.done" ]
    refute called 'wlb-monitoring'
  done
}

# contract_rules TLS HUB_PORTS: wspólna kontrola wyniku firstboot dla dwóch wariantów.
contract_rules() {
  local tls=$1 ports=$2 nftcfg="$SANDBOX/etc/nftables.conf"
  echo "HUB_TLS=$tls" >>"$SANDBOX/etc/wlb/lab.env"
  "$FIRSTBOOT"
  [ -s "$SANDBOX/var/lib/wlb/firstboot.done" ]
  local input egress
  input=$(sed -n '/^    chain input {$/,/^    }$/p' "$nftcfg")
  egress=$(sed -n '/^    chain researcher_egress {$/,/^    }$/p' "$nftcfg")
  grep -Fxq '        type filter hook input priority filter; policy drop;' <<<"$input"
  grep -Fxq "        ip saddr 10.10.1.0/24 tcp dport $ports accept" <<<"$input" || { echo 'contract:hub-port'; return 1; }
  grep -Fxq '        ip saddr 10.10.0.0/24 tcp dport 22 accept' <<<"$input" || { echo 'contract:ssh-port'; return 1; }
  grep -Fxq '        ip daddr 10.20.0.10 tcp dport 3128 accept' <<<"$egress" || { echo 'contract:proxy-port'; return 1; }
  grep -Fxq '        limit rate 5/second log prefix "wlb-egress-deny " level info flags skuid' <<<"$egress" || { echo 'contract:egress-skuid'; return 1; }
  [ -s "$SANDBOX/var/lib/wlb/audit-config.requested" ] || { echo 'contract:audit-marker'; return 1; }
}

@test "kontrakt reguł firstboot HTTP" {
  # #340
  contract_rules 0 80
}

@test "kontrakt reguł firstboot HTTPS" {
  # #340
  contract_rules 1 '{ 80, 443 }'
}

# --- Znaczniki faz i brudne stany (crash-consistency, #400) ---------------------------
# Znaczniki faz zasilają reset QMP po obserwacji w CI (tests/lib/qmp_fault.py); tu — bez KVM —
# sprawdzamy, że produkcja emituje je poprawnie i że firstboot odtwarza się z częściowych stanów.
# UWAGA: tests/unit/wlb-hub-db-restore.bats (#306) bada restore z backupu i obsługę starego
# dziennika. To inna ścieżka niż odzysk bazy przy zwykłym firstboot po resecie. Tutaj
# wlb-hub-user jest atrapą; realna baza i jej recovery pozostają do sprawdzenia w E2E.

@test "znaczniki faz (#400): 5 faz w kolejności wykonania (log/SIEM)" {
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  # Kolejność wg numerów linii w $CALLS (logger jest atrapą): tak jak test kolejności audytu (#251).
  local prev=0 line
  for ph in accounts_created firewall_phase1_locked hub_db_ready firewall_phase2_open done_written; do
    line=$(grep -nF "WLB_FIRSTBOOT_PHASE=$ph" "$CALLS" | head -1 | cut -d: -f1)
    [[ -n $line ]] || { echo "brak znacznika fazy ${ph} w logu"; return 1; }
    [[ $line -gt $prev ]] || { echo "faza ${ph} poza kolejnością (linia ${line} <= ${prev})"; return 1; }
    prev=$line
  done
}

@test "znaczniki faz (#400): zapis WLB_FIRSTBOOT_PHASE na konsolę (WLB_CONSOLE)" {
  # WLB_CONSOLE ustawione w setup() na plik piaskownicy.
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  [ -f "$WLB_CONSOLE" ]
  local ph
  for ph in accounts_created firewall_phase1_locked hub_db_ready firewall_phase2_open done_written; do
    grep -qx "WLB_FIRSTBOOT_PHASE=${ph} boot_id=$(cat /proc/sys/kernel/random/boot_id)" "$WLB_CONSOLE" || { echo "brak ${ph} na konsoli"; return 1; }
  done
}

@test "znaczniki faz (#400): niezapisywalna konsola nie wywraca firstbootu (set -e)" {
  # Zamieniamy ścieżkę konsoli (z setup()) w KATALOG — otwarcie do zapisu zawsze zawodzi (EISDIR),
  # a emit_phase_marker tłumi błąd i zwraca 0, więc firstboot kończy się sukcesem bez wycieku do logu.
  mkdir -p "$WLB_CONSOLE"
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  [[ $output == *"Laboratorium lab-unit01 skonfigurowane"* ]]
  [ -s "$SANDBOX/var/lib/wlb/firstboot.done" ]
  refute grep -qiE 'Is a directory|cannot create|nie można' <<<"$output"
}

@test "brudny stan (#400): niekompletne /etc/nftables.conf jest w pełni nadpisane" {
  # Crash między fazą 1 a 2 zostawia częściowy ruleset; ponowny firstboot odtwarza komplet.
  mkdir -p "$SANDBOX/etc"
  printf 'table inet wlb {\n  chain input {\n' >"$SANDBOX/etc/nftables.conf"
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  local nftcfg="$SANDBOX/etc/nftables.conf"
  grep -q 'meta skuid 10000-59999 jump researcher_egress' "$nftcfg"
  grep -q 'ip saddr 10.10.1.0/24 tcp dport { 80, 443 } accept' "$nftcfg"
  calls | grep -q "nft -c -f $nftcfg"
  [ -s "$SANDBOX/var/lib/wlb/firstboot.done" ]
}

@test "brudny stan (#400): brak firstboot.done po częściowym przebiegu — ponowienie idempotentne" {
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  [ -s "$SANDBOX/var/lib/wlb/firstboot.done" ]
  local pw_before; pw_before=$(hub_password u01)
  # Crash po utworzeniu kont, przed TRWAŁYM znacznikiem: usuwamy firstboot.done (bez --force).
  rm -f "$SANDBOX/var/lib/wlb/firstboot.done"
  : >"$CALLS"
  run "$FIRSTBOOT"
  [ "$status" -eq 0 ]
  [ -s "$SANDBOX/var/lib/wlb/firstboot.done" ]
  # Hasło u01 bez zmian. Ten test z atrapą nie dowodzi braku duplikatów w realnej bazie.
  [ "$(hub_password u01)" = "$pw_before" ]
  # Znaczniki faz emitowane także w ponowionym przebiegu.
  called -F 'WLB_FIRSTBOOT_PHASE=done_written'
}

@test "brudny stan (#400): obcięta wartość w lab.env jest odrzucana fail-closed" {
  # cloud-init przerwany w połowie zapisu: HUB_ALLOWED_CIDR z urwanym prefiksem.
  sed -i '/^HUB_ALLOWED_CIDR=/d' "$SANDBOX/etc/wlb/lab.env"
  echo 'HUB_ALLOWED_CIDR=10.10.1.0/' >>"$SANDBOX/etc/wlb/lab.env"
  run "$FIRSTBOOT"
  [ "$status" -ne 0 ]
  refute grep -Fq 'ip saddr 10.10.1.0/24 tcp dport' "$SANDBOX/etc/nftables.conf"
  [ ! -e "$SANDBOX/var/lib/wlb/firstboot.done" ]
}
