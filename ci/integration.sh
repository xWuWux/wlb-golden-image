#!/usr/bin/env bash
# Stage 5: testy integracyjne i migracji na prawdziwym obrazie.
#   1. budowanie golden image (Packer + Ansible, QEMU/KVM)
#   2. VM z cloud-init Laboratorium testowego + kryteria akceptacji MVP
#   3. migracja: nowa VM na istniejącym dysku roboczym (konta, UID, pliki, baza huba)
#   4. obserwowalność: zdarzenia z observability/contract.yml docierają do logu centralnego
#      (testowy odbiornik SIEM na hoście, VM wysyła do niego rsyslogiem), a dekodery i reguły
#      Wazuh parsują ten log na nazwane pola i rozpoznają podrobione wpisy (#17)
#   5. dryf zamrożonych wersji: czy budowanie odtworzyło dokładnie envs/*.lock
#   6. utwardzenie systemu: raport Lynis z VM testowej (hardening index + ostrzeżenia/sugestie) — #11;
#      WLB_LYNIS_GATING=1 promuje go do bramki regresji (#288): index < WLB_LYNIS_BASELINE lub warning[]
#   7. podatności pakietów zainstalowanych w obrazie: systemowe (bez jądra), R, Python (raport) — osobno:
#      ci/integration.sh image-sca  (w CI jako osobny krok, po zapisaniu artefaktów)
#   8. E2E przeglądarkowe z runnera → Hub VM: render pulpitu noVNC (#206/#277) i UI JupyterLaba
#      (#288, klasa 5) — Playwright/Chromium w warstwie testowej. Raport, nie bramka
#      (WLB_E2E_GATING=1 promuje wynik E2E do bramki)
#
#   PREV_IMAGE=stary.qcow2   migracja z poprzedniej wersji obrazu (domyślnie: ten sam obraz)
#   REUSE_IMAGE=1            nie buduj ponownie, jeśli obraz tej wersji już jest w output/
# shellcheck source=ci/common.sh
. "$(dirname "$0")/common.sh"
# shellcheck source=ci/image-meta.sh
. "$(dirname "$0")/image-meta.sh"
require packer ansible-playbook qemu-system-x86_64 qemu-img cloud-localds osv-scanner oscap python3

IMAGE_VERSION=${IMAGE_VERSION:-0.0.0-ci}
IMAGE_DATE=${IMAGE_DATE:-$(date +%Y%m%d)}
FULL=wlb-general-$IMAGE_VERSION-$IMAGE_DATE
IMAGE=$REPO_ROOT/output/$FULL/$FULL.qcow2
ARTIFACTS=build/artifacts/$FULL
LOGS=build/ci-logs
mkdir -p "$LOGS"
# Porty hostfwd z tests/run-local.sh — E2E na runnerze łączy się z Hubem VM przez localhost (#206).
export HUB_PORT=${HUB_PORT:-8080}
export HUB_TLS_PORT=${HUB_TLS_PORT:-8443}
[[ -w /dev/kvm ]] || {
  echo "Brak dostępu do /dev/kvm — stage 5 wymaga KVM"
  exit 1
}
# Zasoby VM dopasowane do maszyny (runnery GitHub dla repozytoriów prywatnych: 2 vCPU, ~7 GB RAM).
# Maszyna budująca i VM testowa nie działają jednocześnie, więc obie mogą wziąć tyle samo.
CPUS=$(nproc)
# 2,5 GB zostaje poza VM: strażnik (--memory auto) trzyma cały etap o 1 GB poniżej pamięci maszyny,
# a w tej samej cgroup działają też QEMU, Packer i narzędzia testowe
MEM_MB=$(($(awk '/MemTotal/ {print $2}' /proc/meminfo) / 1024 - 2560))
export VM_CPUS=${VM_CPUS:-$((CPUS < 4 ? CPUS : 4))}
export VM_MEMORY=${VM_MEMORY:-$((MEM_MB < 8192 ? MEM_MB : 8192))}
BUILD_CPUS=${BUILD_CPUS:-$VM_CPUS}
BUILD_MEMORY=${BUILD_MEMORY:-$((VM_MEMORY < 6144 ? VM_MEMORY : 6144))}
echo "Zasoby: host $CPUS CPU; VM $VM_CPUS vCPU / $VM_MEMORY MB; budowanie $BUILD_CPUS vCPU / $BUILD_MEMORY MB"
SSH=(ssh -q -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -i build/test/id_ed25519 -p 2222 wlbadmin@127.0.0.1)

build_image() {
  # Przygotowanie środowiska NIEZALEŻNE od budowy bazy: klucz SSH, packer init i metadane Git
  # (GIT_COMMIT/…) muszą istnieć także przy REUSE_IMAGE=1 — flavory budują się packerem z
  # -var git_commit=$GIT_COMMIT, więc pominięcie tego przy trafieniu cache dawało unbound variable
  # (set -u) i brak zainicjowanego packera przy budowie wariantu.
  [[ -f build/packer_ed25519 ]] || ssh-keygen -q -t ed25519 -N '' -C wlb-packer-build -f build/packer_ed25519
  packer init packer/ >/dev/null
  image_provenance # GIT_COMMIT/GIT_DESCRIBE/GIT_DIRTY/BUILD_RUN do metadanych obrazu (#12a)
  if [[ ${REUSE_IMAGE:-0} == 1 && -f $IMAGE ]]; then
    echo "Używam istniejącego obrazu $IMAGE (baza z etapu 5a; środowisko przygotowane dla flavorów)"
    return 0
  fi
  rm -rf "output/$FULL"
  # Tylko baza (wlb.qemu.wlb). Bez -only Packer buduje też flavory (wlb-memory, wlb-radiologia)
  # RÓWNOLEGLE z bazą — a te mają disk_image=true z base_image=output/wlb-general.qcow2
  # (placeholder) i padają natychmiast, bo bazy jeszcze nie ma. Flavory buduje się warstwowo
  # osobno (runbooki RB-build-*), z realnym -var base_image. Integracja testuje bazę.
  # Baza jest obrazem produkcyjnym: profil production i jawne wyłączenie fixture E2E (#277-S3).
  if ! PACKER_LOG=1 PACKER_LOG_PATH="$LOGS/packer.log" packer build -color=false -only='wlb.qemu.wlb' \
    -var "image_version=$IMAGE_VERSION" -var "image_date=$IMAGE_DATE" \
    -var "build_cpus=$BUILD_CPUS" -var "build_memory=$BUILD_MEMORY" \
    -var "git_commit=$GIT_COMMIT" -var "git_describe=$GIT_DESCRIBE" \
    -var "git_dirty=$GIT_DIRTY" -var "build_run=$BUILD_RUN" \
    -var "wlb_build_profile=production" -var "wlb_enable_e2e_target=false" packer/; then
    # budowanie przerwane przez niedostępne repozytoria pakietów (PyPI, conda-forge, CRAN, apt), a nie
    # przez błąd w kodzie: adnotacja INFRA — ci-retry.yml ponowi przebieg jeden raz. Przy zbiegu
    # z prawdziwym błędem kosztem jest jedno zbędne ponowienie.
    if grep -qE 'Read timed out|ConnectTimeout|Temporary failure in name resolution|Backend is unhealthy|HTTP Error 50[234]|CondaHTTPError|Failed to fetch .* 50[234]' "$LOGS/packer.log"; then
      ci_annotate error "INFRA: repozytorium pakietów niedostępne" "Budowanie obrazu przerwane przez błędy sieci (zob. packer.log w artefaktach etapu 5)"
    fi
    return 1
  fi
  ls -lh "output/$FULL/"
}

# zapis logów VM przed jej zatrzymaniem (do artefaktów CI)
collect_vm_logs() {
  local name=$1
  "${SSH[@]}" 'sudo journalctl -b --no-pager' >"$LOGS/$name-journal.log" 2>/dev/null || true
  "${SSH[@]}" 'sudo ausearch --input-logs -k wlb_sluza_out -k wlb_sluza_in -i' >"$LOGS/$name-audit.log" 2>/dev/null || true
  cp build/test/serial.log "$LOGS/$name-serial.log" 2>/dev/null || true
}

