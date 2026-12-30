# #25a — retry nieudanych etapów na GitLab (design)

> Propozycja/design. Analiza: agy; recenzja+weryfikacja: claude. **Nie jest to przyjęty ADR.** GitHub ma `ci-retry.yml` (workflow_run); GitLab Free nie ma odpowiednika — ten dokument projektuje zamiennik. Element „retry" w zakresie #25a; parytet WP7.

**Powiązania:** `ci/ci_failures.py`, `ci/ci_gitlab.py`, `ci/dual_run_parity.py`, GitLab !5 (tokeny); #25a, #25.

## 1. Krytyczne odkrycia w kodzie i API tanuki (blokery implementacyjne)

Zweryfikowane na `origin/main f6e0482` + odczyt API tanuki 19.6.1:

1. **Ryzyko nieskończonej pętli retry.** `[Zweryfikowane — claude]` `ci/ci_gitlab.py:124` hardkoduje `"run_attempt": 1`. GitLab **nie zwiększa** `run_attempt` przy `POST .../retry`, a tanuki 19.6.1 `GET /pipelines/:id/jobs?include_retried=true` **nie zwraca klucza `retried`** (empirycznie: `.[0] | has("retried") == false`). Jedyny pewny sygnał wcześniejszego retry to **duplikat `job["name"]`** w `?include_retried=true` (`Counter(name) >= 2`). Bez poprawki skaner/cron ponawiałby w nieskończoność. <!-- doc-citations:ignore (snapshot f6e0482; na main run_attempt jest w :249) -->
2. **Ślepota na INFRA z guard/sieci.** `ci/ci_gitlab.py:217-219` `annotations()` zwraca `[]` na GitLabie → `ci_failures.py` widzi tylko `failure_reason=="runner_system_failure"` (+ `stuck_or_timeout_failure`→timeout). Awaria z `ci/guard.sh` (rc 75 INFRA) lub HTTP 502/503 z `integration.sh` ma na GitLabie `failure_reason="script_failure"` → dziś traktowane jako „test" (**bezpieczne przed maskowaniem**, ale brak auto‑retry HTTP/guard‑INFRA, dopóki nie czytamy artefaktu `guard.jsonl`).
3. **Brak bridges.** Etap‑5 jest w child pipeline (10018/10034). `ci/ci_gitlab.py` nie rozwija bridges → parent widzi tylko bridge job `etap-5`, nie rzeczywisty `failure_reason` z `build-base`/`integration`.

## 2. Porównanie opcji wyzwalacza (GitLab Free 19.6.1)

| Opcja | Feasibility Free | Token | Ryzyko |
|---|---|---|---|
| (a) **Scheduled pipeline** (cron ~15 min, `rules: schedule && WLB_RETRY_SCAN==1`, na chronionym main) | TAK (`pipeline_schedules` na Free) | PAT `api`, rola **Developer**, protected+masked — działa na chronionym main, ponawia też MR **bez** dawania tokenu do MR | opóźnienie (interwał); wymaga naprawy `run_attempt`/`include_retried` + bridges |
| (b) Webhook (Pipeline events → odbiornik HTTP w GUMed) | CZĘŚCIOWE — hook na Free, ale wymaga zewn. usługi | X‑Gitlab‑Token + PAT `api` poza GitLabem | nowy serwis (SPOF, utrzymanie, auth) |
| (c) `.post` self‑retry w tym pipeline | **NIEAKCEPTOWALNE** | — | w MR token `api` protected niedostępny; `protected=false` wystawiłby zapis repo/tag każdemu MR; pipeline nadal „running" → wyścig; przy padzie runnera `.post` może nie dojechać |
| (d) Manual (UI Retry / `when: manual` / CLI) | TAK, bez nowego sekretu | — (Developer w UI) | brak automatyzacji w nocy, brak parytetu z `ci-retry.yml` |
| (+) **Natywne `retry:`** w `.gitlab-ci.yml` (`{max:1, when:[runner_system_failure, api_failure, scheduler_failure]}`) | TAK, natychmiast, main+MR, **bez tokenu** | — | twarde `max=1`, NIGDY `script_failure`/timeout/OOM; nie sprawdza pipeline mieszanego ani nie daje raportu parytetu — ale odcina ~90% zerwań runnera w sekundach |

## 3. Token (least privilege, rozdział od !5/#4)

- Minimalny scope dla `POST /projects/:id/pipelines/:id/retry`: **`api`** (`read_api` z !5/#4 ani `write_repository` **nie wystarcza**; Free PAT nie ma węższego `write_pipelines`). Rola: **Developer** (nie Maintainer).
- Osobny **Project Access Token** `wlb-ci-retry` → zmienna `GITLAB_RETRY_TOKEN` (protected+masked, expiry ≤ 12 m), **nigdy** mieszany z `GITLAB_TOKEN` (read_api) ani `GITLAB_RELEASE_TOKEN`. Dostępny tylko na chronionym main, nigdy w MR.
- Punkt do dopisania dla Konrada (powiązany z !5), z **wyraźnym zakazem** podnoszenia `GITLAB_TOKEN` z `read_api` na `api`.

## 4. Kontrakt z `ci/dual_run_parity.py`

- `PARITY_JOBS` (`ci/dual_run_parity.py:188-197`): retry ma dziś `wp3_implemented=False, github_only=True`. Po flipie na `True`/`False`:
  - w zwykłym pipeline (GH retry=skipped, GL bez joba retry‑scan w tym pipeline) `_classify_parity:792` dałoby **MISSING** → potrzebna flaga `gl_rules_gated=True` (SKIP); dla jawnego porównania przebiegów retry dodać w harnessie `--gl-extra-pipeline-id` (analog `--gh-extra-run-id`), by nie było FAIL przy `:808-810`.
- Test E2E (anty‑maskowanie):
  1. `script_failure` / OOM 137 / TIMEOUT 124 → `classify_job=test/oom/timeout`, **ZERO** retry;
  2. `runner_system_failure` → dokładnie **1** POST retry; druga runda wykrywa duplikat nazwy w `jobs?include_retried=true` → **STOP**;
  3. mieszany (1 `runner_system_failure` + 1 `script_failure`, także przez child bridges) → `should_retry=False`.

## 5. Rekomendacja

**HYBRYDA:**
1. **Natywne `retry: {max:1, when:[runner_system_failure, api_failure, scheduler_failure]}`** w `.gitlab-ci.yml` — natychmiast, main+MR, zero sekretów. (Wejdzie z serializowaną zmianą YAML, obok 6a.)
2. **Lekki scheduled job `retry-scan`** na chronionym main (co 15 min) — z poprawkami `run_attempt`/`include_retried` + bridges w `ci_gitlab.py` i osobnym `GITLAB_RETRY_TOKEN`.

## 6. Draft kryteriów akceptacji

1. **Anty‑maskowanie:** żadna porażka test/OOM/timeout/cancelled ani pipeline mieszany (infra+test) nigdy nie dostaje retry.
2. **Twardy limit 1:** ponowne wywołanie widzi duplikat w `?include_retried=true` (`run_attempt>=2`) i przerywa.
3. **Token:** `GITLAB_RETRY_TOKEN` (`api`, Developer, protected+masked) oddzielony od `read_api` `GITLAB_TOKEN`, niedostępny w MR.
4. **Child pipelines:** poprawna diagnoza/retry przez bridges dla etap‑5 (build‑base/integration).
5. **Parytet i testy:** testy jednostkowe dla `include_retried` (brak klucza `retried`), pipeline mieszanego i bridges + aktualizacja `dual_run_parity.py` (`wp3_implemented=True`) + 1 test E2E.
