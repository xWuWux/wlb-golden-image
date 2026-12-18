# RB-cutover-gitlab: Plan cutoveru — GitLab jako źródło prawdy

**Rola:** Administrator Platformy / Operator DevOps + właściciel migracji (decyzje G/D)
**Odniesienia:** Jira IC20-804 (epik IC20-575); zgłoszenie #25 (CI/CD)
**Powiązane:** `RB-migracja-gitlab.md` (kod/issues), [`RB-cutover-github.md`](RB-cutover-github.md) (checklista flipu GitHub read-only + lustro odwrotne), `RB-etapy-ci.md` + `RB-runnery-testy.md` (parytet), `migracja-issues/`
**Ostatnia weryfikacja stanu:** 2026-12-15. **Aktualizować po:** każdym domkniętym WP lub decyzji D.

> **Cel (stan docelowy):** `tanuki.gumed.edu.pl/ip_cmc/wlb/golden-image` staje się **źródłem prawdy** —
> kod, **zgłoszenia i MR** trafiają na GitLab; mirror GitHub→GitLab **wyłączony**; GitHub archiwalny
> (read-only) lub lustro odwrotne. Do tego momentu obowiązuje **dual-run** (GitHub Actions = jedyna
> wymagana bramka). Ten dokument opisuje drogę do cutoveru i samą sekwencję przełączenia.