# Flavor obrazu z nazwy logu akceptacji — wymagania kafelków JupyterLaba (#288, klasa 5).
jlab_flavor() {
  case $1 in
    acceptance-memory) echo memory ;;
    acceptance-radiologia) echo radiologia ;;
    acceptance-histologia) echo histologia ;;
    acceptance-pediatria) echo pediatria ;;
    *) echo general ;; # baza: BEZ Desktop/RStudio (regresja lekkości, #105)
  esac
}

# #288 (klasa 5): E2E UI JupyterLaba w przeglądarce — ten sam stack Playwrighta co pulpitu
# (#206/#277): .tools/venv-e2e instalowany przez ci/install-tools.sh e2e, żadnego drugiego.
# Scenariusze: logowanie u01 przez formularz Huba, kafelki Launchera, kernele Python/R/Julia
# (`1+1`), file browser (utwórz/edytuj/zapisz), zablokowany Download/eksport (#284), brak UI
# admina. Krok canvasu/wejścia pulpitu zostaje w tests/desktop-e2e-novnc.py — tu tylko kafelek.
# Nie-bramkujący jak desktop E2E: rc zmienia dopiero WLB_JLAB_GATING=1 (lub WLB_E2E_GATING=1).
jupyterlab_e2e() {
  local logname=$1
  if [[ ! -f tests/jupyterlab-e2e.py || ! -x $TOOLS_DIR/venv-e2e/bin/python ]]; then
    echo "E2E JupyterLaba: SKIP (brak venv-e2e — ci/install-tools.sh e2e)" |
      tee -a "$LOGS/$logname.log"
    return 0
  fi
  local hub passwd flavor rc=0 e2e_reason=""
  if "${SSH[@]}" "grep -qE '^[[:space:]]*HUB_TLS=0[[:space:]]*$' /etc/wlb/lab.env" 2>/dev/null; then
    hub="http://localhost:${HUB_PORT}"
  else
    hub="https://localhost:${HUB_TLS_PORT}"
  fi
  passwd=$("${SSH[@]}" 'sudo cat /root/wlb-hub-u01-initial-password' 2>/dev/null || true)
  if [[ -z $passwd ]]; then
    echo "E2E JupyterLaba: SKIP (brak hasła u01)" | tee -a "$LOGS/$logname.log"
    return 0
  fi
  flavor=$(jlab_flavor "$logname")
  mkdir -p "$LOGS/jlab-$logname"
  WLB_E2E_HUB=$hub WLB_E2E_USER=u01 WLB_E2E_PASS="$passwd" \
    WLB_JLAB_FLAVOR=$flavor WLB_JLAB_TIMEOUT=480 \
    WLB_JLAB_ARTIFACT_DIR="$LOGS/jlab-$logname" \
    "$TOOLS_DIR/venv-e2e/bin/python" tests/jupyterlab-e2e.py \
    >"$LOGS/jlab-$logname.log" 2>&1 || rc=$?
  if [[ $rc -eq 0 ]]; then
    echo "E2E JupyterLaba ($flavor): PASS" | tee -a "$LOGS/$logname.log"
  else
    e2e_reason=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["reason"])' \
      "$LOGS/jlab-$logname/result.json" 2>/dev/null || true)
    if [[ ${WLB_JLAB_GATING:-${WLB_E2E_GATING:-0}} == 1 ]]; then
      echo "E2E JupyterLaba ($flavor): FAIL (rc=$rc; WLB_JLAB_GATING=1; zob. jlab-$logname): $e2e_reason" |
        tee -a "$LOGS/$logname.log"
      return 1
    else
      echo "E2E JupyterLaba ($flavor): SKIP (rc=$rc; nie bramkuje; zob. jlab-$logname): $e2e_reason" |
        tee -a "$LOGS/$logname.log"
    fi
  fi
  return 0
}

# #288 klasa 3: bramka idempotencji Ansible. Drugi przebieg TEGO SAMEGO playbooka (site.yml)
# na tej samej, już zbudowanej VM musi dać changed=0. Taski, które legalnie raportowałyby zmianę
# przy każdym przebiegu (cache apt, pip/conda/R/Julia no-op, fetch artefaktów), mają changed_when
# ustawione tak, żeby changed znaczyło realną zmianę stanu — inaczej bramka byłaby fikcyjna.
# Uruchamiane tylko dla obrazu bazowego: flavory budują się osobnymi playbookami warstwowymi
# (memory.yml, radiologia.yml, histologia.yml), więc site.yml nie odtwarza ich stanu.
idempotency_run() {
  local logname=$1
  local log=$LOGS/idempotency-$logname.log inv=$LOGS/idempotency-$logname.ini rc=0
  cat >"$inv" <<EOF
[wlb_test]
wlb-test ansible_host=127.0.0.1 ansible_port=2222 ansible_user=wlbadmin ansible_ssh_private_key_file=$REPO_ROOT/build/test/id_ed25519
EOF
  ANSIBLE_CONFIG=$REPO_ROOT/ansible/ansible.cfg ansible-playbook -i "$inv" ansible/site.yml \
    -e "wlb_image_name=wlb-general wlb_image_version=$IMAGE_VERSION wlb_image_date=$IMAGE_DATE wlb_prepare_versioned_python=true" \
    -e "wlb_artifacts_dir=$ARTIFACTS" \
    -e "wlb_git_commit=${GIT_COMMIT:-} wlb_git_describe=${GIT_DESCRIBE:-} wlb_git_dirty=${GIT_DIRTY:-} wlb_build_run=${BUILD_RUN:-local}" \
    >"$log" 2>&1 || rc=$?
  if [[ $rc -ne 0 ]]; then
    echo "Drugi przebieg playbooka nie zakończył się czysto (rc=$rc) — ogon logu:"
    tail -40 "$log"
  fi
  # Parsowanie PLAY RECAP w osobnym module (testy jednostkowe: tests/unit/test_idempotency.py).
  python3 ci/idempotency.py "$log" || rc=1
  return $rc
}

# #9/#129: pobiera dpkg-status atomowo. Usuwa poprzedni artefakt PRZED pobraniem, żeby po nieudanym
# `cat`/`mv` nie pozostał stary plik, który kernel_single/image_sca mogłyby uznać za nowy wynik.
fetch_dpkg_status() {
  rm -f "$ARTIFACTS/dpkg-status" "$ARTIFACTS/dpkg-status.tmp"
  if "${SSH[@]}" 'cat /var/lib/dpkg/status' >"$ARTIFACTS/dpkg-status.tmp" &&
    mv "$ARTIFACTS/dpkg-status.tmp" "$ARTIFACTS/dpkg-status"; then
    return 0
  fi
  rm -f "$ARTIFACTS/dpkg-status.tmp" "$ARTIFACTS/dpkg-status"
  echo "BŁĄD: nie udało się pobrać/zapisać dpkg-status z VM — artefakt usunięty (#9)" >&2
  return 1
}

