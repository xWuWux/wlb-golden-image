# shellcheck shell=bash
echo "== Audyt: polityka przepełnienia i auto-wznowienie (IMG-007, #32, #513) =="
# Niezależny kontrakt wartości z IMG-007 — nie odczyt konfiguracji Ansible jako oczekiwania.
# check_auditd_conf KEY EXPECTED: kod 0, gdy w /etc/audit/auditd.conf jest dokładnie KEY = EXPECTED.
check_auditd_conf() {
  grep -Eq "^[[:space:]]*$1[[:space:]]*=[[:space:]]*$2[[:space:]]*$" /etc/audit/auditd.conf
}
while read -r key expected; do
  expect_ok "auditd.conf: $key = $expected" check_auditd_conf "$key" "$expected"
done <<'AUDITD'
max_log_file 50
num_logs 10
space_left 25%
admin_space_left 10%
max_log_file_action ROTATE
space_left_action SYSLOG
admin_space_left_action ROTATE
disk_full_action SUSPEND
disk_error_action SYSLOG
AUDITD
# lineinfile podmienia tylko OSTATNIE wystąpienie klucza (recenzja Pi #514) — każdy klucz polityki ma być
# w auditd.conf dokładnie raz, inaczej wcześniejszy duplikat mógłby zmienić znaczenie konfiguracji.
# check_auditd_conf_unique KEY: kod 0, gdy KEY występuje w /etc/audit/auditd.conf dokładnie raz.
check_auditd_conf_unique() {
  [[ $(grep -Ec "^[[:space:]]*$1[[:space:]]*=" /etc/audit/auditd.conf) == 1 ]]
}
for key in max_log_file num_logs max_log_file_action space_left space_left_action admin_space_left \
  admin_space_left_action disk_full_action disk_error_action; do
  expect_ok "auditd.conf: $key występuje dokładnie raz" check_auditd_conf_unique "$key"
done
# Akcje zatrzymujące VM odrzucone w IMG-007 (ryzyko DoS badaczy).
expect_fail "auditd.conf bez HALT/SINGLE (IMG-007)" grep -Eiq '_action[[:space:]]*=[[:space:]]*(halt|single)' /etc/audit/auditd.conf
expect_ok "backlog_limit audytu 8192 w jądrze" bash -c 'auditctl -s | grep -qx "backlog_limit 8192"'
expect_ok "timer wznowienia zapisu audytu aktywny" systemctl is-active --quiet wlb-audit-resume.timer
# Helper uruchomiony JAK Z TIMERA (sandbox systemd: ProtectSystem=strict, StateDirectory, limity) —
# bez SUSPEND kończy się sukcesem i nie wysyła resume (nie zaśmieca logu auditd).
expect_ok "wlb-audit-resume.service: bez SUSPEND kończy się sukcesem" systemctl start wlb-audit-resume.service
# audit_resume_service_ok: kod 0, gdy ostatni przebieg usługi zakończył się Result=success.
audit_resume_service_ok() {
  [[ $(systemctl show -p Result --value wlb-audit-resume.service) == success ]]
}
expect_ok "wlb-audit-resume.service: Result=success" audit_resume_service_ok
expect_ok "rsyslog → SIEM: queue.timeoutEnqueue=0 (IMG-007)" grep -q 'queue.timeoutEnqueue="0"' /etc/rsyslog.d/60-wlb-siem.conf
