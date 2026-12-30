# RB-cutover-github: GitHub read-only + lustro GitLab→GitHub (checklista flipu)

**Rola:** Administrator Platformy / Operator DevOps + właściciel migracji (D4)
**Odniesienia:** decyzja D4 z [`RB-cutover-gitlab.md`](RB-cutover-gitlab.md); Jira IC20-804
**Powiązane:** [`RB-cutover-gitlab.md`](RB-cutover-gitlab.md) (§5.4, §5.7, §5.9), [`RB-migracja-gitlab.md`](RB-migracja-gitlab.md), [`ochrona-galezi.md`](../ochrona-galezi.md)
**Stan zweryfikowany:** 2026-12-17 przez GitHub API i GitLab API (`tanuki` 19.6.4, plan Free)

> **To jest checklista, nie zmiana wykonana.** Ustawień GitHuba ani GitLaba nie wolno zmieniać przed
> owner sign-off do §5.7. Kolejność jest istotna: **najpierw wyłącz mirror GH→GL (§5.4), potem
> przygotuj bypass i wyłącz required check/Actions, na końcu włącz push-mirror GitLab→GitHub**.
> Nie uruchamiaj obu mirrorów równolegle — walczyłyby o `main` i refy.

## 1. Stan obecny (odczyt 2026-12-17)

### GitHub `xWuWux/wlb-golden-image`

- Repozytorium **publiczne**, `default_branch=main`, `archived=false`, właściciel to konto użytkownika
  `xWuWux` (id `36473827`), nie organizacja. Jest to ważne dla doboru typu PAT (patrz §3).
- `main` = `35f3d0c750bba2a5b976a87f9dde3a6aba4d4959` (2026-12-16 14:18 UTC), brak tagów.
- Współpracownicy:

  | Login | Rola | Uwaga |
  |---|---|---|
  | `xWuWux` | admin (id `36473827`) | właściciel repozytorium |
  | `urioTV` | write | zespół — bez bypassu |
  | `lukaszkosminski` | write | zespół — bez bypassu |
  | `d-t-lipinski` | write | zespół — bez bypassu |

- Klasyczna ochrona gałęzi: `GET /repos/xWuWux/wlb-golden-image/branches/main/protection` → **404
  `Branch not protected`**. Działa wyłącznie ruleset.
- Ruleset **`26372851`** (`main — ochrona + Merge Queue (#125)`):
  - `enforcement=active`, `target=branch`, selektor `~DEFAULT_BRANCH` (zmiana gałęzi domyślnej zmienia cel),
  - `bypass_actors=[]`, `current_user_can_bypass=never`,
  - reguły: `deletion`, `non_fast_forward`, `pull_request` (0 aprobat, dozwolone `merge`/`squash`/`rebase`,
    `require_extra_approval_for_unattributed_changes=true`), `required_status_checks` z jednym kontekstem
    **`Gotowe do code review`** (`strict=false`, brak `integration_id` — źródło nieprzypięte),
  - brak reguły `merge_queue` mimo nazwy rulesetu.
- Check `Gotowe do code review` produkuje **GitHub Actions** (app id `15368`); na `main` ma status
  `completed/success`.