acceptance() {
  # $1 obraz (domyślnie baza), $2 nazwa logu — reużywane dla flavora wlb-radiologia (#135)
  local img=${1:-$IMAGE} logname=${2:-acceptance}
  local rc=0 sink ntp="" ntp_flag="" proxy=""
  # testowy SIEM: VM (sieć QEMU user) wysyła logi po TLS do hosta 10.0.2.2:5514 — tests/cloud-init/user-data.yaml
  rm -f "$LOGS/siem.log"
  tests/lib/test-pki.sh build/test
  python3 tests/syslog_sink.py --port 5514 --out "$LOGS/siem.log" --tls-cert build/test/siem.pem --tls-key build/test/siem.key &
  sink=$!
  sleep 1
  # odbiornik musi słuchać, zanim wystartuje VM — inaczej zdarzenia trafią gdzie indziej
  # (np. do odbiornika z ręcznego testu, który nadal trzyma port) i wynik będzie mylący
  if ! kill -0 "$sink" 2>/dev/null; then
    echo "Testowy odbiornik SIEM nie wystartował — port 5514 zajęty? (ss -ltnp 'sport = :5514')"
    return 1
  fi
  # testowy serwer czasu: VM (chrony) synchronizuje się z 10.0.2.2:123 — tests/ntp_sink.py (#36).
  # Port 123 jest uprzywilejowany → przez sudo (na runnerze CI bez hasła). Bez sudo pomijamy serwer:
  # test synchronizacji w VM dostanie wtedy SKIP (flaga --ntp-sync nieprzekazana), a nie fałszywy wynik.
  if sudo -n true 2>/dev/null; then
    sudo python3 tests/ntp_sink.py --port 123 &
    ntp=$!
    sleep 1
    if kill -0 "$ntp" 2>/dev/null; then
      ntp_flag=1
    else
      echo "Testowy serwer NTP nie wystartował — port 123 zajęty? (ss -lunp 'sport = :123')"
      ntp=""
    fi
  else
    echo "Bez sudo — testowy serwer NTP pominięty (test synchronizacji w VM zrobi SKIP)"
  fi
  # testowy proxy z allowlistą: badacz wychodzi wyłącznie przez 10.0.2.2:3128 — tests/proxy_sink.py (#16).
  # Przepuszcza tylko mirrory (allowlista), resztę (w tym API LLM) odrzuca 403. Port nieuprzywilejowany
  # (bez sudo). W etapie 5 brak fixture jest błędem, nigdy pominięciem testu (#16, #63).
  python3 tests/proxy_sink.py --port 3128 --allow pypi.mirror.local,cran.mirror.local &
  proxy=$!
  sleep 1
  if ! kill -0 "$proxy" 2>/dev/null; then
    echo "Testowy proxy nie wystartował — integracja przerwana (#16, #63)"
    kill "$sink" 2>/dev/null || true
    wait "$sink" 2>/dev/null || true
    if [[ -n $ntp ]]; then
      sudo kill "$ntp" 2>/dev/null || true
      wait "$ntp" 2>/dev/null || true
    fi
    wait "$proxy" 2>/dev/null || true
    return 1
  fi
  tests/run-local.sh "$img" || rc=$?
  # Idempotencja (#288 klasa 3) przed testami akceptacji: testy zmieniają stan VM, więc drugi
  # przebieg playbooka musiałby je odkręcać — bramka ma sprawdzać stan po pierwszym provisioningu.
  if [[ $rc -eq 0 && $img == "$IMAGE" ]]; then
    idempotency_run "$logname" || rc=$?
  fi
  if [[ $rc -eq 0 ]]; then
    WLB_TEST_NTP=$ntp_flag WLB_TEST_PROXY=1 tests/acceptance.sh | tee "$LOGS/$logname.log" || rc=$?
    # Sprawdzamy rzeczywistą odpowiedź node_exportera, nie tylko lokalny plik textfile.
    if ! "${SSH[@]}" "curl --noproxy '*' -fsS --max-time 5 http://127.0.0.1:9100/metrics" >"$LOGS/metrics.prom" ||
      ! python3 ci/metrics_check.py "$LOGS/metrics.prom"; then
      echo "Metryki nie spełniają kontraktu obserwowalności"
      rc=1
    fi
    # brak podsumowania = test urwał się w połowie, nawet jeśli kod wyjścia jest 0
    grep -q '^Wynik:' "$LOGS/$logname.log" || {
      echo "Test akceptacyjny nie doszedł do końca (brak linii 'Wynik:')"
      rc=1
    }
    # #206: E2E renderu pulpitu z runnera. Playwright/Chromium są w warstwie testowej
    # (.tools/venv-e2e), nie w obrazie. Nie-bramkujący: rc zmienia tylko WLB_E2E_GATING=1.
    if [[ -f tests/desktop-e2e-novnc.py && -x $TOOLS_DIR/venv-e2e/bin/python ]]; then
      local e2e_rc=0 e2e_hub e2e_pass e2e_ssh e2e_ca e2e_desktop
      if "${SSH[@]}" "grep -qE '^[[:space:]]*HUB_TLS=0[[:space:]]*$' /etc/wlb/lab.env" 2>/dev/null; then
        e2e_hub="http://localhost:${HUB_PORT}"
      else
        e2e_hub="https://localhost:${HUB_TLS_PORT}"
      fi
      e2e_pass=$("${SSH[@]}" 'sudo cat /root/wlb-hub-u01-initial-password' 2>/dev/null || true)
      # #277: markery /run/wlb/e2e czyta ROOT na VM — test dostaje to samo SSH co akceptacja,
      # a CA testowego Huba (tests/lib/test-pki.sh) pozwala przeglądarce zaufać TLS bez -k.
      e2e_ssh=$(printf '%q ' "${SSH[@]}")
      e2e_ca="$REPO_ROOT/build/test/siem-ca.pem"
      # Baza wlb-general jest bezpulpitująca; flavory z pulpitem wołają acceptance z WLB_E2E_DESKTOP=required.
      e2e_desktop=${WLB_E2E_DESKTOP:-absent}
      if [[ -n $e2e_pass ]]; then
        mkdir -p "$LOGS/e2e-$logname"
        WLB_E2E_HUB=$e2e_hub WLB_E2E_USER=u01 WLB_E2E_PASS="$e2e_pass" \
          WLB_E2E_ARTIFACT_DIR="$LOGS/e2e-$logname" \
          WLB_E2E_SSH="$e2e_ssh" WLB_E2E_CA="$e2e_ca" WLB_E2E_DESKTOP="$e2e_desktop" \
          WLB_E2E_TIMEOUT="${WLB_E2E_TIMEOUT:-600}" \
          "$TOOLS_DIR/venv-e2e/bin/python" tests/desktop-e2e-novnc.py \
          >"$LOGS/e2e-$logname.log" 2>&1 || e2e_rc=$?
        if [[ $e2e_rc -eq 0 ]]; then
          echo "E2E pulpitu: PASS" | tee -a "$LOGS/$logname.log"
        else
          # Powód z result.json — bez niego log etapu 5 mówi tylko "rc=2", a diagnostyka
          # (brak transmisji vs brak reakcji pulpitu, #277) zostaje w artefakcie.
          e2e_reason=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["reason"])' \
            "$LOGS/e2e-$logname/result.json" 2>/dev/null || true)
          if [[ ${WLB_E2E_GATING:-0} == 1 ]]; then
            echo "E2E pulpitu: FAIL (rc=$e2e_rc; WLB_E2E_GATING=1): $e2e_reason" | tee -a "$LOGS/$logname.log"
            rc=1
          else
            echo "E2E pulpitu: SKIP (rc=$e2e_rc; nie bramkuje): $e2e_reason" | tee -a "$LOGS/$logname.log"
          fi
        fi
      else
        echo "E2E pulpitu: SKIP (brak hasła u01)" | tee -a "$LOGS/$logname.log"
      fi
    else
      echo "E2E pulpitu: SKIP (brak venv-e2e — ci/install-tools.sh e2e)" | tee -a "$LOGS/$logname.log"
    fi
    # #288 (klasa 5): E2E UI samego JupyterLaba — ten sam venv i ta sama bramka co pulpit.
    jupyterlab_e2e "$logname" || rc=1
    # pakiety systemowe faktycznie zainstalowane w obrazie (dla skanu podatności).
    # #9/#129: atomowy zapis w fetch_dpkg_status(); nieudany `cat`/`mv` usuwa artefakt i ustawia rc=1,
    # żeby częściowy albo stary plik nie wyglądał na poprawny wynik nowego obrazu.
    fetch_dpkg_status || rc=1
    # tozsamosc systemu z TEJ SAMEJ VM co dpkg-status (#129): osv-scanner ekosystem pakietow
    # deb wnosi z /etc/os-release WLASNEGO procesu, nie z obrazu; bez tej pary raport SCA/SBOM
    # moze dotyczyc zlego wydania po cichu.
    "${SSH[@]}" 'cat /etc/os-release' >"$ARTIFACTS/os-release" || true
    # skan utwardzenia (Lynis) na działającej VM — raport, nie bramka (#11); nigdy nie psuje akceptacji
    "${SSH[@]}" 'sudo lynis audit system --quick --no-colors' >"$LOGS/lynis.log" 2>&1 || true
    "${SSH[@]}" 'sudo cat /var/log/lynis-report.dat' >"$ARTIFACTS/lynis-report.dat" 2>/dev/null || true
  fi
  # Artefakty render-smoke pulpitu (#138): fragment 45-pulpit-render.sh uruchamia render-smoke z
  # WLB_SMOKE_ARTIFACT_DIR=/tmp/wlb-render-smoke na VM (PNG + result.json). Ściągamy je z żywej VM do
  # build/ci-logs, żeby po FAIL/SKIP było co obejrzeć w CI — dotąd ginęły w katalogu badacza (#138 §8).
  # Bezwarunkowo (render-smoke jest nie-bramkujący, więc rc akceptacji go nie odzwierciedla); brak
  # katalogu = render-smoke nie biegł (flavor bez pulpitu), pomijamy. Póki VM żyje (przed stop-local).
  if "${SSH[@]}" 'sudo test -d /tmp/wlb-render-smoke' 2>/dev/null; then
    mkdir -p "$LOGS/render-smoke-$logname"
    "${SSH[@]}" 'sudo tar -C /tmp -cf - wlb-render-smoke 2>/dev/null' |
      tar -C "$LOGS/render-smoke-$logname" --strip-components=1 -xf - 2>/dev/null || true
  fi
  # Artefakty smoke GUI DBeavera (#271/#406): fragment 72-pediatria.sh pisze do
  # /tmp/wlb-dbeaver-smoke/{negative,positive} result.json, dbeaver.png, dbeaver.log, x.log i run.log.
  # Kopiujemy PRZED stop-local, także po FAIL/SKIP — bez tego dowód GUI ginął razem z VM (#406 P1.4).
  # Brak katalogu = flavor bez DBeavera, pomijamy.
  if "${SSH[@]}" 'sudo test -d /tmp/wlb-dbeaver-smoke' 2>/dev/null; then
    mkdir -p "$LOGS/dbeaver-smoke-$logname"
    "${SSH[@]}" 'sudo tar -C /tmp -cf - wlb-dbeaver-smoke 2>/dev/null' |
      tar -C "$LOGS/dbeaver-smoke-$logname" --strip-components=1 -xf - 2>/dev/null || true
    chmod -R a+r "$LOGS/dbeaver-smoke-$logname" 2>/dev/null || true
  fi
  # Kanały eksportu/importu (#292): fragment 46-kanaly-eksportu.sh pisze raport per flavor do
  # /tmp/wlb-channels na VM. Kopiujemy przed stop-local, żeby tabela md (step summary) i JSON
  # (artefakt) przetrwały. Raport jest nie-bramkujący — brak katalogu nie jest błędem.
  if "${SSH[@]}" 'sudo test -d /tmp/wlb-channels' 2>/dev/null; then
    mkdir -p "$LOGS/channels-$logname"
    "${SSH[@]}" 'sudo tar -C /tmp -cf - wlb-channels 2>/dev/null' |
      tar -C "$LOGS/channels-$logname" --strip-components=1 -xf - 2>/dev/null || true
    chmod -R a+r "$LOGS/channels-$logname"
  fi
  # #349 A1: ustrukturyzowane wyniki akceptacji (JUnit XML) — raport obok logu,
  # nie zmienia bramki etapu 5. Parser A2 czyta dokładnie ten plik.
  if "${SSH[@]}" 'sudo test -f /tmp/acceptance.xml' 2>/dev/null; then
    "${SSH[@]}" 'sudo cat /tmp/acceptance.xml' >"$LOGS/acceptance.xml" || true
  else
    echo "Brak /tmp/acceptance.xml na VM — raport JUnit etapu 5 pominięty"
  fi
  if "${SSH[@]}" 'sudo test -f /tmp/wlb-dr-rto.json' 2>/dev/null; then
    "${SSH[@]}" 'sudo cat /tmp/wlb-dr-rto.json' >"$LOGS/dr-rto.json" || true
  fi
  local dr_nonce=""
  dr_nonce=$(sed -n 's/^DR_PROBE_NONCE=//p' "$LOGS/$logname.log" 2>/dev/null | tail -1)
  if [[ -n $dr_nonce ]]; then
    WLB_SIEM_WAIT=30 siem_wait_event "phase=after nonce=$dr_nonce" 1 || true
  fi
  sleep 10 # dostarczenie ostatnich zdarzeń z kolejki rsyslog
  collect_vm_logs acceptance
  tests/stop-local.sh
  kill "$sink" 2>/dev/null
  wait "$sink" 2>/dev/null
  if [[ -n $ntp ]]; then
    sudo kill "$ntp" 2>/dev/null # $ntp to PID sudo; SIGTERM przekazywany do serwera (działa jako root)
    wait "$ntp" 2>/dev/null
  fi
  if [[ -n $proxy ]]; then
    kill "$proxy" 2>/dev/null
    wait "$proxy" 2>/dev/null
  fi
  verify_dr_event_history "$LOGS/$logname.log" "$LOGS/acceptance-journal.log" "$LOGS/siem.log" || rc=1
  {
    echo "### Kryteria akceptacji MVP"
    echo
    echo '```'
    grep -E '^(==|  (PASS|FAIL|SKIP)|Wynik)' "$LOGS/$logname.log" 2>/dev/null || echo "VM nie wystartowała — zob. artefakty ci-logs"
    echo '```'
  } | summary >/dev/null
  # Tabela kanałów (#292) do step summary — ten sam raport, który jest w artefakcie JSON.
  if [[ -f $LOGS/channels-$logname/channels.md ]]; then
    {
      echo
      echo "### Kanały eksportu/importu (#292)"
      echo
      cat "$LOGS/channels-$logname/channels.md"
    } | summary >/dev/null
  fi
  return $rc
}

