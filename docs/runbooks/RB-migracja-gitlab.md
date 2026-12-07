# RB-migracja-gitlab: Migracja repozytorium wlb-golden-image na GitLab GUMed

**Rola:** Administrator Platformy / Operator DevOps
**Odniesienia:** Jira IC20-804 (epik IC20-575); zgłoszenie #25 (migracja CI/CD)
**Zależności:** dostęp do `tanuki.gumed.edu.pl` (bramka G1), GitHub `xWuWux/wlb-golden-image`

> Migracja ma dwie fazy: **1) kod** (ten runbook) i **2) CI/CD** (osobno — plan v0.1 w IC20-804).
> Do cutoveru GitHub pozostaje źródłem prawdy (dual-run); rollback nie rusza kodu na GitHubie.

Metoda wybrana: **importer GitLab z GitHuba** (kod + historia + issues + MR + wiki).
Fallback, gdy GitLab nie ma egresu do github.com: **mirror push** z maszyny deweloperskiej.

## Faza 0 — przygotowanie (stan wyjściowy)
- Repo w stanie spójnym: **0 otwartych PR-ów**, zdalnie tylko `main`.
- `.git` ≈ 22 MB, 0 tagów; `gitleaks` skanuje historię w CI (brak sekretów w kodzie).
- `tanuki.gumed.edu.pl` osiągalny z maszyny deweloperskiej (HTTP 302 → logowanie GitLaba).

## Struktura docelowa (projekty w grupie `ip_cmc/wlb`)

Migrujemy jako **dwa repozytoria**, nie cztery:

| Projekt tanuki | Źródło | Zawartość |
|---|---|---|
| `ip_cmc/wlb/golden-image` | import z GitHub `xWuWux/wlb-golden-image` | **kod** (Packer/Ansible/CI) — pełna historia, gałęzie, tagi |
| `ip_cmc/wlb/dokumentacja` | lokalny `wlb-dokumentacja/` | **dokumenty źródłowe** (OPZ/Regulamin/SLA/specyfikacje/standardy) |

> **Worktree ≠ repozytorium.** Lokalne worktree (np. `wlb-platform` — PR #429, `wlb-tre` — PR #431)
> to **gałęzie** jednego repo `golden-image`, **nie** osobne kodbazy; worktree gałęzi już scalonych
> są usuwane (np. `wlb-migracja`, PR #427 — zniknął po merge). Mapowanie takich gałęzi 1:1 na osobne
> projekty GitLaba dałoby **kopie tej samej historii, osobne CI i dryf**. Ewentualny podział
> `golden-image` na komponenty (image / deployment / kontrole TRE) to świadoma decyzja po migracji,
> poparta ADR — nie efekt uboczny worktree.

## Dual-run — NIE pushować bezpośrednio na tanuki

Do cutoveru kod jest synchronizowany **jednokierunkowo GitHub → GitLab** przez osobny projekt
`ip_cmc/wlb-golden-image-mirror-control` (`sync.sh` + harmonogram): **force-push co 30 min**,
z archiwizacją przepisanych gałęzi w `mirror-archive/`. Konsekwencje:

- **Źródłem prawdy jest GitHub.** Repo `ip_cmc/wlb/golden-image` na tanuki to **lustro** — wszelkie
  commity wypchnięte tam bezpośrednio zostaną **nadpisane przy następnym syncu (≤30 min)**.
- **Praca i bramka: GitHub.** Zmiany wchodzą przez PR na GitHubie (GitHub Actions = wymagana bramka
  merge). Przestrzeń `mirror-archive/` na tanuki jest zastrzeżona — nie tworzyć tam gałęzi.
- **Po cutoverze** (GitLab CI zielony + wyłączenie mirrora) źródłem prawdy staje się GitLab i dopiero
  wtedy przechodzimy na push/MR na tanuki. Token push mirrora wygasa **2027-11-04** (zrotować wcześniej).

## Prerekwizyty wykonania importu (bramka G1)
1. **Projekt/grupa docelowa na tanuki** + konto z rolą Maintainer/Owner.
2. **Egres sieciowy GitLab → github.com** (importer pociąga z GitHuba). Jeśli brak → fallback (niżej).
3. **GitHub Personal Access Token** (scope `repo`, `read:org`) dla importera.

## Kroki importu (GitLab UI)
`New project → Import project → GitHub → <token> → xWuWux/wlb-golden-image → Import`.
- **Przenosi:** kod + pełna historia, gałęzie, tagi, issues, PR→MR, komentarze, labels, milestones, wiki.
- **NIE przenosi:** workflowy Actions (zostają w `.github/` jako martwy kod), sekrety/zmienne Actions,
  branch protection/rulesets, historia przebiegów CI, Projects/Boards, webhooki.

## Po imporcie — odtworzyć ręcznie (GitLab → Settings → CI/CD → Variables)
Sekrety (masked + protected):

| Nazwa | Rola |
|---|---|
| `OPENSTACK_CLOUDS_YAML` | poświadczenia OpenStack (etap 6b, efemeryczny) |
| `OTEL_EXPORTER_OTLP_HEADERS` | nagłówki eksportu telemetrii |

Zmienne zwykłe: `OPENSTACK_EPHEMERAL`, `OPENSTACK_RUNNER`, `OS_CLOUD`, `OS_TEST_FLAVOR`,
`OS_TEST_NETWORK`, `OTEL_EXPORTER_OTLP_ENDPOINT`, `WLB_CHANNEL_GATING`, `WLB_LYNIS_BASELINE`,
`WLB_LYNIS_GATING`.

## Weryfikacja poprawności (po imporcie)
- `git clone` z tanuki → porównać: SHA `main` == GitHub, liczba commitów, gałęzi, tagów, issues, MR.
- Smoke: z klona tanuki `make doctor` oraz `make ci` (etapy 1–4b) dają ten sam wynik co na GitHubie.

## Fallback — mirror push (gdy brak egresu GitLab → GitHub)
```bash
git clone --mirror https://github.com/xWuWux/wlb-golden-image.git wlb.git
cd wlb.git
git remote add gitlab https://tanuki.gumed.edu.pl/<grupa>/wlb-golden-image.git
git push --mirror gitlab        # wymaga tokenu/klucza z write_repository
```
Przenosi kod + historię + gałęzie + tagi. **Issues/MR NIE** — osobno (import przez API albo ręcznie).

## Faza CI/CD (osobno — po migracji kodu)
Plan v0.1 w komentarzu IC20-804 (WP1–WP10, bramki G0–G3, decyzje D0–D5). Fundament przenośności
(#25): dokończyć shim platformy w `ci/common.sh`, test-kontrakt przenośności, szkic `.gitlab-ci.yml`.

## Rollback
Do cutoveru Actions jest jedyną wymaganą bramką, GitLab zgłasza status niewymagany;
wycofanie = wyłączenie dual-run / wyczyszczenie projektu GitLab. Kod na GitHubie nietknięty.
