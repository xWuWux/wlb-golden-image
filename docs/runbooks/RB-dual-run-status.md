# RB-dual-run-status: mostek statusów GitLab → GitHub

**Rola:** operator CI/CD · **Zakres:** WP5 (#25a) · **Status:** kod gotowy, **aktywacja później**.
**Powiązania:** `ci/gitlab_status_bridge.py`, `ci/ci_gitlab.py`, `ci/ci_context.py`, `ci/common.sh`;
aktywacja krok po kroku: [`RB-dual-run-status-aktywacja.md`](RB-dual-run-status-aktywacja.md).

## Cel

W dual-run GitHub pozostaje źródłem prawdy i bramką, ale wynik pipeline'u GitLaba ma być widoczny
przy PR jako **commit status GitHuba**. Mirror zachowuje SHA, więc status mapuje się 1:1; dla
pipeline'u MR GitLab używa merge-commita, dlatego mostek czyta `merge_requests/<iid>` i bierze
`diff_refs.head_sha` (faktyczny HEAD źródła), a nie merge-SHA.

## Kontrakt

| Element | Wartość |
|---|---|
| `context` | `dual-run/gitlab` (jeden kontekst; nie wymagany w branch protection) |
| `state` | `success`, `failure`, `error`, `pending` |
| `target_url` | URL pipeline'u GitLaba |
| SHA | `pipeline.sha` dla gałęzi; `diff_refs.head_sha` dla MR; jawne `--sha` ma pierwszeństwo |

Mapowanie jest **fail-closed**: `success` → `success`, `failed` → `failure`, a `canceled`,
`skipped`, `manual`, `blocked` i nieznany status → `error`. `running`/`pending`/`created` →
`pending`. `skipped` nie jest zielone, bo brak wyniku nie może udawać sukcesu.

## Tryby

- **Dry-run (domyślnie):** `python3 ci/gitlab_status_bridge.py --repo OWNER/REPO --sha SHA`
  albo `--pipeline-json pipeline.json`; wypisuje ładunek, nie woła GitHuba.
- **Offline:** `--pipeline-json` i `--statuses-json` — testy i diagnostyka bez sieci.
- **Post:** `--post` + `GITHUB_TOKEN`; `GITLAB_TOKEN`/`CI_JOB_TOKEN` tylko do odczytu pipeline'u.
- **Wrapper GitLaba:** `ci/dual-run-status.sh --post` używa `ci_run_id` z `ci/common.sh`; nie
  przekazuje `GITHUB_RUN_ID`.

## Aktywacja (poza tym PR)

1. Dodać `GITLAB_TOKEN` jako sekret GitHub Actions (read-only do API GitLaba; project 62).
2. Ustawić `vars.GITLAB_API_URL` i `vars.GITLAB_PROJECT_ID` (domyślnie `62`).
3. Uruchomić ręcznie `.github/workflows/dual-run-status.yml` (`workflow_dispatch`) dla SHA.
4. Po weryfikacji można dodać harmonogram/webhook — **nie w tym PR**.
5. Nie dodawać `dual-run/gitlab` do wymaganych statusów przed cutoverem; GitHub Actions ma
   pozostać jedyną wymaganą bramką.

## Bezpieczeństwo i ograniczenia

- Workflow jest **manualny**; nie ma `workflow_run` ani harmonogramu, więc nie wykonuje kodu z MR.
- Token GitLaba nie jest potrzebny w jobach MR; bridge czyta tylko pipeline/merge request.
- GitHub dopisuje statusy; mostek pomija identyczny wpis dla tego samego `context` (dedupe).
- `skipped`/`manual` są czerwone (`error`) — to celowe, nie błąd mapowania.
- `[Niezweryfikowane]`: dla pipeline'ów MR GitLab może zwrócić inny `head_sha` niż GitHub PR;
  przed aktywacją sprawdzić na realnym MR i ewentualnie wymusić `--sha`.