# Forwarding VM -> testowy SIEM (rsyslog/TLS) jest ASYNCHRONICZNY: zdarzenie śluzy
# (sluza_out.export_request, realne + podrobione) potrafi dotrzeć sekundy po tym, jak akceptacja
# w VM już przeszła. Jednorazowe sprawdzenie logu było wyścigiem — pod obciążeniem (OOM, wolny
# runner) event nie zdążał i bramka czerwieniła się losowo, mimo że dekoder/reguła w etapie 3.5 OK.
# Czekamy do deadline'u aż OBA wpisy (realny + podrobiony = ≥2 wystąpienia) dotrą; verify i tak
# pozostaje jedynym wyrokiem — to tylko cierpliwość, nie zmiana semantyki bramki.
siem_wait_event() {
  local ev=$1 min=${2:-2} deadline=$((SECONDS + ${WLB_SIEM_WAIT:-60}))
  while ((SECONDS < deadline)); do
    # grep -c przy braku dopasowań wypisuje 0 i kończy się kodem 1 — bez „|| echo 0” (dałoby „0\n0”)
    if [[ -s $LOGS/siem.log ]] && (($(grep -c -- "$ev" "$LOGS/siem.log" 2>/dev/null) >= min)); then
      return 0
    fi
    sleep 2
  done
  return 1
}

