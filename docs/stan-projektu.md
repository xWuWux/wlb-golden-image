# WLB — stan obecny projektu (dla kierownictwa / Product Ownera)

**Data:** 2026-12-21 · **Baza:** `origin/main` = `tanuki/main` = `90efc82` · **Autor/źródło:** audyt dokumentacji i stanu CI/CD.
**Odbiorcy:** kierownictwo IP_CMC, Product Owner, interesariusze IC20-804.

**Legenda wiarygodności:** `[Fakt]` — zweryfikowane w repozytorium lub API (źródło w nawiasie). `[Do potwierdzenia]` — brak dowodu w repozytorium; wymaga potwierdzenia operatora / PO / IOD. `[Niezweryfikowane]` — twierdzenie bez dowodu, nie traktować jako fakt.

> **Uwaga kluczowa:** dokumentacja repo opisuje etap **MVP lokalnego** (`CHANGELOG.md:9-10` — „Obraz nie ma jeszcze wydania produkcyjnego — `image_version` domyślnie `0.0.0-dev`”). Twierdzenia o pracy produkcyjnej i liczbie udostępnionych laboratoriów są **`[Do potwierdzenia]`** — nie znajdują potwierdzenia w kodzie i pochodzą spoza repozytorium (operacje IP_CMC).

---

## 1. Cel i zakres dokumentu
Jednostronicowy obraz „gdzie jesteśmy” dla decydentów: co działa, co jest w toku, co wymaga decyzji. Nie zastępuje dokumentacji technicznej (patrz §10) — agreguje jej stan i wyraźnie oddziela fakty z repo od rzeczy wymagających potwierdzenia operacyjnego.

