#!/usr/bin/env bash
# Stage 6c (#497): wdrożenie golden image przez Pulumi (pulumi/cloud) — placeholder „pod dowolną
# chmurę”. Wszystko, co utworzono, jest usuwane na końcu (pulumi destroy w trapie) — także po błędzie.
#
#   WLB_CLOUD_STACK=aws-emu   konfiguracja AWS na emulatorze (moto; API, BEZ bootu) — domyślnie
#   WLB_CLOUD_STACK=libvirt   realny boot obrazu na własnym KVM + gotowość wlb-firstboot
#   WLB_CLOUD_ENFORCE=0|1     0 (domyślnie) = niezaliczony test raportowany, rc 0 (jak PERF_ENFORCE w 6a);
#                             błąd konfiguracji/narzędzi kończy się rc 2 zawsze
#   WLB_CLOUD_IMAGE           (libvirt) obraz qcow2; domyślnie najnowszy output/*.qcow2
#   WLB_CLOUD_AWS_ENDPOINT    (aws-emu) gotowy emulator (np. LocalStack z tokenem); puste = moto w kontenerze
#   WLB_CLOUD_READY_CHECK     (libvirt) polecenie gotowości w VM; domyślnie cloud-init + firstboot.done
#   WLB_CLOUD_ACCEPTANCE=1    (libvirt) dodatkowo kryteria akceptacji z 6b (tests/acceptance-remote.sh)
# shellcheck source=ci/common.sh
. "$(dirname "$0")/common.sh"

# moto (Apache-2.0) zamiast LocalStack: obraz LocalStack od 2026 wymaga LOCALSTACK_AUTH_TOKEN (exit 55),
# a 6c ma działać bez żadnych poświadczeń (#497). Digest przypięty — aktualizacja świadomie, w PR.
MOTO_IMAGE=motoserver/moto@sha256:9d6a02f85c40484818cece7a5f54cb27ca4a5eabcfe395c8da1462dcd4997219

STACK=${WLB_CLOUD_STACK:-aws-emu}
ENFORCE=${WLB_CLOUD_ENFORCE:-0}
[[ $ENFORCE == 0 || $ENFORCE == 1 ]] || {
  echo "WLB_CLOUD_ENFORCE=$ENFORCE: oczekiwano 0 albo 1" >&2
  exit 2
}
config_die() {
  echo "6c: $*" >&2
  exit 2
}
for tool in pulumi uv; do command -v "$tool" >/dev/null || config_die "wymagane $tool (make tools)"; done
PROJECT=pulumi/cloud
uv sync -q --frozen --project "$PROJECT" || config_die "uv sync pulumi/cloud nie przeszedł"
contract() { uv run -q --frozen --project "$PROJECT" python ci/cloud_stack.py "$@"; }

RUN_ID=wlb-6c-$(ci_run_id)-$(date +%s)
WORK=$REPO_ROOT/build/cloud-6c/$STACK
rm -rf "$WORK"
mkdir -p "$WORK/state"
ssh-keygen -q -t ed25519 -N '' -C "$RUN_ID" -f "$WORK/id_ed25519" <<<y >/dev/null
"$REPO_ROOT/tests/lib/test-pki.sh" "$WORK" >/dev/null

