# RB-etapy-ci: Etapy CI — co robią, co sprawdzają, czego wymagają (odtworzenie w innym środowisku)

**Rola:** Administrator Platformy / Operator DevOps
**Odniesienia:** Jira IC20-804; zgłoszenie #25 (migracja CI/CD)
**Źródło prawdy:** `.github/workflows/ci.yml` + `.gitlab-ci.yml` + `ci/gitlab_stage5.py` + `ci/*.sh` + `Makefile` + `ci/install-tools.sh`.
Logika etapów jest w `ci/*.sh` (ta sama lokalnie przez `make`, w GitHub Actions i w GitLab CI);
pliki workflow to orkiestracja. Każdy opis poniżej pochodzi z tych plików.

> Cel dokumentu: umożliwić odtworzenie tych testów na **dowolnym** runnerze/środowisku. Dla każdego
> etapu: **Co robi / Co sprawdza / Czego wymaga**. Elementy specyficzne dla GitHub Actions są oznaczone
> „**Przenośność**". Powiązane: `RB-runnery-testy.md` (macierz runnery×testy z pipeline #9089).

## Wspólna baza (dotyczy większości etapów)

- **Interpreter:** `bash` + coreutils; **Python 3.12** (etapy 0–3, 3.5, 5–6). Etapy 4/4b/4c jawnie
  w kontenerze **`ubuntu:26.04`** (dla `kcov`).
- **Narzędzia CI:** `ci/install-tools.sh <grupy>` pobiera **przypięte wersje** do `.tools/`
  (sha256; ponawianie). Grupy — patrz tabela niżej.
