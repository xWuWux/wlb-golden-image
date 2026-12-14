# #25c — etap 6b (integracja na docelowym hypervisorze) + kryteria akceptacji 6a/6b

> Propozycja/design. Autor analizy: agy; recenzja i weryfikacja: claude. **Nie jest to przyjęty ADR** i nie upoważnia do zmian produkcji. Etap 6b jest **twardo zablokowany** przez #15 (Proxmox vs OpenStack, krytyczny/otwarty). Etap 6a (perf) jest **niezależny od #15** i może powstać wcześniej.

**Powiązania:** #25 (dual-run), #25a (0–5 + release/telemetry/retry/guard/status), **#25c = 6a + 6b**, #15 (decyzja hypervisor), #10/#417 (perf), #12b/#224 (magazyn wydań)

## 1. Stan bazowy (zweryfikowany w repo)

- GUMed nie ma OpenStacka; `ci/ephemeral-openstack.sh` i `OPENSTACK_*` są nieużywane (`docs/runbooks/RB-etapy-ci.md`, `docs/runbooks/RB-cutover-gitlab.md`).
- Etap 5 na GitLab działa w child pipeline na runnerze `ipcmc-cortex-kvm` (VM 250: 24 vCPU / 64 GiB, max 3 joby naraz × 14 GiB / 7 CPU, bez `privileged`, tylko protected refs przez `.etap5_rules`), z przekazaniem obrazu >4 GB przez `/ci-images/wlb-golden-image/$PARENT_PIPELINE_ID` (`ci/gitlab_stage5.py`).
- `[Zweryfikowane — claude]` Obrazy Packera budują się bez `machine_type`/`firmware` → domyślnie **pc/i440fx/SeaBIOS (legacy BIOS)** (`packer/*.pkr.hcl`: tylko `format=qcow2`, `disk_interface=virtio`, `accelerator=kvm`). Obraz BIOS wstaje na Proxmox (SeaBIOS/i440fx), ale **q35+OVMF/UEFI jest wymagane dla GPU passthrough** (RTX PRO 6000) — czyli zależność *obrazu* (nie tylko infry) dla ścieżki GPU. Patrz pkt 2d.

## 2. Rola 6b i mapowanie na `ipcmc-cortex-kvm`

Efemeryczne wdrożenie zweryfikowanego w 5a/5 obrazu qcow2 (artifact promotion + sha256) na **docelowy hypervisor** (Proxmox VE strefy testowej) i test cyklu na prawdziwym storage/sieci/cloud-init:

- (a) odrzucenie *prod* (guard jak `ci/ephemeral-openstack.sh`),
- (b) import/klon qcow2 + osobny dysk roboczy `/workspace` (odpowiednik `vdb`) + cloud-init,
- (c) oczekiwanie na `/var/lib/wlb/firstboot.done` → SSH (`tests/lib/remote-common.sh`) → `tests/acceptance-remote.sh` → zapis `acceptance.log`,
- (d) test izolacji SDN per-Lab + warunkowy test GPU,
- (e) **bezwarunkowy cleanup** (trap EXIT + `after_script` w GitLabie na wypadek cancel/timeout).

**Mapowanie na runner:**

- Uruchamiany w tym samym child pipeline (lub osobnym child stage po integracji) z `needs:[integration:<flavor>]` — **nie równolegle** z integracją (ochrona limitu 3 slotów × 14 GiB/7 CPU na VM 250).
- Wyłącznie protected refs (`.etap5_rules`, zero MR), opt-in (etykieta/flag `deploy-test` albo release RC) przy `image=true`; **bez ruszania `ci/guard.sh`** (tor pi).
- Rozgraniczenie: `ipcmc-cortex-kvm` jest **klientem control-plane** Proxmoksa testowego (nie potrzebuje nested KVM dla samej VM Proxmoxa), ale wymaga L3 do API testowego Proxmox, transferu >4 GB z `/ci-images/...` na storage Proxmox oraz dedykowanego tokenu ograniczonego do puli testowej (prefiks `wlb-ci-*`). Wzorzec `powiadom-infrastrukture` (fire-and-forget) **nie wystarcza** — wymaga `strategy:depend` + zwrotu `acceptance.log` + gwarantowanego teardown.

## 3. Twarda zależność od #15 — 6 punktów do rozstrzygnięcia przed 6b

`Chmura_prywatna_IP_CMC_architektura.docx` rekomenduje Proxmox VE 9.2 + Ceph Tentacle + PBS 4.2, ale #15 formalnie trwa bez ADR. #15 musi przesądzić:

