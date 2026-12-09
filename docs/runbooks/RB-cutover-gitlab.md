# RB-cutover-gitlab: Plan cutoveru — GitLab jako źródło prawdy

**Rola:** Administrator Platformy / Operator DevOps + właściciel migracji (decyzje G/D)
**Odniesienia:** Jira IC20-804 (epik IC20-575); zgłoszenie #25 (CI/CD)
**Powiązane:** `RB-migracja-gitlab.md` (kod/issues), `RB-etapy-ci.md` + `RB-runnery-testy.md` (parytet), `migracja-issues/`
**Ostatnia weryfikacja stanu:** 2026-12-08. **Aktualizować po:** każdym domkniętym WP lub decyzji D.

> **Cel (stan docelowy):** `tanuki.gumed.edu.pl/ip_cmc/wlb/golden-image` staje się **źródłem prawdy** —
> kod, **zgłoszenia i MR** trafiają na GitLab; mirror GitHub→GitLab **wyłączony**; GitHub archiwalny
> (read-only) lub lustro odwrotne. Do tego momentu obowiązuje **dual-run** (GitHub Actions = jedyna
> wymagana bramka). Ten dokument opisuje drogę do cutoveru i samą sekwencję przełączenia.

---

## 1. Stan na 2026-12-08 (zweryfikowany)

- **Kod:** zmigrowany; `main` identyczny GitHub↔GitLab (`e555fea`). Mirror `mirror-control`: jednokierunkowy
  **force-push GitHub→GitLab co 30 min** (token wygasa 2027-11-04). Gałęzie zsynchronizowane (GL ma dodatkowo
  `mirror-archive/`).
