# RB-migracja-gitlab: Migracja repozytorium wlb-golden-image na GitLab GUMed

**Rola:** Administrator Platformy / Operator DevOps
**Odniesienia:** Jira IC20-804 (epik IC20-575); zgłoszenie #25 (migracja CI/CD)
**Zależności:** dostęp do `tanuki.gumed.edu.pl` (bramka G1), GitHub `xWuWux/wlb-golden-image`

> Migracja ma dwie fazy: **1) kod** (ten runbook) i **2) CI/CD** (osobno — plan v0.1 w IC20-804).
> Do cutoveru GitHub pozostaje źródłem prawdy (dual-run); rollback nie rusza kodu na GitHubie.

## Metoda (zaktualizowana 2026-12-07)

Importer GitLab z GitHuba **nie jest używany**: tworzy **nowy** projekt z nowymi IID-ami i gubi daty
issues/komentarzy — rozjechałby istniejący projekt 62 oraz markery migracji danych. Zamiast tego:

| Zawartość | Metoda | Stan |
|---|---|---|
| **Kod** (historia, gałęzie, tagi) | **mirror push** GitHub→GitLab (projekt `mirror-control`, `sync.sh` + harmonogram, force-push co 30 min) | **działa** — `main` na tanuki == GitHub (`27d6de9`) |
| **Issues / komentarze / labele / milestone** | **narzędzie API `migracja-issues/`** (idempotentne, markery `gh-migration:*`) | przepilotowane (3/166); pełny bieg przy cutoverze |
| **MR / wiki / Projects / Boards** | poza zakresem automatu — ręcznie przy cutoverze, jeśli wymagane | — |

## Faza 0 — stan wyjściowy (kickoff, 2026-12-02)
Zarejestrowany stan początkowy przed uruchomieniem mirrora:
- Repo spójne: 0 otwartych PR-ów blokujących, zdalnie tylko `main`, `.git` ≈ 22 MB, 0 tagów.
- `gitleaks` skanuje historię w CI (brak sekretów w kodzie).
- `tanuki.gumed.edu.pl` osiągalny z maszyny deweloperskiej (HTTP 302 → logowanie GitLaba).

## Struktura docelowa (projekty w grupie `ip_cmc/wlb`)

Migrujemy jako **dwa repozytoria**, nie cztery:

| Projekt tanuki | Źródło | Zawartość |
|---|---|---|
| `ip_cmc/wlb/golden-image` | mirror z GitHub `xWuWux/wlb-golden-image` | **kod** (Packer/Ansible/CI) — pełna historia, gałęzie, tagi |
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
- **Issues/labele/milestone tworzone przez API są poza mirroringiem repo** — mirror force-pushuje
  tylko kod, więc dane migracji issues nie są nadpisywane.
- **Po cutoverze** (GitLab CI zielony + wyłączenie mirrora) źródłem prawdy staje się GitLab i dopiero
  wtedy przechodzimy na push/MR na tanuki. Token push mirrora wygasa **2027-11-04** (zrotować wcześniej).

## Prerekwizyty (bramka G1)
1. **Projekt/grupa docelowa na tanuki** + konto z rolą Maintainer/Owner. *(Zrobione: projekt `ip_cmc/wlb/golden-image`, id 62.)*
2. **Token GitLab**: `write_repository` dla mirrora (push kodu) oraz `api` dla migracji issues.
3. **Włączenie CI na projekcie 62** (`jobs_enabled`) — obecnie **wyłączone** (`jobs_enabled=false`,
   endpoint `pipelines` → HTTP 403); blokuje uruchomienie pipeline'u GitLaba (#436).

> Egres GitLab→github.com (wymagany przez importer) jest nieistotny — importera nie używamy.

## Kroki: kod (mirror push)
Realizowane automatycznie przez `mirror-control`. Wariant ręczny/awaryjny z maszyny deweloperskiej:
```bash
git clone --mirror https://github.com/xWuWux/wlb-golden-image.git wlb.git
cd wlb.git
git remote add gitlab https://tanuki.gumed.edu.pl/ip_cmc/wlb/golden-image.git
git push --mirror gitlab        # token/klucz z write_repository
```
Przenosi kod + historię + gałęzie + tagi. **Issues/MR NIE** — osobno (niżej).

## Kroki: dane (issues) — narzędzie `migracja-issues/`
Uruchamiane **przy cutoverze** (nie w dual-run — do tego czasu GitHub pozostaje domem issues):
```bash
cd migracja-issues
python3 migrate.py export                                            # odśwież snapshot z GitHuba
python3 migrate.py plan                                              # podgląd (bez zapisu)
python3 migrate.py run --phase all --yes                            # pełna migracja (166 issues + 327 komentarzy)
python3 verify_migration.py verify --snapshot snapshot --out report  # wymagane FAIL=0
```
Idempotentne (markery `gh-migration:*`); drugi bieg = 0 zapisów. Pilot 3/166 potwierdził metodę
i został usunięty — projekt 62 ma obecnie **0 issues** (scaffolding 33 labele + 3 milestone zostawiony).
Snapshot zamrożony: 166 issues (114 open / 52 closed), 327 komentarzy, 33 labele, 3 milestone.

