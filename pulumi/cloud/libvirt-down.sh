#!/usr/bin/env bash
# Etap 6c, stack libvirt (#497): usuwa domenę i wolumeny przebiegu. Idempotentny — brak zasobu nie
# jest błędem (teardown po częściowo udanym create musi przejść do końca, wzorzec 6b).
set -uo pipefail
: "${WLB_CLOUD_RUN_ID:?}" "${WLB_CLOUD_LIBVIRT_URI:?}" "${WLB_CLOUD_LIBVIRT_POOL:?}"
RUN=$WLB_CLOUD_RUN_ID
virsh() { command virsh -q -c "$WLB_CLOUD_LIBVIRT_URI" "$@"; }

virsh destroy "$RUN" >/dev/null 2>&1
virsh undefine "$RUN" --nvram >/dev/null 2>&1 || virsh undefine "$RUN" >/dev/null 2>&1
# nakładka przed bazą (backing chain)
for vol in system workspace seed base; do
  name=$RUN-$vol.qcow2
  [[ $vol == seed ]] && name=$RUN-seed.iso
  virsh vol-delete --pool "$WLB_CLOUD_LIBVIRT_POOL" "$name" >/dev/null 2>&1
done
if virsh dominfo "$RUN" >/dev/null 2>&1; then
  echo "domena $RUN nadal istnieje po sprzątaniu" >&2
  exit 1
fi
echo "domena $RUN usunięta"