# Weryfikacja ciągłości historii zdarzeń podczas próby DR (99-dr-odtworzenie-bazy.sh) po stronie hosta:
# potwierdza na zapisanych logach VM (journal) oraz dostarczonych przez rsyslog/TLS do SIEM ($LOGS/siem.log),
# że para markerów phase=before/after dla tego samego nonce dotarła w kolejności bez luki.
verify_dr_event_history() {
  local acc_log=$1 journal_log=$2 siem_log=$3
  python3 - "$acc_log" "$journal_log" "$siem_log" <<'PY'
import re, sys
from pathlib import Path

acc_text = Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace") if Path(sys.argv[1]).is_file() else ""
m = re.findall(r"^DR_PROBE_NONCE=(\S+)$", acc_text, re.MULTILINE)
if not m:
    if not acc_text or "Wynik:" not in acc_text:
        # VM nie wystartowała albo test przerwał się przed summary — wcześniejszy rc już jest niezerowy.
        sys.exit(0)
    if "DR_PROBE_SKIPPED=1" in acc_text:
        has_prior_fail = bool(re.search(r"^\s+FAIL\s+", acc_text, re.MULTILINE))
        has_skip_line = "DR: pominięto niszczącą symulację" in acc_text
        has_restore = "wlb-hub-db-restore kończy się sukcesem" in acc_text
        if has_prior_fail and has_skip_line and not has_restore:
            sys.exit(0)
        print(
            "BŁĄD: DR_PROBE_SKIPPED=1 bez wcześniejszego FAIL / jawnego SKIP bramki — odrzucono (fail-closed)",
            file=sys.stderr,
        )
        sys.exit(1)
    print("BŁĄD: zakończony run akceptacyjny bez znacznika DR_PROBE_NONCE", file=sys.stderr)
    sys.exit(1)

nonce = m[-1]
before_tok = f"phase=before nonce={nonce}"
after_tok = f"phase=after nonce={nonce}"

for label, log_path, need_hub in (
    ("journal VM", Path(sys.argv[2]), True),
    ("SIEM (rsyslog/TLS)", Path(sys.argv[3]), False),
):
    if not log_path.is_file() or log_path.stat().st_size == 0:
        print(f"BŁĄD: brak pliku {label} ({log_path}) do weryfikacji historii DR", file=sys.stderr)
        sys.exit(1)
    text = log_path.read_text(encoding="utf-8", errors="replace")
    ib, ia = text.find(before_tok), text.find(after_tok)
    if ib == -1 or ia == -1 or ib >= ia:
        print(f"BŁĄD: brak ciągłości markerów DR w {label} ({ib=}, {ia=}, nonce={nonce})", file=sys.stderr)
        sys.exit(1)
    if need_hub and "jupyterhub" not in text[ib:ia] and "User logged in:" not in text[ib:ia]:
        print(f"BŁĄD: brak zdarzeń jupyterhub między before a after w {label}", file=sys.stderr)
        sys.exit(1)

print(f"OK: ciągłość historii zdarzeń DR potwierdzona (journal + SIEM, nonce={nonce})")
PY
}

siem_delivery() {
  # Daj asynchronicznemu forwardingowi dojść (|| true: timeout nie przesądza — verify orzeka niżej).
  siem_wait_event sluza_out.export_request 2 || true
  [[ -s $LOGS/siem.log ]] || {
    echo "Odbiornik SIEM nie dostał żadnych zdarzeń"
    return 1
  }
  echo "Odebrano $(wc -l <"$LOGS/siem.log") zdarzeń"
  python3 ci/observability_contract.py verify-log "$LOGS/siem.log" --expect-untrusted sluza_out.export_request
}

# Ten sam log, który dotarł do testowego SIEM, przez prawdziwy menedżer Wazuh (#17). Próbka w etapie 3.5
# sprawdza wszystkie zdarzenia; tu — że dekodery nadążają za tym, co obraz faktycznie wysyła.
siem_wazuh() {
  siem_wait_event sluza_out.export_request 2 || true
  [[ -s $LOGS/siem.log ]] || return 1
  # GitLab CI: menedżer Wazuh nie działa w kontenerze joba KVM (bez dockera) — ten sam test robi
  # osobny job w obrazie menedżera na build/ci-logs/siem.log z artefaktów (ci/gitlab_stage5.py).
  if [[ ${WLB_PROBES:-} == jobs ]]; then
    echo "Wazuh (#17) na $LOGS/siem.log — w osobnym jobie GitLab CI (wazuh-siem), tu tylko log"
    return 0
  fi
  ci/wazuh-logtest.sh "$LOGS/siem.log" --expect-untrusted sluza_out.export_request
}

migration() {
  local rc=0
  tests/migration.sh "${PREV_IMAGE:-$IMAGE}" "$IMAGE" | tee "$LOGS/migration.log" || rc=$?
  [[ $rc -eq 0 ]] || collect_vm_logs migration
  tests/stop-local.sh
  {
    echo "### Migracja (dysk roboczy -> nowa VM)"
    echo
    echo '```'
    cat "$LOGS/migration.log"
    echo '```'
  } | summary >/dev/null
  return $rc
}

lock_drift() {
  local rc=0
  python3 - "$ARTIFACTS" <<'PY' || rc=$?
import json, sys
from pathlib import Path
art = Path(sys.argv[1])
problems, notes = [], []

# locki wygenerowane przy budowaniu muszą zawierać pakiety — inaczej zamrożenie wersji nie działa
built_r = json.loads((art / "renv.lock").read_text()).get("Packages", {})
if not built_r:
    problems.append("renv.lock z obrazu nie zawiera pakietów")

r_repo = json.loads(Path("envs/r/renv.lock").read_text())
if r_repo.get("Packages"):
    r_built = json.loads((art / "renv.lock").read_text())
    want = {k: v.get("Version") for k, v in r_repo["Packages"].items()}
    got = {k: v.get("Version") for k, v in r_built["Packages"].items()}
    problems += [f"R {k}: lock {want.get(k)} != obraz {got.get(k)}" for k in sorted(set(want) | set(got)) if want.get(k) != got.get(k)]
else:
    notes.append("renv.lock bez pakietów — wygenerowany lock w artefaktach (make freeze)")

for n in notes:
    print("uwaga:", n)
for p in problems:
    print("DRYF:", p)
sys.exit(1 if problems else 0)
PY
  if [[ ! -s $ARTIFACTS/environment.lock.yml ]]; then
    echo "DRYF: brak environment.lock.yml z obrazu"
    return 1
  fi
  if [[ ! -s envs/python/environment.lock.yml ]]; then
    echo "uwaga: environment.lock.yml nie istnieje — wygenerowany lock w artefaktach (make freeze)"
    return $rc
  fi
  # Porównanie Pythona ma własny moduł (testowany jednostkowo): patrzy na wersje ponad działami
  # menedżerów, bo migracja conda <-> pip przy tej samej wersji nie jest suchym dryfem
  python3 ci/lock_drift.py envs/python/environment.lock.yml "$ARTIFACTS/environment.lock.yml" || rc=1
  return $rc
}

kernel_single() {
  # Twarde kryterium #9: dokładnie jedna wersja linux-image/modules/headers/tools w obrazie.
  # Fail-closed (#9): brak/niepełny dpkg-status to błąd, nie „pomijam" (wzorzec image_sca po #129) —
  # bez artefaktu kryterium jest nieweryfikowalne. Wywoływane dla general/all i flavorów pochodnych
  # (memory/histologia/radiologia/pediatria); kontrola flavora jest w acceptance_with_kernel().
  # 10-jedno-jadro.sh zostaje jako kontrola w obrazie.
  [[ -s $ARTIFACTS/dpkg-status ]] || {
    echo "Brak dpkg-status z VM — kryterium niemożliwe (#9)" >&2
    return 1
  }
  python3 ci/kernel_check.py "$ARTIFACTS/dpkg-status"
}

# Akceptacja flavora + kontrola jądra TEGO obrazu (#9). acceptance() zapisuje dpkg-status z VM
# danego flavora, a kernel_single() czyta ten sam artefakt. Dzięki temu kontrola nie może odczytać
# statusu poprzedniego obrazu ani wystartować po pominiętym buildzie (flavor functions zwracają
# wtedy 0 przed acceptance_with_kernel).
acceptance_with_kernel() {
  local img=$1 logname=$2
  acceptance "$img" "$logname" || return 1
  kernel_single || return 1
}