## Po migracji — sekrety i zmienne CI/CD (GitLab → Settings → CI/CD → Variables)
Sekrety (masked + protected):

| Nazwa | Rola |
|---|---|
| `OTEL_EXPORTER_OTLP_HEADERS` | nagłówki eksportu telemetrii |

Zmienne zwykłe: `OTEL_EXPORTER_OTLP_ENDPOINT`, `WLB_CHANNEL_GATING`, `WLB_LYNIS_BASELINE`,
`WLB_LYNIS_GATING`.

> **Stan po issue #5 (2026-12-15):** projekt 62 ma też `GITLAB_TOKEN` (`read_api`, masked+protected)
> i `GITLAB_RETRY_TOKEN` (`api`, masked+protected) oraz protected tag `v*`; merge gate
> (`only_allow_merge_if_pipeline_succeeds=true`, `allow_merge_on_skipped_pipeline=false`) jest
> włączony. Szczegóły i otwarte punkty: `ip_cmc/wlb/golden-image#5`.

> **Bez OpenStacka:** GUMed nie ma OpenStacka, więc `OPENSTACK_CLOUDS_YAML`, `OPENSTACK_*` i `OS_*`
> nie są potrzebne. Etap 6b to **Proxmox** (WP10, P4, poza sprintem).

## Weryfikacja poprawności
- **Kod:** SHA `main` tanuki == GitHub po synchronizacji mirrora (obecnie GitHub `f6be5f6`,
  GitLab `fded4a5` — mirror dogania co 30 min), zgodna liczba commitów/gałęzi/tagów.
- **Issues (po cutoverze):** `verify_migration.py verify` → FAIL=0; drugi `plan` = 0 zapisów.
- **Smoke:** z klona tanuki `make doctor` oraz `make ci` (etapy 1–4b) — możliwe dopiero po włączeniu CI
  na projekcie 62.

## Faza CI/CD (osobno — po migracji kodu)
Plan v0.1 w komentarzu IC20-804 (WP1–WP10, bramki G0–G3, decyzje D0–D5). Stan na 2026-12-10:
- **#429/#428** (shim `ci/common.sh` + dokończenie WP2) — scalone (#439/#441).
- **#436** (`.gitlab-ci.yml` etapy 1–4b, WP3) — scalony; CI na projekcie 62 jest włączone
  (pipeline `#9533`, sha `fded4a5`).
- **#445** (probe KVM, WP8) — scalony; `kvm-probe` ✅ na `main` (`/dev/kvm` r/w).
- **#449** (sondy #17/#106 bez Dockera) — scalony; `observability`/`wazuh`/`vnc` zielone.
- **#451** (etap 5 GitLab, WP4) — **scalony**: `ci/gitlab_stage5.py` generuje potok podrzędny
  (`etap-5-plan` → `etap-5`), `build-base` (5a) + `integration:<flavor>`; obraz 5a→5 przez
  `/ci-images/wlb-golden-image/<id potoku nadrzędnego>` na runnerze, **nie przez artefakty GitLaba**;
  tylko chronione refy. Runner `ipcmc-cortex-kvm` (VM 250): 24 vCPU / 64 GiB, 3 joby po 14 GiB / 7 CPU.
- **#455** (WP5 mostek statusów), **#457** (WP7 parytet), **#458** (0/4c/4d) i **#461**
  (doc citations) — scalone; **#463** (docs-all), **#464** (JOB-TOKEN) i **#465** (telemetry) — otwarte.
- **6b** = **Proxmox** (WP10, P4) — **poza sprintem**; GUMed nie ma OpenStacka, więc `OPENSTACK_*`
  i `OS_*` nie są potrzebne.

## Rollback
Do cutoveru **kod na GitHubie jest nietknięty** i pozostaje bramką (Actions = jedyny wymagany status).
Wycofanie:
- **Zatrzymać mirror** (harmonogram `mirror-control`) — tanuki przestaje być aktualizowane.
- Opcjonalnie wyczyścić projekt 62 (kod jest lustrem GitHuba, bez unikalnej pracy do utraty).
- **Issues:** migracja jest osobna i idempotentna — ewentualne wpisy w GitLabie można usunąć (jak pilot).

GitLab zgłasza status niewymagany, więc wycofanie nie blokuje pracy ani merge na GitHubie.
