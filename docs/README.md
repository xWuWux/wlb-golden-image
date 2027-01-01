# Indeks dokumentacji WLB

> Plik generowany automatycznie z `docs/**/*.md` przez `python3 ci/docs_index.py`.
> Nie edytuj ręcznie — zmień dokument źródłowy i uruchom generator. W CI
> `python3 ci/docs_index.py --check` wykrywa nieaktualny indeks.

## docs/

- [Code Review Notes](CODE_REVIEW_2026-09-28.md)
- [Architektura i cykl życia WLB](architektura-wlb.md)
- [Runbook CI: co robić, gdy pipeline nie przechodzi](ci-runbook.md)
- [CI/CD WLB ideowo: które elementy potoku odpowiadają jakim etapom](cicd-koncepcja-build-test-deploy.md)
- [Mapa: zgłoszenie → test](mapa-testy-zgloszenia.md)
- [Konfiguracja GitHub Merge Queue](merge-queue.md)
- [Kontrakty mutacyjne WLB](mutation-abstractions.md)
- [Kontrakt sondy HTTPS runnera (#419, #420)](net-preflight.md)
- [Kontrakt testów sieci i utwardzenia (#63, #16)](network-ci.md)
- [Ochrona domyślnej gałęzi (#259)](ochrona-galezi.md)
- [Pierwsze uruchomienie obrazu: przewodnik dla testera](pierwsze-uruchomienie.md)
- [Przewodnik administratora: konta badaczy i administracja obrazem](przewodnik-administratora.md)
- [Runbook: kopia i odtworzenie bazy huba (#8)](runbook-kopia-bazy-huba.md)
- [Śluza danych WLB — przewodnik dla badacza](sluza-badacz.md)
- [Śluza WLB: Podręcznik Kontrolera Eksportu (Output Checker)](sluza-kontroler.md)
- [Budżet zasobów śluzy (#149)](sluza-resources.md)
- [WLB — stan obecny projektu (dla kierownictwa / Product Ownera)](stan-projektu.md)
- [Pipeline testów WLB — jak działają testy golden image](testy-pipeline.md)
- [Wersjonowanie i wydania obrazu (#12a)](wersjonowanie-wydan.md)

## docs/adr/

- [IMG-NNN: \[zwięzły tytuł decyzji\]](adr/000-szablon.md)
- [IMG-001: Model przydziału VM i domyślne limity zasobów badacza](adr/IMG-001-model-vm-i-limity-zasobow.md)
- [IMG-002: Model kont badaczy — bezosobowe konta stanowiskowe (uNN)](adr/IMG-002-model-kont-badaczy.md)
- [IMG-003: Zakres uprawnień Administratora Klienta w hubie — rola ograniczona + wykrywanie](adr/IMG-003-zakres-admina-klienta.md)
- [IMG-004: Instalacja pakietów przez badacza — allowlista (kuratorowany mirror)](adr/IMG-004-instalacja-pakietow-badacz.md)
- [IMG-005: Dostęp i szyfrowanie na pierwszy lokalny pilotaż — Native auth + lokalny TLS + wymagany CIDR](adr/IMG-005-dostep-tls-pilotaz.md)
- [IMG-006: Zamknięcie Laboratorium — „trwałe usunięcie" (crypto-erase + ograniczony purge kopii)](adr/IMG-006-zamkniecie-laboratorium-usuwanie.md)
- [IMG-007: Polityka przy przepełnieniu kolejki logów / dysku audytu — ciągłość + głośny alert](adr/IMG-007-przepelnienie-logow-audytu.md)
- [IMG-008: Decyzje operacyjne eksportu/śluzy wyjściowej przed produkcją](adr/IMG-008-decyzje-operacyjne-eksportu.md)
- [IMG-009: Integralność plików systemowych (AIDE) na jednorazowym dysku — udokumentowane odstępstwo](adr/IMG-009-integralnosc-plikow-aide.md)
- [IMG-010: Monitoring metryk VM — model zbierania i ekspozycja eksportera](adr/IMG-010-monitoring.md)
- [IMG-011: Logowanie przez Microsoft Entra ID — mapowanie (tid, oid) na istniejące konta](adr/IMG-011-logowanie-entra-id.md)
- [IMG-012: TLJH 2.0.0 (JupyterHub 5) zamiast 1.x](adr/IMG-012-tljh-2.md)
- [IMG-013: Administratorzy huba bez uprawnień sudo](adr/IMG-013-admini-huba-bez-sudo.md)
- [IMG-014: Zakres UID badaczy ≥ 10000 (10000–59999)](adr/IMG-014-uid-badaczy-od-10000.md)
- [IMG-015: RStudio Server uruchamiany przez JupyterLab (`jupyter-rsession-proxy`)](adr/IMG-015-rstudio-przez-jupyterlab.md)
- [IMG-016: Baza danych JupyterHub na trwałym dysku roboczym `/workspace`](adr/IMG-016-baza-huba-na-dysku-roboczym.md)
- [IMG-017: Brak automatycznych aktualizacji systemu na żywej VM](adr/IMG-017-brak-automatycznych-aktualizacji.md)
- [IMG-018: Pominięcie pakietu źródłowego `linux` w `osv-scanner` (`ci/osv-scanner-image.toml`)](adr/IMG-018-osv-scanner-override-linux.md)
- [IMG-020: Platforma wirtualizacji dla Laboratoriów — OpenStack wykluczony, Proxmox VE jako stan faktyczny](adr/IMG-020-platforma-wirtualizacji.md)

## docs/architektura/

- [Architektura WLB — indeks](architektura/README.md)
- [Cykl wydania obrazu WLB — budowa, walidacja, pierwszy boot](architektura/cykl-wydania-obrazu.md)
- [Śluza wyjściowa (eksport danych) — architektura i przepływ](architektura/sluza-eksportu.md)

## docs/proposals/

- [Plan wdrożenia kontrolowanego wydania eksportu (#20)](proposals/20-plan-wydania-eksportu.md)
- [Plan realizacji #224 — wydanie całej platformy](proposals/224-plan-wydania-platformy.md)
- [#25a — retry nieudanych etapów na GitLab (design)](proposals/25a-retry-gitlab.md)
- [#25c — etap 6b (integracja na docelowym hypervisorze) + kryteria akceptacji 6a/6b](proposals/25c-etap-6b-integracja-i-kryteria.md)
- [Śluza WLB: pokrycie #20/#33, krytyka porównania TRE i kontrprzykłady](proposals/33-airlock-przeglad-i-kontrprzyklady.md)
- [Materiał wejściowy do przeglądu #33: porównanie TRE](proposals/33-zrodlo-porownania-tre.md)
- [Przegląd #398–#402 i kontynuacja PR #403](proposals/398-403-przeglad-weryfikacji.md)
- [CD na żywą VM Laboratorium — propozycja polityki L/D](proposals/CD-na-zywa-VM.md)
- [Odbiornik bajtów dla sond kanałów (#333)](proposals/kanaly-tier2-odbiornik.md)

## docs/runbooks/

- [RB-05: Aktualizacja obrazu VM Laboratorium i wycofanie (rollback)](runbooks/RB-05-aktualizacja-i-rollback.md)
- [RB-07: Odtworzenie Laboratorium po awarii (VM, dysk roboczy, baza huba, kolejka)](runbooks/RB-07-odtworzenie-po-awarii.md)
- [RB-08: Zamknięcie Laboratorium — trwałe usunięcie](runbooks/RB-08-zamkniecie-laboratorium.md)
- [RB-09: Obsługa incydentów (awarie operacyjne, bezpieczeństwo, dane)](runbooks/RB-09-incydenty.md)
- [RB: Budowa i weryfikacja flavora wlb-histologia](runbooks/RB-build-wlb-histologia.md)
- [RB: Budowa i weryfikacja flavora wlb-memory](runbooks/RB-build-wlb-memory.md)
- [RB: Budowa i weryfikacja flavora wlb-pediatria](runbooks/RB-build-wlb-pediatria.md)
- [RB: Budowa i weryfikacja flavora wlb-radiologia](runbooks/RB-build-wlb-radiologia.md)
- [RB-cutover-github: GitHub read-only + lustro GitLab→GitHub (checklista flipu)](runbooks/RB-cutover-github.md)
- [RB-cutover-gitlab: Plan cutoveru — GitLab jako źródło prawdy](runbooks/RB-cutover-gitlab.md)
- [RB-dual-run-status-aktywacja: włączenie mostka statusów GitLab → GitHub](runbooks/RB-dual-run-status-aktywacja.md)
- [RB-dual-run-status: mostek statusów GitLab → GitHub](runbooks/RB-dual-run-status.md)
- [Kolejka eksportu: prywatna kopia i manifest v1 (#20)](runbooks/RB-eksport-kolejka.md)
- [RB-entra: logowanie przez Microsoft Entra ID (`AUTH_MODE=entra`)](runbooks/RB-entra.md)
- [RB-etapy-ci: Etapy CI — co robią, co sprawdzają, czego wymagają (odtworzenie w innym środowisku)](runbooks/RB-etapy-ci.md)
- [RB-migracja-gitlab: Migracja repozytorium wlb-golden-image na GitLab GUMed](runbooks/RB-migracja-gitlab.md)
- [RB: metryki VM dla centralnego monitoringu (#22)](runbooks/RB-monitoring.md)
- [Wersjonowany prefiks Pythona — M0 (#193)](runbooks/RB-python-prefix-m0.md)
- [RB-runnery-testy: Runnery GitLab CI i parytet testów (etapy 1–5)](runbooks/RB-runnery-testy.md)
- [RB: wydłużenie limitu sesji do 48 h (#78, §9.5)](runbooks/RB-sesja-48h.md)
- [Śluza eksportu: TYMCZASOWA procedura ręcznego wydania (do czasu #20)](runbooks/RB-sluza-wydanie-tymczasowe.md)
- [Śluza eksportu: jak sprawdzić status i dać zwrot badaczowi](runbooks/RB-sluza-zwrot-badaczowi.md)
- [RB: Testy wizualne pulpitu (render-smoke)](runbooks/RB-testy-wizualne-pulpit.md)
- [Stan WLB: lokalne metryki i ograniczenia (#22)](runbooks/RB-wlb-health.md)
- [RB-wydanie-gitlab: Wydanie obrazu z tagu `vX.Y.Z` na GitLabie](runbooks/RB-wydanie-gitlab.md)