> **🔴 DECYZJA WŁAŚCICIELA 2026-12-15 — TWARDY CUTOVER ASAP.** Przechodzimy na GitLab jako **jedyne
> źródło** możliwie najszybciej (najlepiej dziś), **bez pełnego 4-tygodniowego soaku** z WP-D (§2). Po
> przełączeniu: **mirror odwrócony GitLab→GitHub (read-only/archiwum)** — to **zmienia wcześniejsze D4**
> (zakładało brak lustra odwrotnego). Właściciel równolegle rozpoczyna ustalenia z administratorem GitLab
> (Konrad).
>
> **Cutover jest zablokowany KONFIGURACJĄ, nie kodem.** CI krytyczne dla przepływu MR (lint, build,
> security+SARIF, observability, unit, mutation, formal-logic, etap-5 build+integracja, telemetry) **już
> działa na GitLabie**, a bramka merge jest **już skonfigurowana** na projekcie 62 (zweryfikowane
> 2026-12-15): `main` protected (merge+push = Maintainers, force-push off),
> `only_allow_merge_if_pipeline_succeeds=true`, `merge_method=merge`. `release`/`retry`/`perf` to **ogon**
> (fast-follow) — nie blokują cutoveru.
>
> **Jedyna realna akcja administratora GitLab dla cutoveru: odwrócenie mirrora** — zatrzymać
> `mirror-control` (GH→GL, projekt 63) i postawić push-mirror GitLab→GitHub (wymaga GitHub PAT ze scope
> `repo`+`workflow` — mirror dotyka `.github/workflows/*`; fine-grained: Contents + Workflows R/W). Fast-follow
> (nie blokują): `RENOVATE_TOKEN`, `pipeline_schedules`, podniesienie `build_timeout` (~3h, dziś 60 min).
>
> **Egzekwowanie przeglądu na GitLab Free.** Natywne `approval_rules`/Code Owners = Premium
> (`GET /projects/62/approval_rules` → **404**), **ale** `GET /projects/62/merge_requests/:iid/approvals`
> **działa na Free** (→ 200, zwraca `approved_by[]`, zweryfikowane 2026-12-15), więc przegląd właściciela
> ścieżek wrażliwych można **egzekwować własną bramką CI** (#59) — Premium nie jest konieczne. `CODEOWNERS`
> na Free jest doradczy. *(Uwaga wdrożeniowa #59: kliknięcie „Approve" nie wyzwala pipeline'u — bramka
> potrzebuje webhooka MR-approval albo rerunu joba, a `allow_author_approval=false` wyklucza samo-akceptację.)*
>
> **Ryzyko przyspieszenia (uczciwie).** Pominięcie soaku WP-D oznacza mniejszą pewność parytetu —
> rozbieżność GitLab-only może wyjść po cutoverze bez fallbacku na GitHub. **Ale rollback (§7) jest
> odwracalny aż do §5.4** (wyłączenia mirrora): do tego kroku włączamy mirror z powrotem, GitHub zostaje
> bramką, zero strat. Okno ryzyka jest więc ograniczone i odwracalne.

---

## 1. Stan na 2026-12-10 (zweryfikowany)

- **Kod:** zmigrowany; GitHub `main` = `f6be5f6`, GitLab `main` = `fded4a5` (mirror dogania co 30 min).
  Mirror `mirror-control`: jednokierunkowy **force-push GitHub→GitLab co 30 min** (token wygasa 2027-11-04).
  Gałęzie zsynchronizowane (GL ma dodatkowo `mirror-archive/`).
- **CI na projekcie 62:** włączone (`builds_access_level=enabled`, `auto_devops=false`); pipeline'y biegają na push.
  Etapy **1–4b + 3.5: ✅ ZIELONE na GitLab main** (pipeline `#9533`, sha `fded4a5`, runner `ipcmc-cortex-builder`, status **success**):
  `changes`/`lint`/`build-check`/`security`/`observability` (+ `observability-vnc`/`observability-wazuh`)/
  `unit`/`mutation`. **`kvm-probe` ✅** na runnerze KVM: job `#28072`, `/dev/kvm` **r/w**.
  **#449** przeniósł joby na runner IP_CMC (`tags:[image-build]`; shared runnery tanuki wyłączone dla projektu) i
  tym samym rozwiązał `unit` (ptrace), `security` (cache venv) oraz `observability` #17/#106 (split bez Dockera).
  **Zrobione na main:** `unit`/`mutation` `image: ubuntu:26.04`; `before_script` z `openssh-client`/`jq`/`openssl`/`psmisc`;
  guard `sudo` (#441). **Etap 5: ✅ wdrożony (#451)** — `etap-5-plan` success; potok podrzędny `#9534`
  (`build-base` 5a + `integration:general` + `wazuh-siem:general`) **success**; obraz 5a→5 przez `/ci-images`
  na runnerze, **nie przez artefakty GitLaba**; tylko chronione refy. **6a/6b:** poza pierwszym cutoverem;
  6b = **Proxmox** (WP10, P4, poza sprintem).
- **Runner KVM:** `ipcmc-cortex-kvm` (VM 250): `tags:[kvm]`, `/dev/kvm`, **24 vCPU / 64 GiB / 500 GB**,
  **3 joby naraz po 14 GiB / 7 CPU**, tylko chronione refy (bez MR); bez `privileged`. Etap 5 (#451);
  **`kvm-probe` #445 potwierdzony** (job `#28072`, pipeline `#9533`, `/dev/kvm` r/w).
- **Zgłoszenia:** narzędzie `migracja-issues/` gotowe i przepilotowane (3/166, usunięte); tanuki ma **0 issues**,
  scaffolding **33 labele + 3 milestone** założony. Snapshot: 166 issues (114/52), 327 komentarzy.
- **Scalone (main `f6be5f6`):** #427/#433/#434/#437/#438/#440/#447/#450 (docs), #439/#441/#442 (shim/portability/classify-skip), #443 (#340 mutation), #444 (#288 DR), #445 (KVM probe), #446 (ten plan), #449 (sondy #17/#106), #451 (etap 5), #455 (WP5), #457 (WP7), #458 (GitLab 0/4c/4d), #460 (anty-halucynacja), #461 (doc citations). **Zamknięte:** #448 (pusty duplikat #447). **Otwarte:** #463 (docs-all), #464 (JOB-TOKEN), #465 (telemetry).
- **Aktualizacja 2026-12-15 (postęp od 10 XII):** scalone (lustrzone na GitLab): #480 (logika retry GitLab
  `ci_failures.py`/`ci_gitlab.py`), #482 (guard: Docker-OOM = exit 137, licznik `oom_kill` w cgroup v2
  `memory.events`), #483 (6a perf w potoku podrzędnym `gitlab_stage5`, `PERF_ENFORCE=0` = tylko raport),
  #484 (runbook aktywacji mostka statusów), #485 (telemetria logs-only `WLB_OTEL_LOGS_ONLY`), #486 (flip
  parytetu telemetrii), #487 (izolacja `changes.bats` od `IN_*` — odblokowanie 6a), **#488** (job `release`
  + Generic Package Registry, qcow2 zabramkowany `WLB_RELEASE_UPLOAD_QCOW2=0`) i **#489** (ergonomia MR:
  szablon, `CODEOWNERS`, `CONTRIBUTING`) — **scalone**. Dokumentacja operacyjna CI/CD odświeżana w #491
  (`ci-runbook.md` / `RB-etapy-ci.md` / `RB-runnery-testy.md`); ten runbook (`RB-cutover`) należy do #490.