## 2. Podsumowanie wykonawcze
- `[Fakt]` WLB to **golden image Zaufanego Środowiska Badawczego (TRE)** budowany Packer+Ansible+TLJH (`README.md:21`).
- `[Fakt]` **CI/CD działa dwuplatformowo (dual-run):** GitHub Actions = źródło prawdy i bramka; GitLab (tanuki) = cel migracji, zasilany mirrorem. Bieżący `main` na GitLabie jest zielony (pipeline 10641, 2026-12-18 — API).
- `[Fakt]` **Mechanizm wydania istnieje, ale nie wycięto żadnego wydania** (0 tagów / 0 releases). `[Do ujednolicenia]` niespójność wersji do ujednolicenia przy pierwszym wydaniu: `CHANGELOG.md:9-10` podaje `image_version` domyślnie `0.0.0-dev`, a `Makefile:4` ma `IMAGE_VERSION ?= 0.1.0`; to nie rozstrzyga, która wartość obowiązuje.
- `[Do potwierdzenia]` Praca produkcyjna / 3 udostępnione laboratoria — brak dowodu w repo (`CHANGELOG.md:9-10` mówi „przed pierwszym Laboratorium na klastrze”).
- `[Fakt]` Trwa migracja CI/CD na self-hosted GitLab (IC20-804); otwarta decyzja o hypervisorze (#15) i nowa warstwa wdrożenia do chmury (#497).

## 3. Zakres odpowiedzialności (dwa repozytoria)
- `[Fakt]` **`wlb-golden-image`** (GitHub + mirror tanuki `ip_cmc/wlb/golden-image`): zawartość obrazu, testy, CI 0–6.
- `[Zależność zewnętrzna]` **`ip_cmc/infrastructure`** (GitLab, poza tym repo): wdrożenie na Proxmox (Pulumi/Python), mirror, runnery — tam żyje provisioning Laboratoriów. Źródło: przegląd tego repo opisany w [komentarzu do #15](https://github.com/xWuWux/wlb-golden-image/issues/15#issuecomment-7837697570); nie da się tego zweryfikować z `wlb-golden-image`.
- `[Fakt]` Podział admina: Administrator Platformy vs Administrator Klienta (`README.md`, ADR `docs/adr/IMG-003-zakres-admina-klienta.md`).
- `[Do potwierdzenia]` Formalna macierz RACI projektu — brak w repo.

## 4. Aktorzy, konta i uwierzytelnianie
- `[Fakt]` Model kont badaczy (uNN/a01), Native Authenticator; logowanie Entra ID opisane w ADR (`docs/adr/IMG-002-model-kont-badaczy.md`, `docs/adr/IMG-011-logowanie-entra-id.md`).
- `[Do potwierdzenia]` Faktyczny tryb uwierzytelniania w działających Laboratoriach (native vs Entra) i liczba użytkowników.

## 5. Komponenty i warianty (flavory)
- `[Fakt]` Baza headless + warianty pulpitu: `general`, `radiologia` (FSL/3DSlicer), `histologia` (Calc/jamovi), `pediatria` (PostgreSQL 16, DBeaver CE, Calc/jamovi — `ansible/pediatria.yml:1-5`), `memory` (pulpit GUI) — role w `README.md` (§Struktura), katalog wydania `image-catalog.json`.
- `[Do potwierdzenia]` Które warianty są wdrożone u badaczy.

## 6. Produkcja: laboratoria i środowiska — `[Do potwierdzenia PO / operatora IP_CMC]`
- `[Do potwierdzenia]` Liczba i tożsamość udostępnionych Laboratoriów, wersja/SHA obrazu w użyciu, storage `/workspace`, TLS, sieć per-Lab.
- `[Fakt]` Repo nie zawiera dowodu wdrożeń produkcyjnych; `CHANGELOG.md:9-10` wskazuje etap MVP lokalny. **Tę sekcję musi wypełnić operator danymi spoza repo.**

## 7. Bezpieczeństwo i zgodność
- `[Fakt]` Projekt pozycjonowany jako TRE; podejście Five Safes / SATRE, śluza eksportu, audyt (`docs/adr/IMG-006-zamkniecie-laboratorium-usuwanie.md`, `docs/adr/IMG-008-decyzje-operacyjne-eksportu.md`, `docs/sluza-badacz.md`).
- `[Fakt]` Utwardzenie, AIDE, auditd, reguły CIS (ADR `docs/adr/IMG-007-przepelnienie-logow-audytu.md`, `docs/adr/IMG-009-integralnosc-plikow-aide.md`).
- `[Do potwierdzenia IOD / Dział Prawny]` Formalny status zgodności (SATRE jako DRAFT), decyzje prawne (AGPL, dane badaczy).

## 8. Obserwowalność, audyt i odtwarzanie (DR)
- `[Fakt]` Telemetria do Loki, `wlb-health`, kopie bazy huba, monitoring (ADR `docs/adr/IMG-010-monitoring.md`; runbooki `docs/runbooks/RB-monitoring.md`, `docs/runbooks/RB-wlb-health.md`, `docs/runbook-kopia-bazy-huba.md`, `docs/runbooks/RB-07-odtworzenie-po-awarii.md`).
- `[Do potwierdzenia]` Wartości operacyjne (SIEM_HOST, MONITORING_CIDR), RTO. RPO bazy huba: ≤ 24 h (decyzja 2026-12-30, RB-07).

## 9. Wydania, CI/CD i migracja GitLab
- `[Fakt]` Potok 0–6: lint/build/security(+SARIF)/kontrakty/unit/mutacje/formal-logic/etap-5(KVM)/6a perf; opis `docs/testy-pipeline.md`, `docs/cicd-koncepcja-build-test-deploy.md`.
- `[Fakt]` **Wydanie z tagu `vX.Y.Z` jest operacyjne** na GitLabie: reguła tagu (`.gitlab-ci.yml:18`) + stage/job `release` w potoku podrzędnym (`ci/gitlab_stage5.py:161-190`), protected tag `v*`=Maintainers, merge gate włączony (API 2026-12-21). Kanał GitHub: `.github/workflows/release.yml`, `docs/wersjonowanie-wydan.md:71`.
- `[Fakt]` **Brak pierwszego wydania** (0 tagów/releases).
- `[Do ujednolicenia]` Niespójność wersji do ujednolicenia przy pierwszym wydaniu: `CHANGELOG.md:9-10` podaje `image_version` domyślnie `0.0.0-dev`, a `Makefile:4` ma `IMAGE_VERSION ?= 0.1.0`; to nie rozstrzyga, która wartość obowiązuje.
- `[Fakt]` Migracja na GitLab (IC20-804): plan i sekwencja w `docs/runbooks/RB-cutover-gitlab.md`, `docs/runbooks/RB-cutover-github.md`; mirror GH→GL działa (proj 63 `mirror-control`, harmonogram co 30 min).
- `[Do potwierdzenia]` Data cutoveru (zależy od ustawienia odwrotnego mirrora GL→GH po stronie admina GitLab).

## 10. Mapa runbooków i luki statusów
- `[Fakt]` Runbooki operacyjne: `docs/runbooks/RB-05-aktualizacja-i-rollback.md`, `RB-07-odtworzenie-po-awarii.md`, `RB-08-zamkniecie-laboratorium.md`, `RB-09-incydenty.md`, oraz `RB-monitoring.md`/`RB-entra.md`/`RB-wlb-health.md`/`RB-sesja-48h.md`/`RB-eksport-kolejka.md`/`RB-build-wlb-radiologia.md`/`RB-build-wlb-histologia.md`; wydanie i CI: `RB-wydanie-gitlab.md`, `RB-runnery-testy.md`, `RB-etapy-ci.md`; śluza: `RB-sluza-wydanie-tymczasowe.md`, `RB-sluza-zwrot-badaczowi.md`.
- `[Fakt]` Ryzyka w runbookach: `docs/runbooks/RB-sluza-wydanie-tymczasowe.md:3` ma status **DRAFT** (wymaga zatwierdzenia IOD). Ścieżka kopii bazy w `docs/runbooks/RB-05-aktualizacja-i-rollback.md:45` poprawiona 2026-12-30 na `/usr/local/sbin/wlb-hub-db-backup` (`ansible/roles/tljh/tasks/main.yml:383`).
- `[Fakt]` Centralny indeks `docs/README.md` jest generowany przez `ci/docs_index.py` i sprawdzany w etapie 1 (`docs_index --check`, #502 P4); `docs/architektura/README.md` częściowo nieaktualny; **brak właściciela dokumentacji**; część dokumentów oznaczona DRAFT.
- `[Fakt]` Mirror GH→GL (`mirror-control`, proj 63) jest opisany w `docs/runbooks/RB-migracja-gitlab.md`, `docs/runbooks/RB-cutover-gitlab.md` i `docs/runbooks/RB-cutover-github.md`; poza repo jest tylko skrypt `sync.sh` projektu 63.

## 11. Otwarte decyzje i ryzyka (TOP)
- `[Fakt]` #15 — hypervisor/IaC (Proxmox + Pulumi — patrz aktualizacja w #15); #497 — warstwa wdrożenia do chmury (Pulumi, placeholder).
- `[Fakt]` #20/#224 — plan wydania platformy/eksportu; #102 — rejestr Laboratoriów; G3 — sign-off parytetu cutoveru.
- `[Do potwierdzenia]` Priorytety i terminy (`README.md:365` „Otwarte kwestie”).

## 12. Rejestr dowodów, właściciel i kadencja
- **Dowody `[Fakt]`:** `CHANGELOG.md:9-10`, `README.md:21`/`:303`, `.gitlab-ci.yml:18`, `ci/gitlab_stage5.py:161-190`, ADR `docs/adr/IMG-001-model-vm-i-limity-zasobow.md`…`IMG-011-logowanie-entra-id.md`, API tanuki 2026-12-21 (proj 62/63).
- `[Do potwierdzenia]` **Właściciel tego dokumentu i kadencja przeglądu** (proponowane: PO, przegląd co sprint). Dane produkcyjne (§6, §4, §8) muszą dostarczyć operacje IP_CMC — do czasu potwierdzenia pozostają oznaczone.
