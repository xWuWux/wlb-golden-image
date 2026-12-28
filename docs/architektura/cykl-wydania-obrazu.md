# Cykl wydania obrazu WLB — budowa, walidacja, pierwszy boot

| | |
|---|---|
| **Dokument** | Architektura WLB — pakiety 2–3 (#226): budowa, walidacja i wydanie golden image |
| **Odbiorca** | osoba bez wcześniejszego kontaktu z WLB (admin, badacz, recenzent, nowy inżynier) |
| **Zakres** | jak powstaje obraz: potok CI, budowa Packer, kolejność ról Ansible, sanityzacja, warianty (flavory), walidacja na każdym etapie, sekwencja pierwszego bootu |
| **Status** | potok CI dual-run (GitHub + GitLab), budowa i walidacja **DZIAŁAJĄ w CI**; wydanie (tag `v*` → `release.yml` oraz GitLab ci/gitlab_stage5.py:161-192) jest **w repo, częściowo** — upload qcow2 (WLB_RELEASE_UPLOAD_QCOW2=0), magazyn, podpis/weryfikacja importu i wywołanie `verify_platform_images.py` w release to **luka #71/#224** |
| **Wersja bazowa / przegląd** | `origin/main` @ `bb9aa622a8be6069a89ace20941d5f2832b75c13` (zweryfikowano **2026-12-22**: dual-run GH/GL, 5 flavorów, `verify_audit_ready`, `wlb_build_profile`, Entra ID i monitoring) |
| **Właściciel aktualizacji** | zespół platformy (`[Do potwierdzenia]` imiennego opiekuna); przegląd przy zmianie `.github/workflows/ci.yml`, `.gitlab-ci.yml`, `ci/gitlab_stage5.py`, provisionerów Packera, `ansible/site.yml`, `cleanup.sh` lub `wlb-firstboot` |
| **Powiązania** | #226 (dokumentacja), #317 (macierz flavorów), #257 (SARIF/Code scanning), #251/#268 (bramka dostępu — pierwszy boot), #277 (profil `production` vs `test`), #9 (jedno jądro), #288 (idempotencja) |

> Diagramy w Mermaid renderują się w widoku GitHub. Dokument napisany tak, by prześledzić cały proces bez wcześniejszej znajomości WLB. To element indeksu architektury (patrz [`README.md`](README.md)) — „Cykl wydania obrazu".

## Co to jest „golden image" i po co go budować (dla nowej osoby)

**WLB (Wirtualne Laboratorium Badawcze)** to odizolowana maszyna wirtualna. Każde Laboratorium dostaje VM uruchomioną z jednego **obrazu dysku wydania** (*golden image*), identyfikowanego przez **digest konkretnego qcow2**. Obraz budujemy raz; VM dostaje **osobną konfigurację i stan** przy wdrożeniu (niezmienny artefakt wydania ≠ niezmienna działająca VM ani identyczne bajty przy ponownym buildzie tego samego commita). Dopuszczenie do wydania jest osobną polityką. Dzięki temu:

- **powtarzalność** — artefakt wydania jest opisany commitem i identyfikowany digestem qcow2,
- **audytowalność** — inwentarz obrazu jest raportowany (SBOM, skan CVE, metadane); skany wykrywają wzorce wg konfiguracji, nie dowodzą nieobecności podatności,
- **bezpieczeństwo** — hardening (nftables, AppArmor, audyt, sshd) jest „zapieczony" w obrazie, a nie dokładany po fakcie.

Obraz jest budowany przez **CI** (GitHub Actions) z kodu w tym repozytorium; `Makefile` udostępnia też lokalne `make build` dla dewelopera. Dopuszczenie do wydania jest osobną polityką. Konfiguracja konkretnego Laboratorium (klucz SSH admina, nazwy, CIDR) trafia dopiero **przy wdrożeniu**, przez cloud-init — nie jest częścią obrazu.

## Dwa osobne cloud-inity (częsta pomyłka)

| Cloud-init | Kiedy | Co robi | Klucz SSH |
|---|---|---|---|
| **build-time** (`packer/cloud-init/user-data*.pkrtpl.yaml`) | podczas budowy w CI | tworzy **tymczasowego** użytkownika `packer`, żeby Packer mógł się połączyć i odpalić Ansible | testowy klucz CI — **usuwany** przed zapieczętowaniem obrazu (`userdel -r packer` + `cloud-init clean`) |
| **deploy-time** (`cloud-init/lab-user-data.example.yaml`) | przy wdrożeniu VM | tworzy konto `wlbadmin`, wstrzykuje **prawdziwy** klucz admina, pisze `/etc/wlb/lab.env` | klucz operatora platformy (spoza repo) |

Obraz jest „czysty": `cloud-init clean --seed` kasuje stan build-time, więc deploy-time cloud-init uruchamia się od nowa na pierwszym boocie docelowej VM.

## Komponenty (co uczestniczy w budowie)

| Element | Gdzie | Rola |
|---|---|---|
| **Orkiestrator CI (dual-run)** | `.github/workflows/ci.yml` + `.gitlab-ci.yml` + `ci/gitlab_stage5.py` | graf etapów 0–6 (GH i GL) + bramka `ready` (GH) / status pipeline'u (GL) |
| **Skrypty etapów** | `ci/*.sh`, `ci/*.py` | lint, security, kontrakty, testy, integracja, release |
| **Dynamiczny wybór** | `ci/changes.sh` | decyduje, które flavory i etapy 5–6 uruchomić (#317) |
| **Builder obrazu** | `packer/*.pkr.hcl` + QEMU/KVM | buduje qcow2 z chmurowego obrazu Ubuntu |
| **Konfiguracja** | `ansible/site.yml` + role `ansible/roles/*` | instaluje i hartuje system (12 ról) |
| **Sanityzacja** | `packer/scripts/cleanup.sh` | usuwa tożsamość maszyny, sekrety, ślady budowy |
| **Pierwszy boot** | `ansible/roles/lab_config/files/wlb-firstboot` | fail-closed: provisioning + audyt + bramka huba |
| **Artefakty** | qcow2 + `build/ci-logs/*` + SBOM/SARIF | obraz + dowody walidacji |

---

## Diagram 1 — potok CI (kolejność etapów i zależności)

Każdy etap startuje dopiero po swoich zależnościach (`needs:`). Etap 1 dodatkowo decyduje, które flavory i etapy 5–6 w ogóle się uruchomią.

```mermaid
flowchart TD
  N["0. Net-preflight<br/>sonda źródeł komponentów"]
  L["1. Lint, format, sekrety<br/>shellcheck, shfmt, ruff, yamllint,<br/>ansible-lint, gitleaks, actionlint"]
  F["4d. Modele formalne (Lean)<br/>formal-logic"]
  FL["4c. Detekcja niestabilności<br/>niebramkujący (wt. / label)"]
  B["2. Build test<br/>walidatory cloud-init / R / nftables / rsyslog"]
  S["3. Security & compliance<br/>istnienie pakietów, bandit, semgrep, checkov → SARIF"]
  SR["3r. Publikacja Code scanning<br/>upload SARIF (#257)"]
  O["3.5. Kontrakty obrazu<br/>metryki, zmienne wdrożeniowe"]
  U["4. Testy jednostkowe + pokrycie<br/>pytest + bats pod kcov"]
  M["4b. Testy mutacyjne<br/>mutacje bash + mutmut"]
  BA["5a. Budowa bazy<br/>Packer: wlb-general (e2e=false)"]
  I["5. Integracja (per flavor)<br/>build flavora + boot VM + acceptance + SCA"]
  P["6a. Benchmarki wydajności"]
  E["6b. Wdrożenie tymczasowe (OpenStack; #15)"]
  G["Gotowe do code review<br/>bramka zbiorcza"]

  L --> F
  L --> FL
  L --> B --> S
  S --> SR
  S --> O --> U --> M
  L --> BA
  U --> BA
  BA --> I
  I --> P
  I --> E
  L & F & B & S & SR & O & U & M & BA & I & P & E --> G
```

**Istotne zależności:**
- `0. Net-preflight` (.github/workflows/ci.yml:64, .gitlab-ci.yml:105) i `4c. Detekcja niestabilności` (.github/workflows/ci.yml:499, .gitlab-ci.yml:314) nie są w `needs:` bramki `ready` (.github/workflows/ci.yml:769).
- `4d. Modele wydania i decyzji eksportowej` (.github/workflows/ci.yml:118, .gitlab-ci.yml:265) zależy od `lint` i **jest** w `needs:` bramki `ready`.
- `3.5` i `4` czytają **raporty bezpieczeństwa** z etapu 3, dlatego idą po nim.
- `5a` (budowa bazy) wymaga `lint` **i** `unit` — nie budujemy obrazu, dopóki kod nie przejdzie testów.
- `5` (integracja) buduje flavory **na bazie** z `5a` i uruchamia je jako prawdziwe VM.
- Etapy 6a/6b są pomijane poza ścieżką pełną (zależnie od `changes.sh` i limitów konta); docelowy hypervisor dla `6b` (OpenStack vs Proxmox) jest otwarty w `#15`.

### Tabela zależności i warunków etapów

Odwzorowanie `.github/workflows/ci.yml` (stan `origin/main`). **Bramkuje** = job jest w `needs:` bramki „Gotowe do code review" (`ready`, .github/workflows/ci.yml:769), więc jego porażka blokuje merge. Joby warunkowe z fałszywym `if` są **pomijane** (`skipped`) — `ci/ready.sh` traktuje pominięcie warunkowego etapu jako OK, nie jako porażkę.

| Etap (job) | `needs:` | Kiedy biegnie (`if`) | Bramkuje? | Główny artefakt |
|---|---|---|---|---|
| 0. Net-preflight (`net-preflight`) | — | zawsze | nie (poza `ready`, .github/workflows/ci.yml:64-77) | raport dostępności źródeł |
| 1. Lint (`lint`) | — | zawsze | tak | wyjścia `image` / `flavors` / `formal` (sterują etapami 4d, 5–6) |
| 2. Build test (`build-check`) | `lint` | zawsze | tak | — |
| 3. Security (`security`) | `build-check` | zawsze | tak | SARIF (semgrep, checkov) |
| 3r. Code scanning (`security-report`) | `security` | !cancelled() i `security` ∈ {success, failure} | tak | publikacja SARIF do GitHub Code Scanning |
| 3.5. Kontrakty obrazu (`observability`) | `security` | zawsze | tak | — (kontrakt obserwowalności + Wazuh) |
| 4. Testy jednostkowe (`unit`) | `observability` | zawsze | tak | `coverage`, `test-reports`, `flaky.json` |
| 4b. Mutacje (`mutation`) | `unit` | zawsze | tak | `mutation` |
| 4c. Detekcja niestabilności (`flaky-detect`) | `lint` | wt. schedule / dispatch / etykieta `flaky-detect` (.github/workflows/ci.yml:499-508) | nie | `flaky-detect-*` |
| 4d. Modele formalne (`formal-logic`) | `lint` | `needs.lint.outputs.formal != 'false'` (.github/workflows/ci.yml:118-120) | tak (gdy biegnie) | weryfikacja modeli Lean |
| 5a. Budowa bazy (`build-base`) | `lint`, `unit` | `needs.lint.outputs.image == 'true'` | tak (gdy biegnie) | `image-*` (bazowy qcow2) |
| 5. Integracja (`integration`) | `lint`, `unit`, `build-base` | `image == 'true'`; macierz `flavor = fromJSON(flavors)` | tak (gdy biegnie) | `acceptance.xml`, `image-sca` |
| 6a. Benchmarki (`perf`) | `lint`, `integration` | `needs.lint.outputs.perf == 'true'` (.github/workflows/ci.yml:708-710) | tak (gdy biegnie) | wyniki benchmarków |
| 6b. Wdrożenie tymczasowe (`ephemeral`) | `lint`, `integration` | ephemeral == 'true' && vars.OPENSTACK_EPHEMERAL == 'true' (.github/workflows/ci.yml:739-743) | tak (gdy biegnie) | — (OpenStack; decyzja `#15`) |
| Gotowe do code review (`ready`) | wszystkie powyższe oprócz `0` i `4c` | zawsze (`if: always()`) | — (to **jest** bramka) | karta oceny (`ci/ready.sh`) |

### Dual-run GitHub Actions ↔ GitLab CI (`#25`, IC20-804)

GitLab (`.gitlab-ci.yml`) jest cienką nakładką na te same skrypty `ci/*.sh`:
- `workflow:rules` obejmuje tagi `vX.Y.Z` (.gitlab-ci.yml:18), MR, push na domyślną gałąź, `schedule`, `web` i `api` (.gitlab-ci.yml:19-24).
- W potoku głównym działają m.in. `net-preflight` (.gitlab-ci.yml:105), `formal-logic` (.gitlab-ci.yml:265), `flaky-detect` (.gitlab-ci.yml:314), telemetry w stage `.post` dla chronionych refów (.gitlab-ci.yml:453-465) oraz retry-scan dla harmonogramu/web z WLB_RETRY_SCAN=1 (.gitlab-ci.yml:489-500).
- etap-5 (.gitlab-ci.yml:401-413) uruchamia potok podrzędny generowany przez `ci/gitlab_stage5.py`: buduje bazę, uruchamia macierz integracji, opcjonalny job `perf` przy fladze `perf` (ci/gitlab_stage5.py:196-215) oraz job `release` na tagach `vX.Y.Z` (ci/gitlab_stage5.py:161-192; wersja z tagu przez `image_version()` w ci/gitlab_stage5.py:44-49).
- Stan uruchomienia na `tanuki.gumed.edu.pl` (czy wdrożono pierwsze wydanie tagowe / wynik aktualnego retry-scan / data cutoveru): `[Do potwierdzenia]`.

**Raportowe (nie-bramkujące) elementy w bramkujących jobach:** część KROKÓW biegnie `continue-on-error` i nie czerwieni joba — m.in. skan SCA zbudowanego obrazu (`image-sca`, etap 5), Lynis oraz lustro akceptacji. To świadome „raport, nie bramka" (#138): wynik jest widoczny w podsumowaniu, ale nie blokuje. Granicę bramkujące ↔ raportowe trzyma `ci/ready.sh` i flagi `WLB_*_GATING`.

---

## Diagram 2 — co dzieje się wewnątrz budowy obrazu (Packer)

Budowa to: start VM z seedem build-time → Ansible → sanityzacja → wyłączenie z usunięciem użytkownika `packer`. Baza powstaje pierwsza; flavory dokładają warstwę na gotowej bazie (build warstwowy: disk_image=true, base_image=wlb-general.qcow2).

```mermaid
flowchart TD
  subgraph BAZA ["5a. Budowa bazy — wlb-general"]
    C1["seed NoCloud: user packer + klucz CI<br/>(wirtualny CD, nie na dysku obrazu)"]
    C2["provisioner shell:<br/>cloud-init status --wait"]
    C3["provisioner ansible:<br/>site.yml (12 ról)"]
    C4["provisioner shell:<br/>cleanup.sh (sanityzacja)"]
    C5["shutdown_command:<br/>userdel -r packer; shutdown -P"]
    C6["post-processory Packera:<br/>kompresja zstd + manifest + SHA-256<br/>(suma dotyczy KOŃCOWEGO skompresowanego pliku)"]
    C1 --> C2 --> C3 --> C4 --> C5 --> C6
  end
  BAZA --> IMG["wlb-general.qcow2<br/>(obraz bazowy, e2e=false)"]
  IMG --> F1["wlb-memory<br/>desktop + rstudio + memory_apps"]
  IMG --> F2["wlb-histologia<br/>desktop + rstudio + office_apps"]
  IMG --> F3["wlb-radiologia<br/>desktop + neuro_apps"]
  IMG --> F4["wlb-pediatria<br/>desktop + postgres + dbeaver + office_apps"]
```

### Kolejność ról Ansible (`ansible/site.yml`)

Lista to **kolejność wykonania**, nie dowód, że każda rola zależy od bezpośrednio poprzedniej (choć niektóre zależą — np. `tljh` wymaga użytkowników/katalogów z `storage`; `lab_config` hartuje to, co złożyły wcześniejsze). **12 pozycji, w tym 2 warunkowe** — `rstudio` i `desktop` instalują się tylko dla flavorów, które ich wymagają:

| # | Rola | Co wnosi |
|---|---|---|
| 1 | `base` | pakiety bazowe, hardening sshd (klucz-only, `AllowGroups`), użytkownicy platformy |
| 2 | `storage` | katalogi `/workspace`, śluzy, kolejka eksportu, mover, zakresy UID badaczy |
| 3 | `tljh` | JupyterHub (The Littlest JupyterHub), role admina i moduł `WlbEntraAuthenticator` (ansible/roles/tljh/files/wlb_entra_auth.py:58; [IMG-011](../adr/IMG-011-logowanie-entra-id.md) — status: **Proponowana**) |
| 4 | `python_env` | środowisko Python badacza |
| 5 | `r_env` | środowisko R |
| 6 | `julia_env` | środowisko Julia |
| 7 | `rstudio` | serwer RStudio |
| 8 | `desktop` | pulpit XFCE + noVNC (dla flavorów z GUI) |
| 9 | `audit` | reguły auditd + jednostka `wlb-audit-rules` (ładowana przy pierwszym boocie, potem `-e 2`) |
| 10 | `logging` | przekazywanie logów do SIEM (rsyslog + TLS) |
| 11 | `monitoring` | `prometheus-node-exporter` oraz kolektor `wlb-health` (ansible/roles/monitoring/files/wlb-health:13,172, ansible/roles/monitoring/tasks/main.yml:64-84; [IMG-010](../adr/IMG-010-monitoring.md) — status: **Proponowana**) |
| 12 | `lab_config` | **`wlb-firstboot`** (sekwencja pierwszego bootu, w tym `AUTH_MODE=entra`, `verify_audit_ready`, `MONITORING_CIDR`), nftables, limity sesji |

> Flavory (**5 wariantów łącznie z bazowym `wlb-general`**, release/image-catalog.json:1-7): `wlb-memory`, `wlb-histologia`, `wlb-radiologia` i `wlb-pediatria` uruchamiają osobne playbooki (`ansible/desktop.yml`, `ansible/histologia.yml`, `ansible/radiologia.yml`, ansible/pediatria.yml:8-12) **na gotowej bazie** — dokładają tylko warstwę aplikacji i aktualizują metadane obrazu.

### Sanityzacja (`cleanup.sh`) — co usuwa przed zapieczętowaniem

- **Stare jądra/moduły/nagłówki** → zostaje dokładnie jedno jądro (fail-stop przy dwóch, #9).
- **Sekrety huba** (`jupyterhub_cookie_secret`, baza SQLite) → generowane od nowa na pierwszym boocie.
- **Klucze hosta SSH** (`/etc/ssh/ssh_host_*`) → odtwarza cloud-init.
- **`cloud-init clean --logs --machine-id --seed`** → kasuje tożsamość maszyny i cache seedu build-time (w tym testowy klucz CI).
- **Ślady** — `/tmp`, `/var/tmp`, historia, cache, logi; `fstrim` zwalnia bloki.

---

## Walidacja — co dowodzi każdy etap

| Etap | Narzędzie / plik | Czego dowodzi | Typ |
|---|---|---|---|
| 0. Net-preflight | `ci/net-preflight.sh` | dostępność źródeł komponentów przed buildem (.github/workflows/ci.yml:64, .gitlab-ci.yml:105) | sonda |
| 1. Lint | shellcheck, shfmt `-i 2`, ruff, yamllint, ansible-lint, gitleaks, actionlint | styl, składnia, brak sekretów | statyczny |
| 2. Build test | walidatory systemowe (`ci/*validate*`) | poprawność cloud-init / nftables / R / rsyslog przed budową | statyczny |
| 3. Security | `ci/security.sh` → `check_package_existence.py`, bandit, semgrep, checkov | pakiety istnieją w repo Ubuntu; brak znanych anty-wzorców | statyczny + sieć |
| 3r. Code scanning | upload SARIF | widoczność w zakładce Security GitHub (#257) | raport |
| 3.5. Kontrakty | `ci/observability.sh` (`metrics_check`, `deployment_vars`) | metryki i zmienne wdrożeniowe spójne (`/etc/wlb/lab.env` ↔ firstboot ↔ przykłady) | statyczny |
| 4. Unit | pytest + bats pod **kcov** | jednostki (parsery, firstboot, eksport, …) + **pokrycie** | dynamiczny |
| 4b. Mutacje | `ci/mutation.sh`, mutmut | testy faktycznie **zabijają** wprowadzone błędy (nie są puste) | dynamiczny |
| 4c. Flaky-detect | pytest-randomly (.github/workflows/ci.yml:499-508, .gitlab-ci.yml:314) | wykrywanie testów zależnych od kolejności (niebramkujący) | raport |
| 4d. Formal-logic | Lean (.github/workflows/ci.yml:118, .gitlab-ci.yml:265) | formalne modele wydania i decyzji eksportowej | formalny |
| 5a. Baza | `packer build` wlb-general | obraz bazowy **realnie się buduje** (profil `wlb_build_profile`, packer/variables.pkr.hcl:62,68,76) | budowa |
| 5. Integracja | `ci/integration.sh` → boot VM + `tests/acceptance.sh` + osv-scanner | **realna VM** przechodzi akceptację; SBOM + skan CVE obrazu | E2E |
| 6a. Perf | benchmarki (`ci/perf.sh`; też w ci/gitlab_stage5.py:196-215) | budżety wydajności nie są przekroczone | E2E |
| 6b. Ephemeral | deploy OpenStack (.github/workflows/ci.yml:739-743; docelowy hypervisor `#15` `[Do potwierdzenia]`) | obraz startuje na prawdziwej chmurze | E2E |
| Gotowe | bramka zbiorcza | **wszystkie** wymagane etapy zielone | bramka |

**Zasada fail-closed walidacji:** pominięty/anulowany etap nie liczy się jako „czysto"; bramka „Gotowe do code review" wymaga jawnego sukcesu każdego wymaganego joba.

---

## Diagram 3 — pierwszy boot VM (sekwencja, stan main)

To **nie** jest część budowy — dzieje się przy **pierwszym starcie** wdrożonej VM. `wlb-firstboot` (z roli `lab_config`) zamyka **port huba** regułą nftables (faza 1), wykonuje konfigurację i otwiera port **po** starcie jednostki audytu (faza 2). **Kontrakt ograniczony:** `trap fail_closed_on_exit` próbuje zamknąć bramkę **tylko** gdy `HUB_OPENED=1` i brak `firstboot.done`; reboot, SIGKILL, istniejące połączenia (`established,related` poprzedza regułę huba), nieudane zamknięcie oraz ponowienie z istniejącym markerem **nie są** tą sekwencją objęte — to osobny odbiór **#268**.

```mermaid
sequenceDiagram
  autonumber
  participant CI as cloud-init (deploy)
  participant FB as wlb-firstboot
  participant NFT as nftables
  participant AU as audyt
  participant HUB as JupyterHub

  CI->>FB: start przy pierwszym boocie (lab.env gotowe)
  FB->>FB: walidacja lab.env, TLS, CIDR (część przed zamknięciem)
  FB->>NFT: write_nftables 0 (faza 1 - port huba ZAMKNIĘTY — SSH z ADMIN_SSH_CIDR, reguła z roli lab_config)
  FB->>HUB: hub_ready - czeka na lokalne API huba (bramka zamknięta)
  FB->>HUB: provision_hub_account - admin a01 + konta uNN (do bazy huba, nie przez port)
  FB->>AU: audit-config.requested + systemctl start wlb-audit-rules (augenrules --load, warunkowo auditctl -e 2)
  FB->>AU: verify_audit_ready (auditctl -s enabled 1/2 + reguły w jądrze, #268)
  FB->>NFT: HUB_OPENED=1, write_nftables 1 (faza 2 - port huba OTWARTY dla HUB_ALLOWED_CIDR)
  FB->>FB: zapis firstboot.done (atomowo)
  FB->>NFT: etap 8b - opcjonalny wlb-monitoring apply MONITORING_CIDR (IMG-010, Proponowana)
  Note over FB,NFT: trap zamyka bramkę TYLKO przy HUB_OPENED=1 i braku firstboot.done —<br/>reboot / SIGKILL / established / nieudane zamknięcie - poza zakresem (#268)
```

**Stan `#268` i [IMG-010](../adr/IMG-010-monitoring.md)/[IMG-011](../adr/IMG-011-logowanie-entra-id.md) w `origin/main`:**
- Funkcja `verify_audit_ready` **jest w `main`** (ansible/roles/lab_config/files/wlb-firstboot:531,975): sprawdza w jądrze `auditctl -s` (`enabled 1` lub `2`) oraz załadowane reguły (`auditctl -l`) przed otwarciem huba (`write_nftables 1`).
- W etapie 8b (ansible/roles/lab_config/files/wlb-firstboot:994-998) `wlb-firstboot` nakłada opcjonalny `MONITORING_CIDR` (błąd jest niekrytyczny i cofa ekspozycję do `127.0.0.1:9100`); IMG-010 ma nadal status **Proponowana**.
- Konfiguracja `AUTH_MODE=entra` (`WlbEntraAuthenticator`, ansible/roles/tljh/files/wlb_entra_auth.py:58, ansible/roles/lab_config/files/wlb-firstboot:719,796-807) jest wdrożona w kodzie, przy czym IMG-011 ma status **Proponowana** (lokalizacja rejestru przypisań do potwierdzenia przez IOD w `#102`).

---

## Wersjonowanie i artefakty

- **Metadane obraz** (`/etc/wlb/image-release`): `WLB_IMAGE_NAME`, `WLB_IMAGE_VERSION`, `WLB_IMAGE_DATE`, commit — zapisywane przez `post_tasks` w `site.yml`.
- **Artefakty CI**: `image-*` (qcow2), `build/ci-logs/*` (logi, kontrakty, SARIF), `image-sca` (SBOM + skan CVE), `coverage`, `mutation`.

### Wydanie (tag → pakiet metadanych) — co JEST w repo

Osobny workflow `.github/workflows/release.yml` na tag `v*` oraz job `release` w potoku podrzędnym GitLab (ci/gitlab_stage5.py:161-192, wyzwalany przez .gitlab-ci.yml:18, z wersją `image_version()` z tagu w ci/gitlab_stage5.py:44-49): budują i testują przez `ci/integration.sh`, wywołują `ci/release.sh` (na GitLabie dodatkowo `ci/gitlab_release.sh`), publikują `build/release/*` jako Release. Upload `qcow2` do GitLab Generic Package Registry jest domyślnie wyłączony (WLB_RELEASE_UPLOAD_QCOW2=0, ci/gitlab_stage5.py:172).

```mermaid
flowchart LR
  T["tag v X.Y.Z<br/>(ręcznie, z zielonego main)"] --> RW["GH release.yml / GL etap-5"]
  RW --> IT["ci/integration.sh<br/>(build + akceptacja)"]
  RW --> RS["ci/release.sh<br/>(walidacja: format vX.Y.Z,<br/>tag=HEAD, metadane, czyste drzewo)"]
  RS --> PKG["build/release/*<br/>(pakiet metadanych)"]
  PKG --> GH["GitHub Release / GitLab Release"]
```

**Jawne luki (nie 'poza repo', lecz niedomknięte):**
- `ci/release.sh` publikuje **pakiet metadanych, nie sam qcow2** — magazyn obrazu, podpis i weryfikacja przy imporcie: stan **#71/#224**.
- Istnieje walidator `ci/verify_platform_images.py` + katalog `release/image-catalog.json`, ale **release.yml/release.sh go nie wywołują** — jawna luka, nie brak narzędzia.
- „Tag z zielonego main" to **instrukcja w komentarzu** workflow, nie techniczna kontrola `needs` wobec CI.
- Promocja tego samego digestu bez przebudowy i próba odtworzenia: **#224/#71**.
- Rollback: runbook `docs/runbooks/RB-05-aktualizacja-i-rollback.md`.

## Mapa źródeł (plik → symbol)

| Temat | Plik |
|---|---|
| Graf etapów CI (dual-run) | `.github/workflows/ci.yml`, `.gitlab-ci.yml`, `ci/gitlab_stage5.py` |
| Dynamiczny wybór flavorów/etapów | `ci/changes.sh` |
| Budowa bazy + 5 flavorów | `ci/integration.sh` (`build_image`), `packer/*.pkr.hcl`, release/image-catalog.json:1-7 |
| Kolejność ról i flavor `wlb-pediatria` | `ansible/site.yml`, ansible/pediatria.yml:8-12 |
| Sanityzacja | `packer/scripts/cleanup.sh` |
| Profil budowy i target E2E (w main) | `wlb_build_profile` (packer/variables.pkr.hcl:62,68,76) + `wlb_enable_e2e_target` (domyślnie `false`) |
| Pierwszy boot i `verify_audit_ready` (w main) | ansible/roles/lab_config/files/wlb-firstboot:531,975 (`#268`) |
| Entra ID ([IMG-011](../adr/IMG-011-logowanie-entra-id.md), **Proponowana**) | ansible/roles/tljh/files/wlb_entra_auth.py:58, ansible/roles/lab_config/files/wlb-firstboot:719,796-807 |
| Monitoring ([IMG-010](../adr/IMG-010-monitoring.md), **Proponowana**) | ansible/roles/lab_config/files/wlb-firstboot:93,125,994-998, ansible/roles/monitoring/files/wlb-health:13,172, ansible/roles/monitoring/tasks/main.yml:64-84 |
| Wydanie / rollback | `.github/workflows/release.yml`, `ci/release.sh`, ci/gitlab_stage5.py:161-192, `docs/runbooks/RB-05-aktualizacja-i-rollback.md`, `ci/verify_platform_images.py`, `release/image-catalog.json` |

---

> **Status elementów — co jest dowiedzione testem, a co tylko opisane / zaplanowane** (konwencja indeksu):
>
> | Element | Stan | Dowód / uwaga |
> |---|---|---|
> | Potok CI dual-run (GH + GL) | działa (dowiedziony) | `.github/workflows/ci.yml`, `.gitlab-ci.yml`, `ci/gitlab_stage5.py`; `ci/ready.sh` (`test_ready.py`) |
> | Budowa obrazu (Packer → Ansible → sanityzacja) | działa (dowiedziony) | `packer/`, `ansible/site.yml`, `cleanup.sh`; profil `wlb_build_profile` w packer/variables.pkr.hcl:62 |
> | Sekwencja pierwszego bootu (bramka nftables + `verify_audit_ready`) | działa (dowiedziony) | ansible/roles/lab_config/files/wlb-firstboot:531,975; `wlb-firstboot.bats` i etap 5 |
> | Entra ID (`AUTH_MODE=entra`) i monitoring (`MONITORING_CIDR`, `wlb-health`) | kod w `main`; ADR **Proponowana** | IMG-011 (`#102` IOD), IMG-010 (`#22`); wartości produkcyjne `[Do potwierdzenia]` |
> | Wydanie: tag → `release.yml` / GitLab etap-5 release → `release.sh` | **częściowo** | mechanizm jest w repo; magazyn qcow2 (WLB_RELEASE_UPLOAD_QCOW2=0), podpis i weryfikacja importu oraz wywołanie `verify_platform_images.py` — **luki #71/#224** |
>
> **Dowód wykonania ≠ dowód poprawności:** „działa (dowiedziony)" znaczy, że mechanizm jest wdrożony **i pokryty testem** — nie że każdy flavor/etap wykonał się w danym przebiegu. Skan sekretów/CVE wykrywa wzorce wg konfiguracji; brak znalezisk **nie dowodzi** braku podatności. Skan obrazu w CI jest `continue-on-error` i tylko dla `wlb-general`, nie każdego flavora. Diagramy Mermaid zweryfikowane renderem (`mermaid-cli`).