---

## 2. Strumienie pracy do zamknięcia PRZED cutoverem

Każdy strumień ma **bramkę** (G) — cutover nie startuje, dopóki wszystkie bramki P1 nie są zielone.

### WP-A — Parytet CI 1–4b  *(bramka G1)*
Doprowadzić `.gitlab-ci.yml` (etapy 1–4b) do zielonego i stabilnego. Blokery i decyzje: §3.
- **Gate G1:** `changes, lint, build-check, security, observability, unit, mutation` zielone przez
  ≥3 kolejne przebiegi na `main` + ≥3 MR, bez flakowania.

### WP-B — Parytet CI 5–6  *(bramka G2)*
Joby 1–4b są; 0/4c/4d wdrożone w #458; etap 5 wdrożony w #451. Do domknięcia zostaje 3r i bramka:
- **5a/5 (KVM): ✅ #451.** `ci/gitlab_stage5.py` generuje potok podrzędny z flag `ci/changes.sh`:
  `build-base` (5a) + `integration:<flavor>` (`general` zawsze, reszta wg flag). `tags:[kvm]`,
  `needs:[build-base]`; obraz 5a→5 idzie przez `/ci-images/wlb-golden-image/<id potoku nadrzędnego>`
  na runnerze, **nie przez artefakty GitLaba** (sprzątanie po 2 dniach). Tylko chronione refy (nie MR).
  Runner `ipcmc-cortex-kvm` (VM 250): 24 vCPU / 64 GiB / 500 GB, 3 joby po 14 GiB / 7 CPU.
  **Prereq:** ✅ `kvm-probe` (#445) na `main`; `/dev/kvm` r/w potwierdzone w pipeline `#9533`.
- **4d (Lean): ✅ #458.** `formal-logic` — wspólny `ci/install-lean.sh` + `rules:changes` z listy
  `ci/formal-paths.txt` (to samo źródło co `ci/changes.sh`; parytet `skipped` przez `gl_rules_gated`, #457).
  `needs:[changes,lint]`, `timeout:15m`.
- **4c (flaky): ✅ #458.** `rules` web/api/etykieta + `schedule` tylko z `WLB_FLAKY_DETECT=1` (wt.) +
  `allow_failure:true`, `timeout:35m`. Bez `WLB_FLAKY_DETECT=1` nocny 4c nie biegnie (parytet WP7).
- **3r (Code scanning): ✅ zsanityzowany SARIF.** Job `security` publikuje `build/code-scanning/*.sarif` +
  manifest (`ci/sarif_report.py prepare`). Na GitLab Free **nie** używamy `artifacts:reports:sast`
  (`gl-sast-report.json` ≠ SARIF; Vulnerability Report/Security Dashboard = Ultimate). Upload do Code
  scanning UI pozostaje tylko na GitHubie (brak odpowiednika na Free — zaakceptowana luka).
- **ready:** brak odpowiednika `needs(results)` → zastępuje status całego pipeline'u.
- **6a/6b:** 6b = **Proxmox** (WP10, P4) — **poza sprintem** i poza pierwszym cutoverem; GUMed
  **nie ma OpenStacka**, więc wariant OpenStack i zmienne `OPENSTACK_*`/`OS_*` nie są potrzebne.
  6a (WP9) opcjonalnie po cutoverze.
- **Gate G2:** 5 (general) zielony na `main` (po #451); 4c/4d/3r obecne i zielone w swoim trybie.

### WP-C — Infrastruktura i sekrety  *(bramka G2a)*
- **Zmienne CI/CD (zweryfikowane 2026-12-15, 8 szt.):** 3 masked+protected — `GITLAB_TOKEN` (read_api),
  `GITLAB_RETRY_TOKEN` (api), `IPCMC_LOKI_WLB_CI_TOKEN`; 2 protected — `OTEL_EXPORTER_OTLP_ENDPOINT`,
  `OTEL_EXPORTER_OTLP_HEADERS` (odwołuje się do tokena Loki); 3 zwykłe — `WLB_CHANNEL_GATING`,
  `WLB_LYNIS_BASELINE`, `WLB_LYNIS_GATING`. **Bez OpenStacka** (GUMed nie ma) — `OPENSTACK_*`/`OS_*` nie tworzyć.
- **Protected branches/tags (zweryfikowane 2026-12-15):** `main` protected (merge+push = Maintainers,
  force-push off); **protected tag `v*` = Maintainers** (release). Etap 5 tylko na chronionych refach; 6a/6b poza sprintem.
- **Runner KVM:** `ipcmc-cortex-kvm` (VM 250): 24 vCPU / 64 GiB / 500 GB; 3 joby po 14 GiB / 7 CPU;
  `tags:[kvm]`, `/dev/kvm` r/w, tylko chronione refy; bez `privileged`.
- **Mostek statusów SHA mirror↔GitHub (WP5):** ✅ #455 scalony; workflow manualny, fail-closed (`skipped`/`manual`/`canceled` → `error`); opcjonalny do końca dual-run (status z GitLaba na commit GitHuba).

### WP-D — Walidacja dual-run  *(bramka G3 = go/no-go)*
- **Macierz parytetu** (WP7, `ci/dual_run_parity.py`): joby `ci.yml` + workflowy pomocnicze (`release`, `telemetry`/`ci-observability`, `retry`/`ci-retry`); wyniki GitLab **zgodne z kontraktem `PARITY_JOBS`** wobec GitHub Actions dla tych samych MR — kontrakt **dopuszcza asymetrie platform** (`gl_rules_gated`, `github_only` dla 3r/ready, agregacja 3 jobów `observability`↔1), nie 1:1 każdego statusu. Harness #457; `telemetry` sflipowany na implemented (#486).
- **Okres dual-run:** kryterium z planu v0.1 — **4 tygodnie / 20 MR** bez rozjazdu (zgodne przebiegi,
  odsetek INFRA, czasy). Raport parytetu.
- **Gate G3:** owner sign-off na podstawie raportu parytetu.

---

## 3. Blokery 1–4b i decyzje — ✅ ROZWIĄZANE (pipeline #9232)

> **Status 2026-12-08:** wszystkie trzy blokery **rozwiązane przez #449** (routing na runner IP_CMC
> `tags:[image-build]` + split observability `vnc`/`wazuh` bez Dockera). Pipeline main `#9232` zielony
> na `ipcmc-cortex-builder`: `unit` (kcov/ptrace), `security` (cache) i `observability` (#17/#106) przechodzą.
> Decyzje **D-U/D-O stają się bezprzedmiotowe** (nie trzeba cap na współdzielonym runnerze ani `docker:dind`).
> Poniżej diagnoza historyczna (pipeline #9195, runner `tanuki-docker-r1`):

| Job | Realna przyczyna (zweryfikowana w logu) | Natura | Decyzja |
|---|---|---|---|
| `unit` | `image:26.04` już jest; `kcov: Can't attach to bats` = **ptrace** w kontenerze (pytest ✅) | **config runnera** | **D-U:** (A) owner dodaje `cap_add:[SYS_PTRACE]`/`seccomp:unconfined` (runner współdzielony) **lub** (B) kcov tolerancyjny — skip pokrycia powłoki z ostrzeżeniem, gdy brak ptrace (słabsza bramka) |
| `security` | `rm` zcache'owanego `venv-lint` → `Directory not empty` (overlayfs/cache) | **kod/cache** | naprawialne: twardszy `rm -rf`/odporność na overlay **lub** `cache:policy`/klucz; do reprodukcji `gitlab-ci-local` |
| `observability` | kontrakty **#17** (Wazuh) / **#106** (TigerVNC) wymagają **Dockera**; `CI=true` → fail-closed | **infra/decyzja** | **D-O:** `docker:dind` (szersze uprawnienia runnera) **lub** rozdzielić kontrakty statyczne od sond `wazuh_sample`/`desktop_smoke` |

> Dwie z trzech (ptrace, docker) to **config runnera / decyzja bezpieczeństwa**, nie `.gitlab-ci.yml`.
> Cutover nie wymaga, by **każdy** etap był na GitLabie przed przełączeniem — wymaga parytetu **wymaganych**
> bram (1–4b + 5 gdy `image`), zgodnie z `ci/ready.sh`.

---

## 4. Decyzje właściciela — ✅ ZAMKNIĘTE 2026-12-10

| # | Decyzja | Wybór / konsekwencje |
|---|---|---|
| D1 | Gdzie code review po cutoverze | ✅ **MR w GitLabie** — deweloperzy przełączają `origin` na tanuki; GitHub tylko archiwum/read-only. |
| D2 | Zakres migracji danych | ✅ **tylko issues + labele/milestone**; MR/historia dyskusji i Projects/Board zostają w archiwum GitHub. |
| D3 | 6a/6b w cutoverze | ✅ **6a opcjonalnie po cutoverze; 6b = Proxmox poza sprintem**; GUMed nie ma OpenStacka, więc `OPENSTACK_*`/`OS_*` nie dotyczą cutoveru. |
| D4 | Los GitHuba po cutoverze | 🔄 **ZMIENIONE 2026-12-15:** aktywne **lustro odwrotne GitLab→GitHub** (push-mirror; PAT: fine-grained Contents+Workflows R/W lub klasyczny `repo`+`workflow`, bo mirror dotyka `.github/workflows/*`) + GitHub read-only dla zespołu przez **ruleset** `26372851` (reguła `update` + bypass `User`/`always` tylko dla konta mirrora). **NIE** włączać GitHub „Archive" dopóki mirror żyje — archiwum odrzuca każdy `git push` z mirrora. Szczegóły: [`RB-cutover-github.md`](RB-cutover-github.md). |
| D5 | Point of no return | ✅ **§5.7 przełączenie bramki** = moment nieodwracalny; wymagany owner sign-off bezpośrednio przed nim. |
| D-U / D-O | jak w §3 | ✅ zamknięte przez #449: `unit` na `ipcmc-cortex-builder` (ptrace), `observability` split bez Dockera; bez `docker:dind`. |

---

## 5. Sekwencja CUTOVERU (dzień X) — kroki w kolejności

> **Warunek startu:** G1+G2+G2a+G3 zielone; decyzje D1–D5, D-U, D-O zamknięte; okno serwisowe ogłoszone.

1. **Freeze GitHub** — ogłoszenie zespołowi (data/godzina): brak nowych PR/pushy na GitHub od godziny Z.
2. **Domknąć otwarte PR-y GitHub** — zmergować lub zamknąć/przenieść; zdalnie tylko `main` + gałęzie do przeniesienia.
3. **Ostatni sync mirrora** — wymusić przebieg `mirror-control`; zweryfikować `SHA main GitHub == GitLab`.
4. **Wyłączyć mirror** — zatrzymać harmonogram `mirror-control` (projekt 63) / `sync.sh`. Od tej chwili GitHub
   **nie nadpisuje** już GitLaba. *(Potwierdzić: brak dalszych pushy do `ip_cmc/wlb/golden-image`.)*
5. **Migracja zgłoszeń** (narzędzie `migracja-issues/`, token `api`):
   - `python3 migrate.py export` — **świeży** snapshot z GitHuba (liczby mogły się zmienić od 166/327);
   - `python3 migrate.py plan` — przegląd planu;
   - `python3 migrate.py run --phase all --yes` — issues + komentarze + zamknięcia (labele/milestone już są);
   - `python3 verify_migration.py verify --snapshot snapshot --out report` → **wymagane FAIL=0**;
   - drugi `plan` → **0 nowych zapisów** (idempotencja).
6. **(Opcja D2)** migracja Projects/Board i historii MR — jeśli w zakresie.
7. **Przełączenie bramki *(point of no return — po owner sign-off)*:**
   - na GitLabie **już skonfigurowane (zweryfikowane 2026-12-15):** `main` protected (merge+push =
     Maintainers, force-push off), `only_allow_merge_if_pipeline_succeeds=true` — pipeline wymagany do merge;
   - przegląd zmian wrażliwych na Free: własna bramka CI czytająca `/merge_requests/:iid/approvals` (#59);
   - **akcja:** wyłączyć wymóg „GitHub Actions / Gotowe do code review" jako bramki po stronie GitHuba
     (usunąć `required_status_checks` z rulesetu `26372851`; dokładny payload i weryfikacja:
     [`RB-cutover-github.md`](RB-cutover-github.md) §4).
8. **Praca na GitLab** — deweloperzy przełączają `origin` na `tanuki` (`git remote set-url`); push/MR bezpośrednio.
9. **GitHub → read-only dla zespołu (lustro odwrotne, D4):** skonfigurować push-mirror GitLab→GitHub (PAT:
   fine-grained Contents+Workflows R/W lub klasyczny `repo`+`workflow`, bo mirror dotyka `.github/workflows/*`;
   rozważyć *Only mirror protected branches*); w rulesecie `26372851` usunąć `required_status_checks`
   (`Gotowe do code review`), dodać regułę `update` (`update_allows_fetch_and_merge=false`) i bypass `User`
   `always` tylko dla konta mirrora; wyłączyć Actions (minimum `release.yml`/`ci.yml`).
   **Nie** klikać „Archive this repository" — archiwum odrzuca push mirrora; trwała archiwizacja dopiero po
   ewentualnym wygaszeniu mirrora. Dokładna checklista: [`RB-cutover-github.md`](RB-cutover-github.md).
10. **Rotacja/odwołanie tokenów** — stary token mirrora GH→GL odwołać; **utworzyć GitHub PAT dla lustra
    odwrotnego GitLab→GitHub**; zrotować pozostałe.
11. **Dokumentacja i komunikacja** — zaktualizować runbooki (`RB-migracja-gitlab.md`: metoda/rollback),
    README (linki do tanuki), powiadomić zespół i interesariuszy (IC20-804).

---

## 6. Weryfikacja po cutoverze
- **Zgłoszenia:** `verify_migration.py verify` → FAIL=0; liczby/stany/komentarze/odwołania zgodne.
- **Kod:** pierwszy MR na tanuki przechodzi **pełny** pipeline (wymagane etapy zielone); merge zablokowany przy czerwonym.
- **Mirror:** brak nowych pushy z `mirror-control` (potwierdzić wyłączenie).
- **Bramka:** próba merge przy czerwonym pipeline jest odrzucona (test negatywny).
- **GitHub (lustro):** ruleset `26372851` ma `update` i brak `required_status_checks`, `bypass_actors` tylko
  mirror (`User`/`always`), `archived=false`; push-mirror projektu 62 ma `update_status=finished`,
  `last_error=null`, a SHA `main` GitHub == GitLab.

## 7. Rollback
- **Do kroku §5.4 (włącznie):** włączyć mirror z powrotem; GitHub pozostaje bramką — **kod nietknięty**, zero strat.
- **Po §5.7 (przełączenie bramki):** rollback kosztowny — wymaga re-synchronizacji GitLab→GitHub i cofnięcia
  bramek; issues utworzone na GitLab zostają. Dlatego §5.7 jest **punktem bez powrotu** — poprzedzony owner sign-off (D5).

## 8. Ryzyka
- **Runner KVM współdzielony** — pojemność (24 vCPU / 64 GiB; 3 joby) wpływa na inne buildy GUMed;
  etap 5 działa tylko na chronionych refach.
- **GitLab Free** — brak Security Dashboard (SAST), `workflow_run`, Code Scanning UI 1:1. **Zamienniki już wdrożone:** 3r = zsanityzowany artefakt SARIF (`ci/sarif_report.py`), WP5 = `telemetry` w `.post`. Approval rules/Code Owners = Premium → egzekwowanie przez własną bramkę CI (#59).
- **Rozjazd** — praca na GitHub po freeze nadpisałaby się do kroku §5.4; po nim już nie dociera do GitLaba.
- **Cross-ref issues** — `#N`→`!IID`; narzędzie obsługuje (markery), ale snapshot trzeba odświeżyć w §5.5.
- **Token mirrora** — wygasa 2027-11-04; przy cutoverze i tak odwoływany.

## 9. Checklist (skrócony)
```
[ ] G1  1–4b zielone i stabilne (unit/security/observability rozwiązane — §3)
[ ] G2  5 (general, KVM) zielony po #451; 4c/4d/3r obecne; kvm-probe #445 zielony
[ ] G2a Variables (1+4, bez OpenStacka), protected main/refy, runner KVM (24 vCPU/64 GiB/3 joby)
[ ] G3  macierz parytetu (ci/dual_run_parity.py) zgodna z kontraktem wobec Actions + raport; WAIVER 2026-12-15: soak 4 tyg/20 MR POMINIETY; wymagany raport parytetu + owner sign-off tuz przed X.7
[ ] D1–D5, D-U, D-O zamknięte
[ ] X.1 freeze GitHub ogłoszony
[ ] X.3 SHA main GH==GL po ostatnim syncu
[ ] X.4 mirror wyłączony (brak pushy)
[ ] X.5 issues zmigrowane: verify FAIL=0 + 2. dry-run 0 zapisów
[ ] X.7 bramka przełączona na GitLab (point of no return)
[ ] X.8 remoty zespołu na tanuki
[ ] X.9 lustro odwrotne GitLab->GitHub (push-mirror; PAT fine-grained Contents+Workflows R/W lub classic repo+workflow) + GitHub read-only przez ruleset (update + bypass User/always tylko mirror; bez required_status_checks; NIE „Archive" dopoki mirror zyje; szczegoly RB-cutover-github.md)
[ ] X.10 tokeny zrotowane/odwołane
[ ] X.11 docs + komunikacja
```
