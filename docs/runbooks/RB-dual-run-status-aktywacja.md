# RB-dual-run-status-aktywacja: włączenie mostka statusów GitLab → GitHub

**Rola:** operator CI/CD · **Zakres:** WP5 (#25a), element „status” w GitLab issue #5
**Powiązane:** [`RB-dual-run-status.md`](RB-dual-run-status.md) (kontrakt mostka), `RB-cutover-gitlab.md`, `RB-runnery-testy.md`, `docs/ochrona-galezi.md`
**Ostatnia weryfikacja:** 2026-12-15, `origin/main` = `3c1bc8a`, GitLab `tanuki.gumed.edu.pl` 19.6.1 Free, projekt 62; GitHub `xWuWux/wlb-golden-image`. **Zakres: docs — nie zmieniano workflow, `.gitlab-ci.yml` ani ustawień repo.**

> **Cel:** wynik pipeline'u GitLaba ma być widoczny przy commicie/PR na GitHubie jako
> **commit status** o kontekście `dual-run/gitlab`. Mostek jest **informacyjny**: GitHub Actions
> pozostaje jedyną wymaganą bramką do cutoveru (`docs/runbooks/RB-runnery-testy.md:104-105`,
> `docs/runbooks/RB-cutover-gitlab.md:10-11`).
>
> **Status:** kod gotowy i przetestowany offline. **Sieć potwierdzona** (§0.1): tanuki odpowiada
> z hostowanego runnera GitHub Actions; self-hosted runner **nie jest** potrzebny. Aktywacja czeka
> na **decyzję o sekrecie GitHub** (admin repo vs. osoba z prawem `secrets: write`) i dodanie
> `GITLAB_TOKEN` + dwóch zmiennych. Ten runbook opisuje włączenie **ręcznego** wariantu
> `workflow_dispatch`; wariant automatyczny z GitLaba jest odroczony.

---

## 0. Bramka gotowości — sprawdź przed pierwszym uruchomieniem

- [ ] token GitLaba ma scope **`read_api`**, należy do członka projektu 62 (Reporter lub wyżej) i nie wygasł;
  może to być istniejący `GITLAB_TOKEN` projektu 62 (jeśli znasz jego wartość) albo **osobny** token mostka;
- [ ] **decyzja:** kto dodaje sekret GitHub — admin repo czy osoba z prawem `secrets: write` (wartości nie wklejać do issue/PR);
- [ ] sekret GitHub **`GITLAB_TOKEN`** istnieje w repo `xWuWux/wlb-golden-image`;
- [ ] zmienne GitHub **`GITLAB_API_URL`** i **`GITLAB_PROJECT_ID`** istnieją (albo świadomie polegasz na defaultach z kodu);
- [x] **sieć potwierdzona** — tanuki odpowiada z hostowanego runnera GitHub Actions (§0.1); self-hosted runner niepotrzebny;
- [ ] SHA, dla którego chcesz wysłać status, **istnieje na GitLabie** (mirror go przeniósł);
- [ ] dla tego SHA istnieje pipeline GitLaba **albo** znasz jego `pipeline_id`;
- [ ] workflow jest uruchamiany z **`main`**, nie z gałęzi z nieznanym kodem;
- [ ] `dual-run/gitlab` **nie** jest wpisany w required status checks (ruleset 26372851);
- [ ] w issue #5 jest miejsce na dowód aktywacji (run URL, status URL, data, owner/expiry tokenu).

Jeśli którykolwiek punkt nie jest spełniony, **nie uruchamiaj** `--post`: mostek jest fail-closed i
może wysłać `error` na zły commit.

### 0.1. Potwierdzona osiągalność tanuki z GitHub Actions

Sonda `tanuki-reachability.yml` (PR #478, merge `9e00908`) uruchomiona z **hostowanego** runnera
GitHub Actions potwierdziła, że tanuki jest osiągalne:

| Element | Wynik |
|---|---|
| Workflow | `.github/workflows/tanuki-reachability.yml:18-28` (jednorazowa sonda `workflow_dispatch`) |
| Przebieg | [run 49310939139](https://github.com/xWuWux/wlb-golden-image/actions/runs/49310939139), job `probe` — **success** |
| DNS | `tanuki.gumed.edu.pl` → **`153.19.76.91`** |
| HTTP | `GET /api/v4/version` → **`401`** bez tokenu (nie `000`/timeout) |
| Runner | hosted `ubuntu-latest`; egress `172.191.175.11` (adres runnera, nie tanuki) |
| Werdykt | **REACHABLE** — `401` oznacza „wymaga tokenu”, nie blokadę sieci |

**Wniosek:** mostek może czytać API GitLaba z `ubuntu-24.04`/`ubuntu-latest`; **nie** potrzeba
self-hosted runnera ani tunelu. `401` z sondy jest oczekiwane — z `GITLAB_TOKEN` (`read_api`) ten
sam endpoint zwraca `200`. Sonda była jednorazowa; nie zostawiaj jej jako stałego workflow, chyba że
chcesz monitorować osiągalność (wtedy osobna decyzja).

---

## 1. Co istnieje

| Element | Rola | Źródło |
|---|---|---|
| `.github/workflows/dual-run-status.yml` | ręczny workflow GitHub Actions: wejścia `sha` (wymagane) i `pipeline_id` (opcjonalne); `permissions: statuses: write`; uruchamia bridge | `.github/workflows/dual-run-status.yml:1-45` |
| `ci/gitlab_status_bridge.py` | mapowanie statusu GitLaba → GitHub commit status; dry-run domyślnie; `--post` aktywuje zapis; dedupe po `context` | `ci/gitlab_status_bridge.py:1-214` |
| `ci/dual-run-status.sh` | wrapper dla **strony GitLaba**: bierze `ci_run_id` z `ci/common.sh` i woła bridge; działa tylko na GitLabie | `ci/dual-run-status.sh:1-9` |
| `ci/ci_gitlab.py` | klient GitLaba: `GITLAB_TOKEN` ma pierwszeństwo przed `CI_JOB_TOKEN`; domyślny projekt 62 i URL tanuki | `ci/ci_gitlab.py:21-22,149-185,213-224` |
| `RB-dual-run-status.md` | kontrakt: `context=dual-run/gitlab`, mapowanie fail-closed, tryby dry-run/offline/post | `RB-dual-run-status.md:13-42` |
| `tests/unit/test_gitlab_status_bridge.py` | testy mapowania, SHA dla MR, dedupe i dry-run | `tests/unit/test_gitlab_status_bridge.py:18-53` |
| GitHub ruleset 26372851 | wymaga tylko `Gotowe do code review`; `strict=false`; brak `dual-run/gitlab` | `docs/ochrona-galezi.md:3`; odczyt API 2026-12-14 |

### 1.1. Przepływ

```text
GitHub PR/commit (SHA)
        │
        ├─ GitHub Actions: workflow_dispatch (sha, opcjonalnie pipeline_id)
        │        │
        │        └─ ci/gitlab_status_bridge.py
        │                 │  GET /projects/62/pipelines?sha=...   (GITLAB_TOKEN, read_api)
        │                 │  albo GET /projects/62/pipelines/<id>
        │                 │  dla MR: GET /projects/62/merge_requests/<iid> → diff_refs.head_sha
        │                 ▼
        │           GitHub commit status: context=dual-run/gitlab
        │           state=success|failure|error|pending, target_url=pipeline
        │
        └─ GitLab pipeline (mirror; ten sam SHA)
```

**Ważne:** dla pipeline'u MR GitLab używa merge-commita; bridge bierze `diff_refs.head_sha`
(`ci/gitlab_status_bridge.py:81-102`). Workflow zawsze przekazuje `--sha`, więc jawny SHA ma
pierwszeństwo — mostek **nie sprawdza**, czy `--sha` równa się SHA pipeline'u. To jest zaufanie do
wywołującego; patrz §7.

---

## 2. Czego brakuje (stan 2026-12-15)

| Element | Stan | Skutek / gdzie dodać |
|---|---|---|
| GitHub secret `GITLAB_TOKEN` | **brak** (0 sekretów w repo) | bridge nie odczyta prywatnego projektu 62 → 401; GitHub → Settings → Secrets and variables → Actions → Secrets |
| GitHub vars `GITLAB_API_URL`, `GITLAB_PROJECT_ID` | **brak** (0 zmiennych) | bez nich działają defaulty `https://tanuki.gumed.edu.pl/api/v4` i `62`, ale konfiguracja jest niejawna; GitHub → Settings → Variables |
| GitLab `GITLAB_TOKEN` (projekt 62) | **jest** — masked+protected; dodany przez Konrada (issue #5) | można go użyć dla mostka, jeśli znasz wartość; inaczej utwórz **osobny** token `read_api` (nie mieszaj z tokenem retry/release) |
| GitLab `GITLAB_RETRY_TOKEN` | **jest** — osobny token retry (WP5/#476) | **nie** używać go do mostka statusów; mostek ma czytać tylko pipeline/MR |
| GitLab `GITHUB_TOKEN` (`statuses:write` / `repo:status`) | **brak** | potrzebny **tylko** dla ścieżki B (`ci/dual-run-status.sh --post` w GitLab CI); GitLab projekt 62 → Settings → CI/CD → Variables |
| job w `.gitlab-ci.yml` wołający `ci/dual-run-status.sh --post` | **brak**; `git grep` w `.gitlab-ci.yml` → 0 trafień | ścieżka B; `.gitlab-ci.yml` (osobny PR, poza tym runbookiem) |
| automatyczny trigger | **brak** — workflow ma tylko `workflow_dispatch`; nie ma `workflow_run` ani harmonogramu | `.github/workflows/dual-run-status.yml:7-15` |
| required check `dual-run/gitlab` | **celowo nieobecny**; ruleset wymaga tylko `Gotowe do code review` | ruleset 26372851 — nie zmieniać przed cutoverem |

**Odczyt runtime 2026-12-15:**

- GitHub repo: `actions/secrets.total_count=0`, `actions/variables.total_count=0`, `environments.total_count=0`;
- workflow `Dual-run GitLab status` jest `active`, ale `gh run list --workflow=dual-run-status.yml` → **0 przebiegów**;
- GitLab projekt 62: `GITLAB_TOKEN` i `GITLAB_RETRY_TOKEN` są (masked+protected), obok
  `IPCMC_LOKI_WLB_CI_TOKEN`, `OTEL_EXPORTER_OTLP_*`, `WLB_CHANNEL_GATING`, `WLB_LYNIS_*`;
  `protected_tags` zawiera `v*`; merge gate (`only_allow_merge_if_pipeline_succeeds=true`) jest włączony;
- **nadal brakuje** sekretu GitHub `GITLAB_TOKEN` i zmiennych GitHub — to jedyny bloker ścieżki A;
- GitLab issue #5 (WP-C/G2a) opisuje te elementy; `GITHUB_TOKEN` po stronie GitLaba pozostaje
  „odroczony” (ścieżka B).

---

## 3. Ścieżka A (rekomendowana): `workflow_dispatch` na GitHubie

Ta ścieżka **nie wymaga zmian w GitLabie** ani w `.gitlab-ci.yml`. Wystarczy token read-only po
stronie GitLaba i dwa ustawienia w GitHubie.

### 3.1. Przygotuj token GitLaba

Projekt 62 **ma już** `GITLAB_TOKEN` (masked+protected) używany przez telemetrię. Masz dwie opcje:

1. **Reuse** — jeśli znasz wartość tego tokena i ma on `read_api` oraz ważne expiry, użyj go jako
   sekretu GitHub. Nie twórz wtedy drugiego tokena.
2. **Osobny token mostka** — **project access token** projektu 62, rola **Reporter** (albo Developer),
   scope **`read_api`**, expiry ≤ 12 miesięcy, opis `wlb-status-bridge`. Mniejszy blast radius i
   niezależna rotacja.

**Nie** używaj `GITLAB_RETRY_TOKEN` (token retry ma inne przeznaczenie) ani tokenu release.
`CI_JOB_TOKEN` też nie wystarczy: projekt 62 ma `ci_job_token_scope_enabled=false` i
niepotwierdzony `READ_PIPELINES` (issue #5, sekcja 5).

Test tokenu (bez zdradzania wartości w logu):

```bash
export GITLAB_TOKEN='<wartość>'
curl --fail --silent --show-error \
  --header "PRIVATE-TOKEN: ${GITLAB_TOKEN}" \
  "https://tanuki.gumed.edu.pl/api/v4/projects/62/pipelines?per_page=1" \
  | jq 'length'
```

Oczekiwane `1` (albo `0`, jeśli projekt nie ma jeszcze pipeline'ów — ważne, że nie ma 401/403).
Jeśli token jest project access tokenem, jego wartość jest widoczna tylko raz — zapisz ją w
menedżerze sekretów, nie w issue.

### 3.2. Dodaj sekret i zmienne w GitHubie

Sekret (wartość wklej interaktywnie; nie zostawiaj jej w historii powłoki):

```bash
gh secret set GITLAB_TOKEN --repo xWuWux/wlb-golden-image
```

Zmienne:

```bash
gh variable set GITLAB_API_URL --repo xWuWux/wlb-golden-image \
  --body 'https://tanuki.gumed.edu.pl/api/v4'
gh variable set GITLAB_PROJECT_ID --repo xWuWux/wlb-golden-image \
  --body '62'
```

Weryfikacja:

```bash
gh secret list --repo xWuWux/wlb-golden-image
gh variable list --repo xWuWux/wlb-golden-image
```

Oczekiwane: `GITLAB_TOKEN` na liście sekretów; obie zmienne na liście. Wartości nie są pokazywane.

> **Wariant twardszy (opcjonalny):** zamiast sekretu repo trzymaj `GITLAB_TOKEN` w **GitHub
> Environment** (Settings → Environments → np. `wlb-status-bridge`) z regułą „deployment branches:
> main” (+ opcjonalnie required reviewers) i dodaj `environment:` do joba workflow. Wtedy dispatch
> z innej gałęzi nie dostanie sekretu, bo regułę egzekwuje GitHub, a nie kod z dispatchowanego refa.
> To wymaga zmiany `.github/workflows/dual-run-status.yml` (osobny PR); dziś `environments=0`, więc
> ścieżka domyślna to sekret repo + rygor `--ref main` (§7).

> **Uwaga:** workflow używa `${{ secrets.GITLAB_TOKEN }}` i `${{ vars.GITLAB_* }}`
> (`.github/workflows/dual-run-status.yml:31-39`). `GITHUB_TOKEN` w tym workflow to wbudowany
> `github.token` z `permissions: statuses: write` — **nie** dodawaj go jako sekretu.

### 3.3. Znajdź SHA i pipeline

```bash
SHA=$(git rev-parse origin/main)   # SHA maina z GitHuba (nie lokalnego HEAD — możesz być na innej gałęzi)
glab api "projects/62/repository/commits/${SHA}" | jq -r '.short_id'   # 404 = mirror jeszcze nie doszedł
glab api "projects/62/pipelines?sha=${SHA}&per_page=5" \
  | jq -r '.[] | [.id,.status,.ref,.web_url] | @tsv'
```

- Jeśli commit jest `404`: poczekaj na mirror (harmonogram mirrora: `7,37 * * * *`, czyli ≤30 min;
  `RB-migracja-gitlab.md:46`) i sprawdź ponownie.
- Jeśli pipeline'ów jest kilka, wybierz **najnowszy** (`sort=desc`); nie wysyłaj statusu starego
  pipeline'u po nowszym — nadpisałby najnowszy status (bridge nie ma guardu na kolejność).
- Jeśli znasz `pipeline_id`, możesz pominąć wyszukiwanie po SHA.

### 3.4. Dry-run (bez zapisu)

**Offline, bez tokenu i sieci** — najszybszy test mapowania:

```bash
cat > /tmp/pipeline.json <<'JSON'
{"id":9232,"sha":"deadbeef","ref":"main","status":"success","web_url":"https://tanuki.example/pipelines/9232"}
JSON
python3 ci/gitlab_status_bridge.py \
  --repo xWuWux/wlb-golden-image \
  --pipeline-json /tmp/pipeline.json
```

Oczekiwane: `"dry_run": true`, `"posted": false`, `payload.context="dual-run/gitlab"`.
Dla `"status":"skipped"` payload ma `state="error"` — to celowe (`ci/gitlab_status_bridge.py:35-51`).

**Z żywym API GitLaba** (wciąż bez zapisu do GitHuba):

```bash
GITLAB_TOKEN='<wartość>' python3 ci/gitlab_status_bridge.py \
  --repo xWuWux/wlb-golden-image \
  --sha "${SHA}" \
  --gitlab-url 'https://tanuki.gumed.edu.pl/api/v4' \
  --project-id 62
```

Oczekiwane: ten sam `payload`, `"dry_run": true`. Jeśli `brak pipeline'u GitLaba dla SHA` — patrz §6.

### 3.5. Pierwsze uruchomienie (workflow_dispatch) i weryfikacja

**To nie jest dry-run.** Workflow zawsze woła bridge z `--post`
(`.github/workflows/dual-run-status.yml:41`), więc dispatch **publikuje** commit status. Prawdziwy
dry-run to §3.4 (CLI bez `--post`) — wykonaj go najpierw.

```bash
# Wariant 1: bez pipeline_id — bridge wybierze najnowszy pipeline dla SHA
gh workflow run dual-run-status.yml \
  --repo xWuWux/wlb-golden-image \
  --ref main \
  -f sha="${SHA}"

# Wariant 2: ze znanym pipeline_id
PIPELINE_ID="9232"
gh workflow run dual-run-status.yml \
  --repo xWuWux/wlb-golden-image \
  --ref main \
  -f sha="${SHA}" \
  -f pipeline_id="${PIPELINE_ID}"
```

`pipeline_id` jest opcjonalny — wariant 1 wybiera najnowszy pipeline dla SHA.

**Zawsze `--ref main`.** GitHub ładuje definicję workflow **z refa dispatchu** i wykonuje jej kroki
`run:` (w tym ten z `GITLAB_TOKEN`) niezależnie od `actions/checkout`
(`.github/workflows/dual-run-status.yml:27`) — checkout **nie** jest mechanizmem ochrony.
Uruchomienie z cudzej gałęzi wykonałoby jej kod z sekretem; realna bramka to GitHub Environment
albo organizacyjny zakaz dispatchu z innych refów — patrz §7.

### 3.6. Obserwuj i zweryfikuj

```bash
gh run list --workflow=dual-run-status.yml --repo xWuWux/wlb-golden-image --limit 1
gh run watch <RUN_ID> --repo xWuWux/wlb-golden-image
```

W logu joba szukaj JSON-a:

```json
{
 "sha": "<SHA>",
 "pipeline_id": 9232,
 "status": "success",
 "payload": {
  "state": "success",
  "context": "dual-run/gitlab",
  "description": "GitLab pipeline #9232: success",
  "target_url": "https://tanuki.gumed.edu.pl/.../pipelines/9232"
 },
 "posted": true,
 "dry_run": false
}
```

Status na GitHubie:

```bash
gh api "repos/xWuWux/wlb-golden-image/commits/${SHA}/statuses?per_page=100" \
  | jq -r '.[] | select(.context=="dual-run/gitlab")
           | [.state,.description,.target_url,.created_at] | @tsv'
```

Oczekiwane: jeden wpis `success` (albo `failure`/`error` dla odpowiedniego pipeline'u), a
`target_url` wskazuje pipeline GitLaba.

### 3.7. Sprawdź dedupe i rerun

Uruchom workflow drugi raz dla tego samego SHA i pipeline'u. Oczekiwane: `"posted": false` —
`should_post` nie dopisuje identycznego statusu (`ci/gitlab_status_bridge.py:105-111`). GitHub
i tak przechowuje historię statusów; dedupe tylko ogranicza śmieci.

Jeśli pipeline się zmienił (np. rerun GitLaba), uruchom workflow ponownie — `target_url`/`state` się
zmienią i status zostanie dopisany.

### 3.8. Test mapowania failure (opcjonalny, ale zalecany)

Wskaż `pipeline_id` pipeline'u, który zakończył się `failed`, `canceled` albo `skipped`:

- `failed` → `failure`;
- `canceled`/`skipped`/`manual`/`blocked` → `error`;
- `running`/`pending` → `pending`.

Oczekiwane: status na GitHubie ma odpowiedni stan, a nie „zielono”. To jest kontrakt fail-closed
(`ci/gitlab_status_bridge.py:35-51`, `docs/runbooks/RB-dual-run-status.md:22-24`).

### 3.9. Dowód do issue #5

Do issue #5 (sekcja „Mostek statusów”) dopisz:

- URL przebiegu `workflow_dispatch`;
- SHA i `pipeline_id`;
- wynik `gh api .../statuses` (state, context, target_url);
- informację, że `dual-run/gitlab` **nie** jest required;
- owner i expiry tokenu (bez wartości).

---

## 4. Ścieżka B (odroczona): job w GitLab CI

Ta ścieżka jest opisana w issue #5 jako „GitLab → GitHub (status write), odroczone”. Nie jest
potrzebna do ręcznej aktywacji z §3.

### 4.1. Czego wymaga

| Element | Wartość |
|---|---|
| Zmienna GitLab | `GITHUB_TOKEN` — masked + protected; fine-grained PAT z „Commit statuses: Read and write” na `xWuWux/wlb-golden-image` (klasyczny PAT: `repo:status`) |
| Job | `.post` **z zewnętrznym triggerem** (webhook po zakończeniu albo wyliczenie stanu z jobów — patrz niżej) albo ręczny job w `.gitlab-ci.yml`, który woła `ci/dual-run-status.sh --repo xWuWux/wlb-golden-image --post` |
| Token do odczytu GitLaba | `GITLAB_TOKEN` (`read_api`) albo potwierdzony `CI_JOB_TOKEN` z `READ_PIPELINES`; dziś `ci_job_token_scope_enabled=false` (issue #5, sekcja 5) |
| Zakres refów | tylko chronione refy / `main`; nie MR z fork/internal PR |

> **Ograniczenie ścieżki B (potwierdzone w review):** `ci/dual-run-status.sh:9` przekazuje
> `--pipeline-id "$(ci_run_id)"`, a `ci_run_id` w GitLabie to `CI_PIPELINE_ID` **bieżącego** pipeline'u
> (`ci/common.sh:53-54`). Każdy job wewnątrz pipeline'u — także w stage `.post` — widzi pipeline
> o statusie `running` (pipeline kończy się dopiero po wszystkich jobach). Bridge zmapuje to na
> `pending` (`ci/gitlab_status_bridge.py:37-51`) i **nigdy** nie poprawi na `success`/`failure`, bo po
> `.post` nie ma już żadnego joba. Sama zmiana stage'a na `.post` **nie wystarcza**.
>
> Ścieżka B wymaga jednego z:
> 1. **zewnętrznego webhooka** GitLaba (`Pipeline events`) po zakończeniu pipeline'u — woła bridge
>    z finalnym `pipeline_id`, gdy status jest już `success`/`failed`;
> 2. **wyliczenia stanu z jobów** (`GET /projects/:id/pipelines/:id/jobs` + własne mapowanie) zamiast
>    `pipeline.status` — wtedy job w `.post` może policzyć wynik z zakończonych jobów;
> 3. **job poza pipeline'em** (scheduled retry-scan albo osobny projekt), który odczyta **zamknięty**
>    pipeline.

### 4.2. Dlaczego odroczone

- ścieżka A już działa bez zmian w GitLabie; B dodaje **write token do GitHuba** po stronie GitLaba;
- `ci/dual-run-status.sh` nie jest podpięty w `.gitlab-ci.yml` (0 trafień), więc trzeba zaprojektować
  job, reguły i kolejność względem `telemetry`;
- job wewnątrz pipeline'u nie zna finalnego statusu (patrz ograniczenie w §4.1): potrzebny webhook
  po zakończeniu albo wyliczanie stanu z jobów; przy `CI_JOB_TOKEN` bez `READ_PIPELINES` i tak
  potrzebny jest PAT, czyli kolejna zmienna i rotacja;
- mostek nie może działać na MR z niezaufanego źródła (token write); trzeba ograniczyć do
  protected refs i `when: manual` albo `.post`.

**Kiedy włączyć B:** gdy chcesz statusy **automatycznie** (bez ręcznego dispatchu) albo po cutoverze
miałby to być mostek w drugą stronę. Wtedy B jest sensowne, ale nadal **nie** jako required check,
dopóki nie ma SLA i automatycznego triggera.

---

## 5. Dlaczego NIE dodawać `dual-run/gitlab` do required checks przed cutoverem

Obecny ruleset 26372851 wymaga **jednego** kontekstu: `Gotowe do code review`
(`docs/ochrona-galezi.md:3`; odczyt API: `strict_required_status_checks_policy=false`). Dodanie
`dual-run/gitlab` przed cutoverem zamieniłoby informacyjny sygnał w bramkę merge'a i złamało
założenie dual-run.

| Powód | Co by się stało | Źródło |
|---|---|---|
| Workflow jest **manualny** | większość PR-ów nie ma statusu → GitHub czeka na „Expected” i blokuje merge | `.github/workflows/dual-run-status.yml:7-15` |
| Mirror ma **opóźnienie ≤30 min** | SHA z PR-a może jeszcze nie mieć pipeline'u w GitLabie → bridge zwraca błąd, status nie powstaje | `docs/runbooks/RB-migracja-gitlab.md:46`; harmonogram `7,37 * * * *` |
| Mapowanie jest **fail-closed** | `skipped`/`manual`/`canceled` → `error`; pipeline dokumentacyjny albo pominięty etap zablokuje PR, mimo zielonego GitHub Actions | `ci/gitlab_status_bridge.py:35-51` |
| Dual-run ma **jedną bramkę** | GitHub Actions jest jedyną wymaganą bramką; GitLab to parytet/diagnostyka | `docs/runbooks/RB-runnery-testy.md:104-105`, `docs/runbooks/RB-cutover-gitlab.md:10-11` |
| GitLab jest **self-hosted** | awaria tanuki, runnera KVM albo wygaśnięcie tokenu blokuje **wszystkie** merge'e na GitHubie | projekt 62 private; token expiry |
| Brak **auto-odświeżania** | status to migawka; po rerunie pipeline'u nikt go nie odświeży, a stary `error`/`pending` może wisieć | workflow tylko `workflow_dispatch` |
| Cutover **odwraca role** | po przełączeniu to GitLab ma być źródłem prawdy; required check na GitHubie przestaje mieć sens | `docs/runbooks/RB-cutover-gitlab.md:122-145` |

**Uwaga (2026-12-15):** GitLab ma już włączony merge gate
(`only_allow_merge_if_pipeline_succeeds=true`), ale to działa **po stronie GitLaba**. Nie zastępuje
required check GitHuba i nie zmienia zasady dual-run: na GitHubie nadal wymagane jest tylko
`Gotowe do code review`.

**Co robić zamiast tego:**

1. Trzymaj `dual-run/gitlab` jako status **informacyjny**; używaj go do wykrywania rozjazdów
   parytetu (WP7), nie do blokowania merge'a.
2. Jeśli chcesz przetestować required check, zrób to na **osobnym rulesecie/gałęzi testowej**, nigdy
   na `main` w dual-run.
3. Włącz required check dopiero po cutoverze, gdy:
   - GitLab jest źródłem prawdy,
   - pipeline'y tagów/MR są automatyczne i mają SLA,
   - token ma właściciela i rotację,
   - issue #5 / #260 jest zamknięte,
   - `RB-cutover-gitlab.md` G3 jest zaliczona.

---

## 6. Rollback i troubleshooting

| Objaw | Prawdopodobna przyczyna | Działanie |
|---|---|---|
| Workflow nie startuje / brak na liście | workflow nie jest na `main` albo brak uprawnień do dispatchu | sprawdź `gh workflow list`; uruchom z `--ref main` |
| `401` z GitLaba | brak/expired `GITLAB_TOKEN`, zły scope, brak członkostwa w projekcie 62 | utwórz nowy token `read_api`, zaktualizuj sekret GitHub |
| `403` z GitLaba | token bez dostępu do prywatnego projektu albo restricted | dodaj token jako membera projektu 62 (Reporter) |
| `404` projektu | zły `GITLAB_PROJECT_ID`/URL | ustaw `62` i `https://tanuki.gumed.edu.pl/api/v4` |
| `brak pipeline'u GitLaba dla SHA` | mirror jeszcze nie doszedł albo pipeline nie powstał | poczekaj ≤30 min; sprawdź commit w GitLabie; podaj `pipeline_id` |
| `pipeline MR wymaga --sha` | uruchomienie bez `--sha` dla pipeline'u MR | zawsze podawaj `sha` (workflow wymaga) |
| `403` z GitHuba (ścieżka B) | `GITHUB_TOKEN` bez `statuses:write`/`repo:status` | popraw scope fine-grained PAT |
| Status jest na złym commicie | jawny `--sha` nie zgadzał się z pipeline'em; bridge tego nie sprawdza | zweryfikuj `sha` w logu; opublikuj poprawny status na właściwym SHA |
| Status się nie zmienia po rerunie | dedupe: identyczny `state`/`description`/`target_url` | zmień pipeline (nowy `target_url`) albo użyj nowego `pipeline_id`; nie próbuj „usuwać” statusu |
| `skipped` daje `error` | fail-closed — celowe | użyj pipeline'u, który naprawdę się wykonał; nie zmieniaj mapowania bez decyzji |
| Token wygasł | expiry | rotacja: nowy token → sekret GitHub → unieważnij stary; powtórz test |

**Rollback aktywacji:** usuń sekret `GITLAB_TOKEN` i zmienne GitHub — workflow przestanie pisać
statusy. Statusy już wysłane zostają w historii GitHuba (nie da się ich usunąć); kolejny status z
tym samym `context` nadpisuje tylko „najnowszy” w UI. Nie zmieniaj rulesetu, jeśli go nie zmieniałeś.

---

## 7. Bezpieczeństwo i utrzymanie

- **Least privilege:** token GitLaba `read_api` (nie `api`); token GitHub (ścieżka B) tylko
  `statuses:write`/`repo:status`; żaden token nie może być w logach.
- **Workflow dispatch z niezaufanego refa:** GitHub uruchamia definicję workflow **z refa dispatchu**
  i wykonuje jej kroki `run:` przed `actions/checkout` (`.github/workflows/dual-run-status.yml:27`),
  więc `with: ref: ...` w checkoutcie **nie chroni** sekretu. Osoba z write może uruchomić workflow
  z gałęzi i wyeksponować `GITLAB_TOKEN`. Realna ochrona: przenieś `GITLAB_TOKEN` do **GitHub
  Environment** z regułą „deployment branches: main” (+ opcjonalnie required reviewers) i usuń sekret
  repo; alternatywnie organizacyjny zakaz dispatchu z innych refów. Dziś environments=0 — do
  zrobienia przed szerszym udostępnieniem.
- **Token GitLaba w GitHubie:** repo jest publiczne, ale sekrety są dostępne tylko dla workflowów
  repo; nie używaj `pull_request_target` z tym sekretem. Nie loguj `env`.
- **MR-y:** bridge czyta `diff_refs.head_sha` tylko, gdy nie ma jawnego `--sha`; workflow zawsze
  przekazuje SHA. Nie uruchamiaj mostka dla MR z forka bez weryfikacji SHA.
- **Rotacja:** project access token ma expiry; zapisz ownera i datę w issue #5. Przy rotacji
  zaktualizuj GitHub secret i (jeśli używane) GitLab `GITLAB_TOKEN`.
- **Dwa tokeny czy jeden:** issue #5 zakłada jeden read-only token dla telemetrii i mostka. Jeśli
  chcesz mniejszy blast radius, użyj **osobnych** project access tokens o tym samym scope; wtedy
  rotujesz je niezależnie.
- **Prywatny GitLab:** token musi należeć do członka projektu 62; anonimowy dostęp nie działa.

---

## 8. Cutover — kiedy odwrócić bramkę

Po zaliczeniu G3 (`RB-cutover-gitlab.md:122-145`) i przełączeniu źródła prawdy na GitLab:

1. GitLab staje się bramką merge'a; required check przenosi się na GitLab (protected branch +
   „Pipelines must succeed” / status checks — issue #5, sekcja 3).
2. Mostek `dual-run/gitlab` na GitHubie staje się **informacyjny** albo zostaje wyłączony, jeśli
   GitHub jest archiwum read-only.
3. Nie dodawaj `dual-run/gitlab` do required checks na GitHubie „na wszelki wypadek” — po cutoverze
   to GitLab ma być autorytetem, a GitHub nie powinien blokować merge'ów w drugą stronę.
4. Zaktualizuj `RB-dual-run-status.md` i issue #5: status mostka, owner tokenu, data cutoveru.

---

## 9. Źródła

- `.github/workflows/dual-run-status.yml:1-45`
- `ci/gitlab_status_bridge.py:1-214` (mapowanie `:35-51`, SHA MR `:81-102`, dedupe `:105-111`, `main` `:151-206`)
- `ci/dual-run-status.sh:1-9`
- `ci/ci_gitlab.py:21-22,149-185,213-224`
- `docs/runbooks/RB-dual-run-status.md:13-42`
- `docs/runbooks/RB-runnery-testy.md:104-105`
- `docs/runbooks/RB-cutover-gitlab.md:10-11,122-145`
- `docs/ochrona-galezi.md:3`
- `.github/workflows/ci.yml:20,766-775`; `ci/ready.sh:2-5`
- `CHANGELOG.md:35-42`; `tests/unit/test_gitlab_status_bridge.py:18-53`
- GitLab issue #5: `https://tanuki.gumed.edu.pl/ip_cmc/wlb/golden-image/-/issues/5`
- Odczyt runtime 2026-12-14: GitHub `actions/secrets`, `actions/variables`, `environments`,
  `actions/workflows`, `gh run list`; GitLab `projects/62/variables`, `projects/62/pipelines`,
  ruleset 26372851; dry-run offline bridge (success → `success`, skipped → `error`).