overrides=()
targets=()
case $STACK in
  aws-emu)
    targets+=("${WLB_CLOUD_AWS_ENDPOINT:-moto}")
    [[ -n ${WLB_CLOUD_AWS_ENDPOINT:-} ]] || require docker
    ;;
  libvirt)
    require virsh virt-install qemu-img cloud-localds ssh
    URI=${WLB_CLOUD_LIBVIRT_URI:-qemu:///system}
    NET=${WLB_CLOUD_LIBVIRT_NETWORK:-default}
    targets+=("$URI" "$NET")
    # Nieaktywna sieć = błąd ŚRODOWISKA (rc 2, blokuje), nie „niezaliczony test” schowany w raporcie
    # (CI 52477391400: virt-install „network 'default' is not active” przy zielonym jobie report-only).
    virsh -q -c "$URI" net-info "$NET" 2>/dev/null | grep -Eq '^Active:[[:space:]]+yes$' ||
      config_die "sieć libvirt $NET nie jest aktywna (virsh -c $URI net-start $NET)"
    export WLB_CLOUD_IMAGE
    WLB_CLOUD_IMAGE=$(contract image --explicit "${WLB_CLOUD_IMAGE:-}" --output-dir "$REPO_ROOT/output") ||
      config_die "brak obrazu"
    # Sieć NAT libvirt zamiast sieci user QEMU (10.0.2.0/24 z szablonu): zapora wlb-firstboot musi
    # wpuścić SSH z hosta, a usługi „hosta” (proxy/SIEM/NTP) są pod adresem bramki sieci.
    read -r HOST_IP CIDR < <(virsh -q -c "$URI" net-dumpxml "$NET" | python3 -c '
import ipaddress, sys, xml.etree.ElementTree as ET
ip = ET.fromstring(sys.stdin.read()).find("ip")
addr, mask = ip.get("address"), ip.get("netmask") or ip.get("prefix")
net = ipaddress.ip_network(addr + "/" + mask, strict=False)
print(addr, net)') || config_die "nie odczytano sieci libvirt $NET"
    overrides+=(--set "ADMIN_SSH_CIDR=$CIDR" --set "HUB_ALLOWED_CIDR=$CIDR"
      --set "PROXY_URL=http://$HOST_IP:3128" --set "EGRESS_ALLOW=\"$HOST_IP:3128\""
      --set "NTP_SERVERS=$HOST_IP" --set "SIEM_HOST=$HOST_IP")
    ;;
esac
contract check-stack "$STACK" "${targets[@]/#/--target=}" >/dev/null || exit 2

step "User-data 6c (kontrakt lab.env)"
contract render --template tests/cloud-init/user-data.yaml --out "$WORK/user-data" \
  --sub "SSH_PUBKEY=$WORK/id_ed25519.pub" --sub-b64 "SIEM_CA_B64=$WORK/siem-ca.pem" \
  --sub-b64 "HUB_CERT_B64=$WORK/hub.pem" --sub-b64 "HUB_KEY_B64=$WORK/hub.key" \
  --sub-b64 "HUB_CA_B64=$WORK/siem-ca.pem" "${overrides[@]}" || exit 2
endstep

export WLB_CLOUD_RUN_ID=$RUN_ID WLB_CLOUD_USER_DATA=$WORK/user-data
export PULUMI_BACKEND_URL="file://$WORK/state" PULUMI_CONFIG_PASSPHRASE="" PULUMI_SKIP_UPDATE_CHECK=true
pulumi_() { pulumi --cwd "$PROJECT" --stack "$STACK" --non-interactive "$@"; }

# shellcheck disable=SC2329  # wywoływana przez trap
cleanup() {
  echo "Sprzątanie $RUN_ID"
  pulumi_ destroy --yes --skip-preview >"$WORK/destroy.log" 2>&1 || {
    echo "UWAGA: pulumi destroy nie przeszedł — log: $WORK/destroy.log" >&2
    tail -20 "$WORK/destroy.log" >&2
  }
  [[ -n ${MOTO:-} ]] && docker rm -f "$MOTO" >/dev/null 2>&1
  return 0
}
trap cleanup EXIT

if [[ $STACK == aws-emu && -z ${WLB_CLOUD_AWS_ENDPOINT:-} ]]; then
  step "Emulator AWS (moto)"
  MOTO=$RUN_ID-moto
  docker run -d --rm --name "$MOTO" -p 127.0.0.1::5000 "$MOTO_IMAGE" >/dev/null || config_die "moto nie wystartował"
  WLB_CLOUD_AWS_ENDPOINT="http://$(docker port "$MOTO" 5000/tcp | head -1)"
  export WLB_CLOUD_AWS_ENDPOINT
  for _ in $(seq 1 30); do
    curl -fs -o /dev/null "$WLB_CLOUD_AWS_ENDPOINT/moto-api/" && break
    sleep 1
  done
  endstep
fi
if [[ $STACK == libvirt ]]; then
  cloud-localds "$WORK/seed.iso" "$WORK/user-data" <(printf 'instance-id: %s\nlocal-hostname: lab-test01\n' "$RUN_ID")
  export WLB_CLOUD_SEED=$WORK/seed.iso WLB_CLOUD_LIBVIRT_URI=$URI WLB_CLOUD_LIBVIRT_NETWORK=$NET
fi

pulumi --cwd "$PROJECT" --non-interactive stack init "$STACK" >"$WORK/stack-init.log" 2>&1 ||
  pulumi_ stack select >/dev/null 2>&1 || config_die "pulumi stack init $STACK: $(tail -3 "$WORK/stack-init.log")"
rc=0
fail() {
  echo "NIE ZALICZONO: $*"
  rc=1
}

step "pulumi up ($STACK)"
# testy mają się zakończyć werdyktem, nie przerwaniem skryptu (set -e z common.sh)
set +e
pulumi_ up --yes --skip-preview --suppress-progress 2>&1 | tee "$WORK/up.log"
up_rc=${PIPESTATUS[0]}
endstep
if ((up_rc != 0)); then
  fail "pulumi up rc=$up_rc"
else
  pulumi_ stack output --json >"$WORK/outputs.json"
  case $STACK in
    aws-emu)
      step "Kryteria konfiguracji (aws-emu)"
      python3 - "$WORK/outputs.json" <<'PY' || fail "konfiguracja AWS niezgodna z kontraktem"
import json, sys
out = json.load(open(sys.argv[1]))
checks = {
    "instancja utworzona": bool(out.get("instance_id")),
    "obraz zarejestrowany (AMI)": str(out.get("ami_id", "")).startswith("ami-"),
    "user-data dotarł bez zmian": out.get("user_data_sha256") == out.get("user_data_roundtrip_sha256"),
}
for name, ok in checks.items():
    print(f"  {'PASS' if ok else 'FAIL'} {name}")
sys.exit(0 if all(checks.values()) else 1)
PY
      endstep
      ;;
    libvirt)
      step "Boot i gotowość VM ($RUN_ID)"
      HOST=
      for _ in $(seq 1 60); do
        HOST=$(virsh -q -c "$URI" domifaddr "$RUN_ID" 2>/dev/null | awk '/ipv4/ {sub("/.*", "", $4); print $4; exit}')
        [[ -n $HOST ]] && break
        sleep 5
      done
      SSH=(ssh -q -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ConnectTimeout=5
        -i "$WORK/id_ed25519" "wlbadmin@$HOST")
      if [[ -z $HOST ]]; then
        fail "VM nie dostała adresu w sieci $NET"
      else
        for _ in $(seq 1 90); do
          "${SSH[@]}" true 2>/dev/null && break
          sleep 10
        done
        READY=${WLB_CLOUD_READY_CHECK:-'cloud-init status --wait >/dev/null; sudo cat /var/lib/wlb/firstboot.done'}
        "${SSH[@]}" "$READY" || fail "VM $HOST nie osiągnęła gotowości ($READY)"
        if [[ $rc == 0 && ${WLB_CLOUD_ACCEPTANCE:-0} == 1 ]]; then
          # shellcheck disable=SC2016  # zmienne rozwija powłoka w VM
          cat tests/lib/remote-common.sh tests/acceptance-remote.sh |
            "${SSH[@]}" 'f=$(mktemp) && cat >"$f" && sudo bash "$f" </dev/null; rc=$?; rm -f "$f"; exit $rc' |
            tee "$WORK/acceptance.log"
          ((PIPESTATUS[1] == 0)) || fail "kryteria akceptacji"
        fi
      fi
      endstep
      ;;
  esac
fi

{
  echo "### Etap 6c — wdrożenie przez Pulumi (\`$STACK\`)"
  echo
  if ((rc == 0)); then echo "✅ zaliczony"; else echo "❌ niezaliczony (WLB_CLOUD_ENFORCE=$ENFORCE)"; fi
} | summary >/dev/null
if ((rc != 0 && ENFORCE == 0)); then
  ci_annotate warning "6c (raport)" "Etap 6c ($STACK) niezaliczony — report-only, nie blokuje (WLB_CLOUD_ENFORCE=0)"
  exit 0
fi
exit "$rc"