image_sca() {
  # #129 (recenzja #179): raport bez pakietów systemowych jest niekompletny, a bez
  # tożsamości OS — niedowiarygodny. Oba warunki zatrzymują skan PRZED ścieżką
  # "pomijam" dla locków, żeby żadna wcześniejsza asymetria wejść nie ominęła bramki.
  [[ -s $ARTIFACTS/dpkg-status ]] || {
    echo "Brak dpkg-status z VM — skan pakietow systemowych niemożliwy (#129)" >&2
    return 1
  }
  python3 ci/image_identity.py "$ARTIFACTS" || return 1
  [[ -s $ARTIFACTS/renv.lock && -s $ARTIFACTS/environment.lock.yml ]] || {
    echo "Brak locków z obrazu — pomijam"
    return 0
  }
  python3 ci/sca_requirements.py "$ARTIFACTS/environment.lock.yml" build/sca/image-requirements.txt
  local inputs=(-L "$ARTIFACTS/renv.lock" -L build/sca/image-requirements.txt)
  # pakiety systemowe (dpkg-status z VM testowej) — bez pakietu źródłowego "linux", który wywołuje
  # nieograniczone zużycie pamięci w osv-scanner (ci/osv-scanner-image.toml, issue #2)
  inputs+=(-L "dpkg-status:$ARTIFACTS/dpkg-status")
  # Raport, nie bramka: pakiety systemowe Ubuntu mają zwykle CVE bez poprawki w dystrybucji;
  # poprawki wchodzą przez nową wersję obrazu. Strażnik pilnuje pamięci (pomiar: ~1,3 GB) i czasu.
  ci/guard.sh --name "osv-scanner (obraz)" --optional --ok-codes 0,1 --timeout 10m --memory 2500M -- \
    osv-scanner scan source --no-resolve --config ci/osv-scanner-image.toml \
    --format markdown --output-file build/sca/image-osv.md "${inputs[@]}"
  local pending
  pending=$(grep -oP '^PENDING_UPGRADES=\K\d+' "$ARTIFACTS/image-release" 2>/dev/null || echo "?")
  {
    echo "### Podatności pakietów w obrazie (raport)"
    echo
    echo "Zaległe aktualizacje pakietów systemowych w chwili budowania: **$pending**"
    echo
    echo "<details><summary>osv-scanner: pakiety systemowe (bez jądra) + R + Python</summary>"
    echo
    cat build/sca/image-osv.md 2>/dev/null || echo "brak wyniku — zob. build/ci-logs/guard.jsonl"
    echo "</details>"
  } | summary >/dev/null
}

image_oval() {
  [[ -s $ARTIFACTS/dpkg-status ]] || {
    echo "Brak dpkg-status z VM — pomijam OVAL"
    return 0
  }
  # OVAL Canonical (USN): CVE pakietów NIE-jądrowych (oscap) + sygnał świeżości jądra (oval_summary.py),
  # bo oscap nie flaguje jądra (USN kluczują poprawki na wersjonowanych binarkach linux-image-*-NNN).
  # Domyka ślepą plamkę po override "linux" w osv-scanner (#2/#3). Pomiar lokalny: ~0,7 GB / ~6 s.
  ci/guard.sh --name "oscap OVAL (obraz, jądro)" --optional --timeout 10m --memory 1500M -- \
    ci/image_oval.sh "$ARTIFACTS/dpkg-status" build/sca
  {
    echo "### Skan OVAL Canonical (USN) obrazu — jądro i pakiety (#3)"
    echo
    cat build/sca/oval-summary.md 2>/dev/null || echo "brak wyniku — zob. build/ci-logs/guard.jsonl"
  } | summary >/dev/null
}

hardening_report() {
  # Raport utwardzenia z VM testowej (zebrany w acceptance). Domyślnie krok opcjonalny (zawsze 0),
  # bo audyt walidują osobne testy akceptacyjne, a odstępstwa są świadome i opisane (#11).
  # WLB_LYNIS_GATING=1 promuje go do bramki REGRESJI (#288): hardening_index poniżej baseline
  # (WLB_LYNIS_BASELINE, domyślnie 72) albo dowolne warning[] = błąd. Bez flagi — tylko raport.
  local rc=0 args=()
  if [[ ${WLB_LYNIS_GATING:-0} == 1 ]]; then
    args=(--gate --baseline "${WLB_LYNIS_BASELINE:-72}")
    if [[ ! -s $ARTIFACTS/lynis-report.dat ]]; then
      echo "Brak raportu Lynis — bramka WLB_LYNIS_GATING=1 (fail-closed)"
      return 1
    fi
  fi
  if [[ ! -s $ARTIFACTS/lynis-report.dat ]]; then
    echo "Brak raportu Lynis (VM nie wystartowała lub skan się nie wykonał) — pomijam"
    return 0
  fi
  python3 ci/lynis_report.py "${args[@]}" "$ARTIFACTS/lynis-report.dat" | summary >/dev/null || rc=$?
  grep -oP '^hardening_index=\K\d+' "$ARTIFACTS/lynis-report.dat" |
    tail -1 | sed 's/^/Lynis hardening index: /' || true
  if [[ ${WLB_LYNIS_GATING:-0} == 1 ]]; then
    if ((rc == 0)); then
      echo "Lynis: bramka regresji PASS"
    else
      echo "Lynis: bramka regresji FAIL (rc=$rc)"
    fi
  fi
  return "$rc"
}

# Flavor wlb-radiologia (#135): opt-in (etykieta build-radiologia / zmiana plików flavora / nocny build —
# workflow ustawia WLB_BUILD_RADIOLOGIA=1). Buduje warstwowo na obrazie bazowym i uruchamia tę samą
# akceptację (adaptacyjne 70-radiologia + 40-pulpit wykryją flavor). Łapie błędy runtime (np. installer FSL).
# #409 P3: pobrania zewnętrzne buildu FLAVORA (FSL z fsl.fmrib.ox.ac.uk, apt z *.ubuntu.com, Flathub)
# bywają niedostępne niezależnie od zmiany w PR. Decyzja właściciela: „na razie niech przechodzi" —
# awaria POBRANIA ZEWNĘTRZNEGO w buildzie flavora jest tolerowana (SKIP+ostrzeżenie), żeby czkawka
# serwera trzeciego nie blokowała PR-ów (np. pediatrii przez siostrzaną radiologię). UWAGA: tolerowany
# build = obraz NIEKOMPLETNY — do realnie działającej VM potrzebny czysty przebieg (re-run). Realny błąd
# buildu (nie-sieciowy) nadal FAIL. Bazy (wlb-general) NIE tolerujemy — pediatria buduje się na niej.
# Wyłączenie tolerancji: WLB_TOLERATE_EXTERNAL_BUILD=0.
_external_fetch_failure() { # $1=ścieżka logu packera
  local log=$1
  [[ -r $log ]] || return 1
  # Review #410 (dwie iteracje): fałszywy POZYTYW i fałszywy NEGATYW. Rozwiązanie:
  # (a) analizujemy TYLKO linie UI packera (prefiks ' ui: ') — to odcina surowe '[DEBUG] handshake
  #     complete!' z PACKER_LOG=1 (fałszywy pozytyw), więc wzorce timeout/urlopen są znów bezpieczne;
  # (b) OKNO ±2 linii wokół twardego błędu MUSI zawierać host — ansible get_url wypisuje `msg:` (błąd)
  #     i `url:` (host) w OSOBNYCH liniach YAML (#405/#410 miały je w 2 liniach; #407 w jednej, oba łapie).
  grep -aE ' ui: ' "$log" 2>/dev/null | grep -av 'fsl-diag| ' |
    grep -iE -B2 -A2 'Connection refused|Connection reset by peer|ConnectionResetError|Network is unreachable|Temporary failure resolving|Failed to fetch|Could not connect|ConnectionRefusedError|Unable to download FSL|<urlopen error[^>]*>|The handshake operation timed out' |
    grep -ciE 'fsl\.fmrib\.ox\.ac\.uk|archive\.ubuntu\.com|security\.ubuntu\.com|flathub\.org|dl\.flathub' >/dev/null && return 0
  _fslinstaller_network_failure "$log"
}

