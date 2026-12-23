# RB-wydanie-gitlab: Wydanie obrazu z tagu `vX.Y.Z` na GitLabie

**Rola:** Administrator Platformy / Operator DevOps + release manager
**Odniesienia:** Jira IC20-804 (epik IC20-575); #25 (migracja CI/CD), #12a/#12b (wydanie i magazyn obrazu), #224 (wydanie platformy)
**Powiązane:** `RB-cutover-gitlab.md`, `RB-migracja-gitlab.md`, `RB-runnery-testy.md`, `RB-05-aktualizacja-i-rollback.md`, `docs/wersjonowanie-wydan.md`, `docs/architektura/cykl-wydania-obrazu.md`
**Ostatnia weryfikacja:** 2026-12-21, `origin/main` = `90efc82`, GitLab `tanuki.gumed.edu.pl` 19.6.4 (plan Free; `glab api version`, 2026-12-22), projekt 62.

> **STATUS: mechanizm OPERACYJNY — pierwszego wydania jeszcze nie wycięto (0 tagów / 0 releases).**
> Tag `vX.Y.Z` wypchnięty na chroniony ref GitLaba **tworzy pipeline** — `workflow:rules` ma regułę dla
> `$CI_COMMIT_TAG` (`.gitlab-ci.yml:18`). Potok podrzędny etapu 5 ma **stage i job `release`**
> (`ci/gitlab_stage5.py:88`, `:161-190`), który wywołuje `ci/release.sh` + `ci/gitlab_release.sh`
> (`ci/gitlab_stage5.py:184-185`); na tagu `v*` `image_version()` zwraca wersję z tagu
> (`ci/gitlab_stage5.py:44`), więc `ci/release.sh` **nie** odrzuci artefaktu. Protected tag `v*` =
> Maintainers oraz `only_allow_merge_if_pipeline_succeeds=true` są włączone (zweryfikowane API 2026-12-21).
>
> **Czego jeszcze brakuje:** żadnego wydania nie wycięto (`image_version` domyślnie `0.0.0-dev`, etap MVP —
> `CHANGELOG.md:9-10`); upload qcow2 jest domyślnie wyłączony (`WLB_RELEASE_UPLOAD_QCOW2=0`, #488) do czasu
> docelowego magazynu (#12b). W trybie **dual-run** nie pushuj tagu bezpośrednio na tanuki — tag przenosi
> mirror GitHub→GitLab albo wydanie wycinasz na GitHubie (`docs/wersjonowanie-wydan.md:71`); po cutoverze
> tag wycinasz bezpośrednio na GitLabie.

---

## 0. Bramka gotowości — przeczytaj przed tagiem

Wydanie z GitLaba wolno rozpocząć tylko, gdy **wszystkie** punkty są prawdziwe:

> **Aktualizacja 2026-12-21:** większość blokerów P1 jest już spełniona i zweryfikowana (protected tag
> `v*`, reguła `$CI_COMMIT_TAG`, job `release`, wersja z tagu, token, merge gate — P1.1–P1.5, P1.8, P1.9,
> P1.12). Otwarte pozostają: **P1.6/P1.7** (qcow2+metadane i `libguestfs`/`osv-scanner` w jobie `release`
> — do potwierdzenia w realnym przebiegu tagu), **P1.10** (trwały magazyn qcow2 + retencja, #12b; dziś
> upload wyłączony `WLB_RELEASE_UPLOAD_QCOW2=0`), **P1.11** (kanał tagu w dual-run). Pierwszego wydania
> jeszcze nie wycięto.

- [x] protected tag `v*` istnieje, a tag jest tworzony przez uprawnioną rolę (§5.2 P1.1) (zrobione: #481/#483/#488);
- [x] `.gitlab-ci.yml` ma regułę `$CI_COMMIT_TAG` i job `release` (§5.2 P1.2–P1.3) (zrobione: #481/#483/#488);
- [x] etap 5 dostaje wersję z tagu, nie `0.0.0-ci.<id>` (§5.2 P1.4) (zrobione: #481/#483/#488);
- [x] job `release` uwierzytelnia publikację wbudowanym `CI_JOB_TOKEN` (`JOB-TOKEN`, Releases API + Generic Package Registry własnego projektu; decyzja GitLab `ip_cmc/wlb/golden-image` #5 z 2026-12-14, `ci/gitlab_release.sh:7,40,55,64`, §5.2 P1.5);
- [ ] job `release` widzi **jednocześnie** qcow2 z `/ci-images/...` i metadane po akceptacji, w tym `dpkg-status` (§5.2 P1.6);
- [ ] w jobie `release` są `libguestfs-tools`/`virt-ls` i `osv-scanner` (§5.2 P1.7);
- [x] timeout jobów etapu 5/`release` jest dłuższy niż build — joby potoku podrzędnego mają własne `timeout` 90/180/240 min (`ci/gitlab_stage5.py:92,113,166`), projektowy `build_timeout=3600` bez zmian (§5.2 P1.8) (zrobione: #481/#483/#488);
- [x] jest mechanizm publikacji: GitLab Release + magazyn plików (Generic Package Registry), idempotentny — `ci/gitlab_release.sh` (§5.2 P1.9) (zrobione: #481/#483/#488);
- [ ] jest decyzja o trwałym magazynie qcow2 i retencji (dziś `/ci-images` jest sprzątane po 2 dniach, `ci/gitlab_stage5.py:14-16`) (§5.2 P1.10);
- [ ] w dual-run tag trafia do GitLaba przez mirror albo zapada decyzja „GitHub pozostaje kanałem wydania” (§5.2 P1.11);
- [x] `main` ma włączone „Pipelines must succeed” i wyłączone „merge when pipeline skipped” (§5.2 P1.12) (zrobione: #481/#483/#488);
- [ ] commit tagu ma zielony pipeline na `main` (procedura, nie techniczna bramka — `docs/architektura/cykl-wydania-obrazu.md:231`);
- [ ] jest plan rollbacku i poprzedni obraz do przywrócenia (`RB-05:38`, `RB-05:55-69`).

---

## 1. Fakty, na których stoi procedura

| Element | Wartość | Źródło |
|---|---|---|
| Tag wydania | `vX.Y.Z`, tylko stabilny SemVer; `ci/release.sh` odrzuca inne formaty | `ci/release.sh:11-14`, `docs/wersjonowanie-wydan.md:8-16` |
| Wersja obrazu | bez prefiksu `v`; trafia do `IMAGE_VERSION` i `WLB_IMAGE_VERSION` | `.github/workflows/release.yml:34-36`, `ci/release.sh:37` |
| Obraz | qcow2 `wlb-general-<wersja>-<data>.qcow2`, ~4,3 GB; **nie** jest częścią pakietu metadanych | `docs/wersjonowanie-wydan.md:3-6`, `ci/release.sh:85` |
| Pakiet wydania | `image-release`, `packer-manifest.json`, `sbom.spdx.json`, locki, `dpkg-status`, `.qcow2.sha256`, `CHANGELOG.md`, `SHA256SUMS` | `docs/wersjonowanie-wydan.md:34-44`, `ci/release.sh:85-117` |
| Proweniencja | `WLB_GIT_COMMIT`, `WLB_GIT_DESCRIBE`, `WLB_GIT_DIRTY=0`, `WLB_BUILD_RUN`; wiązana z manifestem Packera i sumą SHA-256 | `docs/wersjonowanie-wydan.md:18-32`, `ci/release_provenance.py:1-16` |
| Bramka E2E | `virt-ls` czyta qcow2; brak narzędzia = kod 2 (fail-closed), fixture E2E = kod 3 | `ci/e2e_release_gate.py:10-18`, `ci/release.sh:72-79` |
| Dual-run | GitHub pozostaje źródłem prawdy i bramką do cutoveru; nie pushować kodu bezpośrednio na tanuki | `RB-migracja-gitlab.md:7-8`, `RB-migracja-gitlab.md:43-56` |

**Ważne rozróżnienie:** „wydanie” w tym runbooku to **pakiet metadanych + wpis Release**, nie qcow2.
Sam qcow2 i jego trwałe przechowywanie to #12b, zależne od decyzji o hypervisorze (#15)
(`docs/wersjonowanie-wydan.md:74-78`). Na GitLabie problem jest ostrzejszy, bo `/ci-images` jest
sprzątane po 2 dniach (`ci/gitlab_stage5.py:14-16`).

---

## 2. Stan dzisiaj (2026-12-21) — mechanizm operacyjny, wydanie niewycięte

### 2.1. GitHub: model jest, ale nie ma żadnego wydania

- Workflow `.github/workflows/release.yml` reaguje na `push` tagu `v*` (`release.yml:7-9`), buduje
  obraz i etap 5 (`release.yml:74-78`), składa pakiet przez `ci/release.sh` (`release.yml:79-80`)
  i publikuje `gh release create ... build/release/*` (`release.yml:81-88`).
- **Nie ma jednak ani jednego tagu ani Release w GitHubie** (`git ls-remote --tags origin` → puste;
  `gh api repos/xWuWux/wlb-golden-image/releases` → puste). Workflow `Release` jest `active`, ale
  `gh run list --workflow=release.yml` nie zwraca żadnego przebiegu.
- `CHANGELOG.md:9-11` mówi wprost: „Obraz nie ma jeszcze wydania produkcyjnego — `image_version`
  domyślnie `0.0.0-dev`”.
- Wniosek: **obecny „release GitHub” to proces w repo, nie sprawdzona historia wydań.** Runbook
  GitLaba będzie pierwszym realnym przejściem przez tę procedurę; nie ma się na czym wzorować
  operacyjnie.

### 2.2. GitLab: tag URUCHAMIA pipeline wydania (zmiana względem 2026-12-14)

Odczyt API (GET, 2026-12-21), projekt 62. Blokery z poprzedniej wersji tego runbooka zostały zamknięte przez #481/#483/#488 i konfigurację admina GitLab:

| Obszar | Stan 2026-12-21 | Źródło |
|---|---|---|
| `workflow:rules` | **jest** reguła `$CI_COMMIT_TAG =~ /^v…$/` (pierwsza w kolejności) | `.gitlab-ci.yml:18` |
| stage/job `release` | potok podrzędny etapu 5 ma stage `release` + job wołający `ci/release.sh` + `ci/gitlab_release.sh` | `ci/gitlab_stage5.py:88`, `:161-190`, `:184-185` |
| wersja na tagu | `image_version()` zwraca wersję z tagu (nie `0.0.0-ci`), więc `ci/release.sh` nie odrzuci artefaktu | `ci/gitlab_stage5.py:44` |
| protected tag | `v*` = Maintainers → `CI_COMMIT_REF_PROTECTED=true`, etap 5 się uruchomi | API 2026-12-21 |
| token | `CI_JOB_TOKEN` (Releases API + Generic Package Registry) + `GITLAB_TOKEN`/`GITLAB_RETRY_TOKEN` obecne w projekcie | API 2026-12-21 |
| merge gate | `only_allow_merge_if_pipeline_succeeds=true` | API 2026-12-21 |
| upload qcow2 | domyślnie wyłączony `WLB_RELEASE_UPLOAD_QCOW2=0` do czasu docelowego magazynu (#12b) | #488 |
| tagi/releases | `[]` / `[]` — **wydania jeszcze nie wycięto** | API 2026-12-21 |

### 2.3. Co to znaczy dla operatora

1. **Mechanizm wydania z tagu GitLaba jest gotowy, ale nie był jeszcze użyty.** Tag `vX.Y.Z` na
   chronionym refie uruchomi etap 5 + job `release`; pierwsze wydanie będzie pierwszym realnym
   przejściem tej procedury. Kanał GitHub pozostaje równolegle (`docs/wersjonowanie-wydan.md:71`).
2. **W dual-run nie pushuj tagu bezpośrednio na tanuki.** `RB-migracja-gitlab.md:43-56` zabrania
   bezpośredniego pushu kodu (a tag to ref) w dual-run. Tag przenosi mirror GitHub→GitLab
   (`RB-migracja-gitlab.md:17,33`) albo wydanie wycinasz na GitHubie; po cutoverze tag wycinasz
   bezpośrednio na GitLabie.
3. **Nie obchodź joba ręcznym `glab release create`.** Ominąłbyś wersję z tagu i metadane po
   akceptacji — opublikowałbyś niepowiązany pakiet.

---

## 3. Procedura wydania

> Reguła tagowa i job `release` są **wdrożone** (patrz §2.2). Poniższe kroki to procedura wydania;
> pierwsze realne wydanie nie zostało jeszcze wykonane, więc przy pierwszym tagu potwierdź w logu
> zachowanie etapu 5 i joba `release` (zwłaszcza otwarte P1.6/P1.7/P1.10/P1.11 z §0).

### 3.1. Krok 1 — wybór commita i wersji

```bash
cd wlb-golden-image
git fetch origin --tags --prune
git switch main
git pull --ff-only
git status --porcelain=v1          # musi być puste
git log -1 --format='%H %ad %s' --date=iso
```

- Wersję ustal według SemVer: MAJOR = niekompatybilna zmiana formatu `lab.env`/user-data, układu
  `/workspace` lub migracji bazy bez powrotu; MINOR = nowe funkcje; PATCH = poprawki, w tym
  bezpieczeństwa (`docs/wersjonowanie-wydan.md:8-16`).
- Para `(wersja, data)` jest unikalna i niezmienna — nie wydawaj dwa razy tego samego numeru
  (`docs/wersjonowanie-wydan.md:15-16`).
- Sprawdź zielony `main` dla tego SHA. Na GitLabie:

```bash
SHA=$(git rev-parse HEAD)
glab api "projects/62/pipelines?ref=main&sha=$SHA&status=success&per_page=1" | jq 'length'
```

Oczekiwane `1`. Jeśli `0`, **stop** — tag z czerwonego main łamie zasadę „tag z zielonego main”
(`.github/workflows/release.yml:4`), a na GitLabie nie ma na to technicznej bramki
(`docs/architektura/cykl-wydania-obrazu.md:231`).

### 3.2. Krok 2 — utworzenie tagu

**Tryb A — dual-run (dziś właściwy): tag na GitHubie.**

```bash
TAG=v0.1.0
VERSION=${TAG#v}

git tag -a "$TAG" -m "WLB $TAG"
test "$(git rev-parse "$TAG^{commit}")" = "$(git rev-parse HEAD)" || { echo "tag nie wskazuje HEAD"; exit 1; }
git push origin "$TAG"            # origin = GitHub
```

GitHub uruchomi `release.yml` (`release.yml:7-9`). GitLab dostanie tag **tylko jeśli mirror go
przeniesie** — to jest niezweryfikowane (§5.2 P1.11). Dopóki nie ma potwierdzenia, w dual-run
**nie ogłaszaj wydania GitLaba**; oficjalny Release pozostaje na GitHubie.

**Tryb B — po cutoverze: tag na GitLabie.**

```bash
git remote -v                     # origin powinien wskazywać tanuki.gumed.edu.pl
git push origin "$TAG"
```

Wtedy `origin` = GitLab, a GitHub jest archiwum/read-only (`RB-cutover-gitlab.md:8-11`,
`RB-cutover-gitlab.md:141-143`). Nie pushuj tego samego tagu do obu zdalnych repo bez decyzji o
kanale wydania — grozi to dwoma różnymi Release'ami dla tego samego numeru.

**Zasady tagu:**

- tag **annotated** (`-a`), nie lightweight — `git describe` i changelog są przewidywalne;
- nigdy `git tag -f` ani force-push tagu po publikacji; poprawka = nowy PATCH
  (`docs/wersjonowanie-wydan.md:15-16`);
- tag musi wskazywać dokładnie HEAD; `ci/release.sh:20-21` tego wymaga.

### 3.3. Krok 3 — co robi pipeline tagowy

Reguła `$CI_COMMIT_TAG` jest już w `workflow:rules` (`.gitlab-ci.yml:18`); pipeline tagowy wykonuje:

| Etap / job | Oczekiwane zachowanie | Uwaga |
|---|---|---|
| `changes` | `EVENT=push`, `BASE=CI_COMMIT_BEFORE_SHA` (same zera dla nowego tagu) → `doc_only` false → `image=true` | `ci/changes.sh:37-41`, `:125-128`; to działa „przez przypadek” — dodaj test kontraktu |
| `net-preflight` | sonda źródeł; rc 1 jest raportowy (`allow_failure`) | `.gitlab-ci.yml:87-100` |
| `lint`, `build-check`, `security`, `observability`, `observability-wazuh`, `observability-vnc`, `unit`, `mutation` | pełne bramki 1–4b | brak reguł wyłączających dla tagu; joby istnieją bez `rules` |
| `formal-logic` | uruchomiony, jeśli ścieżki 4d się zmieniły; na tagu zwykle „changes” bez bazy | `.gitlab-ci.yml:228-252`; potwierdź w logu |
| `etap-5-plan` | generuje `stage5.yml` z flag `changes.env` | `.gitlab-ci.yml:342-354` |
| `etap-5` | child pipeline: `build-base` + `integration:general` (+ flavory, jeśli flagi) | `.gitlab-ci.yml:356-368` |
| `release` | job w potoku podrzędnym: pakuje (`ci/release.sh`) i publikuje (`ci/gitlab_release.sh`) | `ci/gitlab_stage5.py:161-190` |
| `telemetry` | `.post`, tylko gdy `CI_COMMIT_REF_PROTECTED=true` i jest `GITLAB_TOKEN` | `.gitlab-ci.yml:408-436`; bez tokenu no-op |
| `kvm-probe` | **pominięty** — reguły tylko `main`/`web` | `.gitlab-ci.yml:319-321` |
| `powiadom-infrastrukture` | **pominięty** — reguła tylko push do default branch | `.gitlab-ci.yml:383-384` |
| `flaky-detect` | **pominięty** — tylko schedule/web/api/MR label | `.gitlab-ci.yml:287-291` |

**Wersja w child pipeline:** `image_version()` (`ci/gitlab_stage5.py:44-49`) na tagu pasującym do
`vX.Y.Z` zwraca wersję z tagu (bez `v`). `0.0.0-ci.<id potoku>` powstaje tylko na gałęziach i MR —
tam `ci/release.sh` i tak nie jest wołany (P1.4 zamknięte, #481/#483/#488).

### 3.4. Krok 4 — build i etap 5

1. `build-base` (5a) buduje bazę `wlb-general-<wersja>-<data>.qcow2` i zapisuje `build/artifacts/`
   oraz `output/` do `/ci-images/wlb-golden-image/<id-potoku-nadrzędnego>` (`ci/gitlab_stage5.py:78-90`).
2. `integration:general` kopiuje handoff z powrotem, uruchamia akceptację na **nakładce** qcow2
   (`tests/run-local.sh:3-5,45,59-63`), zapisuje `dpkg-status`, `os-release`, logi i raporty
   (`ci/gitlab_stage5.py:92-128`, `ci/integration.sh:184-193`).
3. qcow2 **nie** idzie przez artefakty GitLaba (limit instancji); zostaje na dysku runnera
   (`ci/gitlab_stage5.py:14-16`). Metadane i sumy są w artefaktach joba.
4. Kryterium zaliczenia: `build-base` success, `integration:general` success, brak `INFRA` w logach,
   `dpkg-status` i `os-release` obecne, `gitlab_stage5.py` nie ustawił `IMAGE_VERSION=0.0.0-ci.*`.

### 3.5. Krok 5 — pakiet wydania i proweniencja

Job `release` (albo ręczne uruchomienie na runnerze `kvm` w tym samym katalogu) wykonuje:

```bash
# 1. Narzędzia — bez tego bramka E2E i SBOM padną
ci/install-tools.sh lint security          # osv-scanner itd.
apt-get update -qq
apt-get install -yqq --no-install-recommends libguestfs-tools
libguestfs-test-tool >/dev/null            # smoke: virt-ls w ogóle działa

# 2. Odtwórz workspace z handoffu (ścieżka jak w child pipeline)
HANDOFF="/ci-images/wlb-golden-image/${PARENT_PIPELINE_ID}"
test -s "$HANDOFF/image_date" || { echo "brak obrazu z 5a"; exit 1; }
mkdir -p build
cp -a "$HANDOFF/output" .
cp -a "$HANDOFF/artifacts" build/artifacts
export IMAGE_DATE="$(cat "$HANDOFF/image_date")"

# 3. Pakiet metadanych: wymaga qcow2 + manifest + .sha256 + dpkg-status
ci/release.sh "$CI_COMMIT_TAG"
```

`ci/release.sh` sprawdza po kolei (`ci/release.sh:11-117`):

| Bramka | Warunek | Skutek naruszenia |
|---|---|---|
| format tagu | `^v[0-9]+\.[0-9]+\.[0-9]+$` | `die` |
| czyste drzewo | `git diff` i `git diff --cached` puste | `die` |
| tag = HEAD | `git rev-parse TAG^{commit} == HEAD` | `die` |
| artefakty | `build/artifacts/wlb-general-*` | `die` |
| `image-release` | niepuste | `die` |
| `dpkg-status` | niepuste | `die` (`#129`) |
| tożsamość OS | `ci/image_identity.py` | `die` |
| wersja/commit/dirty | zgodne z tagiem i `WLB_GIT_DIRTY=0` | `die` |
| nazwa/data | `wlb-*`, `YYYYMMDD`, katalog = `<nazwa>-<wersja>-<data>` | `die` |
| qcow2 + manifest + suma | istnieją i są spójne | `die` |
| proweniencja | `ci/release_provenance.py` | `die` |
| E2E | `ci/e2e_release_gate.py` rc 0 | rc 2/3 przerywa |

Wynik: `build/release/` z plikami z §1. **qcow2 nie jest kopiowany** (`ci/release.sh:85`).

**Ręczna weryfikacja pakietu:**

```bash
cd build/release
sha256sum -c SHA256SUMS

jq -r '.builds[0].custom_data | [.image_version,.image_date,.git_commit,.git_dirty,.build_run] | @tsv' \
  packer-manifest.json

grep -E '^WLB_(IMAGE_NAME|IMAGE_VERSION|IMAGE_DATE|GIT_COMMIT|GIT_DIRTY|BUILD_RUN)=' image-release

# qcow2 jest poza pakietem — sprawdź go tam, gdzie leży obraz:
cd "$HANDOFF/output/wlb-general-${VERSION}-${IMAGE_DATE}"
sha256sum -c "wlb-general-${VERSION}-${IMAGE_DATE}.qcow2.sha256"
```

Oczekiwane: `custom_data.git_commit` = `WLB_GIT_COMMIT` = SHA tagu; `git_dirty=0`;
`image_version` = wersja bez `v`; `.qcow2.sha256` wskazuje ten sam plik i zgadza się
(`ci/release_provenance.py:107-159`).

### 3.6. Krok 6 — publikacja (GitLab Release + magazyn plików)

**Czego GitLab nie ma:** odpowiednika `gh release create ... build/release/*`, który jednym
poleceniem tworzy Release i uploaduje pliki. GitLab Releases nie przyjmują uploadu plików; pliki
trzeba położyć w **Generic Package Registry** (projekt ma `packages_enabled=true`) i podlinkować
z Release. Implementacja: `ci/gitlab_release.sh`, wołany przez job `release`
(`ci/gitlab_stage5.py:184-185`; P1.9 zamknięte, #481/#483/#488).

Kolejność (idempotentna):

1. **Upload plików** do `packages/generic/wlb-release/<tag>/<plik>` z nagłówkiem
   `JOB-TOKEN: ${CI_JOB_TOKEN}` (wbudowany job token własnego projektu; decyzja GitLab #5 z 2026-12-14,
   `ci/gitlab_release.sh:7,40,55,64`).
2. **Utworzenie Release** `POST /projects/62/releases` z `tag_name`, `name`, `description`
   z `CHANGELOG.md` i `assets.links[]` wskazującymi uploadowane pliki.
3. **Rerun:** jeśli Release istnieje, `PATCH` (albo `PUT` przy 404/405) opisu i linków; jeśli plik
   już jest, pomija ponowny upload (`ci/gitlab_release.sh:14-18,234-267`). Nie twórz drugiego Release
   dla tego samego tagu.

Uproszczony szkic wywołań API — tylko do ręcznej diagnostyki. Jedynym źródłem prawdy jest
`ci/gitlab_release.sh`; w pipeline wywołuj wyłącznie `ci/gitlab_release.sh "$CI_COMMIT_TAG"`.
Szkic **nie** odtwarza skryptu: brak `GET` przed uploadem i porównania SHA-256 istniejącego pliku
(idempotencja), rozróżniania kodów HTTP `200/201/404/409` ani wypisania treści błędu API
(`ci/gitlab_release.sh:51-77`).

```bash
# 1. upload — nazwa kodowana jak urlencode() i timeouty jak w ci/gitlab_release.sh:24-26,60-71
for f in build/release/*; do
  name=$(jq -rn --arg v "$(basename "$f")" '$v|@uri')
  curl -sS -o upload.out -w '%{http_code}\n' \
    --connect-timeout 10 --max-time 600 \
    --header "JOB-TOKEN: ${CI_JOB_TOKEN}" \
    --upload-file "$f" \
    "${CI_API_V4_URL}/projects/${CI_PROJECT_ID}/packages/generic/wlb-release/${CI_COMMIT_TAG}/${name}"
done

# 2. release z linkami (body buduj przez jq, nie ręcznym JSON-em)
#    POST /projects/:id/releases
#    {"name": "...", "tag_name": "...", "description": "...",
#     "assets": {"links": [{"name": "...", "url": "...", "link_type": "package"}]}}
```

**Zasady publikacji:**

- publikuj **tylko** `build/release/*`; qcow2 zostaje w magazynie obrazu (#12b);
- nie publikuj, jeśli `SHA256SUMS` się nie zgadza;
- opis Release = `CHANGELOG.md`; nie wklejaj sekretów ani wewnętrznych URL-i z tokenami;
- projekt GitLaba jest **private** — odbiorca zewnętrzny potrzebuje konta/członkostwa; to zmiana
  względem publicznego GitHub Release i wymaga decyzji (§6);
- nadaj `environment: production` i `resource_group: release-$CI_COMMIT_TAG`, żeby dwa przebiegi
  nie pisały tego samego tagu.

### 3.7. Krok 7 — weryfikacja po wydaniu

- [ ] Release widoczny: `glab api projects/62/releases/$TAG` zwraca `tag_name` i linki.
- [ ] Wszystkie pliki z §1 są podlinkowane; `SHA256SUMS` pobiera się i przechodzi `sha256sum -c`.
- [ ] `image-release` ma wersję z tagu, commit = SHA tagu, `WLB_GIT_DIRTY=0`.
- [ ] `packer-manifest.json` `custom_data` zgadza się z `image-release`; `.qcow2.sha256` wskazuje
      właściwy plik.
- [ ] qcow2 w magazynie ma sumę z `.qcow2.sha256`; jeśli magazynu nie ma — **wydanie jest
      niekompletne** (P1.10).
- [ ] VM z obrazu wstaje; `cat /etc/wlb/image-release` pokazuje nową wersję (`RB-05:53`).
- [ ] Po aktualizacji VM: `tests/migration-remote.sh verify <UID> <HASŁO> <HASŁO_ADMINA>`
      (`RB-05:49-53`).
- [ ] `telemetry` w tag pipeline nie jest no-op (jeśli token jest ustawiony) albo świadomie
      zaakceptowano brak telemetrii.

### 3.8. Krok 8 — komunikacja

- Wpis w dzienniku zmian Laboratorium: wersja przed/po, wynik, data (`RB-05:71-73`).
- Informacja do zespołu/platformy i interesariuszy IC20-804; przy wydaniu platformy — wpis w Jirze.
- Przy wdrożeniu na Laboratoria: okno serwisowe i komunikat do badaczy (`RB-05:25-29`).
- Incydent/odstępstwo: RB-09.

### 3.9. Krok 9 — rollback wydania

Rozróżnij **rollback wydania** (Release/metadane) od **rollbacku VM** (obraz + baza).

| Sytuacja | Działanie | Uwagi |
|---|---|---|
| Tag utworzony na złym commicie, pipeline jeszcze nie wystartował | usuń tag (uprawniony Maintainer/Owner), utwórz ponownie na właściwym SHA | tylko przed publikacją; protected tag może wymagać Ownera |
| Pipeline trwa, ale tag jest zły | anuluj pipeline; usuń tag; nie publikuj | nie pozwól jobowi `release` dojść do końca |
| Release opublikowany, ale jeszcze nieogłoszony i nikt nie pobrał | `DELETE /projects/62/releases/$TAG` (usuwa Release, **nie tag**); popraw i opublikuj ponownie | decyzja release managera; zachowaj ślad w Jirze |
| Release opublikowany i ogłoszony, obraz wdrożony, ale wadliwy | **nie przenoś tagu**; opublikuj nowy PATCH `vX.Y.(Z+1)`; wdróż rollback VM wg `RB-05:55-69` | SemVer: ten sam numer = te same bajty |
| Błąd metadanych, obraz dobry | popraw opis/linki Release; jeśli trzeba zmienić pliki — nowy PATCH | nie podmieniaj po cichu plików o tych samych sumach |
| Brak poprzedniego obrazu do rollbacku | **stop** — nie ma punktu powrotu | to jest luka #12b/P1.10 |
| Incydent bezpieczeństwa | RB-09; unieważnij wydanie, poinformuj SIEM, opublikuj PATCH | `docs/runbooks/RB-09-incydenty.md` |

**Rollback VM (skrót z RB-05 §4):**

```bash
# 1. stop VM na hypervisorze
# 2. przywróć bazę sprzed migracji (na /workspace, nie do /opt/tljh/state)
sudo systemctl stop jupyterhub traefik
pre=/workspace/.wlb-hub/backup/jupyterhub.sqlite.pre-<poprzednia_wersja>
sudo install -o root -g root -m 0600 "$pre" /workspace/.wlb-hub/jupyterhub.sqlite
# 3. podepnij poprzedni obraz systemowy, uruchom VM
# 4. verify
sudo tests/migration-remote.sh verify <UID> <HASŁO> <HASŁO_ADMINA>
# 5. zgłoś incydent wg RB-09
```

Źródło: `RB-05:55-69`; punkt powrotu `pre-<wersja>` tworzy `ExecStartPre` przy pierwszym starcie
nowej wersji (`RB-05:19-21`).

### 3.10. Typowe awarie i co robić

| Objaw | Prawdopodobna przyczyna | Działanie | Źródło |
|---|---|---|---|
| Push tagu nie tworzy pipeline'u | tag nie pasuje do `^v[0-9]+\.[0-9]+\.[0-9]+$` (reguła `$CI_COMMIT_TAG`) | sprawdzić nazwę tagu i `workflow:rules` | `.gitlab-ci.yml:18` |
| Pipeline jest, ale nie ma `etap-5-plan` | tag nie jest protected (`CI_COMMIT_REF_PROTECTED=false`) | utworzyć protected tag `v*`; sprawdzić w logu `echo $CI_COMMIT_REF_PROTECTED` | `.gitlab-ci.yml:336-340`, `RB-runnery-testy.md:82` |
| `ci/release.sh`: „obraz ma wersję 0.0.0-ci…, a tag mówi…” | potok nie był tagowy albo tag nie pasuje do `vX.Y.Z` — `image_version()` zwraca wtedy `0.0.0-ci.*` | wyciąć poprawny tag `vX.Y.Z` | `ci/gitlab_stage5.py:44-49`, `ci/release.sh:37` |
| `release: brak dpkg-status` | release czyta handoff z `build-base`, a `dpkg-status` powstaje w `integration:general` | pobrać artefakty `integration:general` albo dopisać je do handoffu | `ci/release.sh:29-32`, `ci/integration.sh:184-193` |
| `bramka E2E: brak virt-ls` (rc 2) | brak `libguestfs-tools` | doinstalować i wykonać `libguestfs-test-tool` | `ci/e2e_release_gate.py:123-141` |
| `SBOM` nie powstaje | brak `osv-scanner` lub `dpkg-status` | `ci/install-tools.sh security`; sprawdzić `dpkg-status` | `ci/sbom.sh:13-21,33-36` |
| Release API 401/403 | brak `CI_JOB_TOKEN`, ograniczenie job token scope / uprawnień roli uruchamiającej pipeline, tag nieprotected | sprawdzić obecność `CI_JOB_TOKEN`, protected tag `v*` i ustawienia job tokenu w projekcie 62; w razie odrzucenia w pierwszym realnym wydaniu wrócić do GitLab #5 po osobny token | `ci/gitlab_release.sh:7,40,55,64`, §5.2 P1.1/P1.5 |
| Trigger `etap-5` zabity po ~1 h | projektowy `build_timeout=3600`, brak job-level `timeout` | ustawić `timeout` na `etap-5`/`release` > 5 h | `.gitlab-ci.yml:356-368`; API projektu |
| „file already exists” przy uploadzie | ponowny upload tego samego pliku | idempotentny publisher: sprawdź istnienie, PATCH Release | P1.9 |
| Changelog od początku historii | brak poprzedniego tagu w klonie | `git fetch --tags`; `GIT_DEPTH=0` | `ci/release.sh:98-111` |
| Brak miejsca na runnerze | qcow2 4,3 GB + nakładki + cache | monitoruj `/ci-images`; czyść stare pipeline'y | `ci/gitlab_stage5.py:14-16`, `RB-runnery-testy.md:82` |
| `telemetry` zielony, ale pusty | brak `GITLAB_TOKEN` → no-op | ustawić read-only token; nie mylić z tokenem release | `.gitlab-ci.yml:403,424-430` |
| `powiadom-infrastrukture` nie poszedł | reguła tylko default branch | jeśli wydanie ma aktualizować dev-laby, dodać regułę tagową | `.gitlab-ci.yml:383-384` |

---

## 4. GitHub vs GitLab — co się zmienia

| Obszar | GitHub dziś | GitLab docelowo | Zmiana / ryzyko |
|---|---|---|---|
| Trigger | `on.push.tags: ["v*"]` (`release.yml:7-9`) | reguła `$CI_COMMIT_TAG` dla `vX.Y.Z` (`.gitlab-ci.yml:18`) | tag spoza wzorca nie tworzy pipeline'u |
| Kanał wydania | GitHub Release (`release.yml:81-88`) | GitLab Release + Generic Package Registry | nowy mechanizm publikacji; brak `gh release create` |
| Autorytet w dual-run | GitHub źródło prawdy (`RB-migracja:7-8`) | GitLab dopiero po cutoverze | dwa Release'y dla tego samego tagu, jeśli oba kanały włączone |
| Executor | hosted `ubuntu-24.04` + `ci/enable-kvm.sh` (`release.yml:26,41-42`) | self-hosted `kvm` (`RB-runnery-testy.md:82`) | wolniejszy, dysk współdzielony, tylko protected refs |
| Wersja | `${GITHUB_REF_NAME#v}` → `IMAGE_VERSION` (`release.yml:34-36,78`) | `image_version()` = wersja z tagu (`ci/gitlab_stage5.py:44-49`) | bez zmian semantyki; `0.0.0-ci.*` tylko poza tagiem |
| Etap 5 | `ci/integration.sh` w jobie release (`release.yml:74-78`) | child pipeline `build-base` + `integration:general` (`.gitlab-ci.yml:342-368`) | więcej jobów, handoff przez `/ci-images` |
| Proweniencja | te same bramki `ci/release.sh` | te same bramki, ale trzeba dodać narzędzia | libguestfs/osv-scanner poza dotychczasowym obrazem |
| Pakiet | `build/release/*` (`release.yml:81-88`) | ten sam `ci/release.sh` | bez zmian w zawartości |
| Publikacja plików | `gh release create ... build/release/*` | upload do Generic Package Registry + linki | brak bezpośredniego uploadu do Release |
| Uprawnienia | job `contents: write` (`release.yml:28-29`) | project access token `api`, protected+masked | brak odpowiednika `contents: write`; token to nowy sekret |
| Ochrona tagu | brak potwierdzonej ochrony tagów; ruleset dotyczy default branch (`docs/ochrona-galezi.md:3-5`) | protected tag `v*` wymagany | na GitLabie to **wymóg funkcjonalny** (etap 5, protected vars) |
| Zielony main | komentarz „tag z zielonego main” (`release.yml:4`), bez technicznej bramki | też proceduralne; można dodać check API | `docs/architektura/cykl-wydania-obrazu.md:231` |
| Timeout | `timeout-minutes: 200` (`release.yml:27`) | projekt 3600 s, brak job timeout | trigger może paść po 1 h |
| Concurrency | `concurrency: release-${{ github.ref }}` (`release.yml:14-16`) | trzeba dodać `resource_group` | dwa wydania mogą się nałożyć |
| Magazyn qcow2 | poza Release; #12b (`wersjonowanie:4-6,74-78`) | `/ci-images` sprzątane po 2 dniach (`gitlab_stage5.py:14-16`) | **gorszy** punkt wyjścia; rollback bez obrazu niemożliwy |
| Widoczność | repo publiczne, Release publiczny | projekt private (`glab api`) | odbiorca zewnętrzny traci anonimowy dostęp |
| Wieloobrazowość | obecny workflow nie przekazuje katalogu wariantu, więc `release.sh` bierze domyślnie `wlb-general-*` (`release.sh:24-25`); #224:9-10 | bez zmian, dopóki #224 nie wejdzie | „wydanie platformy” nadal niekompletne |
| Telemetria | `ci-observability.yml` (`README.md:258-266`) | `telemetry` `.post` (`.gitlab-ci.yml:408-436`) | brak `GITLAB_TOKEN` → no-op |
| Rollback | brak procedury release; tylko RB-05 dla VM | trzeba dodać usuwanie Release i zakaz przenoszenia tagu | nowa procedura |
| Historia | 0 tagów, 0 Release | 0 tagów, 0 Release | procedura **nieprzetestowana** w obu |

---

## 5. GAP LIST — co musi istnieć, żeby to zadziałało

### 5.1. Baseline odczytany z GitLaba (2026-12-14, tylko GET)

> **Zapis historyczny.** Tabela to stan z 2026-12-14 (m.in. `protected_tags=[]`, merge gate wyłączony).
> Stan aktualny: §0 — protected tag `v*`=Maintainers i `only_allow_merge_if_pipeline_succeeds=true`
> (API 2026-12-22), GitLab 19.6.4.

| Ustawienie | Wartość |
|---|---|
| Projekt | `ip_cmc/wlb/golden-image`, id 62, GitLab 19.6.1, plan Free |
| Default branch | `main`; protected: push/merge Maintainer, force-push false |
| `protected_tags` | `[]` |
| `only_allow_merge_if_pipeline_succeeds` | `false` |
| `allow_merge_on_skipped_pipeline` | `null` |
| `build_timeout` | `3600` s |
| `shared_runners_enabled` | `false` |
| `releases_access_level` / `packages_enabled` | `enabled` / `true` |
| Zmienne projektu | `IPCMC_LOKI_WLB_CI_TOKEN` (protected, masked); `OTEL_EXPORTER_OTLP_ENDPOINT` (protected); `OTEL_EXPORTER_OTLP_HEADERS` (protected). **Brak `GITLAB_TOKEN`, brak tokenu release.** |
| Tokeny projektu | `wlb-mirror-sync`: scope `write_repository`, rola Maintainer, wygasa 2027-11-04, ostatnio użyty 2026-12-14 |
| Tagi / Releases | `[]` / `[]` |
| Ownerzy (50) | `filkolak`, `mateusz.cherek`, `piochw`, `konrad.lemanski`, `wojciech.wozniak` |
| Maintainerzy (40) | `michal.kokoszkiewicz`, `lukasz.kosminski`, bot projektu |
| Zmienne grupy `ip_cmc` | **403 Forbidden** — `[Niezweryfikowane]`; mogą tam być `IPCMC_INFRA_TRIGGER_TOKEN` i `WLB_*` |

### 5.2. P1 — bez tego nie ma wydania

> **Status (2026-12-22):** P1.1–P1.5, P1.8, P1.9 i P1.12 są **zamknięte** (#481/#483/#488) — ich opisy
> „Dlaczego/Stan” niżej to zapis stanu sprzed wdrożenia, zostawiony jako uzasadnienie decyzji.
> Otwarte: **P1.6, P1.7, P1.10, P1.11**.

#### P1.1. Protected tag `v*` — ✅ zamknięte

- **Dlaczego:** `.etap5_rules` wymaga `CI_COMMIT_REF_PROTECTED=true` (`.gitlab-ci.yml:336-340`);
  runner `kvm` przyjmuje tylko chronione refy (`RB-runnery-testy.md:24-25,82`); protected variables
  są dostępne tylko na protected refs.
- **Stan:** `protected_tags=[]`.
- **Akcja (Owner/Maintainer):**

```bash
glab api --method POST projects/62/protected_tags \
  --field 'name=v*' \
  --field 'create_access_level=40'
```

- **Test odbioru:** `glab api projects/62/protected_tags` zawiera `v*`; tag pipeline ma
  `CI_COMMIT_REF_PROTECTED=true`; `etap-5-plan` istnieje.
- **Decyzja:** `create_access_level=40` (Maintainer) czy `50` (Owner). Rekomendacja: 40 dla
  release managerów, z listą osób do zatwierdzenia.

#### P1.2. Reguła tagowa w `workflow:rules` — ✅ zamknięte

- **Dlaczego:** dziś push tagu nie tworzy pipeline'u (`.gitlab-ci.yml:14-21`).
- **Akcja (pi):** dodać regułę przed regułami branch/schedule, np.:

```yaml
workflow:
  rules:
    - if: '$CI_COMMIT_TAG =~ /^v[0-9]+\.[0-9]+\.[0-9]+$/'
    - if: '$CI_PIPELINE_SOURCE == "merge_request_event"'
    # ... reszta bez zmian
```

- **Test odbioru:** push testowego tagu tworzy pipeline; pipeline nie powstaje dla tagu
  niepasującego do regexu (np. `test-1`).
- **Uwaga:** jeśli dopuszczasz RC (`v1.2.3-rc.1`), rozszerz regex i `ci/release.sh:13` (P2.2).

#### P1.3. Job `release` — ✅ zamknięte

- **Dlaczego:** nie ma joba, który składa/publikuje pakiet; GitHub robi to w `release.yml:79-88`.
- **Rekomendacja:** job w **child pipeline** generowanym przez `ci/gitlab_stage5.py`, po
  `integration:general`, bo tylko tam są jednocześnie artefakty po akceptacji i handoff qcow2.
- **Wymagania:**

```yaml
release:
  stage: integracja            # albo nowy stage "release"
  rules:
    - if: '$CI_COMMIT_TAG =~ /^v[0-9]+\.[0-9]+\.[0-9]+$/'
  needs:
    - job: integration:general
      artifacts: true
  tags: [kvm]                  # dostęp do /ci-images
  timeout: 1h
  resource_group: release-$CI_COMMIT_TAG
  variables:
    GIT_DEPTH: "0"
    LIBGUESTFS_BACKEND: direct
  script:
    - ci/install-tools.sh lint security
    - apt-get update -qq && apt-get install -yqq --no-install-recommends libguestfs-tools
    - libguestfs-test-tool >/dev/null
    - ./ci/gitlab_release.sh "$CI_COMMIT_TAG"   # nowy skrypt: release.sh + publikacja
```

- **Test odbioru:** job `release` powstaje tylko na tagu `vX.Y.Z`; na `main`/MR go nie ma; czyta
  `HANDOFF`; kończy się success; drugi przebieg jest idempotentny.
- **Uwaga:** jeśli job zostanie w parent pipeline, musi pobrać artefakty child pipeline przez API
  (parent `needs` nie widzi jobów child). To bardziej kruche — rekomendacja: child.

#### P1.4. Wersja z tagu w etapie 5 — ✅ zamknięte

- **Stan: zamknięte.** `image_version()` (`ci/gitlab_stage5.py:44-49`) zwraca wersję z tagu `vX.Y.Z`;
  `0.0.0-ci.*` tylko dla gałęzi/MR. `ci/release.sh:37` wymaga wersji równej tagowi.
- **Dlaczego (przed wdrożeniem):** wersja była stała `0.0.0-ci.$PARENT_PIPELINE_ID`, więc **każde**
  wydanie z GitLaba padałoby na bramce wersji.
- **Akcja (pi):** w `ci/gitlab_stage5.py`:

```python
tag = os.environ.get("CI_COMMIT_TAG", "")
version = tag[1:] if tag.startswith("v") else os.environ.get("WLB_IMAGE_VERSION") or f"0.0.0-ci.{os.environ['PARENT_PIPELINE_ID']}"
variables["IMAGE_VERSION"] = version
```

- **Test odbioru:** tag `v0.1.0` → `build/artifacts/.../image-release` ma `WLB_IMAGE_VERSION=0.1.0`;
  `ci/release.sh v0.1.0` przechodzi bramkę wersji.
- **Uwaga:** `IMAGE_DATE` musi być wspólna dla build-base i release; dziś build-base robi
  `date +%Y%m%d` i zapisuje `image_date` do handoffu (`ci/gitlab_stage5.py:84-88`) — to jest OK.

#### P1.5. Token(y) CI/CD — ✅ zamknięte (decyzja GitLab #5, 2026-12-14)

- **Decyzja (`ip_cmc/wlb/golden-image` issue #5, notatki 2090 i 2092 z 2026-12-14):** osobny
  token wydania nie jest tworzony. Publikację do Releases API oraz Generic Package Registry własnego
  projektu obsługuje wbudowany **`CI_JOB_TOKEN`** (nagłówek `JOB-TOKEN`, `ci/gitlab_release.sh:7,40,55,64`).
  *(Historycznie przed decyzją z 2026-12-14 rozważano project access token `GITLAB_RELEASE_TOKEN` ze
  scope `api`; zastąpione przez `CI_JOB_TOKEN`, z zastrzeżeniem z notatki 2090, że osobny token
  powstanie dopiero, gdyby skrypt publikacji napotkał odmowę w realnym przebiegu.)*
- **Zmienne projektu 62 (stan po 2026-12-14, GitLab #5):**

| Nazwa | Scope | Rola | Przeznaczenie |
|---|---|---|---|
| `CI_JOB_TOKEN` *(wbudowany)* | job token własnego projektu | rola uruchamiająca pipeline | tworzenie Release + upload Generic Package (`ci/gitlab_release.sh:7,40,55,64`) |
| `GITLAB_TOKEN` | `read_api` | Reporter | odczyt pipeline'ów/jobów dla `telemetry` (`wlb-ci-read`, protected + masked; wygasa 2027-12-13) |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | — | — | protected; adres odbiornika logów OTLP/Loki |
| `OTEL_EXPORTER_OTLP_HEADERS` | — | — | protected; nie zawiera sekretu (odwołanie `Authorization=Bearer $IPCMC_LOKI_WLB_CI_TOKEN` rozwijane w jobie) |
| `IPCMC_LOKI_WLB_CI_TOKEN` | — | — | protected + masked; właściwy sekret używany przez `OTEL_EXPORTER_OTLP_HEADERS` (nie usuwać — notatka 2090) |

- **Uwaga:** do `telemetry` nadal pozostaje osobny `GITLAB_TOKEN` (`read_api`), ponieważ dla job
  tokenu projektu 62 nie potwierdzono `READ_PIPELINES` (notatka 2090 w GitLab #5).
- **Test odbioru:** `glab api projects/62/variables` pokazuje `GITLAB_TOKEN` z `protected=true`,
  `masked=true`; `telemetry` nie wypisuje „brak GITLAB_TOKEN”; pierwszy realny tagowy job `release`
  publikuje przez `CI_JOB_TOKEN` bez błędów 401/403 (`[Do potwierdzenia]` w pierwszym realnym wydaniu).

#### P1.6. qcow2 z handoffu + metadane po akceptacji

- **Dlaczego:** `build-base` kopiuje do `/ci-images/...` obraz i `build/artifacts`, ale
  `dpkg-status`, `os-release` i raporty akceptacji powstają dopiero w `integration:general`
  (`ci/integration.sh:184-193`, `ci/gitlab_stage5.py:92-128`). Artefakty GitLaba **nie zawierają
  qcow2** (`ci/gitlab_stage5.py:117-126`). Job `release` musi połączyć oba źródła.
- **Akcja (pi):** w child pipeline `release` ma `needs: [integration:general]` (artefakty) i kopiuje
  qcow2 z `HANDOFF/output`; albo `integration:general` na końcu kopiuje finalne `output` i
  `build/artifacts` z powrotem do `HANDOFF`. Bez tego `ci/release.sh:29-32` padnie na `dpkg-status`.
- **Test odbioru:** w jobie `release` istnieją:
  `build/artifacts/wlb-general-<wersja>-<data>/dpkg-status`,
  `.../image-release`, `output/<FULL>/<FULL>.qcow2`,
  `output/<FULL>/packer-manifest.json`, `output/<FULL>/<FULL>.qcow2.sha256`;
  `ci/release_provenance.py` zwraca 0.

#### P1.7. `libguestfs-tools` + `osv-scanner` w jobie release

- **Dlaczego:** `ci/release.sh:72-79` uruchamia `ci/e2e_release_gate.py`, który wymaga `virt-ls`;
  brak narzędzia = rc 2 i przerwane wydanie (`ci/e2e_release_gate.py:123-141`). `ci/sbom.sh:13,34-36`
  wymaga `osv-scanner`.
- **Akcja (pi):** w jobie `release`:

```bash
ci/install-tools.sh lint security
apt-get update -qq
apt-get install -yqq --no-install-recommends libguestfs-tools
libguestfs-test-tool >/dev/null
```

- **Test odbioru:** `virt-ls --version` i `osv-scanner --version` działają; smoke-test bramki E2E
  (czysty qcow2 → 0, qcow2 z fixture → 3) przechodzi, jak w GitHub `release.yml:49-69`.
- **Uwaga:** `LIBGUESTFS_BACKEND=direct` ustaw w jobie; GitHub ustawia to globalnie
  (`release.yml:18-21`). Na `kvm` runnerze `/dev/kvm` jest, ale `direct` nie wymaga libvirtd.

#### P1.8. Timeout dłuższy niż build — ✅ zamknięte

- **Dlaczego:** projekt ma `build_timeout=3600` (1 h), a `etap-5` nie ma własnego `timeout`
  (`.gitlab-ci.yml:356-368`); `build-base` ma 90 min, `integration:general` 180 min
  (`ci/gitlab_stage5.py:81,97`). Trigger job może zostać zabity, zanim child skończy.
- **Akcja (Owner/pi):** podnieść project `build_timeout` do ≥ 5 h **lub** dodać `timeout: 5h` na
  `etap-5` i `timeout: 1h` na `release`; sprawdzić limit instancji.
- **Test odbioru:** pełny tag pipeline na sucho (bez publikacji) kończy się w oknie > 1 h i nie jest
  anulowany przez timeout.

#### P1.9. Publikacja idempotentna (Release + pliki) — ✅ zamknięte

- **Dlaczego:** GitLab nie ma `gh release create ... build/release/*`; Releases nie przyjmują
  uploadu. Trzeba zaprojektować Generic Package Registry + linki i obsłużyć rerun.
- **Akcja (pi):** nowy `ci/gitlab_release.sh`:
  1. sprawdza, czy Release dla tagu istnieje (`GET /releases/$TAG`);
  2. uploaduje brakujące pliki do `packages/generic/wlb-release/$TAG/`;
  3. tworzy Release (`POST`) albo aktualizuje opis/linki (`PATCH`);
  4. kończy się błędem, jeśli `SHA256SUMS` się nie zgadza.
- **Test odbioru:** pierwszy przebieg tworzy Release + linki; drugi nie duplikuje plików i nie
  wywala się; przerwany upload można powtórzyć.
- **Decyzja:** nazwa pakietu (`wlb-release`), retencja, kto może pobierać (projekt private).

#### P1.10. Trwały magazyn qcow2 i retencja (#12b)

- **Dlaczego:** `/ci-images` jest sprzątane po 2 dniach (`ci/gitlab_stage5.py:14-16`); pakiet
  Release nie zawiera qcow2 (`ci/release.sh:85`). Po 2 dniach nie ma czym odtworzyć VM ani
  zrobić rollbacku.
- **Akcja (właściciel/PO + Konrad):** wybrać backend (np. Ceph/NFS/obiektowy), politykę retencji
  poprzedników, uprawnienia i procedurę pobrania; powiązać z #12b/#15/#71.
- **Test odbioru:** po wydaniu qcow2 jest dostępny pod stabilnym URL/digestem dłużej niż 2 dni;
  niezależny host pobiera i weryfikuje SHA-256; rollback VM możliwy bez runnera.
- **Uwaga:** to nie jest „tylko GitLab” — GitHub ma tę samą lukę (#12b), ale GitLab dokłada
  krótszy retention.

#### P1.11. Tag w dual-run: mirror albo decyzja o kanale

- **Dlaczego:** `RB-migracja-gitlab.md:17,33` twierdzi, że mirror przenosi tagi; w projekcie 62
  jest **0 tagów**, a GitHub też ma 0 — więc nie ma dowodu, że `sync.sh` przenosi tagi. Push tagu
  bezpośrednio na tanuki jest zabroniony przed cutoverem (`RB-migracja-gitlab.md:43-56`).
- **Akcja (właściciel migracji/Konrad):** potwierdzić w `mirror-control`/`sync.sh`, że tagi są
  pushowane (np. `git push --tags`/`--follow-tags`), albo **zdecydować, że w dual-run wydanie
  pozostaje na GitHubie**, a GitLab tylko trenuje pipeline na tagach tworzonych ręcznie w oknie
  testowym.
- **Test odbioru:** tag utworzony na GitHubie pojawia się na GitLabie z tym samym SHA w ciągu
  jednego cyklu mirrora; albo decyzja jest zapisana i nikt nie oczekuje Release GitLaba w dual-run.

#### P1.12. Bramka `main`: pipeline wymagany — ✅ zamknięte

- **Dlaczego:** `only_allow_merge_if_pipeline_succeeds=false`; `allow_merge_on_skipped_pipeline=null`.
  `RB-cutover-gitlab.md:138-140` wymaga „pipeline wymagany” jako warunku przełączenia bramki.
- **Akcja (Owner):** w Settings → Merge requests włączyć „Pipelines must succeed”, wyłączyć
  „Merge when pipeline succeeds if pipeline is skipped”; rozważyć „Require a successful pipeline
  for merge” / status checks.
- **Test odbioru:** MR z czerwonym pipeline nie da się scalić; MR ze skipniętym pipeline też nie.
- **Uwaga:** GitLab Free nie ma API approvali (`/approvals` → 404); sign-off release managera jest
  proceduralny, nie techniczny.

### 5.3. P2 — potrzebne dla bezpiecznego/kompletnego wydania

1. **`ci/verify_platform_images.py` w release** — obecny workflow nie przekazuje katalogu wariantu,
   więc `release.sh` bierze domyślnie `wlb-general-*` (`ci/release.sh:24-25`), a `#224` wymaga
   całego katalogu (5 wpisów: general + 4 flavory;
   `release/image-catalog.json:1-7`). `#224:9-10` i `docs/architektura/cykl-wydania-obrazu.md:230`
   wskazują brak wywołania walidatora jako lukę. Decyzja: general-only (obecny model) czy pełny
   katalog (#224).
2. **RC tags** — `ci/release.sh:13` dopuszcza tylko `vX.Y.Z`; #224 przewiduje `X.Y.Z-rc.N`
   (`224:35`). Rozszerzyć regex i semantykę Release albo jawnie zabronić RC.
3. **`telemetry` bez `GITLAB_TOKEN`** — dodać read-only token; dziś job jest zielonym no-op
   (`.gitlab-ci.yml:424-430`). To nie blokuje Release, ale ukrywa brak telemetrii.
4. **`powiadom-infrastrukture` na tagu** — dziś tylko default branch (`.gitlab-ci.yml:383-384`);
   jeśli wydanie ma aktualizować dev-laby, dodać regułę i potwierdzić `IPCMC_INFRA_TRIGGER_TOKEN`
   (zmienna grupy; API 403).
5. **Widoczność Release** — projekt private vs GitHub public; jeśli odbiorcy zewnętrzni mają
   pobierać metadane, dodać ich jako members albo opublikować kopię w publicznym archiwum.
6. **Zgodność docs** — `RB-cutover-gitlab.md:71-73` wymienia 1 masked + 4 zwykłe zmienne, a API
   projektu pokazuje 3 (plus brak `WLB_*`); zaktualizować inwentarz i źródło.
7. **Dry-run release** — dodać `WLB_RELEASE_DRY_RUN=1`, żeby testować tag pipeline bez publikacji
   (inaczej testy tworzą prawdziwe Release'y).
8. **Smoke-test bramki E2E przed buildem** — GitHub robi to w `release.yml:49-69`; na GitLabie
   dodać, żeby zły `virt-ls` nie zabił wydania po 4 h.
9. **`git fetch --tags` / pełna historia** — `ci/release.sh:98-111` potrzebuje poprzedniego tagu;
   zapewnić `GIT_DEPTH=0` i tagi w jobie release (globalne `GIT_DEPTH=0` jest, ale potwierdzić
   fetch tagów w child pipeline).
10. **Sanityzacja notatek Release** — `CHANGELOG.md` z `git log` może zawierać niechciane URL-e;
    przejrzeć przed publikacją (GitHub robi to samo, `release.yml:85-88`).
11. **`environment: production` + variable scope** — opcjonalnie ograniczyć token release do
    environment scope, żeby nie był dostępny w MR.
12. **Test kontraktu tag pipeline** — dodać test w `tests/unit/test_gitlab_ci_contract.py`, że
    `workflow:rules` zawiera tag i że `gitlab_stage5.py` przekazuje wersję; dziś brak.

### 5.4. P3 — higiena i dług

1. `IPCMC_LOKI_WLB_CI_TOKEN` — istnieje w projekcie, brak referencji w repo (`git grep` → 0);
   wyjaśnić/ usunąć.
2. `ci/release.sh:17-19` sprawdza tylko tracked zmiany; untracked pliki nie brudzą wydania —
   rozważyć `git status --porcelain` (świadomie?).
3. `kvm-probe` nie biega na tagach (`.gitlab-ci.yml:319-321`); jeśli chcesz sondę przed release,
   dodać tag do reguł.
4. `release` nie ma jeszcze logu/artefaktu z publikacji; dodać `build/release/publish.log` i
   `artifacts:reports` jeśli potrzebne.
5. `RB-cutover-gitlab.md:75-76` ma `[Niezweryfikowane]` dla „rola OpenBao dla tagów”; po decyzji
   o tokenach zaktualizować.
6. `docs/wersjonowanie-wydan.md` opisuje tylko GitHub; dodać sekcję GitLab po wdrożeniu.

### 5.5. Request do Konrada — lista do wklejenia

> Projekt 62 (`ip_cmc/wlb/golden-image`), GitLab 19.6.4 Free. Proszę o:
>
> 1. **Protected tag `v*`** — `create_access_level=40` (Maintainer); potwierdzić, że tag pipeline
>    dostaje `CI_COMMIT_REF_PROTECTED=true`.
> 2. *(Historyczne — zastąpione decyzją GitLab #5 z 2026-12-14)* ~~**Project access token `wlb-release`**~~:
>    publikacja Release i Generic Package Registry używa wbudowanego `CI_JOB_TOKEN` (`ci/gitlab_release.sh:7,40,55,64`);
>    osobny token wydania będzie potrzebny tylko w razie odrzucenia `CI_JOB_TOKEN` w pierwszym realnym wydaniu tagowym.
> 3. **Token read-only `GITLAB_TOKEN`** — scope `read_api`, protected+masked, tylko dla `telemetry` (ustawione 2026-12-14, GitLab #5).
> 4. **Potwierdzić `OTEL_EXPORTER_OTLP_ENDPOINT`/`HEADERS`** (wyjaśnione w GitLab #5, notatka 2090: sekret siedzi w
>    masked `IPCMC_LOKI_WLB_CI_TOKEN`, używanym przez `OTEL_EXPORTER_OTLP_HEADERS` — nie usuwać).
> 5. **Timeout** — `build_timeout` ≥ 5 h lub job-level timeout dla `etap-5`/`release`; dziś 1 h.
> 6. **Merge gate** — włączyć „Pipelines must succeed”, wyłączyć „merge when pipeline skipped”.
> 7. **Runner `kvm`** — potwierdzić, że przyjmuje **protected tagi** (nie tylko `main`), ma
>    `/ci-images` i pozwala jobowi release doinstalować `libguestfs-tools`.
> 8. **Decyzje:** kanał wydania w dual-run (GitHub vs GitLab), mirror tagów, magazyn qcow2/retention
>    (#12b), widoczność Release (private), publikacja plików (Generic Package Registry).
> 9. **Uprawnienia:** kto z Ownerów/Maintainerów tworzy protected tag i zatwierdza release; GitLab
>    Free nie ma approvali MR, więc sign-off jest proceduralny.
>
> Kod/CI po stronie pi: reguła tagowa, job `release`, wersja z tagu w `gitlab_stage5.py`,
> `ci/gitlab_release.sh`, testy kontraktu.

---

## 6. Decyzje do podjęcia przed pierwszym wydaniem

| # | Decyzja | Warianty | Konsekwencja |
|---|---|---|---|
| D1 | Kanał wydania w dual-run | GitHub / GitLab / oba | oba = dwa Release'y i ryzyko rozjazdu; GitHub = zero zmian do cutoveru |
| D2 | Magazyn qcow2 i retencja | Ceph/NFS/obiektowy; 2 dni / 90 dni / stały | bez tego rollback po 2 dniach niemożliwy (#12b) |
| D3 | Zakres obrazów | tylko `wlb-general` (dziś) / pełny katalog #224 | pełny katalog = dłuższy build i walidacja 5 obrazów |
| D4 | Publikacja plików | Generic Package Registry / artefakt joba / external | Registry = trwałe linki; artefakt = 90 dni i znika |
| D5 | Podpis | brak (dziś) / cosign/GPG/minisign | poza zakresem 12a (`wersjonowanie:74-78`), ale #224/#71 tego wymaga |
| D6 | Widoczność | private (dziś) / publiczny mirror | private = odbiorca potrzebuje konta |
| D7 | RC | tylko stable / RC z candidate_id | RC wymaga zmiany regexu i semantyki Release |
| D8 | Approval | proceduralny Owner/Maintainer / GitLab approvals (płatne) | Free nie ma approvali MR |
| D9 | Tag deletion | dozwolone przed publikacją / nigdy | po publikacji przenoszenie tagu łamie SemVer |

---

## 7. Czego nie zweryfikowano

- **Zmienne grupy `ip_cmc`** — `glab api groups/ip_cmc/variables` → **403**; mogą tam być
  `IPCMC_INFRA_TRIGGER_TOKEN` i `WLB_*`. Oznaczone `[Niezweryfikowane]`.
- **Jira IC20-804** — plan CI/CD v0.1 i decyzje D/G są poza repo (`RB-migracja-gitlab.md:7,109-110`);
  nie sprawdzałem treści.
- **`mirror-control`/`sync.sh`** — poza repo (`git ls-tree` → brak); nie potwierdziłem, czy przenosi
  tagi. Projekt 62 ma 0 tagów, więc brak dowodu.
- **Runners API** — tagi/możliwości runnerów są „od właściciela infrastruktury”, nie z API
  (`RB-runnery-testy.md:22-25`); nie sprawdzałem konfiguracji `config.toml`.
- **Rzeczywisty przebieg release** — nie wykonano; GitLab i GitHub mają 0 tagów/Release'ów.
- **Zgodność `ci/release.sh` z GitLabem end-to-end** — nie uruchamiano; wnioski z kodu i docs.
- **Limity GitLaba Free** — wersja 19.6.4; część funkcji (approvals) może wymagać płatnego planu.

**Nie zmieniano** `.gitlab-ci.yml`, nie pushowano na tanuki, nie mergowano.

---

## 8. Źródła (cytowane)

- `docs/wersjonowanie-wydan.md:3-16,18-32,34-44,46-63,65-72,74-78,80-105`
- `docs/architektura/cykl-wydania-obrazu.md:8,215-231,246,258`
- `docs/proposals/224-plan-wydania-platformy.md:7,9-10,19-26,35-42,73-79,85`
- `.github/workflows/release.yml:1-4,7-9,11-12,14-16,18-21,23-29,31-36,41-48,49-69,74-78,79-80,81-88,89-94`
- `ci/release.sh:1-6,11-14,16-22,24-25,26-32,34-39,41-64,66-70,72-79,81-91,94-96,98-111,113-117`
- `ci/release_provenance.py:1-16,107-159,225-230`
- `ci/image-meta.sh:12-21`
- `ci/sbom.sh:13-21,33-36`
- `ci/e2e_release_gate.py:10-18,123-141`
- `ci/gitlab_stage5.py:2-16,26,31-34,45-57,60-66,78-90,92-128,129-142`
- `.gitlab-ci.yml:1-12,14-21,23-30,32-35,40-44,72-81,87-100,102-143,148-189,190-225,228-252,274-291,313-330,332-340,342-368,377-397,408-436`
- `docs/runbooks/RB-05-aktualizacja-i-rollback.md:9-21,23-38,40-53,55-69,71-79,81-83`
- `docs/runbooks/RB-cutover-gitlab.md:8-11,70-78,82-85,122-145,149-158`
- `docs/runbooks/RB-migracja-gitlab.md:7-8,17,33,43-56,58-64,89-100,103-112,120-121`
- `docs/runbooks/RB-runnery-testy.md:12-28,77-84,99-105`
- `docs/ochrona-galezi.md:3-5`
- `CHANGELOG.md:9-11`
- `release/image-catalog.json:1-7`
- `tests/run-local.sh:3-5,45,59-63`
- Odczyt runtime 2026-12-14: `glab api projects/62`, `protected_tags`, `protected_branches`,
  `variables`, `access_tokens`, `repository/tags`, `releases`, `pipelines`; `gh api` dla tagów/
  Release'ów GitHuba.
