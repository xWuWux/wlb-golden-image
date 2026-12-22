#!/usr/bin/env bash
# Etap 6c, stack libvirt (#497): tworzy domenę z golden image przez pulę libvirt. Wołany przez
# pulumi_command (create) z programu pulumi/cloud/__main__.py; sprząta libvirt-down.sh (delete).
#
# Dyski idą przez pulę (vol-upload), nie przez ścieżki w repo: qemu działa jako libvirt-qemu i nie
# przejdzie przez katalog domowy z prawami 750. Obraz bazowy nie jest modyfikowany — system startuje
# z nakładki qcow2 (backing), dysk roboczy jest osobny (vdb), seed cloud-init jako vdc (jak run-local.sh).
set -euo pipefail
: "${WLB_CLOUD_RUN_ID:?}" "${WLB_CLOUD_IMAGE:?}" "${WLB_CLOUD_SEED:?}" "${WLB_CLOUD_LIBVIRT_URI:?}"
: "${WLB_CLOUD_LIBVIRT_POOL:?}" "${WLB_CLOUD_LIBVIRT_POOL_DIR:?}" "${WLB_CLOUD_LIBVIRT_NETWORK:?}"
RUN=$WLB_CLOUD_RUN_ID
POOL=$WLB_CLOUD_LIBVIRT_POOL
virsh() { command virsh -q -c "$WLB_CLOUD_LIBVIRT_URI" "$@"; }

if ! virsh pool-info "$POOL" >/dev/null 2>&1; then
  virsh pool-define-as "$POOL" dir --target "$WLB_CLOUD_LIBVIRT_POOL_DIR" >/dev/null
  virsh pool-build "$POOL" >/dev/null
fi
[[ $(virsh pool-info "$POOL" | awk '/^State:/ {print $2}') == running ]] || virsh pool-start "$POOL" >/dev/null

upload() { # nazwa plik format
  virsh vol-create-as "$POOL" "$1" "$(stat -c %s "$2")" --format "$3" >/dev/null
  virsh vol-upload --pool "$POOL" "$1" "$2"
}

# Overlay nie może być mniejszy od bazy (obcięta tablica partycji, #135): max(40 GiB, rozmiar obrazu).
virtual=$(qemu-img info --output=json "$WLB_CLOUD_IMAGE" | python3 -c 'import json,sys; print(json.load(sys.stdin)["virtual-size"])')
overlay=$((virtual > 40 * 1024 ** 3 ? virtual : 40 * 1024 ** 3))

upload "$RUN-base.qcow2" "$WLB_CLOUD_IMAGE" qcow2
virsh vol-create-as "$POOL" "$RUN-system.qcow2" "$overlay" --format qcow2 \
  --backing-vol "$RUN-base.qcow2" --backing-vol-format qcow2 >/dev/null
virsh vol-create-as "$POOL" "$RUN-workspace.qcow2" 20G --format qcow2 >/dev/null
upload "$RUN-seed.iso" "$WLB_CLOUD_SEED" raw

virt-install --connect "$WLB_CLOUD_LIBVIRT_URI" --name "$RUN" \
  --memory "${WLB_CLOUD_VM_MEMORY:-8192}" --vcpus "${WLB_CLOUD_VM_CPUS:-4}" --cpu host-passthrough \
  --import --osinfo detect=on,require=off \
  --disk "vol=$POOL/$RUN-system.qcow2,bus=virtio" \
  --disk "vol=$POOL/$RUN-workspace.qcow2,bus=virtio" \
  --disk "vol=$POOL/$RUN-seed.iso,bus=virtio,readonly=on" \
  --network "network=$WLB_CLOUD_LIBVIRT_NETWORK,model=virtio" \
  --graphics none --console pty,target_type=serial --noautoconsole >/dev/null
echo "domena $RUN uruchomiona ($WLB_CLOUD_LIBVIRT_URI, pula $POOL)"
