# IMG-020: Platforma wirtualizacji dla Laboratoriów — OpenStack wykluczony, Proxmox VE jako stan faktyczny

* **Status:** Oczekuje na decyzję platformy (wybór Proxmox VE jako platformy docelowej). Rozstrzygnięte
  i zapisane tutaj: wykluczenie OpenStacka (Właściciel Platformy, 2026-12-09).
* **Data:** 2026-12-30 (wpis do rejestru)
* **Autorzy / decyduje:** Właściciel Platformy (OpenStack, 2026-12-09); proces platformy IP_CMC
  (platforma docelowa, IaC stosu Laboratorium)
* **Powiązania:** Zgłoszenia/PR: #15, #25, #71, #19, #497 · Jira: IC20-804 (komentarz Właściciela
  Platformy z 2026-12-09) · Pliki: docs/runbooks/RB-etapy-ci.md:150-156,
  docs/runbooks/RB-cutover-gitlab.md:105-106, .github/workflows/ci.yml:739,
  ci/ephemeral-openstack.sh:47, docs/architektura-wlb.md:207

## Kontekst i problem

Od wyboru platformy wirtualizacji zależą: izolacja sieci Laboratorium, sposób wdrażania obrazu,
IaC stosu Laboratorium, magazyn i promocja obrazów (#71), storage `/workspace` (#19), GPU passthrough
oraz etap 6b CI. Zgłoszenie #15 stawiało pytanie „Proxmox czy OpenStack”.

Stan na 2026-12-30:

1. **OpenStack.** Właściciel Platformy zdecydował 2026-12-09 (Jira IC20-804): „OpenStack na razie nie
   będzie do niczego używany” na GUMed. Runbooki zapisują już tę konsekwencję
   (docs/runbooks/RB-etapy-ci.md:151, docs/runbooks/RB-cutover-gitlab.md:105-106), ale w rejestrze
   decyzji nie było wpisu.
2. **Proxmox VE.** Według przeglądu repozytorium `ip_cmc/infrastructure` opisanego w #15
   (komentarz z 2026-12-18) serwer Proxmox „Cortex” działa produkcyjnie i jest zarządzany przez Pulumi
   (Python): stacki `dev`/`test`/`prod`, stan w PostgreSQL, sekrety z OpenBao, obraz WLB wgrywany jako
   `local:import/<nazwa>.qcow2` tokenem bez prawa usuwania, zasoby VM z `protect=True`.
   `[Niezweryfikowane w tym repozytorium]` — to repozytorium nie zawiera kodu `ip_cmc/infrastructure`.
3. **Etap 6b** jest zaparkowany (WP10, P4, poza sprintem; docs/runbooks/RB-etapy-ci.md:150-156).
   W repozytorium nadal jest wariant OpenStack: job „6b. Wdrożenie tymczasowe (OpenStack)”
   (.github/workflows/ci.yml:739) i ci/ephemeral-openstack.sh.

## Rozważane opcje

1. **OpenStack** (Nova, Neutron, Glance, Ceph RBD/RGW) — izolacja sieci per projekt (Neutron) i rejestr
   obrazów (Glance) z pudełka. Przeciw: GUMed nie ma i nie planuje instalacji (decyzja 2026-12-09);
   koszt utrzymania płaszczyzny sterowania.
2. **Proxmox VE + Pulumi** — istniejący pilot i infrastruktura IP_CMC, jedno narzędzie IaC z resztą
   infrastruktury. Przeciw: izolację sieci per Laboratorium trzeba zbudować i przetestować (Proxmox SDN),
   brak natywnego rejestru obrazów z kanałami promocji.
3. **Proxmox VE + OpenTofu `bpg/proxmox`** — dojrzały provider. Przeciw: drugie narzędzie IaC obok
   Pulumi (duplikacja stanu, sekretów i CI) — #15, komentarz z 2026-12-18.

## Decyzja

* **Rozstrzygnięte (2026-12-09):** OpenStack nie jest platformą WLB. Nowej pracy pod OpenStack nie
  podejmujemy; zmienne `OPENSTACK_*`/`OS_*` nie są potrzebne.
* **Oczekuje na decyzję platformy:** zatwierdzenie Proxmox VE jako platformy docelowej oraz Pulumi
  (`ip_cmc/infrastructure`) jako jedynego IaC stosu Laboratorium. Do czasu decyzji obraz WLB pozostaje
  neutralny wobec platformy: kontrakt wdrożenia to cloud-init → `/etc/wlb/lab.env` → `wlb-firstboot`
  (bramka `ci/deployment_vars.py`).

## Odstępstwo od specyfikacji

* **Czy stanowi odstępstwo:** `[Do potwierdzenia]` — specyfikacja zostawiała wybór otwarty (#15).
* **Uzasadnienie / cytat:** decyzja Właściciela Platformy z 2026-12-09 (Jira IC20-804).

## Konsekwencje

* **Pozytywne:** jeden kierunek platformy w dokumentacji; brak inwestycji w nieużywany wariant.
* **Negatywne / dług techniczny:**
  * Martwy wariant OpenStack w CI (.github/workflows/ci.yml:739, ci/ephemeral-openstack.sh) — do
    usunięcia albo przepisania na Proxmox w ramach 6b (WP10). Dodatkowo ci/ephemeral-openstack.sh:47
    podstawia tylko `__SSH_PUBKEY__` w `tests/cloud-init/user-data.yaml`, więc wariant nie byłby
    poprawny nawet przy dostępnym OpenStacku.
  * Obrazy budują się jako BIOS/i440fx (brak `machine_type`/`firmware` w `packer/*.pkr.hcl`). GPU
    passthrough na Proxmox (q35 + OVMF/UEFI) zmieni sam obraz, nie tylko infrastrukturę.
  * Izolacja sieci per Laboratorium nie jest udowodniona. Według dokumentacji Proxmox SDN (`pvesdn`)
    strefa VXLAN to tunel L2 bez routingu między VNetami `[Niezweryfikowane na Cortex]`; test „Laboratorium A nie widzi Laboratorium B” musi być kryterium odbioru
    platformy.
  * Brak natywnych kanałów promocji obrazów — proces wydania i magazyn qcow2 rozstrzyga #71.
* **Świadomie pominięte:** porównanie kosztów i HA (osobny materiał w #15); szczegóły SDN i GPU —
  decyzje platformy, poza obrazem.

## Warunki zmiany statusu na „Przyjęta”

1. Zatwierdzenie Proxmox VE i Pulumi przez Właściciela Platformy (proces platformy IP_CMC).
2. Zgłoszenia następcze dla: IaC stosu Laboratorium z izolacją sieci (repo infrastruktury), etapu 6b na
   Proxmox (WP10), GPU/q35, usunięcia wariantu OpenStack z CI.