# #409 (przebieg 52521729521, 2026-12-29): fslinstaller wypisuje traceback w `stderr:`, a URL hosta
# dopiero w `stdout:` (>10 linii dalej). Okno ±2 z reguły ogólnej go nie widzi, więc awaria sieci
# dawała FAIL zamiast SKIP. Reguła wąska: KOŃCOWY wyjątek tracebacku to błąd sieci (URLError /
# Connection*Error / timeout), a w tym samym tracebacku jest ramka `download_file` z
# /tmp/fslinstaller.py. Instalator pobiera tylko z serwerów FSL, więc host jest wiadomy z kontekstu.
# Bez wczesnego `exit`/`grep -q`: przy `pipefail` (ci/common.sh) wcześniej zamknięty potok może dać
# SIGPIPE poprzedniego `grep` i fałszywy wynik na dużym logu.
# Błąd nie-sieciowy instalatora (np. `micromamba env update` bez dowodu sieci) nadal daje FAIL.
_fslinstaller_network_failure() { # $1=ścieżka logu packera
  grep -aE ' ui: ' "$1" 2>/dev/null | awk '
    /fsl-diag\| / { next }  # diagnostyka z rescue roli neuro_apps — nie jest dowodem przyczyny
    /Traceback \(most recent call last\):/ { in_fsl_dl = 0 }
    /File "\/tmp\/fslinstaller\.py", line [0-9]+, in download_file/ { in_fsl_dl = 1 }
    # Końcowy wyjątek tracebacku zamyka okno; tylko sieciowy liczy się jako awaria zewnętrzna
    # (HTTPError 404 = zła wersja/URL = realny błąd -> FAIL).
    /[A-Za-z_.]*(Error|Exception|timeout): / {
      if (in_fsl_dl && $0 ~ /(urllib\.error\.URLError: <urlopen error|ConnectionResetError: |ConnectionRefusedError: |TimeoutError: |socket\.timeout: )/) hit = 1
      in_fsl_dl = 0
    }
    END { exit hit ? 0 : 1 }'
}

radiologia_flavor() {
  [[ ${WLB_BUILD_RADIOLOGIA:-0} == 1 ]] || {
    if [[ ${FLAVOR:-all} == radiologia ]]; then
      echo "BŁĄD: flavor 'radiologia' uruchomiony pojedynczo z macierzy, ale WLB_BUILD_RADIOLOGIA=0 — desync changes.sh(flavors)↔ci.yml; nieopt-inowy flavor nie powinien być jobem (#317/P1-5)." >&2
      return 1
    fi
    echo "pominięto: brak etykiety build-radiologia ani zmiany plików flavora (#135)"
    return 0
  }
  local rad_full="wlb-radiologia-$IMAGE_VERSION-$IMAGE_DATE" rad_img
  rad_img="$REPO_ROOT/output/$rad_full/$rad_full.qcow2"
  rm -rf "output/$rad_full"
  echo "== Build flavora wlb-radiologia (base_image=$IMAGE) =="
  # Target in-session E2E (#277-A) włącza się TYLKO w buildach testowych CI — obraz produkcyjny
  # badacza nie zawiera fixture. Bez tego etap 5 nie ma jak dowieść wejścia (markery /run/wlb/e2e).
  # Profil test jest jawny: produkcja (domyślna) wymusza wlb_enable_e2e_target=false (#277-S3).
  if ! PACKER_LOG=1 PACKER_LOG_PATH="$LOGS/packer-radiologia.log" packer build -color=false -only='wlb-radiologia.*' \
    -var "image_version=$IMAGE_VERSION" -var "image_date=$IMAGE_DATE" \
    -var "build_cpus=$BUILD_CPUS" -var "build_memory=$BUILD_MEMORY" \
    -var "git_commit=$GIT_COMMIT" -var "git_describe=$GIT_DESCRIBE" \
    -var "git_dirty=$GIT_DIRTY" -var "build_run=$BUILD_RUN" -var "base_image=$IMAGE" \
    -var "wlb_build_profile=test" -var "wlb_enable_e2e_target=true" packer/; then
    if [[ ${WLB_TOLERATE_EXTERNAL_BUILD:-1} == 1 ]] && _external_fetch_failure "$LOGS/packer-radiologia.log"; then
      echo "OSTRZEŻENIE (#409 P3): build wlb-radiologia padł na POBRANIU ZEWNĘTRZNYM (FSL/apt/Flathub) — toleruję, SKIP (nie blokuję PR). Obraz NIEKOMPLETNY; do działającej VM potrzebny re-run. WLB_TOLERATE_EXTERNAL_BUILD=0 wymusza FAIL. Log: packer-radiologia.log."
      return 0
    fi
    echo "build flavora wlb-radiologia nieudany (packer-radiologia.log w artefaktach etapu 5)"
    return 1
  fi
  ci/image-size-report.sh "$rad_img" "$rad_full" || return 1
  echo "== Akceptacja wlb-radiologia =="
  WLB_E2E_DESKTOP=required acceptance_with_kernel "$rad_img" acceptance-radiologia
}

# Flavor wlb-pediatria (#271): opt-in (etykieta build-pediatria / zmiana plików flavora / nocny build —
# workflow ustawia WLB_BUILD_PEDIATRIA=1). Buduje warstwowo na obrazie bazowym i uruchamia akceptację
# (adaptacyjne 72-pediatria + 40-pulpit wykryją flavor). Łapie init klastra PG na /workspace i realne
# połączenie DBeaver/JDBC przez .pgpass — tego nie dowiedzie test jednostkowy.
pediatria_flavor() {
  [[ ${WLB_BUILD_PEDIATRIA:-0} == 1 ]] || {
    if [[ ${FLAVOR:-all} == pediatria ]]; then
      echo "BŁĄD: flavor 'pediatria' uruchomiony pojedynczo z macierzy, ale WLB_BUILD_PEDIATRIA=0 — desync changes.sh(flavors)↔ci.yml; nieopt-inowy flavor nie powinien być jobem (#317/P1-5)." >&2
      return 1
    fi
    echo "pominięto: brak etykiety build-pediatria ani zmiany plików flavora (#271)"
    return 0
  }
  local ped_full="wlb-pediatria-$IMAGE_VERSION-$IMAGE_DATE" ped_img
  ped_img="$REPO_ROOT/output/$ped_full/$ped_full.qcow2"
  rm -rf "output/$ped_full"
  echo "== Build flavora wlb-pediatria (base_image=$IMAGE) =="
  if ! PACKER_LOG=1 PACKER_LOG_PATH="$LOGS/packer-pediatria.log" packer build -color=false -only='wlb-pediatria.*' \
    -var "image_version=$IMAGE_VERSION" -var "image_date=$IMAGE_DATE" \
    -var "build_cpus=$BUILD_CPUS" -var "build_memory=$BUILD_MEMORY" \
    -var "git_commit=$GIT_COMMIT" -var "git_describe=$GIT_DESCRIBE" \
    -var "git_dirty=$GIT_DIRTY" -var "build_run=$BUILD_RUN" -var "base_image=$IMAGE" \
    -var "wlb_enable_e2e_target=true" packer/; then
    echo "build flavora wlb-pediatria nieudany (packer-pediatria.log w artefaktach etapu 5)"
    return 1
  fi
  ci/image-size-report.sh "$ped_img" "$ped_full" || return 1
  echo "== Akceptacja wlb-pediatria =="
  WLB_E2E_DESKTOP=required acceptance_with_kernel "$ped_img" acceptance-pediatria
}

# Flavor wlb-memory (#105): opt-in (etykieta build-memory / zmiana plików flavora / nocny build —
# workflow ustawia WLB_BUILD_MEMORY=1). Buduje warstwowo na obrazie bazowym i uruchamia tę samą
# akceptację (adaptacyjne 45-memory + 40-pulpit wykryją flavor). Potwierdza instalację LibreOffice Calc
# i konwersję CSV->ODS na realnym obrazie.
memory_flavor() {
  [[ ${WLB_BUILD_MEMORY:-0} == 1 ]] || {
    if [[ ${FLAVOR:-all} == memory ]]; then
      echo "BŁĄD: flavor 'memory' uruchomiony pojedynczo z macierzy, ale WLB_BUILD_MEMORY=0 — desync changes.sh(flavors)↔ci.yml; nieopt-inowy flavor nie powinien być jobem (#317/P1-5)." >&2
      return 1
    fi
    echo "pominięto: brak etykiety build-memory ani zmiany plików flavora (#105)"
    return 0
  }
  local mem_full="wlb-memory-$IMAGE_VERSION-$IMAGE_DATE" mem_img
  mem_img="$REPO_ROOT/output/$mem_full/$mem_full.qcow2"
  rm -rf "output/$mem_full"
  echo "== Build flavora wlb-memory (base_image=$IMAGE) =="
  if ! PACKER_LOG=1 PACKER_LOG_PATH="$LOGS/packer-memory.log" packer build -color=false -only='wlb-memory.*' \
    -var "image_version=$IMAGE_VERSION" -var "image_date=$IMAGE_DATE" \
    -var "build_cpus=$BUILD_CPUS" -var "build_memory=$BUILD_MEMORY" \
    -var "git_commit=$GIT_COMMIT" -var "git_describe=$GIT_DESCRIBE" \
    -var "git_dirty=$GIT_DIRTY" -var "build_run=$BUILD_RUN" -var "base_image=$IMAGE" \
    -var "wlb_build_profile=test" -var "wlb_enable_e2e_target=true" packer/; then
    echo "build flavora wlb-memory nieudany (packer-memory.log w artefaktach etapu 5)"
    return 1
  fi
  echo "== Akceptacja wlb-memory =="
  WLB_E2E_DESKTOP=required acceptance_with_kernel "$mem_img" acceptance-memory
}

