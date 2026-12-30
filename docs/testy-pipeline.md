# Pipeline testów WLB — jak działają testy golden image

> **Dla kogo jest ten dokument.** Dla osoby, która pierwszy raz styka się z projektem i chce
> zrozumieć: *co* jest testowane, *czym*, *w jakiej kolejności*, *co uruchamia co*, *kiedy coś się
> zatrzymuje* i *gdzie szukać wyników*. Nie zakłada wcześniejszej wiedzy o projekcie; terminy
> wyjaśnia [słowniczek](#słowniczek). Źródłem prawdy jest `.github/workflows/ci.yml` oraz skrypty
> `ci/*.sh` — ten dokument je opisuje, nie zastępuje. Gdy coś się rozjedzie, wierz plikom, nie tekstowi.
>
> **GitLab CI w dual-run:** ten sam pipeline jest mapowany w `.gitlab-ci.yml` na 7 parent stages
> (`przygotowanie`, `lint`, `build`, `security`, `test`, `mutacje`, `integracja`) + wbudowany `.post`
> (`telemetry`); 5a/5/6a/release
> są w child `ci/gitlab_stage5.py` (stages `baza`, `integracja`, `perf`, `release`). Ten dokument
> opisuje logikę GitHub Actions; przy diagnozie GitLaba użyj
> [`RB-etapy-ci.md`](runbooks/RB-etapy-ci.md) i [`RB-runnery-testy.md`](runbooks/RB-runnery-testy.md).

## Po co w ogóle ten pipeline

WLB (Wirtualne Laboratoria Badawcze) dostarcza **utwardzony bezpieczeństwem obraz maszyny wirtualnej
(„golden image")** dla laboratoriów badawczych. Obraz powstaje z kodu (Packer + Ansible), a nie
ręcznie, więc **każda zmiana kodu musi przejść przez zautomatyzowaną bramę jakości**, zanim trafi do
wydania. Pipeline realizuje trzy cele:

1. **Szybka informacja zwrotna** — tanie, szybkie kontrole (lint, testy jednostkowe) biegną jako
   pierwsze, żeby błąd wyłapać w sekundy, a nie po 30 minutach budowy obrazu.
2. **Warstwowa pewność** — od statycznej analizy, przez testy jednostkowe skryptów, po realny rozruch
   maszyny wirtualnej i testy akceptacyjne na żywym jądrze. Im wyżej, tym drożej i rzadziej.
3. **Oszczędność zasobów** — kosztowne etapy (budowa obrazu, integracja na KVM, benchmarki) biegną
   **tylko wtedy, gdy zmiana ich dotyczy** — decyduje o tym `ci/changes.sh`.

Ten układ jest zgodny z ugruntowaną praktyką *deployment pipeline* / *fail-fast* i z **piramidą
testów** (dużo tanich testów jednostkowych u podstawy, mniej integracyjnych, nieliczne E2E na
szczycie) — patrz [Odniesienie do praktyki](#odniesienie-do-praktyki-i-źródła).

---

## Słowniczek

Minimum pojęć, żeby zrozumieć resztę dokumentu:

| Termin | Co znaczy w WLB |
|---|---|
| **golden image** | Gotowy, utwardzony obraz dysku VM (`qcow2`) budowany z kodu — „wzorzec", z którego powstają maszyny badaczy. |
| **flavor** | Wariant obrazu dla konkretnego laboratorium (np. `general`, `memory`, `radiologia`, `histologia`, `pediatria`); każdy dokłada swoje aplikacje na wspólnej bazie. |
| **Packer / Ansible** | Packer uruchamia budowę obrazu; Ansible (role w `ansible/roles/`) instaluje i konfiguruje system wewnątrz obrazu. |
| **TLJH / JupyterHub** | „The Littlest JupyterHub" — serwer, przez który badacz loguje się i dostaje własne środowisko. |
| **śluza (eksportu/wejścia)** | Kontrolowany kanał wynoszenia/wnoszenia plików z/do laboratorium (bezpieczeństwo danych). |
| **bats** | Framework testów powłoki (pliki `*.bats`); jeden przypadek to blok `@test`. |
| **pytest** | Framework testów Pythona (pliki `test_*.py`); jeden przypadek to funkcja `def test_...`. |
| **test akceptacyjny** | Test na **żywej** maszynie wirtualnej (`tests/acceptance.d/*.sh`); asercje przez `expect_ok` / `expect_fail`. |
| **KVM** | Wirtualizacja sprzętowa Linuksa; etap 5 realnie bootuje obraz w VM na KVM (dlatego nie odtworzy się bez wirtualizacji). |
| **kcov** | Narzędzie liczące pokrycie kodu dla skryptów powłoki (bats biegną „pod kcov"). |
| **testy mutacyjne** | Wprowadzają drobne zmiany w kodzie i sprawdzają, czy testy je wykryją — mierzą *jakość* testów, nie kodu. |
| **flaky** | Test niestabilny — raz zielony, raz czerwony bez zmiany kodu; etap 4c go wykrywa (losuje kolejność). |
| **SARIF** | Standardowy format wyników skanerów bezpieczeństwa publikowany do „Code scanning" GitHuba. |
| **matryca (matrix)** | Mechanizm GitHub Actions uruchamiający ten sam job wielokrotnie — tu: raz na każdy flavor. |
| **needs / if** | W GitHub Actions: `needs` = „ten job czeka na tamte"; `if` = warunek, czy job w ogóle wystartuje. |
| **fail-fast** | Zasada: najtańsze/najczęściej padające kontrole pierwsze, żeby błąd wyłapać jak najwcześniej. |

---

## Obraz całości — przepływ etapów (flowchart)

Poniższy diagram pokazuje **wszystkie etapy** i **warunki przejścia** między nimi. Strzałka ciągła =
zależność „musi się udać wcześniejszy" (`needs:` w GitHub Actions). Etykieta na strzałce = **warunek
bramkujący** (`if:`), czyli kiedy etap w ogóle się uruchamia. Etapy kosztowne (5a/5/6a/6b) startują
tylko, gdy `ci/changes.sh` uzna, że zmiana ich dotyczy.

```mermaid
flowchart TD
    trig["Zdarzenie<br/>push · pull_request · merge_group · schedule · workflow_dispatch"]
    trig --> lint

    lint["<b>1. Lint, format, sekrety</b><br/>ci/lint.sh + ci/changes.sh<br/><i>wylicza wyjścia: image, perf, ephemeral, flavors</i>"]
    lint --> build2["<b>2. Build test</b><br/>szybki sanity budowy"]
    build2 --> sec3["<b>3. Security &amp; compliance</b><br/>skanery statyczne"]
    sec3 --> secrep["<b>3r. Publikacja Code scanning</b><br/><i>if: !cancelled()</i>"]
    sec3 --> obs["<b>3.5. Kontrakty obrazu</b><br/>observability / kontrakty"]
    obs --> unit["<b>4. Testy jednostkowe + pokrycie</b><br/>pytest + bats pod kcov"]
    unit --> mut["<b>4b. Testy mutacyjne</b>"]
    lint -. "if: opt-in<br/>(etykieta / nightly / dispatch)" .-> flaky["<b>4c. Detekcja niestabilności</b><br/>losowa kolejność, NIE bramkuje"]
    lint == "if: formal!=false<br/>(domyślnie TAK)" ==> formal4d["<b>4d. Modele wydania / eksportu</b><br/>dowody Lean 4 (make formal-logic)<br/>BRAMKUJE"]

    lint == "if: image==true" ==> base["<b>5a. Budowa bazy</b><br/>Packer + Ansible → qcow2"]
    unit --> base
    base ==> integ["<b>5. Integracja (matryca flavorów)</b><br/>general + memory/radiologia/histologia/pediatria<br/>boot VM na KVM + tests/acceptance.d/*"]
    lint == "if: image==true" ==> integ
    unit --> integ

    integ == "if: perf==true" ==> perf["<b>6a. Benchmarki wydajności</b><br/>ten SAM obraz z 5a"]
    integ == "if: ephemeral==true<br/>&amp; OPENSTACK" ==> eph["<b>6b. Wdrożenie tymczasowe</b><br/>OpenStack"]
    lint --> perf
    lint --> eph
    lint == "if: cloud_stacks != []<br/>(aws-emu bez obrazu)" ==> cloud["<b>6c. Wdrożenie w chmurze</b><br/>Pulumi: aws-emu / libvirt (report-only)"]
    base -. "libvirt: obraz z 5a (bez czekania na flavory)" .-> cloud

    mut --> ready
    formal4d --> ready
    secrep --> ready
    perf --> ready
    eph --> ready
    ready["<b>Gotowe do code review</b><br/>if: always() — agreguje WSZYSTKIE etapy<br/>zielono tylko gdy żaden wymagany nie padł"]

    classDef gate fill:#fff3cd,stroke:#d39e00,color:#5c4500;
    classDef heavy fill:#f8d7da,stroke:#b02a37,color:#5c1a1f;
    classDef cheap fill:#d1e7dd,stroke:#0f5132,color:#0a3622;
    class lint,build2,sec3,secrep,obs,unit,mut,flaky,formal4d cheap;
    class base,integ,perf,eph heavy;
    class ready gate;
```

**Jak czytać fail-fast.** Jeśli padnie etap wczesny (np. lint), wszystkie etapy zależne od niego są
**pomijane i automatycznie czerwone** — nie marnujemy ~20 min budowy obrazu na błąd, który 30-sekundowy
lint już wykrył. To świadomy kompromis: wczesne przerwanie oszczędza zasoby, ale **może ukryć** błędy,
które wyszłyby później (patrz [Krytyczna ocena](#krytyczna-ocena--luki-ryzyka-przypadki-skrajne)).

**Dlaczego „ten SAM obraz" w 6a.** Benchmarki (6a) mierzą dokładnie ten artefakt `qcow2`, który zbudował
5a i który przeszedł integrację (5) — promocja tego samego binarium przez kolejne etapy gwarantuje, że
mierzymy to, co przetestowaliśmy (zasada *artifact promotion*).

---

## Jak to jest uruchamiane w czasie (sequence diagram)

Diagram sekwencji pokazuje **kto kogo uruchamia** dla typowego Pull Requesta, który dotyka obrazu
(`image==true`). Dla zmiany czysto dokumentacyjnej gałąź „buduj obraz" się nie wykona.

```mermaid
sequenceDiagram
    actor Dev as Deweloper
    participant GH as GitHub Actions
    participant Chg as ci/changes.sh
    participant Fast as Runnery (1–4b)
    participant Pkr as Runner budowy (5a)
    participant VM as VM KVM (5 / 6a)

    Dev->>GH: push / otwiera PR
    GH->>Chg: policz zakres zmian (diff względem bazy)
    Chg-->>GH: image=?, perf=?, ephemeral=?, flavors=[...]

    GH->>Fast: 1 lint → 2 build → 3 sec → 3.5 → 4 unit → 4b mut; 4d dowody Lean (if formal)
    Note over Fast: fail-fast — błąd na wczesnym etapie<br/>pomija zależne (needs + if)

    alt image == true
        GH->>Pkr: 5a buduj obraz (Packer + Ansible)
        Pkr-->>VM: artefakt qcow2 (przez upload/download-artifact)
        loop dla każdego flavora z matrycy
            GH->>VM: 5 integracja — boot VM, acceptance.d/*, zbierz wynik
        end
        opt perf == true
            GH->>VM: 6a benchmarki na TYM SAMYM obrazie
        end
        opt ephemeral == true and OPENSTACK
            GH->>VM: 6b wdrożenie tymczasowe (OpenStack)
        end
    end

    GH->>GH: „Gotowe do code review" agreguje wyniki → zielono / czerwono
```

---

## Co decyduje, które etapy się uruchomią (bramkowanie `ci/changes.sh`)

Kosztowne etapy nie biegną zawsze — `ci/changes.sh` liczy z `git diff` **wyjścia**, które GitHub
Actions czyta w warunkach `if:` kolejnych jobów. Kluczowe wyjścia: `image`, `perf`, `ephemeral`,
`flavors`, `formal`. Poniższa tabela mapuje **rodzaj zmiany → wyzwalany etap**.

Domyślnie `image=false` (oszczędność minut, #86) — kosztowne etapy nie ruszają, dopóki zmiana ich nie
dotknie.

| Zmiana dotyka (wzorzec plików) | Funkcja w `changes.sh` | Ustawia | Uruchamia |
|---|---|---|---|
| `ansible/roles/{base,lab_config,tljh}/`, `cloud-init/`, `tests/{acceptance,cloud-init,lib,proxy_sink.py}`, `ci/{changes,integration,ready}.sh`, `ci.yml` | `network_change` | `image=true` | 5a + 5 (general) |
| `ansible/roles/storage/`, `group_vars/all.yml`, `tests/{sluza_resources.py,acceptance.sh}`, `acceptance.d/80-sluza`¹, `ci/changes.sh` | `storage_change` | `image=true` | 5a + 5 (śluza #149) |
| `formal/`, `release`, `packer/`, `Makefile`, `ci/{verify_platform_images.py,changes,ready,release}.sh`, `ci.yml`/`release.yml`, `roles/storage`, testy platform/formal | — (`git diff --quiet`) | `formal=true` | 4d (dowody Lean) |
| `roles/{neuro_apps,desktop}/`, `radiologia.yml`, `packer/wlb-radiologia.pkr.hcl`, `acceptance.d/{40-pulpit,70-radiologia}.sh` **lub** etykieta `build-radiologia` | `radiologia_change` | `radiologia`+`image` | flavor `radiologia` w matrycy 5 |
| `roles/{memory_apps,desktop}/`, `desktop.yml`, `wlb-memory.pkr.hcl`, `{40-pulpit,45-memory}.sh` **lub** etykieta `build-memory` | `memory_change` | `memory`+`image` | flavor `memory` |
| `roles/{office_apps,desktop,rstudio}/`, `histologia.yml`, `wlb-histologia.pkr.hcl`, `{40-pulpit,47-histologia,48-office-apps}.sh` **lub** etykieta `build-histologia` | `histologia_change` | `histologia`+`image` | flavor `histologia` |
| `roles/{postgres,dbeaver,office_apps,desktop}/`, `pediatria.yml`, `wlb-pediatria.pkr.hcl`, `{40-pulpit,48-office-apps,72-pediatria}.sh`, `tests/lib/WlbJdbcPing.java` **lub** etykieta `build-pediatria` | `pediatria_change` | `pediatria`+`image` | flavor `pediatria` |
| `ci/perf.sh`, `ci/perf-budget.env`, `ci/perf_summary.py`, `tests/perf-remote.sh`, `tests/lib/{local,remote}-common.sh`, `tests/unit/perf-helpers.bats`, `tests/unit/test_perf_{integrity,summary}.py` (tylko PR/merge_group) | `perf_change` | `perf=true` (+`image`) | 6a |
| etykieta `perf` / `workflow_dispatch` **z zaznaczonym `perf`** / nocny build (wt.) | — | `perf=true` (+`image`) | 6a |
| etykieta `deploy-test` / `workflow_dispatch` **z zaznaczonym `ephemeral`** | — | `ephemeral=true` (+`image`) | 6b (gdy `OPENSTACK_EPHEMERAL`) |
| **tylko** `README.md`/`CHANGELOG.md`/`docs/`/`przewodnik-vm.sh`/`dependabot.yml`/`launcher/*.md` | `doc_only` | `image=false` | pomija 5–6 |

¹ `acceptance.d/80-sluza` to **martwy wzorzec** — plik nie istnieje na `main`, regexp nic nie łapie
(patrz [Krytyczna ocena](#krytyczna-ocena--luki-ryzyka-przypadki-skrajne), pkt 3a).

Zwróć uwagę na odwrotną logikę `formal`: domyślnie **`true`** (opt-OUT) — etap 4d biegnie prawie zawsze
i wyłącza się tylko dla zmian spoza listy kontraktu/wydania. To przeciwieństwo `image` (domyślnie `false`).

Dodatkowo: **push na `main`** buduje obraz, chyba że zmiana jest `doc_only`; **nocny build (wtorek)**
włącza pełny 1–6 ze wszystkimi flavorami; **poniedziałkowy cron** tylko 1–4b. **Fail-safe:** gdy baza
porównania jest pusta/błędna, `network_change` zwraca „true" (lepiej zbudować niż przepuścić regresję).

> **Uwaga o zakresie dokumentu:** opis odpowiada stanowi gałęzi po scaleniu `wlb-pediatria` (#369)
> oraz współdzielonej roli `office_apps` (#407). (`perf_change` i bramka 6a na zmianę aparatury
> pomiarowej są na `main`: `6e0e912` + `e231fb3`.)

---

## Etapy szczegółowo — co uruchamiają, ile testów, co testują, jakie wyniki

> Liczby testów podano **po suitach/plikach** (nie wypisujemy każdego z ~kilkuset przypadków — to byłoby
> nieczytelne i szybko dezaktualne). Dla każdego pliku: liczba przypadków + jednozdaniowy zakres.

Każdy etap biegnie pod `ci/guard.sh` (watchdog czasu i pamięci: adnotacje OOM/TIMEOUT). Cała logika
jest w `ci/*.sh`, więc `make ci` odtwarza przebieg lokalnie.

### Etap 1 — Lint, format, sekrety (`ci/lint.sh`)
- **Uruchamia:** `shellcheck` (skrypty, pliki `*.bats`, oraz *złożony* skrypt akceptacji — konkatenacja
  `remote-common + acceptance-remote + acceptance.d/*`, czyli dokładnie to, co trafia na VM), `shfmt -i 2
  -ci`, `ruff check` + `ruff format --check`, `yamllint --strict`, `ansible-lint --strict`, `actionlint`
  (shellcheckuje też bloki `run:`), `packer fmt -check`, `ci/conflict_markers.py` (ślady merge), `ci/symbol_refs.py` + `ci/doc_citations.py` (anty-halucynacja: symbole i cytaty `plik:linia` w docs; raport, bramka `WLB_SYMBOL_REFS_GATING` / `WLB_DOC_CITATIONS_GATING`; opis zakresu, ograniczeń, trybów i kodów wyjścia `symbol_refs`: [RB-etapy-ci §1](runbooks/RB-etapy-ci.md#kontrola-odwołań-do-symboli-cisymbol_refspy-367)), `gitleaks`
  (drzewo robocze + własne commity `base..HEAD`). Tu też **liczone są bramki** (`ci/changes.sh`).
- **Testy:** brak przypadków — lintuje źródła.
- **Bramka:** jakakolwiek kontrola ≠ 0. **Wyniki:** brak artefaktów.

### Etap 2 — Build test (`ci/build-check.sh`)
- **Uruchamia:** `packer init`+`validate`; `ansible-playbook --syntax-check`; render szablonów (kompilacja
  `10-wlb.py`, `bash -n` audytu powłoki, kształt reguł auditd); parse R; load JSON/YAML env/polityk;
  `cloud-init schema` na 6 wariantach user-data; `wlb-firstboot` w piaskowni na `lab.env.example` (`nft -c`,
  `rsyslogd -N1`).
- **Testy:** brak (waliduje wygenerowane artefakty). **Bramka:** jakakolwiek kontrola pada. **Wyniki:** brak.

### Etap 3 — Security &amp; compliance (`ci/security.sh`) — **to jest brama bezpieczeństwa**
- **Uruchamia:** `semgrep` (zestawy default/python/github-actions/secrets), `bandit -ll`, `checkov` (IaC),
  **kontrakt SARIF** (pinowany semgrep+checkov na fixture, sprawdza że raport wykrywa oczekiwane reguły i
  nie wycieka kanarka), `osv-scanner` (CVE w lockach), `ci/license_check.py` (polityka licencji),
  `ci/check_package_existence.py` (anty-halucynacja: czy pakiety python/R/linux realnie istnieją).
- **Testy:** fixture kontraktu SARIF (`tests/fixtures/sarif-contract/`) — 1 kontrakt, nie suita.
- **Bramka:** znaleziska blokują **tu** (3r jest tylko raportem). **Wyniki:** `security-reports`,
  `code-scanning-sarif` (30 dni).

### Etap 3r — Publikacja Code scanning (`security-report`)
- **Uruchamia:** jedyny job z `security-events: write`; weryfikuje zgodność manifestu (sha/run_id), publikuje
  SARIF do „Code scanning" GitHuba. **Polityka:** raport, nie druga brama — ale zepsuta/brakująca publikacja
  **blokuje** `ready`. Konteksty nieobsługiwane (merge_group, Dependabot) kończą zielono.
- **Testy:** brak. **Wyniki:** wpisy w zakładce Code scanning.

### Etap 3.5 — Kontrakty obrazu (`ci/observability.sh`)
- **Uruchamia:** kontrakt obserwowalności (zdarzenia, pola, klucze audytu, prefiksy firewalla, SIEM),
  kontrakt metryk (#22), spójność `lab.env ↔ wlb-firstboot ↔ cloud-init`, `wazuh_sample` (realny Wazuh w
  Dockerze na fixture logu SIEM), `desktop_smoke` (TigerVNC w kontenerze). Kroki dockerowe fail-closed w CI.
- **Testy:** fixtury (bez policzalnych przypadków). **Bramka:** jakakolwiek kontrola pada. **Wyniki:** brak.

### Etap 4 — Testy jednostkowe + pokrycie (`ci/unit.sh`, kontener `ubuntu:26.04`) — **rdzeń piramidy**
- **Uruchamia:** `bats tests/unit` pod **kcov** (pokrycie powłoki, próg `≥85%`), `pytest tests/unit` pod
  `coverage --branch` (próg `≥90%`).
> **Uwaga o liczbach (ważna).** Poniższe liczby są **orientacyjne, stan na listopad 2026 (gałąź
> `main`)** i dezaktualizują się przy każdej zmianie testów. **Nie wierz liczbie — policz:**
> `grep -rhcE '^\s*@test' tests/unit/*.bats | paste -sd+ | bc` (bats) oraz
> `pytest --collect-only -q tests/unit | tail -1` (pytest, rozwija `@parametrize`).

- **Testy — bats (26 plików, ~388 `@test`), największe suity:**

  | plik | `@test` | zakres |
  |---|---|---|
  | `wlb-firstboot.bats` | 113 | firstboot: nftables/rsyslog/TLS huba/idempotencja `firstboot.done` |
  | `changes.bats` | 34 | logika bramkowania `ci/changes.sh` |
  | `desktop-render-smoke.bats` | 26 | harness render-smoke pulpitu (#138) |
  | `wlb-sluza-out-mover.bats` | 31 | śluza wyjściowa (#149) |
  | `wlb-monitoring.bats` | 20 | konfiguracja monitoringu/node_exporter |
  | `kafelki-exec.bats` | 16 | kafelki pulpitu → absolutny `Exec` (#199) |
  | `mutation-bash.bats` | 15 | self-test harnessu mutacji bash |
  | `wlb-export.bats` | 14 | narzędzie eksportu |
  | `guard.bats` / `wlb-e2e-target.bats` | 10 / 9 | watchdog `ci/guard.sh` / bramka E2E |
  | `image-size-report` / `wlb-usage-record` | 8 / 8 | raport rozmiaru obrazu / rekord użycia |
  | `wlb-apparmor-enforce` + `-mode` | 7 + 7 | AppArmor enforce/mode (#65) |
  | `wlb-hub-db-restore` / `-backup` / `-preupgrade` | 7 / 6 / 4 | DR bazy huba (#306) |
  | `perf-helpers` / `ready` / `release` | 6 / 9 / 6 | helpery perf / `ready.sh` / `release.sh` |
  | `wlb-desktop-xstartup.bats` | 6 | XAUTHORITY xstartup (#278) |
  | pozostałe (`scan-status`, `wlb-usage-sampler`, `wlb-sbom-gate`, `wlb-shell-audit`, `acceptance-junit`…) | 5/5/4/4/1 | helpery CI, SBOM, reguły audytu, konwersja JUnit |

- **Testy — pytest (56 plików, ~715 funkcji `def test_`), największe:** `test_sarif_report.py` 58,
  `test_check_package_existence.py` / `test_flaky_detect.py` 30, `test_wlb_entra.py` 29,
  `test_observability_contract.py` / `test_wlb_export_snapshot.py` 28, `test_wlb_export_resolve.py` 27,
  `test_channels_matrix.py` 21, `test_flaky_report.py` 26, `test_pr_inspector.py` 24, `test_wlb_hub_user.py` 18 … do 1
  (`test_{histologia,radiologia}_size_gate.py`, `test_sca_requirements.py`). Pokrywają: helpery CI,
  tożsamość obrazu, eksport/śluza, konta huba, obserwowalność, SARIF, bramki rozmiaru flavorów, narzędzia
  flaky. **Uwaga:** ~715 to liczba *funkcji*; 48 dekoratorów `@parametrize` rozwija realnie zebraną liczbę
  wyżej (patrz [Krytyczna ocena](#krytyczna-ocena--luki-ryzyka-przypadki-skrajne)).
- **Bramka:** wszystkie testy zielone **i** pokrycie bash ≥85% **i** python ≥90%. **Wyniki:** `coverage`
  (kcov, `python-coverage.xml`, podsumowania; 14 dni).

### Etap 4b — Testy mutacyjne (`ci/mutation.sh`, kontener `ubuntu:26.04`)
- **Uruchamia:** `mutmut` na `ci/verify_platform_images.py` (próg zabicia ≥85%, allowlista 1 mutant
  równoważny); **tablicowe mutacje bash** (`ci/mutations/bash-mutations.tsv` = **11 mutacji**, każda musi
  zostać zabita przez wskazany test bats — cele: `wlb-firstboot` ×4, `wlb-apparmor-enforce` ×3,
  `wlb-hub-db-restore` ×4); kontrakty mutacja×konsument (`abstractions.yml`).
- **Co mierzy:** *jakość testów* (czy testy wykryją celowo wprowadzony błąd), nie kodu. **Bramka:** żaden
  nieallowlistowany mutant nie przeżył **i** score python ≥85%. **Wyniki:** `mutation` (14 dni).

### Etap 4c — Detekcja niestabilności (`ci/flaky_detect.py`) — **NIE bramkuje**
- **Uruchamia:** `pytest-randomly` 5× z losową kolejnością na `tests/unit`; klasyfikuje każdy test jako
  `stable_pass` / `broken` / `flaky` / `skipped` / `inconclusive` / `incomplete` (zależność od kolejności — Gruber, ICST 2021). `inconclusive` obejmuje mieszankę SKIP z PASS/FAIL/ERROR, a `incomplete` brak testu w części przebiegów; żadna z tych kategorii nie jest dowodem PASS.
- **Wyzwalany opt-in:** `workflow_dispatch` / nocny build / etykieta `flaky-detect`. `continue-on-error`,
  **poza** `needs` bramy `ready` → czerwony nigdy nie blokuje merge. **Wyniki:** `flaky-detect-*` (90 dni).
  _GitLab CI (#458):_ harmonogram odpala 4c tylko ze zmienną `WLB_FLAKY_DETECT=1` (wt.), `allow_failure`, `timeout:35m`.

### Etap 4d — Modele wydania i decyzji eksportowej (`make formal-logic`) — **warunkowy, bramkuje**
- **Uruchamia:** przypina toolchain **Lean 4** i dowodzi formalnie modeli: `lake build && lake env lean
  Audit.lean`, potem `python3 formal/compare.py` — porównuje model Lean z walidatorem Python (#352). Pliki:
  `formal/{Release,ExportDecision,Bridge,Audit}.lean`.
- **Co weryfikuje:** własności modelu wydania i **atomowej decyzji eksportowej** (śluza) jako dowody
  matematyczne, a nie tylko testy przykładów.
- **Wyzwalany:** `needs: lint`, `if: formal != 'false'` — czyli **domyślnie włączony** (opt-OUT); wyłącza się
  tylko, gdy zmiana nie dotyka plików kontraktu/wydania (patrz `formal` w tabeli bramkowania). To **różni go
  od ciężkich etapów 5/6** (tanie, ~10 min, biegnie prawie zawsze).
  _GitLab CI (#458):_ `needs:[changes,lint]` + `rules:changes` z `ci/formal-paths.txt` (ta sama lista co `ci/changes.sh`);
  brak zmian 4d = job nie powstaje (= GH `skipped`, harness `gl_rules_gated` traktuje to jako SKIP, #457).
- **Bramka:** **tak** — jest w `needs` bramy `ready`; nieudany dowód blokuje merge. **Wyniki:** brak artefaktu.

### Etap 5a — Budowa bazy (`ci/integration.sh build-base`) — **warunkowy (`image==true`)**
- **Uruchamia:** QEMU/KVM — buduje raz obraz bazowy `wlb-general-<wersja>-<data>`; `IMAGE_DATE` liczona
  raz i reużywana przez matrycę 5 oraz 6a/6b (#288).
- **Testy:** brak. **Wyniki:** `image-<run_id>` (artefakt `qcow2`, 1 dzień — przekazywany dalej jako
  artefakt, nie cache, #317); `build-artifacts` (locki do dryfu/SBOM, 7 dni).

### Etap 5 — Integracja (`ci/integration.sh`) — **matryca flavorów, warunkowy (`image==true`)**
- **Uruchamia:** dla każdego flavora pobiera obraz bazowy, dobudowuje warstwę flavora, **bootuje VM pod
  KVM** z fixturami (sink SIEM TLS:5514, sink NTP:123, proxy allowlisty:3128), uruchamia testy akceptacyjne.
  `max-parallel: 2`, `fail-fast: false`.
- **Flavory (członkowie matrycy):** `general` (zawsze gdy `image=true`) + `radiologia` / `memory` /
  `histologia` / `pediatria` (każdy tylko po opt-in). Flavor bez opt-in **nie jest** jobem (bez „pustego zielonego",
  #317).
- **`acceptance` = `tests/acceptance.sh`:** konkatenuje na hoście `kafelki-exec.sh` + `acceptance-remote.sh`
  + wszystkie `acceptance.d/*.sh` + test zasobów śluzy + finalizacja JUnit, i wysyła **jeden** skrypt na VM
  (z prefiksem `remote-common.sh` definiującym `expect_ok`/`expect_fail`/`skip`). W środku biegną też sondy
  E2E Playwright (`jupyterlab-e2e.py`, `desktop-e2e-novnc.py`) — **niebramkujące** bez `WLB_E2E_GATING=1`.
- **Asercje akceptacji (zliczenie statyczne; runtime jest adaptacyjny):** rdzeń `acceptance-remote.sh`
  `expect_ok 126 / expect_fail 35`; fragmenty `acceptance.d/*` razem `expect_ok 214 / expect_fail 41`.
  Fragmenty **zawsze**: single-kernel, TLS/CIDR, AppArmor, sysctl, hooki sesji (33 `expect_ok` + 4 `expect_fail`, #97/#98),
  usage, node_exporter, wlb-health, monitoring sieci, Entra/OIDC, DR bazy huba (#306). Fragmenty
  **adaptacyjne (tylko pasujący flavor)**: `40-pulpit`/`41-biuro`/`42-pulpit-wartosci`/`43-kafelki`
  (pulpit — `41-biuro` weryfikuje standard biurowy Writer/`evince`/`mousepad`/`geany` podlegający śluzie
  `/sluza-out` i `ReadOnlyPaths=` sesji; sam `geany` nie ma osobnego confinementu AppArmor/seccomp),
  `45-memory` (memory), `47-histologia` (histologia — RStudio), `48-office-apps`
  (histologia + pediatria — Calc i jamovi), `70-radiologia` (radiologia), `72-pediatria`
  (pediatria — PG + DBeaver). Fragmenty
  **niebramkujące**: `44-copy-lockdown`, `45-pulpit-render`, `46-gui-launch` oraz GUI-smoke otwarcia/zapisu
  `geany` w `41-biuro` (promowany dopiero przy `WLB_GEANY_GUI_GATING=1`). `46-kanaly-eksportu` jest
  **sterowany matrycą** `tests/channels.yaml` (**28 kanałów**, 45 asercji `wlb_expect_exit`) — **niebramkujący
  domyślnie** (`WLB_CHANNEL_GATING=0`; promocja do FAIL tylko przy `WLB_CHANNEL_GATING=1`).
- **Poza akceptacją (flavor general):** `siem_delivery`/`siem_wazuh` (#17), `migration`, `acceptance_mirror`
  (wariant cloud-init — mirror pakietów, #288 klasa 4), `lock_drift`,
  `kernel_single` (#9), `hardening_report` (Lynis, próg bramkujący za `WLB_LYNIS_GATING`).
- **Bramka:** każdy `run_check` = 0 (fragmenty adaptacyjne/niebramkujące wyłączone lub report-only).
  **Wyniki:** `integration-logs-<flavor>` (logi, artefakty, SBOM, sha256, manifest; 30 dni); `image-sca`
  (skan CVE obrazu, general, `continue-on-error`).

### Etap 6a — Benchmarki wydajności (`ci/perf.sh`) — **warunkowy (`perf==true`)**
- **Uruchamia:** bootuje **ten sam** obraz z 5a pod KVM, mierzy boot-to-ready (mediana `PERF_BOOT_REPEAT`)
  i metryki zdalne (`tests/perf-remote.sh`, `PERF_REPEAT=3` na etykiecie/nightly). Porównuje do
  `ci/perf-budget.env` = **8 budżetów**: `boot_to_ready_s≤180`, `hub_login_ms≤1000`, `spawn_first_ms≤3000`,
  `python_import_pandas_ms≤2000`, `pandas_groupby_5m_ms≤500`, `r_load_hades_ms≤6000`,
  `workspace_write_mbps≥60`, `workspace_read_mbps≥2000`.
- **Bramka:** metryka poza budżetem blokuje, chyba że `PERF_ENFORCE=0`. **Wyniki:** `perf`
  (`results.txt`, `samples.txt`, `summary.md`).

### Etap 6b — Wdrożenie tymczasowe (`ci/ephemeral-openstack.sh`) — **warunkowy**
- **Uruchamia:** (`ephemeral==true` i `OPENSTACK_EPHEMERAL`) wdraża obraz do testowej chmury OpenStack.
- **Testy:** brak policzalnych przypadków. **Wyniki:** brak zadeklarowanych.
- **GUMed:** 6b jest planowany na **Proxmox** (WP10, P4), poza sprintem; wariant OpenStack w repo
  pozostaje nieużywany. Nie konfiguruj `OPENSTACK_*`/`OS_*` dla GUMed.

### Brama końcowa — Gotowe do code review (`ci/ready.sh`)
- **Uruchamia:** agreguje `toJSON(needs)` wszystkich jobów (poza `flaky-detect`). **Wymagane zawsze:**
  1–4b + 3.5 + **4d** (gdy `formal!=false`); **3r** gdy etap 3 skanował; **5a/5** gdy `image==true`; **6a/6b** nigdy wymagane
  (pominięte-gdy-nieuruchomione = zielone). Wymagany job pominięty/czerwony **blokuje**. To **wymagany
  status check** dla `main`. Przy porażce: `ci/ci_failures.py diagnose`.

### Podsumowanie liczbowe

| Typ | Liczba | Etap / uwaga |
|---|---|---|
| bats jednostkowe (`@test`, 26 plików) | **~388** | 4 (podzbiór zabijany w 4b; 4c przebiega ponownie) |
| pytest jednostkowe (`def test_`, 56 plików) | **~715 funkcji** | 4 (dolna granica — 48 `@parametrize` rozwija zebraną liczbę wyżej) |
| akceptacja `expect_ok` (rdzeń + `acceptance.d`) | **340** | 5 — adaptacyjne w runtime |
| akceptacja `expect_fail` | **76** | 5 |
| akceptacja bezpośrednie `ok`/`ko` | **29 / 23** | 5 — wiele w pętlach/warunkach |
| akceptacja `skip` | **46** | 5 |
| mutacje bash (tablica) | **11** | 4b — każda musi zostać zabita |
| mutanty python (mutmut) | generowane w runtime | 4b — score ≥85% |
| budżety perf | **8** | 6a |
| kanały eksportu (`channels.yaml`) | **28** | 5 — `46-kanaly` (niebramkujący domyślnie), 45 asercji |

**Nagłówkowo:** bramkujące testy jednostkowe (etap 4) = **~388 bats + ~715 pytest ≈ 1103 funkcje**;
bramkujące asercje akceptacji (etap 5, statycznie) = **~468 punktów** (`expect_ok` 340 + `expect_fail` 76
+ bezpośrednie `ok`/`ko` 52) + 46 `skip`, z czego ~85 jest adaptacyjnych per flavor. Metoda (reprodukowalna):
`expect_ok`/`expect_fail` to `grep -rhoE 'expect_(ok|fail)' tests/acceptance*.sh tests/acceptance.d/*.sh | wc -l`;
bezpośrednie `ok`/`ko`/`skip` to `git grep -hoE '(^|[^_a-zA-Z])(ok|ko|skip) ' -- 'tests/acceptance*.sh' 'tests/acceptance.d/*.sh'`.
Runtime jest adaptacyjny (per flavor, pętle po `channels.yaml`), więc wykonana liczba różni się od statycznej.

---

## Wyniki i artefakty — gdzie szukać dowodów

| Artefakt | Z etapu | Zawiera | Retencja |
|---|---|---|---|
| `security-reports` | 3 | wyniki SCA/skanerów (bez `*.sarif`) | 30 dni |
| `code-scanning-sarif` | 3 → 3r | `semgrep.sarif`, `checkov.sarif`, manifest | 30 dni |
| Code scanning (zakładka GitHub) | 3r | wpisy SARIF w UI repo | — |
| `test-results-<run_attempt>` | 4 | wyniki testów / telemetria flaky (#349) | 90 dni |
| `test-reports` | 4 | raporty testów (JUnit itp.) | 14 dni |
| `coverage` | 4 | kcov (bash), `python-coverage.xml`, podsumowania | 14 dni |
| `mutation` | 4b | raport mutacji + score | 14 dni |
| `flaky-detect-*` | 4c | `flaky-detect.json` + JUnit per przebieg | 90 dni |
| `image-<run_id>` | 5a | obraz `qcow2` bazy (do matrycy 5 i 6a/6b) | 1 dzień |
| `build-artifacts` | 5a | locki (dryf/SBOM) | 7 dni |
| `integration-logs-<flavor>` | 5 | logi, artefakty, SBOM, sha256, manifest Packera | 30 dni |
| `image-sca` | 5 (general) | skan CVE/OVAL obrazu | 30 dni |
| `perf` | 6a | `results.txt`, `samples.txt`, `summary.md` | 90 dni (domyślna) |

W podsumowaniach jobów (GitHub „Summary") publikowane są też: karta pre-review (`ci/ready.sh`),
tabela błędów perf, raport Lynis, metryki WLB. Testy akceptacji konwertowane są do **JUnit**
(`acceptance-junit`) do wglądu w UI.

---

## Jak odtworzyć testy lokalnie (skrót)

Pełny pipeline CI biegnie w GitHub Actions, ale większość testów można uruchomić u siebie:

Cała logika etapów jest w `ci/*.sh`, więc przebieg da się odtworzyć u siebie:

| Chcę odtworzyć | Polecenie | Wymaga |
|---|---|---|
| Lint/format (etap 1) | `make lint` | shellcheck, shfmt, ruff, yamllint, ansible-lint, actionlint, gitleaks |
| Testy jednostkowe (etap 4) | `make unit` | bats, kcov, python+pytest, **sqlite3** (testy DR huba), flock |
| Pełny przebieg CI | `make ci` | jak wyżej + narzędzia bezpieczeństwa (semgrep, bandit, checkov, osv-scanner) |
| Integracja na VM (etap 5) | `make test-up` → `run-local.sh` → `make test-down` | **QEMU/KVM** (wirtualizacja sprzętowa) |

> **Czego nie odtworzysz bez wirtualizacji:** etapy **5/5a/6a** realnie bootują obraz w VM na **KVM** —
> bez dostępu do `/dev/kvm` nie zadziałają. Etap **6b** wymaga dostępu do testowej chmury OpenStack.
> Etapy dockerowe (3.5 `wazuh`/`desktop_smoke`) wymagają Dockera (w CI fail-closed, lokalnie pomijane).

**Pisanie nowych testów (skrót):** test jednostkowy powłoki → `tests/unit/*.bats` (`@test`); test
Pythona → `tests/unit/test_*.py` (`def test_`); test na żywej VM → fragment `tests/acceptance.d/NN-*.sh`
z `expect_ok`/`expect_fail`. Pamiętaj: helpery (`as`, `in_unit`) to **funkcje powłoki** — jeśli używasz
ich w `bash -c '...'`, najpierw `export -f`, inaczej podpowłoka ich nie zobaczy (patrz niżej).

---

## Odniesienie do praktyki i źródła

Układ pipeline'u WLB jest zgodny z ugruntowanymi wzorcami inżynierii:

- **Fail-fast / kolejność po koszcie.** Tanie i najczęściej padające kontrole (lint, testy
  jednostkowe) biegną przed drogimi (budowa obrazu, integracja, benchmarki). Uruchamianie E2E przed
  testami jednostkowymi marnowałoby minuty na błąd, który wyłapałby lint. WLB realizuje to przez
  kolejność `needs:` i bramki `if:`.
- **Piramida testów.** Dużo szybkich testów jednostkowych skryptów (bats/pytest) u podstawy, mniej
  integracyjnych na realnym jądrze (acceptance na KVM), nieliczne wizualne/E2E pulpitu (zwykle
  **niebramkujące**, bo kruche i niedeterministyczne). To świadome ograniczenie zaufania do szczytu
  piramidy.
- **Bramy jakości (quality gates).** Każdy etap ma jasne kryterium pass/fail i zatrzymuje pipeline jak
  najwcześniej; brak ręcznych bramek na wczesnych etapach.
- **Promocja artefaktu.** Ten sam obraz `qcow2` przechodzi przez integrację i benchmarki — mierzymy i
  wydajemy dokładnie to, co przetestowaliśmy.
- **Zatrzymywanie zależnych.** Gdy część pipeline'u pada, zależne części nie są wykonywane i same się
  czerwienią (wzorzec z literatury o projektowaniu workflowów CI/CD) — kompromis: oszczędza zasoby,
  ale może zamaskować inne błędy do następnego przebiegu.

Uwaga metodyczna: materiały branżowe dużo mówią o *strukturze* takich pipeline'ów, ale **mało o ich
dokumentowaniu** — ten dokument celowo wypełnia tę lukę dla WLB.

**Źródła:**
- [Patterns for Designing CI/CD Workflows (arXiv)](https://arxiv.org/pdf/2611.17276)
- [Quality Gates — continuous delivery explanation](https://ready-to-release.github.io/eac/explanation/continuous-delivery/quality-gates)
- [Bamboo Best Practice — Using stages (Atlassian)](https://confluence.atlassian.com/bamboo/bamboo-best-practice-using-stages-388401113.html)
- [CI/CD strategy patterns and common pitfalls (AWS Builder Center)](https://builder.aws.com/content/3CRE0sUkv7aQTimJ695xwuSMzOZ/ci-cd-strategy-patterns-and-common-pitfalls)
- [The Testing Pyramid (CircleCI)](https://circleci.com/blog/testing-pyramid/)
- [Testing Pyramid and Continuous Automated Testing (Huawei CodeArts)](https://support.huaweicloud.com/intl/en-us/bestpractice-testman/cloudtest_14_0004.html)

---

## Krytyczna ocena — luki, ryzyka, przypadki skrajne

Pipeline jest dojrzały (fail-fast, mutacje, kontrakty, anty-halucynacja pakietów). Poniżej — bez
uprzejmości — realne luki, ryzyka i przypadki skrajne, z konkretną rekomendacją dla każdego.

**1. „Zielono" nie znaczy „pulpit działa" — spory obszar niebramkujący.**
Niebramkujące są: sondy E2E Playwright (`jupyterlab-e2e.py`, `desktop-e2e-novnc.py`, bez
`WLB_E2E_GATING=1`), etap `4c` flaky-detect, matryca kanałów eksportu `46-kanaly-eksportu`
(`WLB_CHANNEL_GATING=0`), raport Lynis (`WLB_LYNIS_GATING=0`), oraz fragmenty `44-copy-lockdown`,
`45-pulpit-render`, `46-gui-launch`. *Problem:* regresja UX pulpitu (render, schowek, uruchamianie GUI) może przejść przy
zielonym `ready`. Dodatkowo **detekcja niestabilności (4c) jest opt-in i niebramkująca** — nowo wprowadzona
zależność od kolejności testów scala się zielono i **wychodzi dopiero w nocnym buildzie (wt.)**, nawet do
tygodnia później. *Rekomendacja:* zdefiniować minimalny **gating** podzbiór E2E dla krytycznych ścieżek
(logowanie + render + jedno uruchomienie aplikacji) na stabilnym flavorze, resztę zostawić report-only;
rozważyć uruchamianie 4c na PR dotykających `tests/unit` (bez bramki, ale bez tygodniowego opóźnienia).

**2. „Fałszywy zielony" z błędnego powodu — realny, niedawny przypadek.**
Testy akceptacji wołają helpery (`as`, `in_unit`) **wewnątrz** `bash -c '...'`, a `expect_ok` tłumi
stderr (`"$@" >/dev/null 2>&1`). W #369 `as` w `bash -c` rozwiązywał się do **GNU assemblera
`/usr/bin/as`**, nie do funkcji — polecenie „padało" (test czerwony) **albo** test negatywny
„przechodził" z błędnego powodu. *Problem:* klasa błędów, w której wynik testu nie odzwierciedla
przyczyny; tłumienie stderr utrudnia diagnozę. *Rekomendacja:* (a) `export -f` dla helperów używanych w
podpowłokach; (b) **reguła lintu** (`ci/lint.sh`) wykrywająca `bash -c '…(as|in_unit)…'` bez wcześniejszego
`export -f`; (c) rozważyć, by `expect_ok` przy FAIL zrzucał ostatnie N linii stderr do logu.

**3. Bramkowanie po wzorcach plików ma martwe pola.**
`ci/changes.sh` wyzwala etap 5/6 tylko dla znanych wzorców. *Problem:* zmiana w pliku spoza wzorców
przechodzi **bez** testu, który jej dotyczy (historycznie sama **aparatura pomiarowa** `ci/perf.sh` nie
wyzwalała 6a — od `perf_change` wdrożonego **na `main`** (`6e0e912` + `e231fb3`) już wyzwala; ale zasada
pozostaje). Trzy konkretne, realne otwory:
(a) **Martwy wzorzec w `storage_change`.** Regexp (`ci/changes.sh`) grepuje `tests/acceptance.d/80-sluza`,
który **nie istnieje** na `main` — wzorzec nic nie łapie (fałszywe poczucie pokrycia; i odwrotnie: gdyby
plik kiedyś wrócił pod inną nazwą, nie byłby bramkowany). Patterny bramkowania wymagają okresowego audytu
względem realnego drzewa.
(b) **`doc_only` przepuszcza wykonywalny skrypt.** Allowlista `doc_only` zawiera `przewodnik-vm.sh`, który
na dysku jest **wykonywalnym** (`-rwxr-xr-x`) skryptem ~32 KB. Zmiana jego **zachowania** scala się z
`image=false` → **bez budowy obrazu i etapu 5**. (c) **Wąskie globy flavorów = regresje flavora niewidoczne
per-PR.** Flavor bez opt-in „nie jest jobem", a jego globy są wąskie — zmiana we **wspólnej** bazie/obrazie,
która psuje np. render radiologii, **nie uruchomi** joba radiologia na zwykłym PR (zielono do nocnego
buildu/etykiety). Projekt reklamuje „brak pustego zielonego" jako czysty plus — druga strona medalu
(niewidoczność regresji flavora) też powinna być jawna. *Rekomendacja:* traktować listę wzorców jako
**rejestr** wymagający przeglądu przy dodawaniu obszarów; rozważyć wyjęcie `przewodnik-vm.sh` z `doc_only`
albo jawny warunek „tylko zmiany nie-wykonywalne"; nocny pełny build (wt.) to siatka bezpieczeństwa, ale z
opóźnieniem do 24 h — udokumentować jako świadomy kompromis.

**4. Pokrycie to warunek konieczny, nie wystarczający — i mutacje są wąskie.**
Bramki pokrycia (bash ≥85%, python ≥90%) nie mierzą *jakości* asercji. Mutacje to nadrabiają, ale
obejmują **jeden** plik python (`verify_platform_images.py`) + **11** mutacji bash. *Problem:* reszta
krytycznego kodu (firstboot, śluza, provisioning PG) nie ma pętli mutacyjnej. *Rekomendacja:* stopniowo
rozszerzać `bash-mutations.tsv` i zakres mutmut na najbardziej ryzykowne skrypty (firstboot, storage).

**5. „Ile jest testów" jest nieostre — i to jest ryzyko komunikacyjne.**
`~715` to liczba **funkcji** `def test_`; 48 `@parametrize` rozwija realnie zebraną liczbę wyżej, a
asercje akceptacji liczone statycznie różnią się od wykonanych w runtime (adaptacja per flavor, pętle po
`channels.yaml`). *Problem:* nikt nie zna dokładnej liczby wykonanych przypadków per przebieg.
*Rekomendacja:* publikować w „Summary" liczbę **zebraną** (`pytest --collect-only -q | tail`) i liczbę
**wykonanych** asercji akceptacji per flavor (JUnit już to umożliwia).

**6. Zależność od zasobów i rozliczeń — czerwone ≠ kod.**
Etapy 5/5a/6a wymagają KVM; 6b w GUMed — Proxmoxa (wariant OpenStack w repo jest nieużywany); całość — minut GitHub Actions (konto bywało na limicie —
ciężkie joby odrzucane). Zagnieżdżona wirtualizacja z nadsubskrypcją **zaburza** pomiary 6a (stąd
`perf_vm_resources` czyta limity cgroup). *Problem:* czerwień infrastrukturalną łatwo pomylić z regresją
kodu. *Rekomendacja:* `ci/ci_failures.py diagnose` powinien wyraźnie etykietować przyczyny
infrastrukturalne (OOM/limit/timeout) odrębnie od porażek testów.

**7. Brama `ready` to pojedynczy punkt prawdy o subtelnej logice.**
`ci/ready.sh` decyduje „zielono/czerwono" na podstawie `toJSON(needs)` i reguł „wymagane kiedy".
*Problem:* błąd w tej logice mógłby przepuścić czerwony wymagany job (ma własne testy `ready.bats`, ale
to krytyczny, łatwy do cichego zepsucia element). *Rekomendacja:* utrzymać wysokie pokrycie `ready.bats`
i rozważyć mutacje tego pliku (pkt 4).

**8. `PERF_ENFORCE=0` to furtka.**
Umożliwia zielony mimo przekroczenia budżetu. *Problem:* użyta nieświadomie maskuje regresję wydajności.
*Rekomendacja:* logować głośno w „Summary", że enforcement był wyłączony, i nie pozwalać na to na `main`.

> **Wniosek.** Model jest bezpieczny i w większości weryfikowalny testami, z sensownym marginesem
> (fail-fast + warstwy + mutacje). Największe realne ryzyka to **obszary niebramkujące** (pkt 1),
> **fałszywy zielony z błędnego powodu** (pkt 2) i **martwe pola bramkowania** (pkt 3) — wszystkie
> adresowalne przyrostowo, bez przebudowy pipeline'u.

---

## Mapa na pliki źródłowe (dla utrzymania)

| Element | Plik |
|---|---|
| Definicja etapów i zależności (GitHub) | `.github/workflows/ci.yml` |
| Orkiestracja GitLab (parent + child stage5) | `.gitlab-ci.yml`, `ci/gitlab_stage5.py` |
| Wydanie/release | `ci/release.sh`, `ci/gitlab_release.sh` |
| Bramkowanie (image/perf/ephemeral/flavors) | `ci/changes.sh` |
| Integracja / akceptacja | `ci/integration.sh`, `tests/acceptance-remote.sh`, `tests/acceptance.d/*.sh` |
| Testy jednostkowe | `tests/unit/*.bats`, `tests/unit/test_*.py` |
| Lint | `ci/lint.sh`, `ci/common.sh` |
| Benchmarki | `ci/perf.sh`, `ci/perf-budget.env`, `tests/perf-remote.sh` |
| Brama „gotowe" | `ci/ready.sh` |
