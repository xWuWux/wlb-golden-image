#!/usr/bin/env bash
# Stage 3.5: kontrakty obrazu zgodne z kodem — obserwowalność (observability/contract.yml),
# dekodery i reguły Wazuh (observability/siem/wazuh/) i zmienne wdrożeniowe (/etc/wlb/lab.env). Obraz buduje się raz i stawia wiele razy, więc
# parametr per Laboratorium musi istnieć jednocześnie w kodzie firstboot, we wzorze lab.env
# i w działającym przykładzie cloud-init — inaczej rozjazd jest niewidoczny do pierwszego wdrożenia.
# Część dynamiczna (czy zdarzenia docierają do SIEM) działa w stage 5 — ci/integration.sh.
# shellcheck source=ci/common.sh
. "$(dirname "$0")/common.sh"
require python3

run_check "Kontrakt obserwowalności: zdarzenia, pola, klucze audytu, prefiksy zapory, SIEM" \
  python3 ci/observability_contract.py static
run_check "Kontrakt metryk WLB (#22)" python3 ci/metrics_check.py --static
run_check "Kontrakt zmiennych wdrożeniowych: lab.env ↔ wlb-firstboot ↔ przykłady cloud-init" \
  python3 ci/deployment_vars.py
# Zmienne konfiguracyjne Ansible/Packer użyte poza komentarzami: domyślnie raport,
# bramkuje nowe trafienia przy WLB_CONFIG_VARS_GATING=new lub wszystkie przy =all (=1).
config_vars_args=(--root .)
config_vars_base=$(ci_diff_base)
if [[ -n $config_vars_base ]]; then
  config_vars_args+=(--diff-base "$config_vars_base")
fi
case ${WLB_CONFIG_VARS_GATING:-0} in
  1 | all) config_vars_args+=(--gate) ;;
  new) config_vars_args+=(--gate-new) ;;
esac
run_check "Zmienne konfiguracyjne Ansible/Packer (config_vars, raport; bramka z WLB_CONFIG_VARS_GATING=new|all)" \
  python3 ci/config_vars.py "${config_vars_args[@]}"

# Sondy #17 i #106 potrzebują obrazu (menedżer Wazuh, Ubuntu 24.04). GitHub Actions uruchamia je
# przez dockera; GitLab CI — jako osobne joby w tych obrazach (bez dockera na runnerze):
# WLB_PROBES=jobs pomija je tutaj, a joby observability-wazuh/observability-vnc mają je jako bramkę.
probes_in_jobs() {
  [[ ${WLB_PROBES:-} == jobs ]] || return 1
  echo "sonda w osobnym jobie GitLab CI ($1) — tu tylko kontrakty statyczne"
}

# Dekodery i reguły Wazuh na prawdziwym menedżerze (#17), na próbce z każdym zdarzeniem kontraktu.
# W CI docker jest zawsze; lokalnie bez dockera krok jest pomijany z ostrzeżeniem (jak kcov w unit.sh).
wazuh_sample() {
  probes_in_jobs observability-wazuh && return 0
  if ! command -v docker >/dev/null; then
    [[ -z ${CI:-} ]] || return 1
    echo "docker niedostępny — pomijam test Wazuh (lokalnie: zainstaluj docker albo polegaj na CI)"
    return 0
  fi
  ci/wazuh-logtest.sh tests/fixtures/siem-sample.log --require-all \
    --expect-untrusted sluza_out.export_request --expect-untrusted hub.login --expect-untrusted shell.command
}
run_check "Wazuh: dekodery i reguły na próbce strumienia (#17)" wazuh_sample

# Wersja Ubuntu i wrapper zgodne z obrazem. Test startuje prywatny VNC w kontenerze,
# nigdy na żywej VM ani w istniejącej sesji badacza.
desktop_smoke() {
  probes_in_jobs observability-vnc && return 0
  if ! command -v docker >/dev/null; then
    [[ -z ${CI:-} ]] || return 1
    echo "docker niedostępny — pomijam lokalny test TigerVNC"
    return 0
  fi
  ci/desktop-vnc-smoke.sh
}
run_check "TigerVNC: konfiguracja Ubuntu i polityka schowka (#106)" desktop_smoke
finish