- **Strażnik** uruchamia wybrane kroki przez `ci/guard.sh --name … --timeout … --memory auto -- <cmd>`.
  `cgroup=true` oznacza wybór systemd-run. Docker może osobno ograniczać cały job.
  OOM wymaga wyniku jednostki albo wzrostu `oom_kill` w obserwowanej grupie. Samo 137 daje FAIL.
  Krok obowiązkowy z OOM zwraca błąd także przy kodzie 0 rodzica. `--require-cgroup` pozostaje opt-in.
  Na GitLabie limit pamięci joba egzekwuje Docker; guard czyta `memory.events` i odróżnia OOM
  (`oom_evidence`) od samego 137 — [kontrakt guard.jsonl i próba odbiorowa](../ci-runbook.md#oom)
  opisują też utratę kontenera.
- **Shim platformy:** `ci/common.sh` rozpoznaje GitHub/GitLab/lokalnie (`ci_platform`), ujednolica bazę
  diffu, sekcje logu, adnotacje.
- **Sieć:** egres HTTPS do pobrania narzędzi (`github.com`, PyPI) i — w etapie 0 — źródeł komponentów.

### Grupy narzędzi (`ci/install-tools.sh`, do `.tools/`, przypięte)

| Grupa | Zawartość | `sudo`? |
|---|---|---|
| `lint` | `shellcheck`, `shfmt`, `gitleaks` (binarki) + `venv-lint` (`ansible-lint`/`ansible-core`, `ruff`, `yamllint`, `PyYAML`) | nie |
| `unit` | `bats` (git clone) + `venv-unit` (`pytest`, …). **`kcov` instaluje osobno CI (apt)** | nie (kcov: tak) |
| `security` | `osv-scanner` (binarka) + **`oscap`/`openscap-utils` (apt, `sudo`)** + `venv-security` (SAST/IaC: `semgrep`, `checkov`, …) | **tak** (oscap) |
| `e2e` | `venv-e2e` (`playwright`) + `playwright install --with-deps chromium` (**`sudo`**) + `libnss3-tools`/`certutil` (**`sudo`**) | **tak** |
| `flaky` | `bats` + `venv-flaky` (jak unit + `pytest-randomly`) | nie |

> **Przenośność (istotne):** `install-tools.sh` zakłada `sudo` dla `oscap`/`playwright`/`certutil`.
> Na obrazie bez `sudo` (np. `ubuntu:24.04` jako root) etap 3 pada `sudo: command not found`
> (potwierdzone w pipeline #9089). Odtwarzając w innym środowisku: zapewnić `sudo` **lub** uruchamiać
> jako root z guardem `sudo` w skrypcie.

---

## 0. Net-preflight (źródła komponentów) — `ci/net-preflight.sh`
- **Co robi:** sonda **HTTPS** (`curl`) dostępności źródeł pobierania komponentów budowy (apt/pip/GitHub/FSL/…) z perspektywy runnera; zwraca kod/czas/szybkość odpowiedzi. Nie ping, nie iperf3.
- **Co sprawdza:** czy źródła z manifestu `ci/net-sources.txt` odpowiadają. Polityka: host `reference` nieosiągalny → rc 1; źródła zewnętrzne niedostępne → **nie blokuje** (adnotacja, #409/#410); `WLB_NET_GATING=1` → bramkuje.
- **Czego wymaga:** `bash`, `curl`, `ca-certificates`; egres HTTPS; limit 5 min. **Nie** wymaga `.tools/`. Kontrakt/kody: `docs/net-preflight.md`.

## 1. Lint, format i sekrety — `ci/lint.sh`
- **Co robi:** najszybszy etap; lint/format kodu i skan sekretów. `FIX=1 ci/lint.sh` poprawia format.
- **Co sprawdza:** `shellcheck`/`shfmt` (powłoka), `ansible-lint`/`yamllint` + **`ruff check`/`ruff format --check`** (Python; `ci/lint.sh:28-29`, **nie `black`**), **`gitleaks`**: zawsze drzewo robocze, a historia tylko w zakresie commitów zmiany `base..HEAD` (baza PR/MR lub `WLB_GITLEAKS_BASE`); bez bazy skan historii jest pomijany (`ci/lint.sh:51-65`).
- **Czego wymaga:** Python 3.12; grupa `lint`; **pełna historia git** (`fetch-depth: 0`, żeby baza `base..HEAD` dla gitleaks była dostępna); `ci/guard.sh`. W tym samym jobie krok `changes` (`ci/changes.sh`, wejście `EVENT`/`BASE`/`LABELS`) liczy, które etapy 5–6 uruchomić.

### Kontrola odwołań do symboli (`ci/symbol_refs.py`, `#367`)

Deterministyczny walidator offline (bez sieci i LLM, ci/symbol_refs.py:10) uruchamiany w etapie 1 (ci/lint.sh:37-43). Sprawdza, czy odwołania do plików, funkcji/zmiennych bash, zmiennych HCL Packera, zmiennych Ansible, celów `Makefile`, nazw ról Ansible i zmiennych wdrożeniowych (ci/symbol_refs.py:597-608) w dokumentacji Markdown mają rzeczywistą definicję albo jawny znacznik planu.

- **Zakresy (`--scope`):**
  - `docs` (domyślny w CI, ci/lint.sh:43) — wyłącznie `docs/architektura/*.md` (ci/symbol_refs.py:1300-1304). Na `origin/main` (`5c27ded`): 382 sprawdzone odwołania (PASS).
  - `docs-all` — rekurencyjnie wszystkie `docs/**/*.md` (ci/symbol_refs.py:1305-1309). Ponad 2400 zgłoszeń w trybie raportowym (migawka na `origin/main` `5c27ded`; dokładna liczba zmienia się z każdą zmianą `docs/`). Duży udział szumu w historycznych dokumentach i runbookach — bez triage i allowlisty ten zakres nie nadaje się do bramkowania.
  - `<ścieżka>` — pojedynczy plik lub pliki `*.md` we wskazanym katalogu (ci/symbol_refs.py:1310-1317).
- **Tryb raportowy vs bramkujący:**
  - Domyślnie działa w trybie **report-only**: zmienna `WLB_SYMBOL_REFS_GATING` nie jest ustawiona w `.github/` ani `.gitlab-ci.yml`, więc w CI wynik ze znaleziskami zwraca kod `0` (ci/lint.sh:37-43, ci/symbol_refs.py:1361,1383-1387).
  - Tryb bramkujący włącza flaga `--gate` lub `WLB_SYMBOL_REFS_GATING` ustawione na `1` (kod `1` przy znaleziskach, ci/symbol_refs.py:1376-1381). Włączenie bramki w CI wymaga osobnej decyzji właściciela repo.
- **Uruchomienie lokalne:**
  ```bash
  python3 ci/symbol_refs.py --root . --scope docs          # raport (zakres CI)
  python3 ci/symbol_refs.py --root . --scope docs --gate   # bramka lokalna
  python3 ci/symbol_refs.py --root . --scope docs-all      # raport dla całego docs/
  ```
- **Jak czytać wynik i kody wyjścia:**
  - Każde znalezisko ma format `plik:linia:token:powód` (ci/symbol_refs.py:1374).
  - Kod `0` — albo brak nieistniejących symboli (`symbol_refs: sprawdzono ... — wszystkie są zdefiniowane lub zaplanowane (PASS).`, ci/symbol_refs.py:1390), albo tryb report-only ze znaleziskami (`### RAPORT symbol_refs`, ci/symbol_refs.py:1384).
  - Kod `1` — wykryto nieistniejące symbole w trybie bramkującym (`### BRAMKA symbol_refs — FAIL`, ci/symbol_refs.py:1378-1381).
  - Kod `2` — błąd argumentów CLI, brak katalogu `--root`, nieznany `--scope` albo błąd parsera (ci/symbol_refs.py:1351-1367).
- **Ograniczenia:**
  - W CI poza zakresem `--scope docs` pozostają `README.md`, `CHANGELOG.md`, `docs/adr/*.md`, `docs/runbooks/*.md` i `docs/architektura-wlb.md`.
  - Walidator nie sprawdza poprawności semantycznej tekstu, numerów linii w cytatach (od tego jest `ci/doc_citations.py`, ci/lint.sh:44-50) ani istnienia pakietów Python/R/Linux (`ci/check_package_existence.py`).
  - Status `planned` (PASS) wymaga jawnego słowa kluczowego planu/propozycji obok tokenu — samo `#NNN` lub `PR #NNN` nie wystarcza (ci/symbol_refs.py:722-733).
  - Złożone cytaty `ścieżka:linia` albo zapisy `ZMIENNA=wartość` umieszczone w backtickach są traktowane jako dosłowne nazwy plików lub symboli (w `docs/architektura/*.md` zapisywać `plik:linia` poza backtickami).
  - Zakres `docs-all` zawiera obecnie liczne zgłoszenia szumowe (np. przekierowania `>/dev/null`, opcje systemd czy nazwy pakietów w starszych przeglądach), więc nie nadaje się jeszcze do bezpośredniego włączenia jako bramka bez triage i allowlisty.

## 2. Build test — `ci/build-check.sh`
- **Co robi:** walidacja definicji obrazu **bez budowania**.
- **Co sprawdza:** `packer validate`, `ansible --syntax-check`, render szablonów + kompilacja wyników, walidacja `cloud-init` i konfiguracji generowanej przez `wlb-firstboot`.
- **Czego wymaga:** Python 3.12; grupa `lint`; walidatory systemowe **`cloud-init`, `r-base-core`, `nftables`, `rsyslog`** (apt, `sudo`); **`ssh-keygen`/`openssh-client`** (klucz maszyny budującej — potwierdzony brak w #9089); Packer, Ansible.

## 3. Security & compliance — `ci/security.sh`
- **Co robi:** SAST, skan IaC, podatności zależności (SCA) i licencje.
- **Co sprawdza:** `semgrep` (SAST), `checkov` (IaC), `osv-scanner` (SCA), skan licencji; produkuje SARIF (`build/sca/`). **To jedyna bramka podatności** (job 3r tylko publikuje).
- **Czego wymaga:** Python 3.12; grupa `security` (→ `osv-scanner`, **`oscap` przez `sudo`**, `venv-security`); `ci/guard.sh`. Wynik skanu wystawiany jako outputy `semgrep`/`checkov` (`clean`/`findings`).

## 3r. Publikacja Code scanning — *(krok workflow, nie `ci/*.sh`)*
- **Co robi:** publikuje SARIF z etapu 3 do **GitHub Code scanning** (raport, nie druga bramka).
- **Co sprawdza:** spójność manifestu (sha/run_id = ten przebieg), zgodność skrótów raportów; potwierdza przetworzenie SARIF przez GitHub.
- **Czego wymaga:** **GitHub‑specyficzne** — `security-events: write` (jedyny job), `github/codeql-action/upload-sarif`, API `code-scanning/sarifs`. **Przenośność:** nie przenosi się 1:1; na GitLabie **nie używamy** `artifacts:reports:sast` (`gl-sast-report.json` ≠ SARIF; Vulnerability Report = Ultimate) — job `security` publikuje zsanityzowany SARIF + manifest w artefakcie `build/code-scanning/` (`ci/sarif_report.py prepare`), a upload do UI Code scanning pozostaje tylko na GitHubie. Konteksty bez publikacji (merge queue, Dependabot poza PR) → stan `unsupported`.

## 3.5. Kontrakty obrazu — `ci/observability.sh`
- **Co robi:** statyczna weryfikacja spójności kontraktów obrazu (część dynamiczna — czy zdarzenia docierają do SIEM — jest w etapie 5).
- **Co sprawdza:** zgodność `observability/contract.yml`, dekoderów i reguł Wazuh (`observability/siem/wazuh/`) oraz zmiennych wdrożeniowych (`/etc/wlb/lab.env`) między kodem firstboot, wzorem `lab.env` i przykładem cloud-init.
- **Czego wymaga:** Python 3.12; grupa `lint`; **Docker** — przy `CI=true` `ci/observability.sh:21,34` jest **fail-closed bez Dockera** (`wazuh_sample`/`desktop_smoke` zwracają FAIL, nie SKIP). W GitLabie job musi dostać Docker (`docker:dind`/gniazdo) **albo** rozdzielić kontrakty statyczne od sond wymagających Dockera — decyzja bezpieczeństwa, nie detal. `[Niezweryfikowane]` zakres menedżera Wazuh w kontenerze (#17; limit 20 min).

## 4. Testy jednostkowe + pokrycie — `ci/unit.sh`
- **Co robi:** testy jednostkowe z progami pokrycia.
- **Co sprawdza:** `bats` (skrypty powłoki) + `pytest` (Python), progi pokrycia (podnoszone, nie obniżane bez uzasadnienia).
- **Czego wymaga:** **kontener `ubuntu:26.04`**; apt: `ca-certificates curl git openssl jq kcov psmisc python3 python3-venv sqlite3`; grupa `unit`; **locale UTF-8** (`kcov` bez `LANG` daje 0% pokrycia na plikach z polskimi znakami); `sqlite3` (testy DR huba #306 — bez niego skip = błąd w 4b).

## 4b. Testy mutacyjne (bramkujące) — `ci/mutation.sh`
- **Co robi:** testy mutacyjne.
- **Co sprawdza:** Python — `mutmut` mutuje `ci/verify_platform_images.py` i uruchamia jego testy; powłoka — harness tabelaryczny `ci/mutations/bash-mutations.tsv` (każda celowa mutacja MUSI zostać zabita przez wskazany test bats; przeżycie = czerwony).
- **Czego wymaga:** kontener `ubuntu:26.04`; apt jak w etapie 4 (bez `kcov`); grupa `unit`; `sqlite3`.

## 4c. Detekcja niestabilności (kolejność) — `ci/flaky_detect.py`
- **Co robi:** **niebramkujący** (`continue-on-error`), opt‑in (nocny build wt., `workflow_dispatch`, etykieta `flaky-detect`). Wykrywa zależność testów od kolejności.
- **Co sprawdza:** `pytest-randomly` tasuje kolejność (5 przebiegów `tests/unit`) — wykrywa flaky niewidoczne dla ponawiania w tej samej kolejności.
- **Czego wymaga:** kontener `ubuntu:26.04`; apt jak w etapie 4; grupa `flaky` (`venv-flaky` + `pytest-randomly`); `.tools/bin` i `.tools/bats/bin` na `PATH`.

## 4d. Modele wydania i decyzji eksportowej — `make formal-logic`
- **Co robi:** buduje i weryfikuje modele formalne (Lean) i porównuje z walidatorem Python (#352). Uruchamiany gdy `formal != false` (zmiany kontraktu / harmonogram / ręcznie).
- **Co sprawdza:** `cd formal && lake build && lake env lean Audit.lean`, następnie `python3 formal/compare.py` (zgodność modelu Lean z walidatorem Python).
- **Czego wymaga:** **Lean 4** przypięty (`formal/lean-toolchain`), pobierany z release'ów leanprover z weryfikacją sha256 (archiwum linux x86_64); `lake`; Python 3.

## 5a. Budowa bazy — `ci/integration.sh build-base`
- **Co robi:** buduje bazowy golden image (Packer + Ansible, QEMU/KVM). Tylko gdy `image=true`.
- **Co sprawdza:** że obraz bazowy się buduje; wylicza `IMAGE_DATE` (output joba — matrix 5 i 6 MUSZĄ użyć tej samej daty).
- **Czego wymaga:** **`/dev/kvm`** (`ci/enable-kvm.sh`); **QEMU** (`qemu-system-x86 qemu-utils cloud-image-utils genisoimage`, apt `sudo`); grupy `lint security`; **dużo miejsca na dysku** (job zwalnia preinstal runnera); env `IMAGE_VERSION`, `IMAGE_DATE`; limit 90 min. Wynik: artefakt `output/` (obraz) + `build/artifacts/` (locki/SBOM).
- **Przenośność (GitLab #451):** `build-base` jest jobem **potoku podrzędnego** generowanego przez
  `ci/gitlab_stage5.py` (`etap-5-plan` → `etap-5`, `strategy: depend`). Obraz, `build/artifacts` i
  `image_date` trafiają do `/ci-images/wlb-golden-image/<id potoku nadrzędnego>` na runnerze `kvm`
  (sprzątane po 2 dniach), a **nie** do artefaktów GitLaba. Tylko chronione refy; nie w MR.

## 5. Integracja (`matrix.flavor`) — `ci/integration.sh`
- **Co robi:** testy integracyjne i migracji na **prawdziwym obrazie** (per flavor; `general` zawsze gdy `image=true`, reszta opt‑in). Nie na każdym PR (koszt, #86).
- **Co sprawdza:** (1) budowa, (2) VM z cloud-init + kryteria MVP, (3) migracja na istniejącym dysku (konta/UID/pliki/baza huba), (4) obserwowalność: zdarzenia → SIEM (rsyslog → odbiornik, dekodery/reguły Wazuh), (5) dryf `envs/*.lock`, (6) utwardzenie (Lynis; `WLB_LYNIS_GATING`), (7) SCA pakietów obrazu (raport).
- **Czego wymaga:** `/dev/kvm`; QEMU; grupy `lint security e2e` (Playwright/Chromium do E2E pulpitu #206); artefakty z 5a (`image-*`, `build-artifacts`); miejsce na dysku; env `IMAGE_VERSION`/`IMAGE_DATE`/`REUSE_IMAGE=1`/`WLB_FLAVOR`/`WLB_BUILD_*`/`WLB_LYNIS_*`/`WLB_CHANNEL_*`; limit 180 min.
- **Przenośność (GitLab #451):** warianty wybiera `ci/gitlab_stage5.py` z flag `ci/changes.sh`
  (`general` zawsze, `radiologia`/`memory`/`histologia`/`pediatria` wg flag), bo `rules:` GitLaba
  nie widzą `changes.env`. Joby `integration:<flavor>` dostają obraz z `/ci-images/...`, nie przez
  `artifacts:`. Runner `ipcmc-cortex-kvm` (VM 250): 24 vCPU / 64 GiB, 3 joby po 14 GiB / 7 CPU;
  **tylko chronione refy**.

## 6a. Benchmarki wydajności — `ci/perf.sh`
- **Co robi:** benchmarki zbudowanego obrazu względem `ci/perf-budget.env`. Opt‑in (`perf=true`).
- **Co sprawdza:** metryki vs budżet (`PERF_ENFORCE=0` → tylko raport; błędy pomiaru blokują); boot ×`PERF_BOOT_REPEAT`, pomiary ×`PERF_REPEAT`; weryfikacja sha256 obrazu.
- **Czego wymaga:** `/dev/kvm`; QEMU; artefakt obrazu z 5a; limit 60 min.

## 6b. Wdrożenie tymczasowe (Proxmox) — poza sprintem (WP10, P4)
- **Stan:** **poza sprintem** (WP10, P4). GUMed **nie ma OpenStacka**, więc wariant
  `ci/ephemeral-openstack.sh` i zmienne `OPENSTACK_*`/`OS_*` są **niepotrzebne** — nie konfigurujemy ich.
- **Cel:** wdrożenie tymczasowe obrazu na **Proxmoxie** i sprawdzenie kryteriów akceptacji na VM;
  implementacji w repo jeszcze nie ma.
- **W repo:** pozostaje wariant OpenStack (`ci/ephemeral-openstack.sh` i job GitHub Actions), ale
  jest nieużywany w GUMed.

## 6c. Wdrożenie w chmurze (Pulumi) — `ci/cloud-6c.sh` (report-only, #497)
- **Co robi:** warstwa IaC Pulumi (`pulumi/cloud/`) w macierzy stacków `cloud_stacks` z `ci/changes.sh`:
  `aws-emu` — konfiguracja AWS na emulatorze moto (VPC, SG z `lab.env`, AMI, instancja z `user_data`), **bez bootu**;
  `libvirt` — realny boot obrazu z 5a na KVM (cloud-init → `lab.env` → `wlb-firstboot`, gotowość `firstboot.done`).
  Decyzja i uzasadnienie: [IMG-019](../adr/IMG-019-warstwa-wdrozeniowa-pulumi-6c.md).
- **Kiedy:** etykieta `cloud-test`, `workflow_dispatch` (`cloud`) i nocny build — oba stacki; zmiana samej warstwy 6c
  na PR (`pulumi/cloud/`, `ci/cloud-6c.sh`, `ci/cloud_stack.py`, jego test) — tylko `aws-emu`.
- **Co sprawdza:** `WLB_CLOUD_ENFORCE=0` → niezaliczony test to ostrzeżenie (rc 0); błąd konfiguracji (rc 2) blokuje
  „Gotowe do code review”. Teardown (`pulumi destroy`) zawsze, także po błędzie; stack `*prod*` odrzucany.
- **Czego wymaga:** `ci/install-tools.sh cloud` (Pulumi CLI + `uv`, przypięte sumami); `aws-emu` — docker;
  `libvirt` — `/dev/kvm`, libvirt (`virsh`, `virt-install`), `cloud-localds`, artefakt obrazu z 5a; limit 60 min.
- **Artefakt:** `cloud-6c-<stack>` — tylko logi i `outputs.json` (katalog roboczy ma klucze i `user-data`).

## Gotowe do code review — `ci/ready.sh`
- **Co robi:** końcowa bramka agregująca wyniki jobów (wymagany status check dla main).
- **Co sprawdza:** etapy 1–4b (z 3.5) muszą przejść zawsze; 3r — gdy etap 3 wykonał skan; 5 — gdy zmiana dotyczy obrazu (`image=true`); 6 — gdy uruchomiony. Wejście: `NEEDS` (JSON wyników), `GITHUB_BASE_REF`.
- **Czego wymaga:** agregat statusów jobów. **Przenośność:** GitLab nie ma odpowiednika `needs` z wynikami w tej formie — gotowość zastępuje status całego pipeline'u (redesign `ready.py`, #428/#436).

---

## Mapowanie na GitLab CI (odpowiednik 1:1 dla migracji)

Stan `.gitlab-ci.yml` po #488 (zweryfikowany 2026-12-15): parent stages
`przygotowanie`, `lint`, `build`, `security`, `test`, `mutacje`, `integracja` + wbudowany
`.post` (`telemetry`); child
`ci/gitlab_stage5.py` ma stages `baza`, `integracja`, `perf`, `release`. Joby parent:
`changes`, `net-preflight`, `lint`, `build-check`, `security`, `observability`
(+ `observability-wazuh`/`observability-vnc`), `unit`, `mutation`, `formal-logic`,
`flaky-detect`, `kvm-probe`, `etap-5-plan`/`etap-5`, `powiadom-infrastrukture`, `retry-scan`, `telemetry`;
`image: ubuntu:24.04` (unit/mutation/flaky: `ubuntu:26.04`); outputy przez
`artifacts:reports:dotenv` (job `changes`).

| Etap | Odpowiednik / mechanizm GitLab CI | Stan |
|---|---|---|
| 0 Net-preflight | zwykły job (stage `przygotowanie`), ten sam `ci/net-preflight.sh`; `timeout: 5m`, `allow_failure.exit_codes:[1]` (rc 2 = czerwony) | jest (#458) |
| 1 Lint | job `lint` | **jest** (#436) |
| 2 Build test | job `build-check` | **jest** (#436) |
| 3 Security | job `security`; zsanityzowany SARIF + manifest → artefakt `build/code-scanning/` (`ci/sarif_report.py prepare`); `artifacts:reports:sast` — **nie używamy** (`gl-sast-report.json` ≠ SARIF) | **jest** |
| 3r Code scanning | brak osobnego joba; artefakt `build/code-scanning/*.sarif` + manifest zamiast `artifacts:reports:sast` (**nie używamy** na Free); upload do UI Code scanning tylko na GitHubie | **jako artefakt**; brak odpowiednika UI na Free (Vulnerability Report = Ultimate — zaakceptowana luka) |
| 3.5 Kontrakty obrazu | job `observability` | **jest** (#436) |
| 4 Unit | job `unit` — `image: ubuntu:26.04` **ustawione** (kcov); bieżący bloker: `kcov` ptrace-attach w kontenerze | **jest** (26.04); pozostaje config runnera |
| 4b Mutacje | job `mutation` (`image: ubuntu:26.04`) | **jest** (#436) |
| 4c Flaky | job z `rules` (web/api/label + schedule tylko z `WLB_FLAKY_DETECT=1`, wt.) + `allow_failure: true`; `timeout: 35m` | jest (#458) |
| 4d Modele formalne | job z `ci/install-lean.sh` + `rules:changes` z `ci/formal-paths.txt`; `needs:[changes,lint]`, `timeout: 15m` | jest (#458) |
| 5a Budowa bazy | `build-base` w potoku podrzędnym `ci/gitlab_stage5.py`; `tags: [kvm]`; obraz → `/ci-images/wlb-golden-image/<id potoku>` (nie artefakt GitLaba) | **jest** (#451) |
| 5 Integracja | `integration:<flavor>` w potoku podrzędnym; `needs: [build-base]`; obraz z `/ci-images/...` | **jest** (#451) |
| 5 (pominięte) | `etap-5-pominiety` w child `ci/gitlab_stage5.py` — pojedynczy job informacyjny (bez budowy), gdy `ci/changes.sh` dał `image=false` | jest |
| 6a Benchmarki | `perf` w child `ci/gitlab_stage5.py`, stage `perf`; `needs:[build-base]`, `tags:[kvm]`, opt-in `perf=true`, `PERF_ENFORCE=0` (report-only), `timeout:60m` | **jest** (#483); E2E na runnerze GUMed do potwierdzenia |
| Release (tag) | `release` w child, stage `release`; tylko tag `vX.Y.Z`; `needs:[integration:general]` z artefaktami; `ci/release.sh` + `ci/gitlab_release.sh`; `WLB_RELEASE_UPLOAD_QCOW2=0` (qcow2 nie publikowany); `timeout:240m`; protected tag `v*` | **jest** (#481); pierwszy tag/release E2E pending; **ryzyko:** projekt 62 ma `build_timeout=3600` (60 min), więc 240m może zostać przerwane, jeśli Konrad nie podniesie limitu |
| powiadom-infrastrukture | trigger `ip_cmc/infrastructure` (project 3) po push na main; `needs:[changes,etap-5]`; tylko `image=true`; token grupy `IPCMC_INFRA_TRIGGER_TOKEN`; `.gitlab-ci.yml:394-416` | jest |
| 6b Proxmox | wdrożenie tymczasowe na Proxmoxie (WP10, P4); GUMed nie ma OpenStacka — bez `OPENSTACK_*`/`OS_*` | **poza sprintem** |
| 6c Pulumi | brak (decyzja 2026-12-28): joby KVM na tanuki to kontener bez dockera i libvirtd; w `ci/dual_run_parity.py` oznaczony jako niezaimplementowany | **tylko GitHub** (IMG-019) |
| Retry (GitLab) | natywne `retry:` w `default:` (parent `.gitlab-ci.yml`) i child (`build-base`/`integration:*`/`wazuh-siem:*`) + cykliczny job `retry-scan` (`WLB_RETRY_SCAN=1`, `ci/ci_failures.py scan --token-env GITLAB_RETRY_TOKEN`) | **jest** (wymaga harmonogramu `WLB_RETRY_SCAN=1` po stronie instancji) |
| Gotowe do review | **brak odpowiednika `needs(results)`** — zastępuje go status całego pipeline'u | redesign (#428/#436) |

### Retry i telemetria (stan)

- **Natywne retry:** `default:` w `.gitlab-ci.yml` (parent) oraz child `build-base`, `integration:*` i `wazuh-siem:*` mają
  `retry: {max:1, when:[runner_system_failure, api_failure, scheduler_failure]}`. Nie dotyczy
  `script_failure`, timeoutu ani OOM (`etap-5` ma `inherit: default: false`, bo child definiuje własne `retry:`).
- **Skaner retry:** job `retry-scan` w `.gitlab-ci.yml` (stage `przygotowanie`, `rules: WLB_RETRY_SCAN=1` dla harmonogramu `main` lub chronionych `web`/`api`, wyciszający pozostałe joby) uruchamia `python3 ci/ci_failures.py scan --platform gitlab --token-env GITLAB_RETRY_TOKEN --limit 10`.
- **Izolacja tokenów (`--token-env`):** `ci_gitlab.py` domyślnie preferuje `GITLAB_TOKEN` (`read_api`) przed `CI_JOB_TOKEN`; dla `retry`/`scan` w `ci_failures.py` parametr `--token-env` domyślnie wskazuje `GITLAB_RETRY_TOKEN` (`api`, Developer, protected+masked) i nie spada do `GITLAB_TOKEN`, chroniąc przed błędem 403. Do pełnej automatyzacji wymagany jest harmonogram w GitLab (`WLB_RETRY_SCAN=1`).
- **Telemetria:** `telemetry` `.post` wymaga `GITLAB_TOKEN` (`read_api`); bez niego jest zielonym
  no-op. Eksport OTLP domyślnie wysyła tylko logi (`WLB_OTEL_LOGS_ONLY=1`, Loki ma tylko
  `/v1/logs`); `=0` włącza traces/metrics, a ich 404 jest pomijane. Szczegóły:
  [ci-runbook](../ci-runbook.md#eksport-otlp-loki).

### Mechanizmy: GitHub Actions → GitLab CI

| GitHub Actions | GitLab CI |
|---|---|
| `needs:` | `needs:` (DAG) |
| `if:` + `github.event_name` | `rules:` + `CI_PIPELINE_SOURCE` |
| `strategy.matrix` | `parallel:matrix:` |
| `container:` | `image:` |
| `upload-/download-artifact` | `artifacts:` + `needs:artifacts` / `dependencies` |
| `actions/cache` | `cache:` |
| step `outputs` | `artifacts:reports:dotenv` (już w `changes`) |
| `secrets.X` | masked/protected **CI/CD Variables** |
| `environment:` | `environment:` |
| `security-events: write` + `upload-sarif` | `artifacts:reports:sast` — **nie używamy** (dashboard = Ultimate); zamiast tego artefakt `build/code-scanning/` (SARIF + manifest) |
| `schedule` (cron) | **pipeline schedules** |
| `workflow_dispatch` | `when: manual` / web / schedule |
| self-hosted / KVM runner | runner `tags:` (np. `kvm`) |
| `GITHUB_*` | `CI_*` (przez shim `ci/common.sh`) |

> `artifacts:reports:sast` **nie używamy** (patrz `.gitlab-ci.yml:141-143` —
> `gl-sast-report.json` ≠ SARIF; publikujemy zsanityzowany SARIF w `build/code-scanning/`).
> `[Niezweryfikowane]`: tagi runnerów na tanuki (Free) — do potwierdzenia na żywym pipeline
> (etapy 1–4b już biegają, patrz `RB-runnery-testy.md`).

## Odtwarzanie w innym środowisku — podsumowanie zależności

| Wymaganie | Etapy | Uwaga |
|---|---|---|
| `bash`, Python 3.12, git | wszystkie | 4/4b/4c w kontenerze `ubuntu:26.04` |
| `.tools/` (`install-tools.sh`) | 1–3, 3.5, 5–6 | przypięte wersje; `security`/`e2e` wymagają `sudo` |
| `sudo` | 2, 3, 5, 5a, 6 | apt (validators/QEMU/oscap) + playwright/certutil |
| `ssh-keygen`/`openssh-client` | 2 | potwierdzony brak w #9089 |
| `kcov` + locale UTF-8 | 4 | `ubuntu:26.04` ma kcov |
| `/dev/kvm` + QEMU | 5, 5a, 6a | runner `ipcmc-cortex-kvm` (`tags:[kvm]`, **tylko chronione refy**; VM 250: 24 vCPU / 64 GiB, 3 joby po 14 GiB / 7 CPU) |
| Proxmox (plan 6b) | 6b | WP10, P4 — **poza sprintem**; GUMed nie ma OpenStacka, więc `OPENSTACK_*`/`OS_*` nie są potrzebne |
| Lean 4 (przypięty) | 4d | pobierany z sha256 |
| egres HTTPS | 0, 1–3, 5 | źródła komponentów + narzędzia |

**Reprodukcja lokalna:** `gitlab-ci-local` odtwarza **część** jobów (`changes`/`lint`) na obrazie
z `.gitlab-ci.yml`; `unit`/`mutation` mają `image: ubuntu:26.04` (job-level),
a `observability` wymaga Dockera i bez niego nie jest odtwarzany. To **pętla diagnostyczna, nie dowód
parytetu** — patrz `RB-runnery-testy.md` (luki: `sudo`, `openssh-client`, `kcov`/26.04, `jq`/`openssl`/`psmisc`, CA bundle, Docker).