# Flavor wlb-histologia (#108): opt-in (etykieta build-histologia / zmiana plików flavora / nocny build —
# workflow ustawia WLB_BUILD_HISTOLOGIA=1). Buduje warstwowo na obrazie bazowym i uruchamia tę samą
# akceptację (adaptacyjne 47-histologia + 40-pulpit wykryją flavor). Łapie błędy runtime: instalację
# jamovi-Flatpak i — kluczowo — start sandboxa bwrap (nieuprzywilejowane userns na utwardzonym jądrze).
histologia_flavor() {
  [[ ${WLB_BUILD_HISTOLOGIA:-0} == 1 ]] || {
    if [[ ${FLAVOR:-all} == histologia ]]; then
      echo "BŁĄD: flavor 'histologia' uruchomiony pojedynczo z macierzy, ale WLB_BUILD_HISTOLOGIA=0 — desync changes.sh(flavors)↔ci.yml; nieopt-inowy flavor nie powinien być jobem (#317/P1-5)." >&2
      return 1
    fi
    echo "pominięto: brak etykiety build-histologia ani zmiany plików flavora (#108)"
    return 0
  }
  local his_full="wlb-histologia-$IMAGE_VERSION-$IMAGE_DATE" his_img
  his_img="$REPO_ROOT/output/$his_full/$his_full.qcow2"
  rm -rf "output/$his_full"
  echo "== Build flavora wlb-histologia (base_image=$IMAGE) =="
  if ! PACKER_LOG=1 PACKER_LOG_PATH="$LOGS/packer-histologia.log" packer build -color=false -only='wlb-histologia.*' \
    -var "image_version=$IMAGE_VERSION" -var "image_date=$IMAGE_DATE" \
    -var "build_cpus=$BUILD_CPUS" -var "build_memory=$BUILD_MEMORY" \
    -var "git_commit=$GIT_COMMIT" -var "git_describe=$GIT_DESCRIBE" \
    -var "git_dirty=$GIT_DIRTY" -var "build_run=$BUILD_RUN" -var "base_image=$IMAGE" \
    -var "wlb_build_profile=test" -var "wlb_enable_e2e_target=true" packer/; then
    echo "build flavora wlb-histologia nieudany (packer-histologia.log w artefaktach etapu 5)"
    return 1
  fi
  ci/image-size-report.sh "$his_img" "$his_full" || return 1
  echo "== Akceptacja wlb-histologia =="
  WLB_E2E_DESKTOP=required acceptance_with_kernel "$his_img" acceptance-histologia
}

# Wariant cloud-init: mirror pakietów (#288 klasa 4, IMG-004/#16).
# Weryfikuje konfigurację kuratorowanego mirrora PyPI/CRAN z testowym proxy_sink.py.
acceptance_mirror() {
  local img=${1:-$IMAGE}
  local tmpl="$REPO_ROOT/tests/cloud-init/user-data-mirror.yaml"
  [[ -f $tmpl ]] || {
    echo "brak szablonu $tmpl — pomijam"
    return 0
  }
  echo "== Akceptacja wariantu mirror (RESEARCHER_PACKAGE_INSTALL=mirror) =="
  USER_DATA_TEMPLATE="$tmpl" acceptance "$img" acceptance-mirror
}

mkdir -p build/sca "$ARTIFACTS"
if [[ ${1:-} == image-sca ]]; then
  # osobny krok CI: artefakty ostatniego budowania, niezależnie od daty w nazwie
  # (najnowszy katalog, który faktycznie zawiera locki — mkdir powyżej mógł utworzyć pusty)
  if [[ ! -s $ARTIFACTS/renv.lock ]]; then
    latest=$(find build/artifacts -mindepth 2 -maxdepth 2 -name renv.lock -printf '%T@ %h\n' | sort -nr | head -1 | cut -d' ' -f2-)
    [[ -n $latest ]] && ARTIFACTS=$latest
  fi
  echo "Artefakty: $ARTIFACTS"
  run_check "Podatności pakietów w obrazie (raport)" image_sca
  run_check "Skan OVAL Canonical obrazu (raport)" image_oval
  finish
  exit
fi

if [[ ${1:-} == build-base || ${1:-} == build ]]; then
  step "Budowanie obrazu bazowego $FULL"
  build_image
  endstep
  # #421: fail-fast po 5a — dryf locków zatrzymuje pipeline PRZED macierzą flavorów.
  # Opt-in w CI (GitHub/GitLab ustawiają WLB_LOCK_DRIFT_IN_BASE=1); lokalnie domyślnie 0.
  if [[ ${WLB_LOCK_DRIFT_IN_BASE:-0} == 1 ]]; then
    run_check "Dryf zamrożonych wersji po 5a (fail-fast, #421)" lock_drift
  fi
  finish
  exit 0
fi

FLAVOR=${WLB_FLAVOR:-${1:-all}}
echo "Uruchamiam testy integracji dla wariantu: $FLAVOR"
step "Budowanie obrazu $FULL"
build_image
endstep
flavor_dispatch() {
  case $FLAVOR in
    general)
      run_check "Kryteria akceptacji MVP" acceptance
      run_check "Obserwowalność: zdarzenia z kontraktu w logu centralnym (SIEM)" siem_delivery
      run_check "Wazuh: dekodery i reguły na logu z SIEM (#17)" siem_wazuh
      run_check "Migracja na istniejącym dysku roboczym" migration
      run_check "Wariant cloud-init: mirror pakietów (#288 klasa 4)" acceptance_mirror
      run_check "Dryf zamrożonych wersji (envs/*.lock vs obraz)" lock_drift
      run_check "Jedno jądro w obrazie (#9)" kernel_single
      run_check "Utwardzenie systemu (Lynis, raport; bramka z WLB_LYNIS_GATING=1)" hardening_report
      ;;
    memory)
      run_check "Flavor wlb-memory: build + akceptacja (#105)" memory_flavor
      ;;
    histologia)
      run_check "Flavor wlb-histologia: build + akceptacja (#108)" histologia_flavor
      ;;
    radiologia)
      run_check "Flavor wlb-radiologia: build + akceptacja (#135)" radiologia_flavor
      ;;
    pediatria)
      run_check "Flavor wlb-pediatria: build + akceptacja (#271)" pediatria_flavor
      ;;
    mirror)
      run_check "Wariant cloud-init: mirror pakietów (#288 klasa 4)" acceptance_mirror
      ;;
    all | *)
      run_check "Kryteria akceptacji MVP" acceptance
      run_check "Obserwowalność: zdarzenia z kontraktu w logu centralnym (SIEM)" siem_delivery
      run_check "Wazuh: dekodery i reguły na logu z SIEM (#17)" siem_wazuh
      run_check "Migracja na istniejącym dysku roboczym" migration
      run_check "Wariant cloud-init: mirror pakietów (#288 klasa 4)" acceptance_mirror
      run_check "Dryf zamrożonych wersji (envs/*.lock vs obraz)" lock_drift
      run_check "Jedno jądro w obrazie (#9)" kernel_single
      run_check "Utwardzenie systemu (Lynis, raport; bramka z WLB_LYNIS_GATING=1)" hardening_report
      run_check "Flavor wlb-radiologia: build + akceptacja (#135)" radiologia_flavor
      run_check "Flavor wlb-memory: build + akceptacja (#105)" memory_flavor
      run_check "Flavor wlb-histologia: build + akceptacja (#108)" histologia_flavor
      ;;
  esac
}
flavor_dispatch
finish