- Actions: `enabled=true`, `allowed_actions=selected`, `sha_pinning_required=true` (zmiana API
  2026-12-30, #258; `github_owned_allowed=true`, `verified_allowed=false`, `patterns_allowed=[]`);
  aktywne workflow: `ci.yml`, `release.yml`,
  `ci-retry.yml`, `ci-observability.yml`, `dual-run-status.yml`, `tanuki-reachability.yml`, Dependabot.
  `ci.yml` ma trigger `push: branches: [main]` i `pull_request`; `release.yml` ma trigger
  `push: tags: [v*]`.

### GitLab (projekt 62 = `ip_cmc/wlb/golden-image`)

- Brak push-mirrora: `GET /projects/62/remote_mirrors` → `[]`.
- Chroniona jest **tylko `main`**: push/merge = Maintainers, `allow_force_push=false`.
- `only_allow_merge_if_pipeline_succeeds=true`, `merge_method=merge`, `default_branch=main`.
- W projekcie 63 (`ip_cmc/wlb-golden-image-mirror-control`) harmonogram id `8` (`7,37 * * * *`) jest
  **aktywny**; ostatnie pipeline'y `success`. To jest stary mirror GH→GL do wyłączenia w §5.4.
- Token `MIRROR_PUSH_TOKEN` w projekcie 63 jest chroniony i maskowany; wygasa **2027-11-04**.

### Co z tego wynika

- Obecny ruleset **nie pozwala pushować do `main` nawet właścicielowi** (`current_user_can_bypass=never`),
  więc mirror GitLab→GitHub bez zmiany bypassu dostanie odmowę.
- Samo usunięcie wymaganego checku `Gotowe do code review` **nie czyni repo read-only**: trzej
  współpracownicy z rolą write mogliby dalej otwierać PR i scalać je bez checków (0 wymaganych aprobat).
  Dlatego potrzebna jest reguła **`Restrict updates`** + bypass tylko dla konta mirrora.
- `ochrona-galezi.md` opisuje docelową politykę #259 (approvals/strict/CODEOWNERS). **Nie stosuj jej
  tabeli „Zmiana do zatwierdzenia” w tym flipie** — po cutoverze GitHub ma być read-only, a bramką jest GitLab.

## 2. Cel zmiany

| Element | Teraz | Po flipie | Dlaczego |
|---|---|---|---|
| `bypass_actors` w rulesecie `26372851` | `[]` | `User` = konto mirrora, `bypass_mode=always` | tylko mirror może pushować `main`; zespół nie |
| `required_status_checks` | `Gotowe do code review` | **usunięte** | GitHub Actions nie jest już bramką; po wyłączeniu Actions wymagany kontekst nie byłby już produkowany (blokowałby PR/merge) |
| reguła `update` | brak | **dodana** (`update_allows_fetch_and_merge=false`) | blokuje push **i merge** do `main` wszystkim poza bypassem |
| `deletion`, `non_fast_forward`, `pull_request` | są | zostają | nadal blokują usunięcie, force-push i bezpośrednie zmiany; PR daje ślad audytowy |
| Actions | aktywne | rekomendowane wyłączone (minimum: `release.yml` i `ci.yml`) | push mirrora/tagów nie powinien uruchamiać GitHub CI ani tworzyć GitHub Release |
| `archived` | `false` | **`false` dopóki mirror żyje** | archiwum odrzuca push mirrora — patrz §7 |
| współpracownicy write | 3 konta | opcjonalnie `pull` (read) | jeśli „read-only” ma obejmować także brak pushy na gałęzie robocze/PR |

## 3. Krok 1 — konto i PAT dla mirrora

**Rekomendacja:** osobne konto techniczne (np. `wlb-mirror-bot`) z rolą write w repo, nie konto
właściciela. Wtedy bypass dostaje wyłącznie to konto, a zespół i `xWuWux` pozostają bez bypassu.

1. Utwórz/wskaż konto bota i dodaj je jako współpracownika z uprawnieniem write (bot musi zaakceptować
   zaproszenie):

   ```bash
   MIRROR_LOGIN=wlb-mirror-bot
   gh api --method PUT repos/xWuWux/wlb-golden-image/collaborators/"$MIRROR_LOGIN" -f permission=push
   gh api --paginate repos/xWuWux/wlb-golden-image/collaborators \
     --jq ".[] | select(.login == \"$MIRROR_LOGIN\") | {login, role_name, permissions}"
   ```

   Konto musi mieć `push: true`; nie nadawaj mu admina.

2. Wygeneruj PAT **na koncie mirrora**. GitLab rekomenduje **fine-grained PAT** z uprawnieniami:
   - **Contents: Read and write** (push kodu),
   - **Workflows: Read and write** (repo ma `.github/workflows/*`; bez tego GitHub odrzuci push zmian
     w workflow),
   - **Metadata: Read** (wybierane automatycznie),
   - Repository access: **Only select repositories** → `xWuWux/wlb-golden-image`,
   - bez uprawnień do Issues, Secrets, Administration, Actions.

   Jeśli z jakiegoś powodu nie możesz użyć fine-grained PAT dla tego repo (np. ograniczenia konta),
   użyj **klasycznego PAT** z zakresami **`repo` + `workflow`** — bot ma dostęp tylko do tego repo, więc
   zakres `repo` obejmuje wyłącznie `xWuWux/wlb-golden-image`. Wariant klasyczny `repo`+`workflow` jest
   zgodny z wymaganiami GitHuba dla repo z `.github/workflows/*` i z tym, co opisuje D4 w
   [`RB-cutover-gitlab.md`](RB-cutover-gitlab.md).

3. Zapisz PAT wyłącznie w konfiguracji mirrora w GitLabie (lub menedżerze sekretów). Nie wklejaj go do
   repo, skryptów ani historii powłoki. Ustaw datę wygaśnięcia i zaplanuj rotację.

4. W GitLabie używaj jako **Username** loginu właściciela PAT (np. `wlb-mirror-bot`), a jako
   **Password** samego PAT. GitLab nie wymaga osobnego konta GitLaba dla mirrora — mirror działa
   z uprawnieniami projektu 62 (Maintainer/Owner konfiguruje).

## 4. Krok 2 — ruleset `26372851`: read-only + bypass mirrora

1. Zrób kopię obecnego rulesetu (do rollbacku):

   ```bash
   gh api repos/xWuWux/wlb-golden-image/rulesets/26372851 \
     | jq '{name,target,enforcement,conditions,rules,bypass_actors}' \
     > /tmp/github-ruleset-26372851.before.json
   ```

2. Ustal id konta mirrora i przygotuj payload (usunięcie required check + dodanie `update` + bypass
   `User`):

   ```bash
   MIRROR_LOGIN=wlb-mirror-bot
   MIRROR_ID=$(gh api users/"$MIRROR_LOGIN" --jq .id)
   jq --argjson id "$MIRROR_ID" '
     .bypass_actors = [{"actor_id": $id, "actor_type": "User", "bypass_mode": "always"}]
     | .rules |= (
         map(select(.type != "required_status_checks" and .type != "update"))
         + [{"type": "update", "parameters": {"update_allows_fetch_and_merge": false}}]
       )
   ' /tmp/github-ruleset-26372851.before.json \
     > /tmp/github-ruleset-26372851.after.json
   ```

   `User` jako bypass actor jest wspierany w rulesetach repository od 2026-05-07 (UI, REST, GraphQL).
   Nie dodawaj jako bypassu roli `write` ani `admin` — `write` objąłby cały zespół, a `admin` także
   właściciela. `bypass_mode` musi być `always` (nie `pull_request`), bo mirror pushuje bezpośrednio.

3. Zastosuj przez API (lub równoważnie w UI: Settings → Rules → Rulesets → `26372851` → Bypass list →
   dodaj użytkownika `wlb-mirror-bot` → Always allow; w Branch protections usuń Require status checks,
   dodaj Restrict updates):

   ```bash
   gh api --method PUT repos/xWuWux/wlb-golden-image/rulesets/26372851 \
     --input /tmp/github-ruleset-26372851.after.json
   ```

4. Sprawdź wynik:

   ```bash
   gh api repos/xWuWux/wlb-golden-image/rulesets/26372851 \
     --jq '{bypass_actors, rules: [.rules[].type], current_user_can_bypass}'
   gh api repos/xWuWux/wlb-golden-image/rules/branches/main \
     --jq '[.[].type]'
   ```

   Oczekiwane: `bypass_actors` zawiera tylko `User` mirrora z `always`; w `rules` są `deletion`,
   `non_fast_forward`, `pull_request`, `update`, **brak** `required_status_checks`; `current_user_can_bypass`
   dla właściciela pozostaje `never`.

   Uwaga: `User` i `always` dotyczą bypassu reguł gałęzi przy push/merge. Właściciel repo (admin) nadal może
   edytować sam ruleset w Settings — to nie jest zabezpieczenie przed administratorem repo, tylko read-only
   dla zespołu i innych kont z write.

5. (Opcjonalnie, pełny read-only także dla gałęzi roboczych) Odbierz zespołowi write, zostawiając read:

   ```bash
   for login in urioTV lukaszkosminski d-t-lipinski; do
     gh api --method PUT repos/xWuWux/wlb-golden-image/collaborators/"$login" -f permission=pull
   done
   ```

   Przy repo publicznym odczyt i tak jest publiczny; `pull` wystarcza do przeglądania. Jeśli zespół ma
   jeszcze zgłaszać issues/PR w okresie przejściowym, zostaw write — reguła `update` i tak zablokuje
   push/merge do `main`.

6. Test negatywny/pozytywny dopiero **po** włączeniu mirrora (krok 5): konto write bez bypassu nie może
   wypchnąć ani scalić `main`; konto mirrora z PAT może zaktualizować `main` po merge na GitLabie.

## 5. Krok 3 — push-mirror GitLab→GitHub (projekt 62)

**Warunek wstępny:** projekt 63 (stary mirror GH→GL) jest zatrzymany i nie ma uruchomionego pipeline'u.
Sprawdź harmonogram id `8` i wyłącz go, jeśli jeszcze działa:

```bash
glab api projects/63/pipeline_schedules | jq '.[] | {id,active,cron}'
# dopiero po potwierdzeniu §5.4:
# glab api --method PUT projects/63/pipeline_schedules/8 -f active=false
```

1. W GitLabie: projekt `ip_cmc/wlb/golden-image` (id 62) → **Settings → Repository → Mirroring
   repositories → dodaj nowy mirror (Push)**:
   - **Git repository URL:** `https://github.com/xWuWux/wlb-golden-image.git`
   - **Mirror direction:** **Push**
   - **Authentication method:** **Username and Password** (Username = login właściciela PAT, Password = PAT)
   - **Only mirror protected branches:** patrz niżej
   - **Keep divergent refs:** zostaw wyłączone, jeśli chcesz, żeby GitLab był jedynym źródłem prawdy i
     nadpisywał rozbieżny `main`; włącz, jeśli wolisz zachować rozbieżny ref (aktualizacja takiego refu
     zostanie pominięta i oznaczona jako failed) do ręcznego rozstrzygnięcia.
   - Zapisz **Mirror repository**.

   API (opcjonalnie, zamiast UI): `POST /projects/62/remote_mirrors` z `url`, `auth_method=password`,
   `enabled=true`, `only_protected_branches=...`, `keep_divergent_refs=...`; odpowiedź ma URL z
   poświadczeniami scrubowany, ale nie wpisuj PAT do historii powłoki — użyj UI albo bezpiecznego źródła
   zmiennej.

2. **`Only mirror protected branches` — czy ma sens?**
   - W projekcie 62 chroniony jest **tylko `main`**. Włączenie opcji oznacza więc, że do GitHuba trafi
     tylko `main`; gałęzie feature nie będą lustrzone. GitLab dokumentuje też szybszy push (1 min zamiast 5).
   - To dobry wybór dla read-only lustra „tylko main” po cutoverze. Jeśli potrzebujesz pełnego lustra
     gałęzi (backup/ciągłość), zostaw opcję wyłączoną.
   - Opcja **nie zastępuje ochrony GitHuba** i nie jest mechanizmem bypassu. Dokumentacja opisuje ją jako
     filtr gałęzi; nie zakładaj, że filtruje tagi — mirror synchronizuje branches/tags/commits. Po pierwszym
     pushu sprawdź `git ls-remote --tags https://github.com/xWuWux/wlb-golden-image.git`.

3. Wymuś pierwszy push: **Update now** w UI albo `POST /projects/62/remote_mirrors/:id/sync`.
   Sprawdź:

   ```bash
   glab api projects/62/remote_mirrors \
     | jq '.[] | {id,enabled,only_protected_branches,last_error,last_successful_update_at,update_status}'
   ```

   `last_error` ma być `null`, `update_status=finished`, a `last_successful_update_at` ustawione.

4. Porównaj SHA `main` na obu zdalnych repo (GitHub `main` == GitLab `main`) i sprawdź, że na GitHubie
   nie ma nowego wymaganego checku/PR. Jeśli `only_protected_branches=true`, sprawdź, że feature-branche
   nie pojawiły się na GitHubie.

## 6. Krok 4 — wyłączenie GitHub Actions (rekomendowane)

Po usunięciu `required_status_checks` Actions nie jest już bramką, ale nadal może reagować na push
mirrora: `ci.yml` ma trigger `push: branches: [main]`, a `release.yml` — `push: tags: [v*]` i uprawnienie
`contents: write` (tworzenie GitHub Release). Przy pierwszym pushu tagu z GitLaba mirror mógłby więc
uruchomić stare wydanie na GitHubie. Dlatego przed włączeniem mirrora:

- **Minimum:** wyłącz workflow `release.yml` (i najlepiej `ci.yml`) w Actions → Workflows → `...` → Disable,
  albo przez API (najpierw odczytaj aktualne ID: `gh api repos/xWuWux/wlb-golden-image/actions/workflows`).
- **Prościej / bezpieczniej:** wyłącz całe Actions:

  ```bash
  gh api --method PUT repos/xWuWux/wlb-golden-image/actions/permissions -f enabled=false
  gh api repos/xWuWux/wlb-golden-image/actions/permissions --jq .enabled   # false
  ```

  Konsekwencja: przestają działać także Dependabot/Renovate na GitHubie i ewentualne ręczne workflow.
  Jeśli Dependabot ma być jeszcze potrzebny, wyłącz tylko `release.yml`/`ci.yml` i zaplanuj wygaszenie
  pozostałych workflow osobno. Nie przywracaj `required_status_checks` — bramką jest GitLab.

## 7. Krok 5 — weryfikacja po flipie

- [ ] Ruleset `26372851`: `bypass_actors` = tylko konto mirrora (`User`, `always`); brak `required_status_checks`;
      jest `update`; `current_user_can_bypass` dla właściciela = `never`.
- [ ] `GET /repos/.../rules/branches/main` nie zwraca `required_status_checks`.
- [ ] `GET /repos/.../actions/permissions` → `enabled=false` (jeśli wybrano pełne wyłączenie) lub brak
      nowych runów po pushu mirrora.
- [ ] `GET /repos/.../branches/main` → `protected=true`; `archived=false`.
- [ ] GitLab `GET /projects/62/remote_mirrors` → `enabled=true`, `last_error=null`,
      `last_successful_update_at` świeże; SHA `main` GitHub == GitLab.
- [ ] Test negatywny z konta write bez bypassu: `git push` / merge do `main` odrzucone.
- [ ] Test pozytywny: merge na GitLabie → w ciągu 1–5 min nowy commit na GitHubie, bez wymaganego checku.
- [ ] Stary harmonogram projektu 63 (`8`) `active=false`; brak nowych pushy GH→GL.

## 8. Dlaczego NIE używać „Archive” dopóki mirror żyje

GitHub „Archive this repository” ustawia repo w tryb **całkowicie read-only** — odrzuca **każdy**
`git push`, w tym push z mirrora GitLab→GitHub. Mirror będzie kończył się błędem (`last_error`), a GitHub
przestanie być aktualizowany. Archiwum nie ma bypassu ani wyjątku dla konta mirrora; nie da się nim
zrobić „read-only dla zespołu + write dla mirrora”.

Do read-only z bypassem służy ruleset z `update` + `User` bypass (krok 2). „Archive” włącz dopiero po
**wyłączeniu/usunięciu push-mirrora** i decyzji, że GitHub ma już nigdy nie dostawać aktualizacji z GitLaba.

## 9. Rollback

- Przed punktem bez powrotu (§5.7): przywróć ruleset z `/tmp/github-ruleset-26372851.before.json` przez
  `gh api --method PUT repos/xWuWux/wlb-golden-image/rulesets/26372851 --input /tmp/github-ruleset-26372851.before.json`,
  usuń push-mirror w projekcie 62 (`DELETE /projects/62/remote_mirrors/:id` — id z `GET /projects/62/remote_mirrors`),
  w razie potrzeby włącz Actions (`PUT /repos/xWuWux/wlb-golden-image/actions/permissions` z `enabled=true`)
  i harmonogram projektu 63 (`PUT /projects/63/pipeline_schedules/8` z `active=true`), a potem wróć do
  mirroru GH→GL. Kolejność odwrotna niż przy flipie.
- Po §5.7: kod zostaje na GitLabie; rollback GitHuba oznacza tylko wyłączenie lustra i ewentualne
  przywrócenie rulesetu, bez cofania merge'y na GitLabie. Issues utworzone na GitLabie zostają.

## 10. Odnośniki weryfikacyjne

- Ruleset: <https://github.com/xWuWux/wlb-golden-image/rules/26372851>
- GitHub — rulesets i bypass: <https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/creating-rulesets-for-a-repository>
- GitHub — changelog „User bypass” (2026-05-07): <https://github.blog/changelog/2026-05-07-repository-rulesets-user-bypass-and-branch-renaming/>
- GitHub — REST rulesets (`PUT /repos/{owner}/{repo}/rulesets/{id}`): <https://docs.github.com/en/rest/repos/rules>
- GitHub — PAT i scope `workflow`: <https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens>
- GitHub — dostępne reguły (m.in. `Restrict updates`): <https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets>
- GitHub — archiwizacja repo (read-only, odrzuca push): <https://docs.github.com/en/repositories/archiving-a-github-repository/archiving-repositories>
- GitLab — push mirroring (GitHub: fine-grained PAT Contents + Workflows R/W): <https://docs.gitlab.com/user/project/repository/mirror/push/>
- GitLab — remote mirrors API: <https://docs.gitlab.com/api/remote_mirrors/>