1. **Platforma docelowa i IaC:** ADR Proxmox VE vs OpenStack + narzędzie (OpenTofu/Terraform `bpg/proxmox` vs Ansible/`pvesh`/`qm`), dedykowana pula testowa odseparowana od prod, model uprawnień tokenu CI (tylko pula/prefiks testowy).
2. **Format obrazu qcow2 i storage `/workspace`:** ścieżka importu >4 GB (np. `importdisk`/`qemu-img convert` do Ceph RBD raw vs lokalne qcow2), nazwa urządzenia dysku roboczego (`virtio-blk vdb` vs `virtio-scsi sdb` dla cloud-init/firstboot), provisioning Ceph RBD dla `/workspace`.
3. **Sieć per-Lab (Proxmox SDN vs Neutron) i ścieżka SSH/proxy:** typ strefy SDN (Simple/VLAN/VXLAN/EVPN), trasa L3 z `ipcmc-cortex-kvm` do SSH testowej VM w izolowanej podsieci (bez łamania `HUB_ALLOWED_CIDR`), dostęp do `EGRESS_ALLOW` proxy, obsługa wielu CIDR admina (#387). Źródła: `WLB_Specs.txt`, `wlb-firstboot` (izolacja P2P per-Lab).
4. **GPU passthrough / partycjonowanie:** PCI/VFIO passthrough vs vGPU/MIG, **typ maszyny QEMU (q35 + OVMF/UEFI vs obecny BIOS/pc z Packera — zmienia sam obraz qcow2)**, dostępność węzła GPU w środowisku testowym 6b. Źródło: `WLB_Specs.txt` (1× RTX PRO 6000 96 GB passthrough, `wlb-radiologia`).
5. **Profile VM vs flavory obrazu:** rozdzielenie 5 flavorów *zawartości* (`release/image-catalog.json`) od 4 profili *sprzętowych* VM z `WLB_Specs.txt` (8/32, 16/128+GPU, 16/256, 32/128) + sposób cloud-init (NoCloud/ConfigDrive) + testowe udziały CephFS/NFS (`/sluza-*`, `/data-mart`, `/docs`, `/projekt`).
6. **Kontrakt z #12b/#224 i TTL sierot:** jak 6b pobiera kandydatów RC z przyszłego magazynu (#12b po #15, `docs/wersjonowanie-wydan.md`) i jaki garbage-collector czyści osierocone VM `wlb-ci-*` po ubiciu joba.

## 4. 6a (perf) vs 6b (integracja)

| | 6a — perf | 6b — integracja |
|---|---|---|
| Co | Regresja samego obrazu na lokalnym QEMU/KVM runnera pod limitami cgroup; mediana 3 powtórzeń 8 metryk (`ci/perf.sh`, `perf-budget.env`, `perf_summary.py`; `tests/lib/local-common.sh` max 4 vCPU / 8192 MiB) | End-to-end na docelowym hypervisorze: SDN, Ceph/storage, cloud-init hypervisora, `acceptance-remote.sh`, opcjonalnie GPU/profil sprzętowy |
| NIE jest | pomiarem SLA ani pojemności | testem jednostkowym — to pełny cykl VM |
| Zależność #15 | **Niezależne** | **Twardo zablokowane** |

## 5. Draft kryteriów akceptacji #25c

**Wspólne**
1. Artifact promotion + SHA-256: 6a i 6b używają dokładnie tego samego qcow2 z 5a/5 (przy `image=false` pomijane).
2. Bezpieczeństwo: wyłącznie protected refs (`.etap5_rules`, bez MR), twardy guard blokujący *prod*, bez omijania `ci/guard.sh`.
3. Parytet i telemetria: oba joby zmapowane w `ci/dual_run_parity.py` i raportowane w telemetry (`.post`).

**6a — perf na GitLab KVM**
4. `ci/perf.sh` biegnie na `ipcmc-cortex-kvm` (`PERF_REPEAT=3`, `PERF_BOOT_REPEAT=3`) z `/ci-images/...`, zapisując `build/perf/*` (`when: always`).
5. Zgodność z cgroup/OOM (#10 + tor pi): `perf_vm_resources` mieści się w limicie slotu (14 GiB / 7 CPU), brak OOM, wpis w `guard.jsonl`.
6. Kontrakt exit code `ci/perf_summary.py`: `rc=2` (błąd pomiaru/konfiguracji) zawsze czerwony; `rc=1` (budżet) raportuje przy `PERF_ENFORCE=0`, blokuje przy `PERF_ENFORCE=1`.
7. Kalibracja dla runnera GUMed (#10/#417): seria bazowa (≥3–5 przebiegów na stałym obrazie na `ipcmc-cortex-kvm`) + aktualizacja `ci/perf-budget.env` i docs (oddzielenie od historycznej bazy GH 2 vCPU).

**6b — integracja KVM/Proxmox (po #15)**
8. Zamknięte #15 (ADR Proxmox/SDN/GPU/storage) + jawne wygaszenie `OPENSTACK_*`/`OS_*` w CI GUMed.
9. Pełny cykl na testowym Proxmox VE: upload/klon qcow2, VM + osobny dysk `/workspace` + cloud-init → `firstboot.done` → `acceptance-remote.sh` po SSH z `FAIL=0` w artefakcie `acceptance.log`.
10. Weryfikacja różnic hypervisora: test izolacji SDN między dwiema VM różnych Labów, testy montowań docelowego storage, warunkowo smoke GPU passthrough/vGPU (jeśli klaster testowy ma GPU).
11. Deterministyczny cleanup (trap EXIT + `after_script` + TTL/GC): po PASS, FAIL, timeout i cancel brak osieroconych VM/wolumenów/obrazów `wlb-ci-*`.
12. (Opcjonalny mostek do #10): niebramkujący profil odniesienia wydajności na docelowym NVMe bez zagnieżdżenia — osobny artefakt dla `WLB_Specs`/DO.5.
