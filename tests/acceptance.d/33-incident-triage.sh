# shellcheck shell=bash
echo "== Zrzut śledczy procesu na żądanie roota (wlb-incident-triage, RB-09, #513) =="
for tool in ss ps pstree readlink lsof; do
  expect_ok "Narzędzie $tool w obrazie (zrzut śledczy, #513)" bash -c "command -v $tool"
done
# shellcheck disable=SC2016  # $() celowo rozwija wewnętrzny bash -c
expect_ok "wlb-incident-triage zainstalowany (0750, root:root) (#513)" \
  bash -c '[ -x /usr/local/sbin/wlb-incident-triage ] && [ "$(stat -c "%a:%U:%G" /usr/local/sbin/wlb-incident-triage)" = "750:root:root" ]'
# shellcheck disable=SC2016  # $() celowo rozwija wewnętrzny bash -c
expect_ok "Katalog zrzutów /var/lib/wlb-incident (0700, root:root) (#513)" \
  bash -c '[ "$(stat -c "%a:%U:%G" /var/lib/wlb-incident)" = "700:root:root" ]'

# Zrzut własnego procesu (EUID 0): pełny wynik, katalog 0700, plik 0600, bez lsof (--with-files nie podano).
wlb_triage_pid=$$
wlb_triage_out=$(mktemp)
wlb_triage_rc=0
/usr/local/sbin/wlb-incident-triage --pid "$wlb_triage_pid" >"$wlb_triage_out" 2>/dev/null || wlb_triage_rc=$?
wlb_triage_snapshot=$(<"$wlb_triage_out")
rm -f "$wlb_triage_out"
if [[ $wlb_triage_rc -eq 0 ]]; then
  ok "wlb-incident-triage: zrzut własnego procesu kończy się kodem 0 (#513)"
else
  ko "wlb-incident-triage: zrzut własnego procesu kończy się kodem 0 (rc=$wlb_triage_rc) (#513)"
fi
wlb_triage_dir=${wlb_triage_snapshot%/snapshot.json}
# shellcheck disable=SC2016  # $1/$2 celowo rozwija wewnętrzny bash -c
expect_ok "Zrzut zapisany w /var/lib/wlb-incident/<UTC>-<PID>/snapshot.json (#513)" \
  bash -c '[[ $1 == /var/lib/wlb-incident/*Z-"$2"/snapshot.json && -f $1 ]]' _ "$wlb_triage_snapshot" "$wlb_triage_pid"
# shellcheck disable=SC2016  # $1 i $() celowo rozwija wewnętrzny bash -c
expect_ok "Podkatalog zrzutu ma tryb 0700 (#513)" \
  bash -c '[ -d "$1" ] && [ "$(stat -c "%a:%U:%G" "$1")" = "700:root:root" ]' _ "$wlb_triage_dir"
# shellcheck disable=SC2016  # $1 i $() celowo rozwija wewnętrzny bash -c
expect_ok "Plik snapshot.json ma tryb 0600 (#513)" \
  bash -c '[ -f "$1" ] && [ "$(stat -c "%a:%U:%G" "$1")" = "600:root:root" ]' _ "$wlb_triage_snapshot"
# Zrzut bez --with-files: kompletny, bez lsof, z filtrem ss tylko na PID.
# shellcheck disable=SC2016  # $pid celowo rozwija jq --argjson
expect_ok "snapshot.json: complete, bez lsof, kolektory ps/pstree/readlink/ss ok (#513)" \
  jq -e --argjson pid "$wlb_triage_pid" \
  '.result == "complete" and .with_files == false and .pid == $pid
   and ((.collectors | keys) == ["ps", "pstree", "readlink", "ss"])
   and ([.collectors[].ok] | index(false) == null)' "$wlb_triage_snapshot"

# Zdarzenie w journald: wyłącznie metadane zrzutu, bez danych procesu.
wlb_triage_event() { # PID — czeka do 10 s na zdarzenie forensics_snapshot z pokryciem pól kontraktu
  local pid=$1 line
  local re="^forensics_snapshot actor=[A-Za-z0-9._-]+ pid=$pid uid=0 result=complete files=0 sha256=[0-9a-f]{64}$"
  for _ in $(seq 1 20); do
    line=$(journalctl -t wlb-incident-triage --since '-2min' -o cat 2>/dev/null | grep -F "pid=$pid " | tail -n 1 || true)
    if [[ $line =~ $re ]]; then
      return 0
    fi
    sleep 0.5
  done
  return 1
}
expect_ok "Zdarzenie forensics.snapshot w journald (t=wlb-incident-triage) (#513)" wlb_triage_event "$wlb_triage_pid"

# Recenzja opencode #516 P2: nie tylko szczęśliwa ścieżka.
# --with-files: gałąź lsof (-b -w -S 2) działa na żywej VM, a zdarzenie nadal bez ścieżek i argv.
wlb_triage_files_out=$(/usr/local/sbin/wlb-incident-triage --pid "$wlb_triage_pid" --with-files 2>/dev/null) || true
# shellcheck disable=SC2016  # $1 celowo rozwija wewnętrzny bash -c
expect_ok "--with-files: kolektor lsof ok w zrzucie (#513)" \
  bash -c '[[ -f $1 ]] && jq -e ".with_files == true and .collectors.lsof.ok == true" "$1" >/dev/null' _ "$wlb_triage_files_out"
# shellcheck disable=SC2016  # $1 celowo rozwija wewnętrzny bash -c
expect_fail "--with-files: zdarzenie w journald bez ścieżek plików (#513)" \
  bash -c 'journalctl -t wlb-incident-triage --since "-2min" -o cat | grep -F "pid=$1 " | grep -q "/"' _ "$wlb_triage_pid"
# Nieistniejący PID: kod 2 (błąd wejścia), bez zrzutu i bez zdarzenia.
wlb_triage_missing_rc=0
/usr/local/sbin/wlb-incident-triage --pid 2147483646 >/dev/null 2>&1 || wlb_triage_missing_rc=$?
if [[ $wlb_triage_missing_rc -eq 2 ]]; then
  ok "wlb-incident-triage: nieistniejący PID → kod 2 (#513)"
else
  ko "wlb-incident-triage: nieistniejący PID → kod 2 (rc=$wlb_triage_missing_rc) (#513)"
fi
expect_fail "Nieistniejący PID: brak zdarzenia w journald (#513)" \
  bash -c 'journalctl -t wlb-incident-triage --since "-2min" -o cat | grep -qF "pid=2147483646 "'
# Użytkownik bez roota nie uruchomi narzędzia (plik 0750 root:root, a w kodzie kontrola EUID).
expect_fail "wlb-incident-triage: odmowa dla użytkownika nie-root (#513)" \
  setpriv --reuid=65534 --regid=65534 --clear-groups /usr/local/sbin/wlb-incident-triage --pid "$wlb_triage_pid"
