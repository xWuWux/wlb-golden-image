# Changelog

Istotne zmiany w golden image VM Laboratorium (WLB). Format wzorowany na
[Keep a Changelog](https://keepachangelog.com/pl/1.1.0/); wersjonowanie obrazu —
[SemVer](https://semver.org/lang/pl/). Numery `#NN` odsyłają do zgłoszeń i PR-ów
w repozytorium `xWuWux/wlb-golden-image`. Decyzje architektoniczne mają własne
rekordy w [`docs/adr/`](docs/adr/).

Obraz nie ma jeszcze wydania produkcyjnego — `image_version` domyślnie `0.0.0-dev`.
Projekt jest na etapie **MVP lokalnego** (budowa i akceptacja na WSL2/KVM, przed
pierwszym Laboratorium na klastrze).

---

## Niewydane

- **Etap 6c: warstwa wdrożeniowa w chmurze — Pulumi (#497, IMG-019).** Nowy niebramkujący etap
  (`WLB_CLOUD_ENFORCE=0`) w GitHub Actions, macierz stacków z `ci/changes.sh` (`cloud_stacks`):
  `aws-emu` — konfiguracja AWS na emulatorze moto (bez bootu, $0, bez sekretów) i `libvirt` — realny
  boot obrazu z etapu 5a na KVM z kontraktem `lab.env` → `wlb-firstboot`. Teardown zawsze, odmowa
  stacków `*prod*`, artefakt bez kluczy. Wyzwalanie: etykieta `cloud-test`, `workflow_dispatch`,
  nocny build; zmiana warstwy 6c na PR — `aws-emu`. GitLab CI: jeszcze nie (parytet: niezaimplementowany).

- **Anty-halucynacja: walidator cytatów `plik:linia` w dokumentacji (#394).** Nowy
  `ci/doc_citations.py` sprawdza, że cytaty `ścieżka:LINIA` (i zakresy `:A-B`) w Markdown
  wskazują istniejący plik oraz linię w jego zakresie. URL-e, wersje obrazów, porty, SCP
  i ścieżki absolutne są pomijane; bloki fenced i marker `doc-citations:ignore` wyłączają
  sprawdzanie. Raport w `ci/lint.sh` (bramka `WLB_DOC_CITATIONS_GATING=1`); uzupełnia rodzinę
  `symbol_refs`/`check_package_existence`/`deployment_vars`/`conflict_markers`.
- **Anty-halucynacja dokumentacji: `docs-all` + ostrzejsze linki/planned/bash (#367, #460, #463).**
  `ci/symbol_refs.py` indeksuje teraz cele `Makefile`, role Ansible i zmienne z
  `cloud-init/lab.env.example`; nowy zakres `--scope docs-all` skanuje rekurencyjnie `docs/**/*.md`
  (raport-only, bez zaostrzenia bramki `docs/architektura`). Dodano walidację linków Markdown
  (`[tekst](ścieżka)`), ostrzejszy marker `planned` (samo `#NNN` nie ukrywa symbolu), obsługę
  cytowanych/`export`/`readonly` zmiennych bash oraz manifesty `ci/requirements-*.in` z `-r`
  (22 pakiety źródłowe zamiast 196 pozycji locków). Testy: `test_symbol_refs.py` 23/23,
  `test_deployment_vars.py` 20/20 + `test_check_package_existence.py` 39/39 (rodzina 82/82);
  `docs-all` na `main`: 1298 znalezisk, 0 zepsutych linków. `test_gitlab_ci_contract.py` (10/10)
  sprawdza kontrakt `.gitlab-ci.yml`, nie anty-halucynację.
  **#367 pozostaje otwarte** — brak twardego gatingu `docs-all` i decyzji o runbookach/ADR.

- **WP5 (#25a): mostek statusów dual-run GitLab → GitHub + neutralny pipeline-id.** Nowy
  `ci/gitlab_status_bridge.py` mapuje wynik pipeline'u GitLaba na GitHub commit status po SHA
  (`context: dual-run/gitlab`, fail-closed dla `skipped`/`manual`/`canceled`); dla MR bierze
  `diff_refs.head_sha`, nie merge-SHA. `ci/ci_gitlab.py` normalizuje pipeline/joby GitLaba do
  kontraktu telemetrii i retry, a `ci/ci_context.py` + `ci/common.sh` dają neutralny
  `WLB_CI_RUN_ID`/`ci_run_id` (bez wymuszania `GITHUB_RUN_ID`). `ci_telemetry.py` i
  `ci_failures.py` przyjmują `--pipeline-id`/`--platform gitlab`. Workflow
  `.github/workflows/dual-run-status.yml` jest **manualny** — aktywacja tokenu później.

- **Etap 4b: mianownik mutacji nie pomija nieprzetestowanych mutantów (#340).** `ci/mutation_score.py`
  raportuje dwie metryki: `tested_percent` (killed / killed+unlisted+timeouts+unknown) i `total_percent`
  (dolicza `no_tests`). `no tests`, timeout i nieznany status są osobnymi błędami; `no tests` ma
  zapadkę `PYTHON_NO_TESTS_MAX` (domyślnie 0 — twardy zakaz), a `total_percent` osobną bramkę
  `PYTHON_MUTATION_TOTAL_MIN` (domyślnie 85%). Wcześniej `no tests` wypadało z mianownika, więc wynik
  mógł pokazać 100% mimo nieprzetestowanych mutantów. Dodano testy `main()` (`argv`/`capsys`) dla
  `ci/verify_platform_images.py`; `no tests` spadło z 40 do 0. Zaktualizowano testy i runbook.

- **`.gitlab-ci.yml` — pipeline GitLab, etapy 1–4b (#25, IC20-804).** Cienka nakładka wołająca te same
  `ci/*.sh` przez `ci/guard.sh` (logika bez zmian; shim `ci/common.sh` rozpoznaje GitLab sam). Joby:
  `changes` (gating → artefakt dotenv), `lint`, `build-check`, `security`, `observability`, `unit`,
  `mutation`. Mapuje zdarzenia/bazę/etykiety GitLab na kontrakt `changes.sh` (`EVENT`/`BASE`/`LABELS`).
  Zweryfikowane `glab ci lint` wobec tanuki (`valid: true`). Etap 5 (KVM), 4d (Lean), 6 i bramka
  `ready` — osobno po konfiguracji runnera (WP4/WP8). Do cutoveru bramką merge pozostaje GitHub Actions.

- **Etap „0" net-preflight: `curl rc=23/26` nie czerwieni już etapu (#430).** Błąd zapisu/odczytu
  transferu (`CURLE_WRITE_ERROR`/`READ_ERROR`) na pojedynczym źródle bywa przejściowy, więc nie jest
  już klasyfikowany jako lokalny błąd narzędzia (`exit 2`) — idzie ścieżką `unreachable`, niebramkującą
  dla źródeł zewnętrznych (#419). Lista twardych błędów narzędzia zostaje dla kodów powtarzalnych,
  dotykających wszystkich sond (zła opcja, brak CA, brak binarki, błąd wewnętrzny/OOM). Dodano regresje.

- **Warstwa platformy CI — fundament migracji na GitLab (#25, IC20-804).** `ci/common.sh` ma shim
  platformy: `ci_platform` (github/gitlab/local), `ci_base_ref`, `ci_ref_name`, `ci_run_id`,
  `ci_summary_file`, `ci_annotate`, a `step`/`endstep`/`summary` emitują grupy `::group::` (GitHub),
  sekcje `section_start/_end` (GitLab) albo zwykły tekst (lokalnie). Skrypty `lint.sh`, `release.sh`,
  `image-meta.sh`, `integration.sh`, `install-tools.sh` nie odwołują się już do `GITHUB_*` wprost.
  Zachowanie na GitHubie bez zmian (zweryfikowane). Test-kontrakt `tests/unit/test_ci_portability.py`
  (zapadka) blokuje regresję; allowlista pozostałych skryptów do konwersji kurczy się w kolejnych
  inkrementach WP2. niezależna diagnostyka HTTPS z runnera,
  z manifestem źródeł i podsumowaniem. Uwzględnia niezerowy kod curl również po HTTP 200,
  odrzuca błędny/pusty manifest oraz konfigurację (rc 2), ogranicza przekierowania do HTTPS
  i nie czyta `.curlrc`. Awaria reference daje rc 1 zgodnie z polityką #419, bez wnioskowania
  o braku całej sieci; pozostałe awarie są raportowane (opcjonalna bramka `WLB_NET_GATING=1`).
  Sonda nie sprawdza poprawności artefaktów ani połączeń z VM. Kontrakt i ograniczenia:
  [`docs/net-preflight.md`](docs/net-preflight.md). Regresje obejmują stuby i lokalny serwer TLS.

- **Pediatria: smoke GUI DBeavera i naprawy setupu klastra (#271, #406).** Smoke
  (`tests/dbeaver-gui-smoke.sh`) uruchamia wrapper DBeavera JAKO badacz w prywatnym TigerVNC + XFCE i
  wymaga GŁÓWNEGO okna: `WM_CLASS` DBeavera, `_NET_WM_PID` należący do procesu DBeavera,
  `Map State: IsViewable`, normalny typ (nie splash/dialog) i geometrię ≥800×600. Warunkiem wstępnym jest
  działający PostgreSQL i `SELECT 1` przez TCP/SCRAM z `.pgpass`; kontrola negatywna (PG zatrzymany) musi
  zwrócić `db_unavailable`. Test pozostaje nie-bramkujący do walidacji KVM
  (`WLB_DBEAVER_GUI_GATING=1`), a `ci/integration.sh` zabiera `result.json`, PNG i logi przed `stop-local`.
  Setup klastra: adopcja istniejącego datadir seeduje `postgresql.conf`/`pg_hba.conf`/`pg_ident.conf` do
  `PGDATA` przed `pg_createcluster` (kontrakt `move_conffile`), odtwarza częściowy `CONFDIR`, wymusza
  `data_directory` na `/workspace/pgdata` i `include_dir = 'conf.d'`; `createcluster.conf` zachowuje
  `add_include_dir = 'conf.d'`. Drop-in klastra nie ma już `Requires=wlb-postgres-setup.service`
  (restart setupu zatrzymywał PostgreSQL) — setup biegnie jako `ExecStartPre`. Path-unit provisioningu
  nie ma `After=postgresql@...` (cykl kolejności usuwał go z bootu i `.pgpass` nie powstawał); istniejące
  konta obsługuje enabled `wlb-postgres-provision.service`, a nowe — `PathChanged`. `PathExistsGlob`
  celowo NIE jest używany: poziom-triggerowany glob na katalogi kont pętlił usługę do `start-limit-hit`
  (7 startów w ~27 s w runie 47087756017), po którym path-unit był FAILED i nie łapał nowych kont.
  **Pełny E2E wymiany dysku systemowego pozostaje poza tym PR** —
  adopcja jest pokryta jednostkowo (kontrakt `pg_createcluster`), a scenariusz na żywej VM wymaga
  osobnego zadania. Pobranie sterownika pgJDBC jest odporne na `HTTP 429` z Maven Central
  (rate-limit IP runnera, #406): kaskada primary `repo1.maven.org` → mirror GCS (ten sam SHA256) →
  awaryjnie `apt libpostgresql-jdbc-java` (podpis GPG apt), dowiązany w ścieżce sterownika.

- **Flavor `wlb-pediatria`: LibreOffice Calc + jamovi (#107/#108/#271).** Rola `histo_apps` przemianowana
  na współdzieloną `office_apps` (LibreOffice Calc + jamovi-Flatpak, sweep AppArmor przez skrypt
  `/usr/local/sbin/wlb-apparmor-enforce` z roli `desktop`) i podłączona do `ansible/pediatria.yml`
  po `dbeaver`; `wlb-histologia` używa tej samej roli. Dysk wirtualny pediatrii 40G→50G (jak
  `wlb-histologia` dla buforów buildu Flatpak/OSTree+PG+DBeaver; zmierzone 11,43 GiB na `/` po
  `fstrim`). Współdzielone asercje akceptacji (`48-office-apps.sh`) sprawdzają Calc (CSV→ODS) oraz
  jamovi (Flatpak, kafelek, override `/workspace`, sandbox bwrap jako badacz `$R1`) na obu flavorach;
  zaktualizowano matrycę kanałów (`owner: office_apps` dla `JM-*`), `docs/testy-pipeline.md`,
  `ci/changes.sh` (`histologia_change`/`pediatria_change`) i `tests/unit/changes.bats`. Bez zmian w bazie.

- **Pulpit: edytor kodu `geany` (styl Notepad++) na każdym flavorze z pulpitem (#272).** Rola `desktop`
  (jak Writer/evince/mousepad — #269/#270): numeracja linii, podświetlanie składni, zakładki; pakiety
  `geany` + `geany-common` (~13,6 MiB; GTK3 już w obrazie przez XFCE). Bez własnego kafelka — stockowy
  `geany.desktop` w menu „Applications”. `mousepad` zostaje jako najlżejszy notatnik. Pakiet `geany` nie
  ma profilu AppArmor i posiada `Build -> Execute`, więc ograniczenie zapisu/eksportu zapewnia wyłącznie
  warstwa sesji (`ReadOnlyPaths`, prawa Unix, śluza `/sluza-out` w `46-kanaly-eksportu.sh`), nie izolacja
  aplikacji. Testy (`41-biuro.sh`): binarka + `--version`, wpis menu, brak `setuid`/`setgid` (binarka
  i wtyczki), weryfikacja `ReadOnlyPaths=` `/data-mart` w przestrzeni montowania jednostki `jupyter-$R1`
  (`findmnt` `ro` + `EROFS` z kontrolą odczytu) oraz smoke otwarcia i zapisu pliku tekstowego w prywatnej
  sesji X/VNC jako badacz (tymczasowe `HOME`, niebramkujący bez `WLB_GEANY_GUI_GATING=1` do walidacji KVM).

- **Refresh locka: tornado 6.6.1→6.6.2 (odblokowanie etapu 5):** `envs/python/environment.lock.yml`
  pinował `tornado==6.6.1`, a świeży build rozwiązuje `6.6.2` (tornado nie jest pinowane w
  `environment.yml` — zależność przechodnia stosu Jupyter/TLJH), przez co `ci/lock_drift.py`
  czerwienił required check „5. Integracja (general)" na #405/#406/#407 (`0 FAIL` w akceptacji,
  blokada wyłącznie na dryfie). Lock odzwierciedla teraz faktyczną wersję w obrazie.
  _Niezweryfikowane:_ nie wyklucza to duplikatu `tornado-*.dist-info` z nakładki tljh+conda
  (wzorzec #179 pydantic) — osobno w #421; bump zdejmuje bramkę dryfu, nie maskując tej analizy.

- **Harness QMP (#400/#404):** znaczniki firstboot zawierają `boot_id`; iniekcja wymaga ID odpowiedzi
  i hostowego `RESET`. Harness tworzy log wyłącznie (`O_EXCL`), kontroluje inode przed odczytem,
  waliduje pełny rekord i końcową pozycję `done_written`. Wynik nie potwierdza rebootu ani recovery.
  Dodano regresje, próbki konsumenta Wazuh i regenerację mapy `--offline` z zachowaniem metadanych.

- **Utwardzenie „jedno jądro w obrazie" (#9):** `ci/kernel_check.py` jest fail-closed — brak/nieczytelny
  `dpkg-status` (w tym niepoprawne UTF-8 — bez `errors="replace"`), pusty plik albo zero wersji
  `linux-image` to błąd (wcześniej „pomijam" = 0), tak jak `image_sca` po #129. Rozpoznawane są też
  warianty `linux-image-unsigned-*`; meta-pakiety z polem `Version` nadal są ignorowane.
  `kernel_single()` w `ci/integration.sh` zwraca 1 przy braku artefaktu; kontrola flavorów
  (memory/histologia/radiologia/pediatria) biegnie w `acceptance_with_kernel()` — PO `acceptance()`
  tego samego obrazu, więc pominięty build nie czyta starego `dpkg-status`. `fetch_dpkg_status()`
  pobiera artefakt atomowo: usuwa poprzedni plik przed pobraniem, a nieudany `cat` albo `mv` usuwa
  tmp i cel i kończy akceptację błędem (`rc=1`).
  `10-jedno-jadro.sh` zostaje jako kontrola w obrazie. Testy: `test_kernel_check.py` (brak pliku, pusty
  status, zero `linux-image`, zły UTF-8, `unsigned`, meta z `Version`, niekompletny stanza) +
  `test_kernel_single_gating.py` (fail-closed, kolejność acceptance→kernel, nieudany `cat`/`mv`
  przy istniejącym starym artefakcie, dispatch flavorów na atrapach).

- **Dokumentacja: `docs/sluza-kontroler.md` — podręcznik Kontrolera eksportu (output checker).** Rola i
  rozdział obowiązków, słowniczek + mapa katalogów, ingress/egress ze statusem wdrożenia, kryteria decyzji
  merytorycznej (SDC: identyfikatory bezpośrednie/pośrednie, małe liczności, differencing, modele ML,
  ukryte dane), limity/fail-stop (#162/IMG-008), ślad audytowy/SIEM. **Jawnie oznaczony stan:** krok
  zatwierdzania przez Kontrolera NIE jest zbudowany jako software (manifest tylko `pending_review`;
  operatorskie CLI `wlb-export` `verify→stage→scp`; runbook wydania DRAFT); stany `approved/rejected/published`
  = PLAN (schema v2, #20/#393). Twierdzenia z `file:line`, zweryfikowane recenzją; nieweryfikowalne i
  niezrealizowane (np. alarm SIEM na zablokowaną kolejkę) oznaczone `[PLAN]`/`[Niezweryfikowane]`. Perspektywę
  badacza opisuje osobny `docs/sluza-badacz.md`.


- **Dokumentacja: `docs/testy-pipeline.md` — przewodnik po pipelinie testów CI.** Flowchart (pełny DAG
  etapów + bramki `needs`/`if`), sequence diagram (trigger → `ci/changes.sh` → etapy w czasie),
  słowniczek dla nowicjusza, per etap: co uruchamia, pliki testowe + liczby (orientacyjnie, stan main:
  ~388 bats + ~715 pytest + ~468 asercji akceptacji; z komendami do przeliczenia), warunki przejścia,
  artefakty; mapa bramkowania `changes.sh`; skrót
  odtwarzania lokalnego; zakotwiczenie w praktyce (fail-fast, piramida testów, bramy jakości) oraz
  **krytyczna ocena** luk (obszary niebramkujące, „fałszywy zielony", martwe pola bramkowania). Linkowany
  z `README.md`.

- **Dokumentacja: `docs/sluza-badacz.md` — przewodnik po śluzie dla badacza.** Dla osoby z dostępem do
  WLB bez wcześniejszego kontaktu z projektem: wniesienie danych (ingress — uczciwie: `/sluza-in`+`/data-mart`
  tylko-do-odczytu, kanał wnoszenia poza obrazem), eksport krok po kroku (timeline, EXDEV/CephFS), dokładne
  stringi komunikatów (potwierdzenia #208 / odrzucenia #162), limity (#149), co nie przejdzie, błędy+obejścia,
  diagram Mermaid, „16 punktów czego śluza NIE gwarantuje", mapa źródeł z komendami do weryfikacji. Każde
  twierdzenie z `file:line`; nieweryfikowalne oznaczone `[Niezweryfikowane]`/`[Wniosek]`. (Perspektywę
  Kontrolera eksportu opisuje osobny dokument `docs/sluza-kontroler.md`.)


- **Hardening targetu E2E pulpitu — asercje negatywne w obrazie produkcyjnym (#277, S2):**
  dodano bramkujące asercje negatywne `test ! -e` w `tests/acceptance.d/40-pulpit.sh` dla obrazu nie-E2E
  (`wlb-general`), sprawdzające nieobecność 4 ścieżek targetu (`/opt/wlb/e2e`, autostart, kafelek, tmpfiles).
  Dodano testy jednostkowe w `tests/unit/test_e2e_negative_acceptance.py`.

- **#271/#369: provisioning PostgreSQL per badacz jest teraz ZDARZENIOWY (po pierwszym spawnie).** Konto
  systemowe `jupyter-uNN` i jego katalog `/workspace/jupyter-uNN` powstają leniwie przy pierwszym spawnie
  serwera badacza (TLJH), więc `wlb-postgres-provision` uruchamiany tylko przy boocie nie zastawał konta i
  nie tworzył roli/bazy/`.pgpass` (10 FAIL w akceptacji pediatrii). Dodano `wlb-postgres-provision.path`
  (`PathChanged=/workspace`), który wyzwala idempotentny provisioning, gdy pojawia się katalog konta —
  konto dodane PO budowie/boocie dostaje bazę+rolę+`.pgpass` bez restartu VM (administracja żywego
  Laboratorium, wariant B). `wlb-postgres-provision.service` straciło `RemainAfterExit=yes`, żeby path-unit
  mógł je wyzwalać wielokrotnie; start przy boocie (WantedBy) zostaje dla przypadku wymiany dysku. Test
  `72-pediatria.sh` spawnuje u01/u02 i czeka na provisioning przed asercjami bazy. Ponieważ path-unit może
  odpalić provisioning zbieżnie, `wlb-postgres-provision` serializuje przebiegi przez `flock`
  (`WLB_PG_LOCK`, limit `WLB_PG_LOCK_WAIT`): bez tego dwa równoległe przebiegi mogłyby wygenerować różne
  hasła i rozjechać `ALTER ROLE` z zapisanym `.pgpass`.

- **#10/#381: integralność pomiarów 6a + bramka na zmianę aparatury.** Niepełna/uszkodzona seria prób nie
  daje już zielonej mediany (`emit` wymaga kompletu nieujemnych próbek, inaczej `ERROR` + `MEASUREMENT_FAILED`);
  `remote_run ... || true` nie maskuje awarii zdalnego skryptu; `PERF_ENFORCE` ma ścisły parser
  (`1/true/yes/on` vs `0/false/no/off`, śmieci = błąd konfiguracji), a brak wymaganej metryki i niezerowy
  status zdalny blokują niezależnie od trybu enforcement. **Bramka (`perf_change` w `ci/changes.sh`):** zmiana
  samej aparatury pomiarowej (`ci/perf.sh`, `ci/perf-budget.env`, `ci/perf_summary.py`, `tests/perf-remote.sh`,
  `tests/lib/{local,remote}-common.sh`, testy perf) wymusza teraz etap 6a na PR — wcześniej 6a ruszał tylko na
  etykietę/nightly, więc regresja integralności pomiaru mogła trafić na main bez uruchomienia benchmarku.
  Zawężenie świadome: zmiany treści obrazu (packer/base/desktop) 6a na PR NIE wyzwalają (pokrywa build nocny,
  oszczędność minut #86). Testy: `tests/unit/test_perf_integrity.py`, `test_perf_summary.py`, `changes.bats`.
  **To poprawa wiarygodności oceny pomiaru — NIE kalibracja progów ani sizing (#10 pozostaje otwarte).**

- **CI: `httpx==0.29.0` w locku obrazu (dryf etapu 5, #386)** — JupyterLab 4.6.4 wymaga `httpx<1,>=0.25`,
  a TLJH instaluje go pipem; obraz z 27.11 ma `httpx==0.29.0`, podczas gdy
  `envs/python/environment.lock.yml` pinował conda `httpx=0.28.1`. Bramka `lock_drift` czerwieniła
  przez to każdy PR budujący obraz (m.in. #381/#384). Przenoszę pin do sekcji pip w wersji z obrazu;
  pozostałe piny resolvera pip z #179 zostają bez zmian.

- **#20: śluza wyjściowa przyjmowała UCIĘTE pliki w trakcie kopiowania (utrata danych)** — dla pojedynczego
  pliku jedynym warunkiem gotowości był `fuser` (czy plik jest otwarty). Kopiowanie menedżerem plików
  (Thunar/GIO) ma okna, w których duży plik nie jest otwarty — `wlb-sluza-out-mover` trafiał wtedy w środek
  zapisu i zabierał początek archiwum (np. 12,6 GB → 8 MB), a sumę liczył z tego, co zabrał. Teraz plik, tak
  jak katalog, przechodzi **dwuetapowe badanie niezmienności rozmiaru+mtime** (model `readLock=changed`
  z Apache Camel): przyjmowany jest dopiero, gdy (1) od ostatniego zapisu minęło ≥ `WLB_FILE_SETTLE_SECONDS`
  (domyślnie 20 s) **i** (2) rozmiar oraz `mtime` są identyczne w dwóch próbkach odległych o
  `WLB_STABILITY_SAMPLE_SECONDS` (domyślnie 1 s). Drugi warunek łapie plik wciąż rosnący **nawet przy
  `mtime` z przeszłości** — kopia zachowująca atrybuty (`cp -p`, `rsync -a`, `tar -x`, drag-drop
  z zewnętrznego archiwum) ustawia stary `mtime` od pierwszej sekundy, więc sam wiek `mtime` by ją
  przepuścił w trakcie zapisu. Oba progi walidowane (pusty/nienumeryczny/ujemny przerywa start). To nadal
  **heurystyka, nie gwarancja kompletności** — dłuższy niż próg przestój zapisu (I/O throttling) w oknie
  próbki może ją oszukać; twarda gwarancja wymagałaby sygnału od nadawcy (temp+rename albo manifest), co
  przy dostarczaniu drag-drop jest poza zakresem. Potwierdzenie (#208) pokazuje realny rozmiar i każe
  badaczowi porównać z zamierzonym. Obejście doraźne `*.part` → rename nadal działa. Testy w
  `wlb-sluza-out-mover.bats` (m.in. rosnący plik ze starym `mtime`, kopia `cp -p` zakończona).

- **Pre-Review Inspector w etapie „Gotowe do code review” (`ci/pr_inspector.py`):** dodano automatyczną inspekcję
  diffu PR pod kątem rozmiaru (kategorie XS–XL), korelacji kodu wykonawczego z testami (regress-first), stref ryzyka
  architektury (firewall, AppArmor, uprawnienia, pipeline) oraz podejrzanych wzorców powłoki (chmod 777, curl | bash).
  Karta oceny i pytania pomocnicze dla recenzenta są publikowane w podsumowaniu joba `ready` (`ci/ready.sh`).
  Inspekcja jest fail-closed: błąd `git diff` kończy CLI kodem 2, a brak `GITHUB_BASE_REF` pomija kartę
  zamiast pokazywać fałszywe `XS/LOW`. Testy jednostkowe: `tests/unit/test_pr_inspector.py` oraz
  `tests/unit/ready.bats`.

- **#349: lane detekcji niestabilności (losowa kolejność)** — nowy, NIEBRAMKUJĄCY job `4c. Detekcja
  niestabilności`: `ci/flaky_detect.py` uruchamia testy jednostkowe wielokrotnie z różnymi ziarnami
  `pytest-randomly` (osobny `venv-flaky`, poza bramką etapu 4, by nie tasować bramki) i klasyfikuje
  każdy test jako `stable_pass` (PASS we wszystkich przebiegach), `flaky` (PASS+FAIL/ERROR przy pełnym
  zestawie przebiegów → zależność od kolejności, dominująca przyczyna flaky w Pythonie — Gruber ICST
  2021), `broken` (FAIL/ERROR we wszystkich przebiegach → realna porażka, NIE flaky — nie wolno
  kwarantannować), `skipped` (same SKIP), `inconclusive` (SKIP zmieszany z PASS/FAIL/ERROR) albo
  `incomplete` (brak testu w części przebiegów). SKIP nie jest dowodem PASS; `schema_version` payloadu
  podniesiono do 2. Wykonawca zabezpieczony
  kontraktem `RunResult` (fail-closed exit codes, czyszczenie starych raportów XML, timeout z zabijaniem
  grupy procesów, obsługa przestrzeni nazw XML, precyzyjne wskazywanie ziarna awarii w podsumowaniu
  i artefakty XML per-run). Report-only (nie zamienia porażki na sukces — żadnego retry-do-zielonego),
  opt-in (nocny build / `workflow_dispatch` / etykieta PR `flaky-detect`). Lock z hashami `ci/requirements-flaky.txt`;
  testy regresyjne w `tests/unit/test_flaky_detect.py` (36 testów).

- **CI: pin `libpkgconf=3.0.11` w `envs/python/environment.lock.yml`** — obraz (conda) zawiera bibliotekę
  `libpkgconf` obok narzędzia `pkgconf`, ale lock pinował tylko `pkgconf`. Bramka `lock_drift` etapu 5
  czerwieniła przez to KAŻDY PR budujący obraz („DRYF: libpkgconf 3.0.11 tylko w obrazie"). Dopięcie
  biblioteki usuwa dryf u źródła (0 dryfu, 423 pakiety).

- **#323 PR A: wiarygodne sondy egress etapu 5** — testowy helper `tests/lib/net_probe.py`
  klasyfikuje odpowiedź, odmowę, timeout, błąd środowiska i odmowę odczytu jądra; sekcja 6b
  wymaga korelacji z unikalnym wpisem `wlb-egress-deny` (cel/port), zamiast uznawać dowolny
  timeout lub `OSError` za blokadę. Dodane testy klasyfikacji `tests/unit/test_net_probe.py`;
  helper jest wstrzykiwany wyłącznie do skryptu akceptacji, nie do obrazu produkcyjnego.

- **#20 E1: czytnik wniosków eksportu po UUID** — `wlb-export-snapshot resolve <queue> <uuid>`
  oraz `resolve_request(queue, request_id)` wybierają dokładnie jeden pakiet v1 po `request_id`
  (nie po nazwie pliku). Zwracany `VerifiedBundle` trzyma przypięty `package_fd`; weryfikacja
  payloadu i ponowne odczyty używają wyłącznie fd-relative, bez reopen po ścieżce. `manifest_sha256`
  wiąże dokładne bajty manifestu; duplikaty kluczy JSON, legacy, duplikat UUID, symlink, nieznane
  pola i zły manifest są odrzucane. `resolve` domyślnie nie ujawnia ścieżki/nazwy pakietu;
  `--show-path` jest jawnym trybem administracyjnym. Testy: `tests/unit/test_wlb_export_resolve.py`.

- **#20 interim: operatorskie CLI `wlb-export`** — `list`/`show`/`verify`/`stage`/`staged-clear`
  ułatwiają ręczne wyciąganie wyników ze śluzy, dopóki pełny proces #20 nie jest wdrożony.
  `stage` kopiuje **zweryfikowany** payload do obszaru czytelnego dla konta SSH operatora (do
  ręcznego `scp`), tylko po `request_id` (nigdy dowolna ścieżka — przez `resolve`), i loguje
  zdarzenie do SIEM. Decyzje interim: retencja staged **ręczna** (`staged-clear`), admin=Kontroler,
  bez wymuszonego powodu. `list`/`show`/`verify` są read-only. Testy: `tests/unit/wlb-export.bats`.

- **Telemetria testów niestabilnych flaky per-test (#349, Phase 1):** dodano zbieranie ustrukturyzowanych
  raportów JUnit XML z testów jednostkowych (pytest i bats) w etapie 4 (`ci/unit.sh`), agregację per-test w formacie
  `build/ci-logs/flaky.json` (`ci/flaky_report.py collect`) z metadanymi commita, numerem próby (attempt) i podsumowaniem
  w GITHUB_STEP_SUMMARY oraz upload długoterminowych artefaktów w potoku CI (retencja 90 dni dla `flaky.json`, 14 dni dla raportów).

- **Property-based testing (#351):** dodano `hypothesis` do etapu 4 i testy własności w
  `tests/unit/test_verify_platform_images_properties.py` oraz `tests/unit/test_image_identity_properties.py`.
  Obejmują idempotencję walidacji, niezależność kolejności rekordów, wykrywanie zmiany payloadu/wersji/base,
  odrzucanie brakujących/nadmiarowych/pustych/symlinkowanych obrazów, fail-closed dla dowolnego JSON
  oraz parser/validator tożsamości OS. Profile Hypothesis w `tests/conftest.py`: CI 50 przykładów bez deadline,
  lokalnie 15 przykładów z deadline 5 s; kontrprzykłady są raportowane przez Hypothesis.

- **Normalizator raportów JUnit i testów niestabilnych (#349, PR A2):** dodano moduł `ci/flaky_report.py`
  parsujący i normalizujący raporty JUnit XML z etapu 4 (pytest) oraz etapu 5 (akceptacja VM). Moduł
  działa w trybie fail-closed, obsługuje wielokrotne znaczniki `<failure>` w pojedynczym `<testcase>`
  (subtesty pytest), rozróżnia `<error>` i `<skipped>`, mapuje stabilne `test_id` oraz zapisuje
  znormalizowany JSON do `build/ci-logs/flaky-raw.json`.

- **Kontrakty mutacyjne (#340)** — etap 4b osobno sprawdza przykłady wdrożenia oraz HTTP/HTTPS firstboot.
  Kolejny etap rozszerza macierz o AppArmor (early-exit, `WLB_SWITCHED`, fail-secure, wywołanie `aa-enforce`)
  i integralność snapshotu eksportu (payload, algorytm digestu, wersja manifestu).

- **Testy cyklu życia sesji badacza i osieroconych sesji (#97):** wdrożono testy jednostkowe
  w `tests/unit/test_wlb_session_hook.py` dla domykania osieroconych sesji (`interrupted`)
  przy restarcie huba (rejestracja w `wlb-usage-record` z zachowaniem starego UUID, pusty `stop_wall`,
  start nowej sesji z nowym UUID i odporność na uszkodzone pliki JSON). W `ansible/roles/tljh/templates/80-wlb-session.py.j2`
  znormalizowano nazwę jednostki (`.service`) oraz dodano obsługę `tljh.user.ensure_user` przy pierwszym spawnie
  badacza, zapewniając poprawne utworzenie scratcha i emisję UID w `wlb-session-log`. W `tests/lib/remote-common.sh`
  dodano funkcję `hub_stop` zamykającą serwer badacza przez API JupyterHub ze sprzątaniem tymczasowego tokenu API.
  Rozszerzono test akceptacyjny `tests/acceptance.d/50-hooki-sesji.sh` o pełny cykl życia E2E z realnym Hubem
  (start serwera, uprawnienia scratch 0700 na tmpfs, emisja `session_start`, asercja pliku-markera, stop przez API huba,
  weryfikacja usunięcia scratcha, markera i stanu, skorelowany `session_stop` z czasem trwania, ponowny spawn
  z nowym identyfikatorem sesji oraz zabezpieczenie sesji badacza przez trap/finally).

- **Procedura DR i odtwarzanie bazy huba (`wlb-hub-db-restore`, #306, #288):** aktualizacja runbooków
  `docs/runbooks/RB-07-odtworzenie-po-awarii.md` (RB-07b) oraz `docs/runbook-kopia-bazy-huba.md`:
  wywołanie skryptu `/usr/local/sbin/wlb-hub-db-restore` jako jednego źródła prawdy procedury DR
  (opcje CLI `--from`, `--no-start`, zmienne środowiskowe, kody wyjścia 0–6); ujednolicenie procedury
  awaryjnej/fallbacku na wyszukiwanie kopii przez `find` (odporne na format i spacje), sprawdzanie niepustości
  kopii (`test -s`) przed `integrity_check`, zabezpieczenie dowodowe (`mv` bazy i dzienników `-wal`, `-shm`,
  `-journal` do katalogu dowodowego) przed jakąkolwiek podmianą, zatrzymanie timera `wlb-hub-db-backup.timer`
  oraz procedura rollbacku w razie niepowodzenia. Dodano ostrzeżenie operacyjne dotyczące okna RPO (do 1h)
  i konieczności uzgodnienia przywróconych/usuniętych kont z autorytatywnym rejestrem źródłowym. Zarejestrowano
  skrypty `wlb-hub-db-backup` i `wlb-hub-db-restore` w `SHELL_SCRIPTS` (`ci/common.sh`) oraz zdeduplikowano wpisy
  #288 w mapie testów (`99-dr-odtworzenie-bazy.sh`). Testy: `tests/unit/wlb-hub-db-restore.bats` (7 przypadków,
  w tym kontrola negatywna — brak powrotu huba daje exit 6 i rollback), `tests/fixtures/sqlite_hot_journal.py`
  + `tests/unit/test_sqlite_hot_journal.py` (prawdziwy gorący `-journal`) oraz 4 mutacje w
  `ci/mutations/bash-mutations.tsv`.

- **Dryf locka: `pkgconf` w obrazie, brak w zamrożeniu (odblokowanie etapu 5):** obraz (conda)
  zawiera `pkgconf 3.0.11` jako zależność, której nie było w `envs/python/environment.lock.yml` —
  `ci/lock_drift.py` słusznie zgłaszał `DRYF: pkgconf tylko w obrazie` i blokował etap 5 na **wszystkich**
  PR-ach. Dopisano `pkgconf=3.0.11` do sekcji conda locka (lock = obraz). Klasa jak soupsieve (#311).
- **Dryf locka: `libpkgconf` — biblioteka obok `pkgconf` (#360, etap 5):** conda dostarcza
  `libpkgconf 3.0.11` jako osobną zależność od `pkgconf 3.0.11`; lock miał tylko pakiet CLI, więc
  `ci/lock_drift.py` zgłaszał `DRYF: libpkgconf 3.0.11 tylko w obrazie (conda)` i blokował etap 5.
  Dopisano `libpkgconf=3.0.11` do sekcji conda (między `libpciaccess` a `libpng`). Ta sama zasada:
  lock = obraz; weryfikacja na locku z artefaktu daje 0 przy 423 pakietach.
- **Logowanie przez Microsoft Entra ID (`AUTH_MODE=entra`, #18):** `WlbEntraAuthenticator`
  (podklasa `AzureAdOAuthenticator`, oauthenticator 17 z TLJH 2.0) loguje na konto wskazane
  w rejestrze przypisań `(tid, oid) -> konto` (`/etc/wlb/entra-accounts`, root 0600, tylko
  identyfikatory) i wymaga roli aplikacji Laboratorium (`ENTRA_REQUIRED_ROLE`). Claim osobowy
  (UPN, e-mail) nie staje się loginem. Zakresy `openid profile` (`oid` wymaga `profile`), ale imię i UPN są odrzucane po odczycie. Sprawdzane są tenant,
  issuer, audience i ważność id_token. `allow_all` nie da się włączyć. Pierwsze logowanie trwale wiąże konto z osobą,
  a przekazanie konta innej osobie jest zablokowane do czasu procedury z odwołaniem poświadczeń (#102 D3).
  Usunięcie wiersza z rejestru blokuje nowe logowania i żądania podlegające odświeżeniu, ale nie zamyka trwających
  połączeń (pełne odcięcie: zatrzymanie serwera). Konta, dane i hasła Native się nie zmieniają. Migracja to procedura
  w oknie serwisowym (zatrzymanie serwerów, rejestr, `AUTH_MODE=entra`), powrót to `AUTH_MODE=native` po resecie
  haseł kont z odebranym dostępem (runbook `RB-entra`). Testy są modułowe (podstawiona odpowiedź tokenu);
  odbiór z tenantem testowym opisuje IMG-011.
  `wlb-firstboot` waliduje całość przed zmianą na VM. Wzór: `cloud-init/examples/lab-user-data-entra.yaml`.
- **Odwołanie poświadczeń przy zmianie sposobu logowania (`wlb-hub-revoke`, #18):** przy każdej zmianie
  `AUTH_MODE` (stan w `/workspace/.wlb-hub/auth-mode`), także przy powrocie do haseł, `wlb-firstboot` przed otwarciem
  huba zatrzymuje hub i serwery kont, zmienia `cookie_id` kont i usuwa ich tokeny API/OAuth oraz kody OAuth. Ciasteczka
  i tokeny z logowania hasłem nie przechodzą więc po migracji na Entra, także po pierwszym logowaniu tej samej osoby
  przez Entra. Plik powiązań kont z osobami zakłada firstboot; jego brak w trakcie pracy wstrzymuje logowanie,
  a odtworzenie bez niego wymaga świadomej reinicjalizacji (`WLB_ENTRA_REINIT=1`, z odwołaniem wszystkich poświadczeń).
  Zdarzenia logowania Entra mają kody przyczyn i pseudonimy (oid albo skrót loginu), bez loginów.
- **`AUTH_MODE=oidc` naprawiony (P0 z audytu #18):** bez `OIDC_ALLOWED_GROUPS` firstboot kończy
  się błędem przed zmianą, zamiast generować `allow_all = True` (dostęp dla każdego użytkownika IdP).
  Konfiguracja z grupami uruchamia się na oauthenticator 17: wcześniej hub nie startował
  (`claim_groups_key requires manage_groups`). Teraz generowane jest `manage_groups` + `auth_state_groups_key`.

- **Target in-session dla testów E2E pulpitu (#277-A):** deterministyczny in-session
  target weryfikacji wejścia myszy i klawiatury w sesji noVNC. Katalog markerów
  `/run/wlb/e2e` (tmpfs 0777, root) z deskryptorem `/run/wlb/e2e/target.json`
  (schema `wlb.e2e-target/v1`, trwały `session_id`, `screen.w/h`, współrzędne przycisku
  `button.x/y/w/h` w pikselach ekranu oraz tytuł okna `keyboard.title`).
  Target myszy `/opt/wlb/e2e/mouse-target.sh` uruchamia `zenity --question`,
  pozycjonuje okno deterministycznie przez `wmctrl`, oblicza współrzędne przycisku OK
  i zapisuje `rc=0` do `/run/wlb/e2e/mouse.txt`. Target klawiatury
  `/opt/wlb/e2e/keyboard-target.sh` w `xfce4-terminal` z fokusem X zapisuje odebrany
  nonce do `/run/wlb/e2e/keyboard.txt`. Skrypt `/opt/wlb/e2e/target-runner.sh`
  zapewnia autostart w sesji XFCE (`/etc/xdg/autostart/wlb-e2e-target.desktop`)
  oraz kafelek w menu (`/usr/share/applications/wlb-e2e-mouse.desktop`). Target instalowany
  WYŁĄCZNIE dla buildów testowych/E2E pod flagą roli `wlb_enable_e2e_target: true`
  (domyślnie wyłączony, nieobecny w obrazie produkcyjnym badacza).

- **Bramka wydania E2E (#277-S3):** produkcja jawnie wymusza `wlb_enable_e2e_target=false`
  przez profil Packera `wlb_build_profile=production` (domyślny); profil `test` ustawia tylko
  CI dla flavorów E2E. `ci/release.sh` odrzuca wydanie, gdy qcow2 zawiera którąkolwiek
  z czterech ścieżek fixture (`/opt/wlb/e2e/`, wpis autostartu, kafelek myszy, tmpfiles) —
  kod wyjścia 3, brak możliwości sprawdzenia = kod 2 (fail-closed). Release CI robi przed
  buildem smoke-test bramki na małym qcow2.

- **Target in-session dla testów E2E pulpitu (#277-A):** deterministyczny in-session
  target weryfikacji wejścia myszy i klawiatury w sesji noVNC. Katalog markerów
  `/run/wlb/e2e` (tmpfs 0777, root) z deskryptorem `/run/wlb/e2e/target.json`
  (schema `wlb.e2e-target/v1`, trwały `session_id`, `screen.w/h`, współrzędne przycisku
  `button.x/y/w/h` w pikselach ekranu oraz tytuł okna `keyboard.title`).
  Target myszy `/opt/wlb/e2e/mouse-target.sh` uruchamia `zenity --question`,
  pozycjonuje okno deterministycznie przez `wmctrl`, oblicza współrzędne przycisku OK
  i zapisuje `rc=0` do `/run/wlb/e2e/mouse.txt`. Target klawiatury
  `/opt/wlb/e2e/keyboard-target.sh` w `xfce4-terminal` z fokusem X zapisuje odebrany
  nonce do `/run/wlb/e2e/keyboard.txt`. Skrypt `/opt/wlb/e2e/target-runner.sh`
  zapewnia autostart w sesji XFCE (`/etc/xdg/autostart/wlb-e2e-target.desktop`)
  oraz kafelek w menu (`/usr/share/applications/wlb-e2e-mouse.desktop`). Target instalowany
  WYŁĄCZNIE dla buildów testowych/E2E pod flagą roli `wlb_enable_e2e_target: true`
  (domyślnie wyłączony, nieobecny w obrazie produkcyjnym badacza).

- **Koniec losowych czerwonych bramki SIEM w etapie 5:** forwarding VM→testowy SIEM (rsyslog/TLS)
  jest asynchroniczny — zdarzenie śluzy `sluza_out.export_request` potrafiło dotrzeć sekundy po tym,
  jak akceptacja w VM już przeszła, a `siem_delivery`/`siem_wazuh` sprawdzały log jednorazowo (wyścig;
  pod obciążeniem/OOM bramka czerwieniła się losowo, mimo że dekoder/reguła w etapie 3.5 były OK).
  Dodano polling na dotarcie realnego + podrobionego wpisu (≥2 wystąpienia) z deadline'em
  (`WLB_SIEM_WAIT`, domyślnie 60 s) przed weryfikacją — `verify-log`/Wazuh pozostają jedynym wyrokiem,
  to tylko cierpliwość, bez zmiany semantyki bramki.

- **Koniec konfliktów mapy testów przy równoległych PR-ach:** `.gitattributes` oznacza
  `docs/mapa-testy-zgloszenia.md merge=union` — ten generowany plik (`ci/mapa-testy.py`) dotykany
  przez wiele PR-ów scala się zachowując wiersze z obu stron, zamiast konfliktować N-stronnie.
  Docelowo regeneracja w CI znormalizuje kolejność.
- **Wyniki SAST/IaC w GitHub Code scanning (#257):** raporty SARIF `semgrep` i `checkov` z etapu 3
  trafiają do zakładki Security (kategorie `semgrep`/`checkov`), z adnotacjami w PR, także gdy etap 3
  jest czerwony od znalezisk. `ci/security.sh` zapisuje kod wyjścia każdego skanera i usuwa stary
  raport przed skanem; `ci/sarif_report.py` klasyfikuje wynik (`clean`/`findings`/`error`/`not_run`),
  waliduje SARIF (także notyfikacje `level: error` = analiza niekompletna), eksportuje go z jawnej allowlisty
  pól (sekret z `p/secrets` nie trafia do GitHuba ani do treści wyniku) i zapisuje manifest z wersją skanera
  i skrótem reguł. Surowe SARIF nie trafiają do artefaktów, a log semgrepa/bandita nie zawiera kodu.
  Job 3r potwierdza w API terminalny status przetworzenia (`complete`) każdego `sarif-id` i skrót każdego
  raportu z manifestem. Nowe sprawdzenie etapu 3 „Kontrakt SARIF” uruchamia przypięte semgrep/checkov na
  fixture `tests/fixtures/sarif-contract/` (celowe znaleziska i canary) i sprawdza cały łańcuch eksportu. Publikuje osobny job „3r” — jedyny z `security-events: write`,
  bez wykonywania kodu z repo. Polityka: raport, nie druga bramka; brak publikacji blokuje „Gotowe do
  code review” jako błąd infrastruktury. Runbook: `docs/ci-runbook.md#code-scanning`.

- **Koniec konfliktów CHANGELOG przy równoległych PR-ach:** `.gitattributes` oznacza
  `CHANGELOG.md merge=union` — git scala sekcję „Niewydane" zachowując wpisy z obu stron
  zamiast zgłaszać konflikt. Automatyzuje dotychczasową ręczną regułę „zachowaj wszystkie wpisy",
  także na przycisku merge w GitHub. Przy wydaniu warto sprawdzić kolejność wpisów (union może je poprzeplatać).

- **Testy izolacji Ring3->Ring0 (#288, klasa 2):** rozszerzenie sekcji 6b w `tests/acceptance-remote.sh`
  o aktywne próby naruszenia granic uprawnień jądra z przestrzeni badacza:
  kontrola file-capabilities rozszerzona o `cap_sys_module`, nowa asercja weryfikująca zbiór capabilities
  procesu badacza (`CapEff=0` i `CapAmb=0` w `/proc/self/status`), oraz odmowa odczytu urządzeń pamięci
  i portów jądra (`/dev/mem`, `/proc/kcore`, `/dev/kmem`, `/dev/port`) kończąca się błędem uprawnień
  (`EACCES`/`EPERM`). Brak opcjonalnego urządzenia na obrazie jest zgłaszany jako `SKIP` (fail-secure).

- **E2E UI JupyterLaba w przeglądarce (#288, klasa 5):** nowy `tests/jupyterlab-e2e.py` na tym samym
  stacku Playwrighta co E2E pulpitu (`.tools/venv-e2e`, `ci/install-tools.sh e2e`) dowodzi tego, czego
  nie widać w grepie configu: badacz `u01` loguje się przez formularz Huba i dostaje działający
  JupyterLab. Scenariusze: kafelki Launchera (Python/R/Julia/Help, a Desktop/RStudio zależnie od
  flavora — baza bez GUI to regresja lekkości #105), kernele Python i R liczą `1+1` z UI (Julia, gdy
  kafelek jest), file browser tworzy/edytuje/zapisuje plik (weryfikacja po ponownym otwarciu),
  Download i eksport notebooka są zablokowane w DOM (#284), a `/hub/admin` zwraca 403 i nie ma do
  niego linku. Krok canvasu/wejścia pulpitu zostaje w `tests/desktop-e2e-novnc.py` (#206/#277) — ten
  test tylko pilnuje kafelka. Wpięty w etap 5 obok E2E pulpitu, za bramką `WLB_JLAB_GATING=1`
  (lub `WLB_E2E_GATING=1`); flavor z nazwy logu akceptacji.
- **Sprzatanie scratcha sesji w post_stop_hook (#318):** `pre_spawn` tworzy dedykowany scratch
  per-unit na tmpfs (`/run/wlb/scratch/<unit>`, właściciel = UID badacza) i wstawia go do środowiska
  sesji jako `TMPDIR`; `post_stop` usuwa go w całości. Artefakty X/VNC są reapowane **UID-scoped**
  (właściciel = UID 10000–59999): gniazda/locki X w `/tmp`, pliki TigerVNC `<host>:<d>.pid/.log`
  w `~/.vnc` skorelowane z reapowanym DISPLAY oraz wpis `xauth` dla tych DISPLAY; cały `.Xauthority`
  nie jest usuwany. **Znana granica:** hook nie zna realnie zwalnianego DISPLAY (spawner go nie
  niesie w `post_stop`), więc przy współbieżnych sesjach tego samego UID reapuje artefakty wszystkich
  sesji tego UID. **Deny-lista:** `/workspace` i wszystko pod nim (zwłaszcza `.wlb-export-queue` —
  kolejka eksportu #20) nigdy nie jest czyszczone rekurencyjnie; jedyny, wąski wyjątek to pliki
  TigerVNC w `~/.vnc` skorelowane z DISPLAY — blanket `*.pid`/`*.log` nie jest usuwany (dane badacza
  zostają). Sprzatanie jest fail-secure (awaria = warning, nie blokuje stopu), idempotentne
  i name-agnostic. Testy: jednostkowe w `tests/unit/test_wlb_session_hook.py` (scratch/TMPDIR,
  deny-lista, reaping tylko skorelowanych plików, fail-secure, zakres UID) oraz akceptacyjne w
  `tests/acceptance.d/50-hooki-sesji.sh` (scratch znika, plik-świadek w `/workspace`, w kolejce
  i `~/.vnc/keepme.log` zostaje, ścieżka spoza allowlisty nietknięta).

- **Test dryfu wersji bez fałszywych alarmów (#277/#304):** `ci/lock_drift.py` porównuje wersje
  semantycznie (PEP 440), a nie znakowo. Lock (pip) zapisuje `soupsieve==4.0.0`, a `conda env export`
  w obrazie podaje `4.0` — to to samo wydanie, więc pin jest spełniony i pip nic nie doinstalowuje.
  Wcześniej taki zapis czerwienił etap 5 jako `DRYF` (po bumpie bezpieczeństwa soupsieve), mimo że
  obraz był zgodny z lockiem. Wersje nieparsowalne nadal porównujemy znakowo, a realna różnica
  (np. `4.0.1` vs `4.0.0`) pozostaje błędem.
- **E2E pulpitu bez fałszywych bramek (#277, część B):** `tests/desktop-e2e-novnc.py` nie rozstrzyga
  już o wejściu po diffie pikseli ani liczniku `WebSocket.send` — jedno i drugie jest **wyłącznie
  diagnostyką** w `result.json` (progu diffu nie kalibrujemy). Bramką jest *skutek* wejścia odczytany
  out-of-band z VM: klawiatura wpisuje świeży nonce i root porównuje go z `/run/wlb/e2e/keyboard.txt`,
  mysz klika konkretny przycisk targetu (geometria z `/run/wlb/e2e/target.json`, odświeżona tuż przed
  akcją) i root czyta `/run/wlb/e2e/mouse.txt` (`rc=0`). Katalog markerów czyści się przed każdą akcją.
  Scenariusze launcher/render/pointer/keyboard/resize/reconnect są rozstrzygane niezależnie (mysz OK
  nie zalicza klawiatury), a Launcher→Desktop to wymagany scenariusz bez fallbacku `goto /desktop/`.
  Viewport jest dopasowywany do `target.screen` z kalibracją wysokości paska noVNC (bez zgadywania
  stałej), a resize zmienia go tylko na czas scenariusza i przywraca przed akcją myszy — przy
  `rfb.resizeSession=true` framebuffer X idzie za oknem, więc target publikowany przy starcie
  opisywałby nieaktualną geometrię.
  Wynik v3 (`status: pass|fail|error`, pole `gating`) powstaje na każdej ścieżce, także po deadline;
  test czyta markery jako root (lokalnie `sudo -n` albo `WLB_E2E_SSH`) i wymaga realnego zaufania do
  `WLB_E2E_CA` (tymczasowy NSS DB + `certutil`) — niezaufany certyfikat to ERROR, nie
  `--ignore-certificate-errors`. Etap 5 przekazuje SSH/CA oraz `WLB_E2E_DESKTOP=absent|required`:
  baza jest bezpulpitująca, a flavory (memory, radiologia, histologia) wołają akceptację z `required`.
- **Bramka regresji utwardzenia Lynis (#288):** etap 5 nadal domyślnie tylko raportuje
  (`hardening_index`, ostrzeżenia, sugestie), ale `WLB_LYNIS_GATING=1` promuje wynik do bramki:
  spadek `hardening_index` poniżej `WLB_LYNIS_BASELINE` (domyślnie 72) albo dowolne `warning[]`
  czerwieni etap. Brak raportu przy włączonej bramce = fail-closed. Nie wymagamy absolutnego 100 —
  pilnujemy regresji względem bieżącego baseline. Parser i bramka mają testy offline na fixture
  `tests/fixtures/lynis-report.dat`.
- **Standard biurowy pulpitu — LibreOffice Writer (#269):** edytor tekstu (`.odt`/`.docx`) w roli
  `desktop`, czyli na **każdym** flavorze z pulpitem (memory, histologia, radiologia) — decyzja PO:
  Opcja A, bez wyjątku. Instalowane `libreoffice-writer` + `libreoffice-gtk3` (natywny VCL pod XFCE);
  bez Impress/Base i bez metapakietu `libreoffice`. Pakiet jest przed końcowym sweepem AppArmor,
  więc profil `soffice` z `libreoffice-common` trafia od razu w enforce (CIS 1.6.3). Kafelek stockowy
  `libreoffice-writer.desktop`. Akceptacja `41-biuro.sh`: binarka + kafelek + GTK3 + smoke
  `.txt`→`.odt`→`.docx` (silnik dokumentów, nie tylko `--version`). Koszt: radiologia zyskuje biuro
  (~+240 MB warstwy) — świadomie zaakceptowane.

- **Standard biurowy pulpitu — czytnik PDF (evince) (#270):** przeglądarka dokumentów PDF
  przeniesiona z `neuro_apps` (#200) do ogólnej roli `desktop`, dzięki czemu czytnik PDF jest
  dostępny na **każdym** flavorze z pulpitem (memory, histologia, radiologia) bez podwójnej
  instalacji (deduplikacja). Instalowany pakiet `evince` przed końcowym sweepem AppArmor (CIS 1.6.3).
  Kafelek stockowy `/usr/share/applications/org.gnome.Evince.desktop`. Akceptacja w `41-biuro.sh`:
  weryfikacja binarki, kafelka w menu XFCE oraz headless smoke renderowania PDF bez środowiska
  graficznego (`evince-thumbnailer`).

- **Standard biurowy pulpitu — edytor tekstu Mousepad (#272):** lekki graficzny edytor tekstu
  i kodu (GTK3, podświetlanie składni, numeracja linii) w roli `desktop` na **każdym** flavorze
  z pulpitem (memory, histologia, radiologia) jako linuksowy odpowiednik Notepad++ dla badacza.
  Instalowany pakiet `mousepad` przed końcowym sweepem AppArmor (CIS 1.6.3). Kafelek stockowy
  `/usr/share/applications/org.xfce.mousepad.desktop`. Akceptacja w `41-biuro.sh`.

- **Macierz flavorów i integracja CI (#288):**
  - Uruchomiono nocny harmonogram w `.github/workflows/ci.yml` ostrożnie raz w tygodniu (`0 3 * * 2`, wtorki 03:00 UTC) zsynchronizowany co do znaku z `NIGHTLY_CRON` w `ci/changes.sh`.
  - Etap 5 rozdzielony na jednokrotną budowę bazy `build-base` (`ci/integration.sh build-base` z zapisem `output/` do cache `actions/cache/save`) oraz macierz `integration` (`strategy.matrix` po `flavor: [general, memory, histologia, radiologia]`, `fail-fast: false`, `max-parallel: 2`) odtwarzającą bazę z cache (`actions/cache/restore`).
  - Dodano wariant akceptacji cloud-init dla instalacji pakietów z lokalnego mirrora (`RESEARCHER_PACKAGE_INSTALL=mirror`, `tests/cloud-init/user-data-mirror.yaml`) z asercjami proxy sink.
  - Dodano obsługę i testy fail-secure firstboota dla `AUTH_MODE=oidc` z automatycznym pobieraniem konfiguracji z `/.well-known/openid-configuration` (`OIDC_DISCOVERY_URL`), zachowując blokadę runtime (#18, brak produkcyjnego IdP) w testach akceptacyjnych.
- **Statyczna bramka kafelek → Exec (#314 część A):** nowy fragment akceptacji
  `tests/acceptance.d/43-kafelki-exec.sh` sprawdza **każdy** `/usr/share/applications/wlb-*.desktop`:
  parsuje `Exec=`, odcina field-codes (`%f %F %u %U %i %c %k`), bierze pierwszy token i wymaga
  ścieżki absolutnej albo rozwiązania na **PATH sesji XFCE/jrdp** — nie roota (root ma
  `/usr/local/bin`, sesja go nie ma, #199/#202; `command -v` roota dawał fałszywy zielony).
  Cel musi istnieć i być wykonywalny, a wrapper WLB (`/usr/local/bin`, `/opt/wlb`) musi wskazywać
  istniejący cel (m.in. `fsleyes`/`fsl` przez `FSLDIR`). Do tego **obowiązkowy test negatywny**:
  kopia kafelka ze złym `Exec` musi dać FAIL. Headless i deterministyczna → bramkuje etap 5 (`ko`).
  Parser w `tests/lib/kafelki-exec.sh`, testy jednostkowe `tests/unit/kafelki-exec.bats` (15).

- **Idempotencja Ansible w etapie 5 (#288, klasa 3):** po pierwszym provisioningu VM drugi przebieg
  `ansible/site.yml` jest uruchamiany na tej samej maszynie, a PLAY RECAP musi dać **changed=0**
  (bramka `ci/idempotency.py`, testy `tests/unit/test_idempotency.py`). Żeby bramka była realna,
  przejrzano taski raportujące zmianę przy każdym przebiegu: cache apt wydzielony do osobnego
  tasku z `changed_when: false` (9 miejsc — bezsporny no-op cache'a), a taski, które **realnie
  pracują**, raportują changed przez **sondę różnicy** (hash pliku przed/po), nie przez maskowanie:
  Julia (`Manifest.toml.generated`), pakiety R (`renv.lock.generated`), `R CMD javareconf`
  (`/etc/R/Renviron.site`), `flatpak override` (plik overrides/<app>), `pip` („Successfully
  installed”), `conda env update` („All requested packages already installed”). Eksport locka
  condy zapisuje plik tylko przy `cmp` różnicy, a `fetch`/log diagnostyczny condy to kopie
  artefaktów, nie stan VM. Strefa czasowa używa modułu `timezone`. Blok wersjonowanego prefiksu
  Pythona (#193) jest pomijany, gdy prefiks jest już dowiązaniem — inaczej drugi przebieg
  przełączałby hub.
  **Koszt obserwowalności (znana granica):** sonda widzi tylko zmiany plików, które hashuje —
  np. samo precompile Julii bez zmiany Manifestu albo zmiana cache'ów w `JULIA_DEPOT_PATH` nie
  zostanie zaraportowana jako `changed`; bramka pilnuje no-opu playbooka, nie pełnego stanu
  wewnętrznego narzędzi.

- **E2E wejścia pulpitu w przeglądarce (#277):** krok interakcji `tests/desktop-e2e-novnc.py` przestał
  być best-effort i **deterministycznie potwierdza reakcję** pulpitu. Przyczyną fałszywego
  `before == after` była próbka: czytała tylko lewy-górny róg 200×200, a prawy klik trafiał w ~(640,400)
  — menu xfdesktop powstawało poza próbką, a zrzut robiono już po `Escape`. Teraz porównujemy **pełny
  bufor** canvasu (próg na piksel + minimalna liczba zmienionych pikseli), klikamy przez
  `locator.click(position=…)` (bez ręcznego offsetu paska noVNC) i fotografujemy menu, zanim `Escape`
  je zamknie. Dodatkowo opakowany `WebSocket.send` liczy komunikaty RFB (`PointerEvent`/`KeyEvent`),
  więc wynik rozróżnia „zdarzenie nie dotarło do noVNC” od „noVNC wysłał, pulpit nie zareagował”.
  Krok jest domyślnie wymagany (`WLB_E2E_INTERACTION=required`; `optional`/`off` = tryb raportowy),
  a etap 5 nadal nie bramkuje całości bez `WLB_E2E_GATING=1`. `result.json` ma teraz `status: pass|fail`
  (schemat v2) i sekcję `interaction` z różnicą pikseli, bounding boxem i licznikami RFB.
- **Testy mutacyjne w CI:** nowy blokujący etap **4b** (`ci/mutation.sh`) sprawdza, czy testy
  naprawdę wykrywają błędy, a nie tylko „przechodzą”. Python: `mutmut` mutuje
  `ci/verify_platform_images.py` i uruchamia jego testy; próg `PYTHON_MUTATION_MIN` (domyślnie 85%)
  liczy się z mutantów pokrytych testami („no tests” nie wchodzi do mianownika; globalny próg
  pokrycia etapu 4 nie pilnuje pojedynczego pliku — to znana luka do domknięcia testami `main()`),
  a timeout mutanta jest błędem. Przeżyty mutant spoza allowlisty (`ci/mutations/python-allowlist.txt`
  — tylko mutanty równoważne, z uzasadnieniem) czerwieni pipeline. Powłoka: własny harness
  `ci/mutation-bash.sh` z tabelą `ci/mutations/bash-mutations.tsv` — każda celowa mutacja skryptu
  obrazu (np. reguła huba fazy 2 usunięta, brak znacznika `firstboot.done`, odwrócony warunek
  sweepu AppArmor) MUSI zostać zabita przez wskazany test bats; baseline przed mutacją wymaga
  dokładnie jednego zielonego testu, więc zepsuty test nie udaje „killed”. `--check` pilnuje, że
  fragment do mutacji występuje w pliku dokładnie raz. Lokalnie: `make mutation`.
  Runbook: [docs/ci-runbook.md](docs/ci-runbook.md#mutation).

- **Anty-halucynacja pakietów apt (#294):** etap 3 sprawdza także pakiety OS z zadań Ansible
  (`apt:`/`ansible.builtin.apt`) wobec oficjalnego indeksu Ubuntu noble (noble/updates/security,
  wszystkie komponenty, nazwy wirtualne z `Provides`). Piny wersji są obcinane, nazwy z Jinja
  bez literalnej pętli są raportowane jako pominięte, a pakiety spoza archiwum (PPA/.deb) mają
  allowlistę z uzasadnieniem. Oracle to jednorazowy indeks `Packages.xz` zamiast ~80 zapytań
  do Launchpada na PR (Launchpad rate-limituje i pojedyncze strony timeoutują).
- **Architektura WLB (#226):** [diagramy cyklu życia, kontrakty i macierz odbioru](docs/architektura-wlb.md).
- **AppArmor w warstwie pulpitu (#65, CIS 1.6.3):** rola `desktop` wymusza enforce **po**
  wszystkich swoich pakietach — skrypt `wlb-apparmor-enforce` (`/usr/local/sbin`) przełącza
  profile pozostawione w complain (XFCE/TigerVNC/noVNC oraz aplikacje GUI dokładane w tej
  warstwie, np. planowany LibreOffice Writer z #269). Wcześniej sweep był tylko w
  `memory_apps`/`histo_apps`, więc flavor, który dostał profil w complain od pakietu warstwy
  pulpitu, nie schodził do licznika 0 wymaganego przez `20-apparmor.sh` (dotyczyło to m.in.
  radiologii, gdzie `libreoffice-common` wnosi profil `soffice` w complain). Testy: bats
  (7 przypadków — idempotencja, śmieci z `aa-status`, JSON bez nazw, `aa-enforce` bez efektu,
  profil bez pliku) oraz adaptacyjny `40-pulpit.sh` (realny przebieg skryptu + complain = 0).
  Na radiologii sweep jest no-opem: `base` enforce'uje wcześniej, a pakiety pulpitu nie
  wnoszą profili w complain — bez nowych pakietów.
- **Kontrakt wizualny pulpitu (#204):** wartości wyglądu XFCE (motyw/ikony/kursor/fonty/DPI/
  panel/tapeta/locale/klawiatura/geometria) z jednego źródła w `ansible/group_vars/all.yml`;
  wdrożenie jako systemowe domyślne xfconf (`/etc/xdg/xfce4/...`, bo konta badacza powstają
  `useradd -M`) + `/etc/skel` + plik `/etc/wlb/desktop-contract` dla testów. Akceptacja
  `42-pulpit-wartosci.sh` porównuje wartości efektywne (xfconf-query, xrdb/xfsettingsd,
  fc-match, xdpyinfo, setxkbmap, locale) i rozwiązywalność `Icon=` launcherów; testy
  negatywne dla zmienionej/brakującej wartości i martwej ikony. Kopiowanie ikony FSLeyes
  bez cichego fallbacku (brak pliku = błąd budowy). Kontrakt ma wersję
  (`desktop_contract_version`). Uwaga: `LANG=C.UTF-8` w `/etc/default/locale` jest zmianą
  systemową (formaty, sortowanie, komunikaty), nie tylko pulpitu.

- **Śluza wyjściowa (#208):** pozytywne potwierdzenie przyjęcia do kolejki — po udanym
  przyjęciu badacz znajdzie w `/sluza-potwierdzenia` (0750, jak `/sluza-odrzucone`) plik
  `*.potwierdzenie.*` z metadanymi: liczba plików, łączny rozmiar, `sha256-inventory` i
  identyfikator wniosku; treść (0640, właściciel UID) tylko dla właściciela. Potwierdzenie
  = przyjęcie do kolejki, NIE zgoda na eksport (#20); błąd zapisu potwierdzenia nigdy nie
  przerywa przyjęcia. Prywatność jak `/sluza-odrzucone`: nazwa pliku widoczna dla grupy przez
  listowanie katalogu, treść wyłącznie dla właściciela. Testy bats + akceptacja VM;
  [runbook](docs/runbooks/RB-eksport-kolejka.md).

- **Pulpit (#106/#135):** poprawna składnia konfiguracji TigerVNC na Ubuntu 24.04;
  test rzeczywistego uruchomienia i parametrów blokujących schowek w izolowanym kontenerze.

- **Lokalne metryki stanu (#22):** timer `wlb-health`, agregaty kolejki, spoolu SIEM,
  miejsca, auditd i chrony oraz kontrola kontraktu na odpowiedzi node_exportera.
  Brak zdalnego scrape i alertowania; [runbook](docs/runbooks/RB-wlb-health.md).

- **Ekspozycja metryk dla monitoringu (#22):** opcjonalny `MONITORING_CIDR` (jeden kanoniczny adres
  `/32`) w `lab.env` i narzędzie `wlb-monitoring apply|disable|status` do zmiany na działającej VM —
  bez `wlb-firstboot --force` i bez zamykania huba. Reguła portu 9100 w osobnym łańcuchu
  `monitoring_in` (atomowe `nft -f`, utrwalenie przez `include`), eksporter poza pętlą zależny od zapory
  (`PartOf` + guard w `ExecStartPre`), weryfikacja gniazda i automatyczne cofnięcie przy błędzie.
  Etap 5: próba sieciowa z dozwolonego i innego źródła oraz kontrola identyfikatorów badaczy w pełnej
  odpowiedzi eksportera; `metrics_check.py` zgłasza też nieznane metryki `wlb_*`. Wyłączony kolektor
  `systemd` eksportera (wypisywał jednostki `jupyter-<login>.service` badaczy). Model i odstępstwo
  od OPZ CH.8: [IMG-010](docs/adr/IMG-010-monitoring.md); procedura: [RB-monitoring](docs/runbooks/RB-monitoring.md).
  Nadal brak alertingu po stronie monitoringu i `/hub/metrics`.

- **SIEM / Wazuh (#17):** dekodery RFC 5424, reguły zdarzeń i audytu oraz testy
  na menedżerze Wazuh dla próbki i logu integracyjnego. Instrukcja i ograniczenia:
  [`observability/siem/wazuh/README.md`](observability/siem/wazuh/README.md).
  Retencja oraz wdrożenie i weryfikacja w środowisku docelowym pozostają do uzgodnienia.

## Stan obecny (2026-10-29)

**Czym jest obraz.** Niezmienne (immutable) qcow2 na bazie Ubuntu 24.04 z
[TLJH](https://tljh.jupyter.org/) / JupyterHub 5 (Python + R/HADES + Julia w jednej
sesji JupyterLab). Budowany warstwowo: Packer + QEMU/KVM, provisioning Ansible,
kompresja równoległa zstd. Dane badacza i baza huba żyją na osobnym dysku roboczym;
sam obraz jest wymienny (aktualizacja = podmiana obrazu, workspace zostaje).

**Flavory (warstwy na bazie `wlb-general`):**

| Flavor | Zawartość | Status |
|---|---|---|
| `wlb-general` | baza: hub, kernele, hardening, śluza, obserwowalność | **gotowy** — baza zielona (akceptacja 144/0) |
| `wlb-memory` | + pulpit w przeglądarce (XFCE/noVNC) + GUI pod analizę pamięciową | PoC pulpitu (#106) gotowy; aplikacje GUI w toku (#105) |
| `wlb-radiologia` | + pulpit + stos neuroobrazowania (FSL, FSLeyes, 3DSlicer) | **gotowy technicznie**; zostaje certyfikujący build + kafelki pulpitu (#135) |
| `wlb-histologia` | + pulpit + RStudio + Calc + jamovi (Flatpak) | **gotowy, CI-zielony** (etap 5: Calc/RStudio/jamovi + smoke sandboxa userns #108) |

**Bezpieczeństwo i zgodność (wdrożone):** hub bez sudo w sesji badacza
(SystemdSpawner, `NoNewPrivileges`), TLS huba wymuszony (#18/IMG-005), wymuszony
CIDR dostępu, AppArmor w trybie enforce (#65), sysctl/hardening CIS, izolacja i
limity cgroups demona śluzy wyjściowej (#149), kontrakt obserwowalności + przekaz
do SIEM, skan OVAL/USN CVE jądra (#3), model kont i zakres Administratora Klienta
rozstrzygnięte w ADR-ach (IMG-002, IMG-003).

**Pipeline CI (6 etapów):** 1 lint/sekrety · 2 build-check · 3 bezpieczeństwo (SAST/IaC/SCA/licencje)
· 3.5 kontrakt obserwowalności · 4 testy jednostkowe + pokrycie · 5 integracja na KVM
(build bazy + akceptacja MVP + migracja + dryf locków). Flavor radiologia ma własną
bramkę opt-in (#167).

**Jak zacząć:** budowa i pierwszy test — [`docs/pierwsze-uruchomienie.md`](docs/pierwsze-uruchomienie.md);
konta badaczy i administracja — [`docs/przewodnik-administratora.md`](docs/przewodnik-administratora.md).

---

## [Nieopublikowane]

Zmiany scalone do `main`, jeszcze bez tagu wydania.

### Pulpit i flavory
- **Flavor `wlb-memory`**: rola `memory_apps` na warstwie pulpitu — **LibreOffice Calc** (arkusz,
  warstwa arkuszowa zamiennika Prism), natywny render GTK3 pod XFCE; stockowy kafelek w menu.
  Pierwsza aplikacja GUI #105; kolejne (jamovi, LabPlot/SciDAVis, kafelek Leaf) dojdą do tej roli (#105).
  Etap 5 buduje i testuje `wlb-memory` opt-in (etykieta `build-memory` / zmiana plików flavora / nocny
  build; `WLB_BUILD_MEMORY`) — akceptacja potwierdza LibreOffice Calc i konwersję CSV→ODS na obrazie.
- **Flavor `wlb-radiologia`**: pulpit + FSL/FSLeyes/3DSlicer na warstwie na `wlb-general` (#135, #137).
  Naprawa budowy (błędna flaga instalatora FSL), dopasowanie `run-local` do dużego obrazu (#164),
  komplet bibliotek Qt xcb dla 3DSlicer + smoke faktycznego uruchomienia GUI (#4), bramka CI opt-in (#167).
  Narzędzia z pierwszego wdrożenia: **MRtrix3** (`dwidenoise`/mp-pca, pipeline dMRI) i **evince**
  (czytnik PDF na pulpicie) w roli `neuro_apps` (#200).
- **Flavor `wlb-histologia`**: drugi flavor z pulpitem — **LibreOffice Calc** (#107), **RStudio**
  (R-IDE w przeglądarce przez `jupyter-rsession-proxy`) i **jamovi** przez **Flatpak** na pulpicie (#108).
  jamovi instaluje się z Flathub w warstwie build (ma sieć) i działa lokalnie w runtime (egress zamknięty);
  sandbox jamovi dostaje dostęp do `/workspace`, kafelek XFCE ma absolutny `Exec` (#199). Etap 5 buduje i
  testuje flavor opt-in (`build-histologia` / zmiana plików / nocny build; `WLB_BUILD_HISTOLOGIA`) —
  akceptacja potwierdza Calc (CSV→ODS), RStudio oraz jamovi, w tym **gatingowy smoke startu sandboxa bwrap
  przez nieuprzywilejowane userns** na utwardzonym noble (#63/#65). Build: [RB-build-wlb-histologia.md](docs/runbooks/RB-build-wlb-histologia.md).
- **Rola `desktop` i PoC pulpitu w przeglądarce** (`wlb-memory`): remote-desktop-proxy, XFCE, TigerVNC/noVNC,
  kafelek „Pulpit", render-smoke (#106/#113, #138/#139).
- Kompresja obrazów równoległym zstd zamiast jednowątkowego zlib (#71/#165).

### Obraz bazowy i środowisko badacza
- `prometheus-node-exporter` udostępnia metryki lokalnie na `127.0.0.1:9100`; integracja z siecią monitoringu pozostaje osobnym etapem (#22).
- Jedno jądro w obrazie — purge starych `linux-*` (#9/#89).
- Kernel Julia (IJulia) w bazie + naprawy rejestru/hangów budowy (#111 i pochodne).
- Biblioteki DICOM/neuroobrazowania dla badaczy: pydicom (+gdcm), oro.dicom, nibabel, dcm2niix, snakemake (#128/#133).
- Jawny przełącznik instalacji pakietów przez badacza: `deny`/`mirror` (#23/IMG-004/#159).
- Hooki cyklu życia sesji badacza + korelacja sesji w SIEM (#97/#114).

### Bezpieczeństwo i zgodność
- Opcjonalny wydłużony limit sesji per-Laboratorium: `MAX_SESSION_HOURS` (1–48) w `lab.env` — `wlb-firstboot`
  spójnie ustawia `cull.max_age` oraz TTL ciasteczka/tokenu (`11-wlb-session.py`). Domyślnie 12 h; >12 h to
  świadome odstępstwo §9.5 (dłuższe okno re-auth). Nie czyni obliczenia odpornym na awarię — checkpoint
  dalej konieczny. Runbook podmiany na działającej VM: `docs/runbooks/RB-sesja-48h.md` (#78).
- Konta stanowiskowe `u01`…`uNN` i Administrator Klienta `a01` tworzone przez `wlb-firstboot`
  (`RESEARCHER_ACCOUNTS`), samodzielna rejestracja wyłączona (IMG-002 Faza 1, #102/#185).
  Loginy `u01`–`u99` zarezerwowane dla badaczy; hasło początkowe przez plik `.pending`, więc
  przerwany start nie zostawia konta z nieznanym hasłem. Rejestr przypisań osoba↔konto
  i przekazanie stanowiska pozostają otwarte (#102 Faza 2).
- Wymuszony CIDR dostępu + TLS huba, inkrement 1 (#18/IMG-005/#161).
- AppArmor: dokładny tryb profilu z `aa-status --json`, wymuszenie enforce (#65, #155/#156/#158/#163).
- Sysctl sieciowe + wyłączenie zrzutów pamięci (CIS 1.x/3.x, #63/#94).
- Izolacja i limity cgroups demona śluzy wyjściowej (#149/#153).
- Prywatne kopie i manifest eksportu v1 — podstawa śluzy (#20/#147); decyzje operacyjne w #162.
- Skan OVAL Canonical (USN) obrazu — widoczność CVE jądra niezależnie od osv-scanner (#3/#130).

### CI/CD i jakość
- Rozbicie testów akceptacyjnych na fragmenty `tests/acceptance.d/` — koniec konfliktów append (#127).
- Etap 5 buduje tylko bazę (`-only`), nie flavory równolegle (#144); allowlista na prawdziwym proxy — koniec SKIP (#16/#93).
- Bramka znaczników konfliktu gita + hak pre-commit (#123/#124); trigger Merge Queue (#121).
- Kontrakt zmiennych wdrożeniowych w etapie 3.5 (`ci/deployment_vars.py`): `/etc/wlb/lab.env`,
  `cloud-init/lab.env.example` i przykład `cloud-init/lab-user-data.example.yaml` muszą się zgadzać
  z tym, co czyta `wlb-firstboot` — obraz stawia się wiele razy, a rozjazd parametru był dotąd
  widoczny dopiero na VM. Przykład wdrożenia uzupełniony o `AUTH_MODE`, `LOCAL_TEST_MODE`
  i wzory limitów zasobów.
- Bieżące podbicia zależności i locków pod skan SCA (wiele PR-ów dependabot/ręcznych).

### Decyzje architektoniczne (ADR)
- Faza 1: ADR-y decyzji blokujących pierwsze lokalne Laboratorium (#145), w tym:
  IMG-001 (model VM i limity), IMG-002 (model kont badaczy — docelowo bezosobowe `uNN`),
  IMG-003 (ograniczony zakres Administratora Klienta), IMG-004 (instalacja pakietów),
  IMG-005 (dostęp TLS), IMG-006 (zamknięcie Laboratorium), IMG-007 (przepełnienie logów audytu).
- IMG-009 (integralność plików / AIDE): bez AIDE jako świadome odstępstwo od CIS L1 — dysk systemowy
  jednorazowy, integralność wydania przez SHA-256/SBOM (#12); 3 reguły CIS zapisane w
  `docs/hardening-exceptions.yml` (#68).

---

## Jak prowadzić ten plik

- Każdy PR zmieniający zachowanie obrazu, procedurę lub bezpieczeństwo dopisuje punkt do
  sekcji **[Nieopublikowane]** pod właściwym nagłówkiem, z numerem `#NN`.
- Przy wydaniu: zamień **[Nieopublikowane]** na `## [wersja] – RRRR-MM-DD`, załóż nowy pusty
  blok Nieopublikowane i zaktualizuj „Stan obecny".
- Kategorie: _Dodane_, _Zmienione_, _Naprawione_, _Bezpieczeństwo_, _Usunięte_ — albo
  podział tematyczny jak wyżej, gdy wydań jeszcze nie ma.
