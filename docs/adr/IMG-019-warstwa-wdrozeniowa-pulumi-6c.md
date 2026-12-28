# IMG-019: Warstwa wdrożeniowa w chmurze — Pulumi, etap 6c (report-only)

* **Status:** Proponowana
* **Data:** 2026-12-28
* **Autorzy / decyduje:** Właściciel Platformy (decyzje D1–D4 w #497; zakres CI 2026-12-28)
* **Powiązania:** Zgłoszenia/PR: #497, #15, #25 · Pliki: `pulumi/cloud/__main__.py`, `ci/cloud-6c.sh`, `ci/cloud_stack.py`, `.github/workflows/ci.yml` (job `cloud`), `ci/changes.sh` (`cloud_stacks`)

## Kontekst i problem

Obraz WLB (Packer + Ansible, `.qcow2`) jest z założenia niezależny od miejsca wdrożenia: wszystko per Laboratorium wchodzi przez cloud-init → `/etc/wlb/lab.env` → `wlb-firstboot` (kontrakt pilnowany przez `ci/deployment_vars.py`). Dziś jedyną ścieżką wdrożenia w repo jest etap 6b (`ci/ephemeral-openstack.sh`), a GUMed nie ma OpenStacka. Infrastruktura (`ip_cmc/infrastructure`) stawia VM-y przez **Pulumi (Python, `uv`)** na Proxmoksie. Potrzebna jest warstwa IaC „pod dowolną chmurę”, testowana w CI za $0 i bez ryzyka uderzenia w zasoby produkcyjne.

## Rozważane opcje

1. **Terraform/OpenTofu** — popularny, ale drugie narzędzie IaC obok Pulumi w infrastrukturze GUMed.
2. **Pulumi (Python) z emulatorem AWS i realnym bootem na KVM** — spójne z `pulumi/proxmox`; dwie warstwy testu: konfiguracja (API) i boot.
3. **Test na realnym koncie chmurowym** — najwierniejszy, ale koszt, sekrety w CI i ryzyko zasobów osieroconych.

## Decyzja

**Opcja 2**, wdrożona jako **niebramkujący etap 6c** (`WLB_CLOUD_ENFORCE=0`, jak `PERF_ENFORCE` w 6a):

* **Narzędzie:** Pulumi (Python), projekt `pulumi/cloud/` z przypiętym `uv.lock`; CLI Pulumi w wersji SDK (`ci/install-tools.sh cloud`, suma SHA-256 z oficjalnego pliku checksum).
* **Stack `aws-emu` (konfiguracja, bez bootu):** provider `pulumi_aws` kierowany na **emulator moto** (obraz przypięty digestem). VPC, podsieć, grupa bezpieczeństwa z CIDR-ów i `EGRESS_ALLOW` z `lab.env`, wolumen → snapshot → AMI, instancja z IMDSv2 i `user_data` = wyrenderowany `lab.env`; test porównuje SHA-256 `user_data` w obie strony.
  * **LocalStack odrzucony:** obraz LocalStack od 2026 wymaga `LOCALSTACK_AUTH_TOKEN` (bez tokenu kończy się kodem 55) — sekret i zależność od konta zewnętrznego dla testu, który ma być darmowy i offline. `WLB_CLOUD_AWS_ENDPOINT` pozwala podać inny emulator.
* **Stack `libvirt` (realny boot):** `pulumi_command` wokół `virsh`/`virt-install` (`pulumi/cloud/libvirt-up.sh`, `libvirt-down.sh`): nakładka qcow2 na obraz z etapu 5a, dysk roboczy, seed cloud-init, domena; gotowość = `cloud-init status --wait` + `/var/lib/wlb/firstboot.done` (opcjonalnie `WLB_CLOUD_ACCEPTANCE=1` — kryteria z 6b).
  * **Bridge `terraform-provider-libvirt` świadomie pominięty:** dodatkowa warstwa (provider Terraform przez bridge) dla czterech poleceń CLI, które i tak są narzędziem operatora.
* **Bezpieczny margines:**
  * zamknięta lista stacków i odmowa celów wyglądających na produkcję (`ci/cloud_stack.py`, `refuse_production`; `aws-prod` → kod 2);
  * stan Pulumi lokalny w `build/cloud-6c/` (bez backendu infrastruktury), jednorazowe klucze;
  * **teardown zawsze** (`pulumi destroy` w `trap` w `ci/cloud-6c.sh`), także po błędzie;
  * artefakt CI zawiera wyłącznie logi i `outputs.json` (katalog roboczy ma klucze SSH/PKI i `user-data`).
* **Wyzwalanie (`ci/changes.sh`, wyjście `cloud_stacks`):** etykieta `cloud-test`, `workflow_dispatch` (`cloud`) i nocny build — oba stacki (libvirt wymaga obrazu z 5); zmiana samej warstwy 6c na PR — tylko `aws-emu` (bez obrazu i KVM).
* **GitLab CI:** na razie **nie** (decyzja właściciela 2026-12-28). Joby KVM na tanuki działają w kontenerze bez dockera i libvirtd; w macierzy parytetu (`ci/dual_run_parity.py`) 6c jest oznaczony jako niezaimplementowany po stronie GitLaba, jak 6b.

## Odstępstwo od specyfikacji

* **Czy stanowi odstępstwo:** Nie — warstwa testowa CI; obraz i kontrakt wdrożeniowy bez zmian.

## Konsekwencje

* **Pozytywne:** ten sam kontrakt `lab.env`, którego używa Proxmox, sprawdzony na drugim modelu wdrożenia (chmura) i na realnym boocie; koszt $0; brak sekretów w CI.
* **Negatywne / dług techniczny:**
  * emulator nie dowodzi zachowania prawdziwego AWS (limity, IAM, sieć) — to test konfiguracji, nie wdrożenia;
  * realny boot obrazu WLB jest potwierdzany dopiero w przebiegu CI z obrazem 5a `[Do potwierdzenia]` (lokalnie sprawdzono boot na Ubuntu 24.04 minimal);
  * brak 6c w GitLab CI do czasu decyzji o runnerze z libvirtd/dockerem.
* **Świadomie pominięte:** realne konto chmurowe; backend stanu Postgres infrastruktury; bramkowanie (`WLB_CLOUD_ENFORCE=1`) — dopiero po stabilnych przebiegach.