- **CI na projekcie 62:** włączone (`builds_access_level=enabled`, `auto_devops=false`); pipeline'y biegają na push.
  Etapy **1–4b: ✅ ZIELONE na GitLab main** (pipeline `#9232`, sha `ea0331d`, runner `ipcmc-cortex-builder`):
  `changes`/`lint`/`build-check`/`security`/`unit`/`mutation`/`observability` (+ `observability-vnc`/`observability-wazuh`).
  **#449** przeniósł joby na runner IP_CMC (`tags:[image-build]`; shared runnery tanuki wyłączone dla projektu) i
  tym samym rozwiązał `unit` (ptrace), `security` (cache venv) oraz `observability` #17/#106 (split bez Dockera).
  **Zrobione na main:** `unit`/`mutation` `image: ubuntu:26.04`; `before_script` z `openssh-client`/`jq`/`openssl`/`psmisc`;
  guard `sudo` (#441). Etapy **5–6:** jeszcze **nie przeniesione** do `.gitlab-ci.yml`.
- **Runner KVM:** `ipcmc-cortex-kvm` online (wg właściciela: `tags:[kvm]`, `/dev/kvm`, 12 GB/7 CPU, tylko `main`,
  bez `privileged`); **potwierdzenie uruchomieniem** — PR #445 (`kvm-probe`).
- **Zgłoszenia:** narzędzie `migracja-issues/` gotowe i przepilotowane (3/166, usunięte); tanuki ma **0 issues**,
  scaffolding **33 labele + 3 milestone** założony. Snapshot: 166 issues (114/52), 327 komentarzy.
- **Scalone (main `e555fea`):** #427/#433/#434/#437/#438/#440 (docs), #439/#441/#442 (shim/portability/classify-skip), #447 (korekty docs), #443 (#340 mutation). **Zamknięte:** #448 (pusty duplikat #447). **Otwarte:** #444 (#288 DR, draft), #445 (probe KVM), #446 (ten plan), #449 (`ci/sondy-bez-dockera` #17/#106 bez Dockera — praca zespołu, ocalona z tanuki MR !1).

---

## 2. Strumienie pracy do zamknięcia PRZED cutoverem

Każdy strumień ma **bramkę** (G) — cutover nie startuje, dopóki wszystkie bramki P1 nie są zielone.

### WP-A — Parytet CI 1–4b  *(bramka G1)*
Doprowadzić `.gitlab-ci.yml` (etapy 1–4b) do zielonego i stabilnego. Blokery i decyzje: §3.
- **Gate G1:** `changes, lint, build-check, security, observability, unit, mutation` zielone przez
  ≥3 kolejne przebiegi na `main` + ≥3 MR, bez flakowania.

### WP-B — Parytet CI 5–6  *(bramka G2)*
Przenieść do `.gitlab-ci.yml` brakujące joby (dziś tylko 1–4b):
- **5a/5 (KVM):** `build-base` + `integration` (matrix flavorów, `parallel:matrix`), `tags:[kvm]`,
  `needs`+`artifacts` (obraz 5a→5). **Prereq:** zielony `kvm-probe` (#445).
- **4d (Lean):** `formal-logic` — instalacja Lean + `rules:changes`.
- **4c (flaky):** job `rules`(manual/schedule/label) + `allow_failure:true`.
- **3r (Code scanning):** `artifacts:reports:sast` (semgrep/checkov). `[Niezweryfikowane]` zakres na GitLab **Free**
  (Vulnerability Report/Security Dashboard = Ultimate; artefakt powstaje).
- **ready:** brak odpowiednika `needs(results)` → zastępuje status całego pipeline'u.
- **6a/6b:** decyzja D3 (zakres) — plan sprintu wyłącza efemeryczny 6b; 6a/6b po cutoverze dopuszczalne.
- **Gate G2:** 5 (general) zielony na `main`; 4c/4d/3r obecne i zielone w swoim trybie.

### WP-C — Infrastruktura i sekrety  *(bramka G2a)*
- **Zmienne CI/CD (GitLab → Settings → CI/CD → Variables):** odtworzyć 2 masked
  (`OPENSTACK_CLOUDS_YAML`, `OTEL_EXPORTER_OTLP_HEADERS`) + 9 zwykłych (`OPENSTACK_EPHEMERAL`,
  `OPENSTACK_RUNNER`, `OS_CLOUD`, `OS_TEST_FLAVOR`, `OS_TEST_NETWORK`, `OTEL_EXPORTER_OTLP_ENDPOINT`,
  `WLB_CHANNEL_GATING`, `WLB_LYNIS_BASELINE`, `WLB_LYNIS_GATING`).
- **Protected branches/tags:** `main` protected; reguły tagów (kto wyzwala 5–6); rola OpenBao dla tagów `[Niezweryfikowane]`.
- **Runner KVM:** config potwierdzony (`cap_add`/seccomp — zależne od decyzji §3 pkt 1).
- **Mostek statusów SHA mirror↔GitHub (WP5):** opcjonalny do końca dual-run (status z GitLaba na commit GitHuba).

### WP-D — Walidacja dual-run  *(bramka G3 = go/no-go)*
- **Macierz parytetu 18 wpisów** (WP7, `ci/dual_run_parity.py`): 15 jobów `ci.yml` + 3 workflowy pomocnicze (`release`, `telemetry`/`ci-observability`, `retry`/`ci-retry`); wyniki GitLab == GitHub Actions dla tych samych MR.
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

## 4. Decyzje właściciela do zamknięcia przed cutoverem

| # | Decyzja | Opcje / konsekwencje |
|---|---|---|
| D1 | Gdzie code review po cutoverze | **MR w GitLabie** (docelowo) — deweloperzy przełączają remote; vs utrzymanie PR GitHub do ostatniego dnia |
| D2 | Zakres migracji danych | tylko **issues** (+labele/milestone) — pewne; **MR/historia dyskusji** i **Projects/Board** — opcjonalne, pracochłonne |
| D3 | 6a/6b w cutoverze | plan: 6b efemeryczny **poza** pierwszym cutoverem (runner OpenStack + sekrety); 6a opcjonalnie |
| D4 | Los GitHuba po cutoverze | **archiwum/read-only** vs **lustro odwrotne GitLab→GitHub** (ciągłość, wymaga egresu i tokenu) |
| D5 | Point of no return | potwierdzić, że krok §5.7 (przełączenie bramki) = moment nieodwracalny; owner sign-off przed nim |
| D-U / D-O | jak w §3 | ptrace runnera; docker w 3.5 |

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
   - na GitLabie: `main` protected, **pipeline wymagany** (merge tylko gdy zielony);
   - wyłączyć wymóg „GitHub Actions / Gotowe do code review" jako bramki.
8. **Praca na GitLab** — deweloperzy przełączają `origin` na `tanuki` (`git remote set-url`); push/MR bezpośrednio.
9. **GitHub → read-only / archiwum** (D4). Jeśli lustro odwrotne — skonfigurować GitLab→GitHub.
10. **Rotacja/odwołanie tokenów** — token push mirrora (nie jest już potrzebny) odwołać; zrotować pozostałe.
11. **Dokumentacja i komunikacja** — zaktualizować runbooki (`RB-migracja-gitlab.md`: metoda/rollback),
    README (linki do tanuki), powiadomić zespół i interesariuszy (IC20-804).

---

## 6. Weryfikacja po cutoverze
- **Zgłoszenia:** `verify_migration.py verify` → FAIL=0; liczby/stany/komentarze/odwołania zgodne.
- **Kod:** pierwszy MR na tanuki przechodzi **pełny** pipeline (wymagane etapy zielone); merge zablokowany przy czerwonym.
- **Mirror:** brak nowych pushy z `mirror-control` (potwierdzić wyłączenie).
- **Bramka:** próba merge przy czerwonym pipeline jest odrzucona (test negatywny).

## 7. Rollback
- **Do kroku §5.4 (włącznie):** włączyć mirror z powrotem; GitHub pozostaje bramką — **kod nietknięty**, zero strat.
- **Po §5.7 (przełączenie bramki):** rollback kosztowny — wymaga re-synchronizacji GitLab→GitHub i cofnięcia
  bramek; issues utworzone na GitLab zostają. Dlatego §5.7 jest **punktem bez powrotu** — poprzedzony owner sign-off (D5).

## 8. Ryzyka
- **Runner KVM współdzielony** — `cap_add`/pojemność wpływają na inne buildy GUMed (D-U).
- **GitLab Free** — brak Security Dashboard (SAST), `workflow_run`, Code Scanning 1:1 (3r/WP5 wymagają zamienników).
- **Rozjazd** — praca na GitHub po freeze nadpisałaby się do kroku §5.4; po nim już nie dociera do GitLaba.
- **Cross-ref issues** — `#N`→`!IID`; narzędzie obsługuje (markery), ale snapshot trzeba odświeżyć w §5.5.
- **Token mirrora** — wygasa 2027-11-04; przy cutoverze i tak odwoływany.

## 9. Checklist (skrócony)
```
[ ] G1  1–4b zielone i stabilne (unit/security/observability rozwiązane — §3)
[ ] G2  5 (general, KVM) zielony; 4c/4d/3r obecne; kvm-probe #445 zielony
[ ] G2a Variables (2+9), protected main/tagi, runner KVM config
[ ] G3  macierz parytetu 18 wpisów (ci/dual_run_parity.py) == Actions; dual-run 4 tyg / 20 MR; owner sign-off
[ ] D1–D5, D-U, D-O zamknięte
[ ] X.1 freeze GitHub ogłoszony
[ ] X.3 SHA main GH==GL po ostatnim syncu
[ ] X.4 mirror wyłączony (brak pushy)
[ ] X.5 issues zmigrowane: verify FAIL=0 + 2. dry-run 0 zapisów
[ ] X.7 bramka przełączona na GitLab (point of no return)
[ ] X.8 remoty zespołu na tanuki
[ ] X.9 GitHub read-only/archiwum (lub lustro odwrotne)
[ ] X.10 tokeny zrotowane/odwołane
[ ] X.11 docs + komunikacja
```
