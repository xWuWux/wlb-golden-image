# Wkład w projekt (CONTRIBUTING)

Obraz WLB to usługa **regulowana (Tier 4)** — dane medyczne/osobowe, RODO, Regulamin.
Wszystkie zmiany idą przez PR z zielonym CI; `main` jest chroniony.

## Merge requesty (MR) w GitLabie

**Stan na 2026-12-15 (dual-run):** źródłem prawdy i ścieżką scalania pozostaje GitHub
(`xWuWux/wlb-golden-image`), a repozytorium GitLaba
[`ip_cmc/wlb/golden-image`](https://tanuki.gumed.edu.pl/ip_cmc/wlb/golden-image) (projekt 62) jest
lustrem jednokierunkowym (force-push GitHub→GitLab co 30 min). Scalony MR na GitLabie przed
cutoverem nie jest więc drogą zmiany — zostałby nadpisany przez mirror. Poniższy workflow obowiązuje
po cutoverze; przełączenie źródła prawdy to osobna decyzja opisana w
[`docs/runbooks/RB-cutover-gitlab.md`](docs/runbooks/RB-cutover-gitlab.md).

- **Gdzie powstaje MR:** w projekcie GitLaba `ip_cmc/wlb/golden-image` (projekt 62) — bezpośrednio
  po pushu gałęzi (link proponowany przez GitLaba) lub przez `glab mr create`. Opis wypełnia szablon
  [`.gitlab/merge_request_templates/default.md`](.gitlab/merge_request_templates/default.md)
  (automatycznie dla nowych MR — projekt nie ma ustawionego własnego szablonu).
- **Bramka scalenia:** włączone `only_allow_merge_if_pipeline_succeeds` — MR można scalić dopiero po
  zielonym pipeline GitLaba dla ocenianego commitu. Rozwiązywanie wątków dyskusji nie jest obecnie
  wymagane (`only_allow_merge_if_all_discussions_are_resolved=false` — stan przejściowy; docelowo
  `docs/ochrona-galezi.md:16` wymaga rozwiązania wątków). `merge_method=merge`,
  `squash_option=default_off`, gałąź źródłowa usuwana po scaleniu.
- **Ochrona `main` i tagów:** `main` to protected branch — push i merge tylko dla Maintainerów
  (access level 40), force-push wyłączony; tag `v*` może utworzyć tylko Maintainer (poziom 40).
  Projekt 62 działa na licencji Free: konfigurowalne Code Owners i approval rules (`approval_rules`)
  są niedostępne (Premium/Ultimate), a `.gitlab/CODEOWNERS` ma dziś wyłącznie charakter doradczy (bez
  egzekwowania) i jest placeholderem bez właścicieli. Endpoint per-MR
  `GET /merge_requests/:iid/approvals` odpowiada na Free (200; `approved_by[]`, `user_can_approve`),
  więc własną bramkę aprobat można zbudować w CI — decyzja i przydział obszarów czekają na #59.

## Reguła regresji (obowiązkowa)

**Każda poprawka błędu i każda nowa funkcjonalność dodaje test, który _pada przed_ zmianą
i _przechodzi po_ niej.** Celem jest, by po każdym kolejnym PR było widać, że działają zarówno
nowe, jak i wszystkie wcześniejsze funkcjonalności — bez ręcznego sprawdzania.

Dlaczego: błąd, który raz się wydarzył, to najlepszy kandydat na trwały test. Dla Tier 4 wymaga
tego Definition of Done (DoD #46 „testy pokrywają zmienione zachowanie, przypadki brzegowe i
regresję”, #52 „testy negatywne/bezpieczeństwa”). Przyjęcie DoD śledzi #58, zasady przeglądu #59.

### Jak to robić w praktyce

1. **Dobierz warstwę testu** (im niżej, tym szybciej i taniej):
   - logika skryptów (`wlb-firstboot`, śluza, `wlb-hub-user`, narzędzia CI) → **bats/pytest**
     w `tests/unit/` (etap 4, odpala się na **każdym** PR);
   - zachowanie na żywej VM (hub, spawner, sieć, rsyslog→SIEM, chrony→NTP, Traefik) →
     **akceptacja** w `tests/acceptance-remote.sh` lub migracja w `tests/migration-remote.sh`
     (etap 5, odpala się przy zmianach obrazu).
2. **Oznacz test numerem zgłoszenia** — wpisz `#NN` w tytule testu albo w nagłówku sekcji
   (`@test "... (#NN)"`, `expect_ok "... (#NN)"`, `# --- ... (#NN) ---`). Dzięki temu test trafia
   do mapy [`docs/mapa-testy-zgloszenia.md`](docs/mapa-testy-zgloszenia.md)
   (generowana skryptem `ci/mapa-testy.py`).
3. **Trzymaj test hermetycznie** — bez zależności od zasobów zewnętrznych. Używaj lokalnych
   zaślepek (`tests/syslog_sink.py`, `tests/ntp_sink.py`, `tests/lib/test-pki.sh`) i atrap, tak jak
   istniejące testy; migoczący test to zły test (DoD #56 „determinizm”).
4. **Zaktualizuj dokumentację w tym samym PR** (README/runbook/kontrakt obserwowalności), jeśli
   zmieniasz zachowanie (DoD #115).

### Po dodaniu dokumentu odśwież indeks

Gdy dodajesz, usuwasz, przenosisz plik `docs/**/*.md` albo zmieniasz jego tytuł (`# `), wygeneruj
indeks i dołącz go do PR — etap 1 (`ci/lint.sh`) blokuje nieaktualny `docs/README.md`:

```sh
python3 ci/docs_index.py           # nadpisuje docs/README.md
python3 ci/docs_index.py --check   # 0 = aktualny, 1 = nieaktualny (diff), 2 = błąd wejścia
```

Jeśli inny PR dodający dokument wszedł do `main` przed Twoim, po `git merge origin/main`
uruchom generator ponownie.

### Po dodaniu testu odśwież mapę

```sh
python3 ci/mapa-testy.py   # nadpisuje docs/mapa-testy-zgloszenia.md
```

## Haki gita (wskazane, nie obowiazkowe)

```sh
git config core.hooksPath .githooks   # jednorazowo, w kazdym lokalnym klonie
```

`pre-commit` blokuje commit, jesli w indeksie zostaly nierozwiazane znaczniki konfliktu —
ta sama logika co w etapie 1 (`ci/conflict_markers.py --staged`, skan indeksu, nie dysku).
Hak to tylko wygoda wczesnego alarmu (`--no-verify` go omija); prawdziwa bramka pozostaje
CI: `run_check "znaczniki konfliktu"` w `ci/lint.sh` (#123).

## Etapy CI (skrót)

| Etap | Kiedy | Zakres |
|---|---|---|
| 1–4 (lint, build, security, kontrakt, jednostkowe) | **każdy PR** + nocny/cotygodniowy harmonogram | szybka pętla |
| 5 (integracja + migracja na KVM) | PR sieci/utwardzenia i harnessu; inne na etykietę; push kodu do main | e2e na żywej VM |
| 6a/6b (benchmarki, wdrożenie tymczasowe) | etykieta/`workflow_dispatch` | wydajność, OpenStack |

Nocny pełny build jest obecnie wyłączony w workflow. Harmonogram tygodniowy uruchamia
etapy 1–4. Zmiany sieci/utwardzenia wymagają etapu 5 przed scaleniem (także w merge queue),
pozostałe PR mogą go włączyć etykietą `run-integration`. Zakres ścieżek, kontrakty
oraz ograniczenia dowodów opisuje [kontrakt testów sieci](docs/network-ci.md).

## Publiczne wątki

Repozytorium jest **publiczne** (stan na 2026-12-30): zgłoszenia, komentarze, opisy PR i historia git
są widoczne dla wszystkich. Nie umieszczaj w nich danych osobowych (imion, loginów badaczy, nazw ich
plików). Treści publikowane poza repozytorium (np. zgłoszenia upstream) zatwierdza wcześniej
właściciel projektu.

## Zgłaszanie podatności

Podatności zgłaszaj wyłącznie prywatnie, zgodnie z [`SECURITY.md`](SECURITY.md) — nie przez publiczne
zgłoszenia ani PR-y.
