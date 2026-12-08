# RB-runnery-testy: Runnery GitLab CI i parytet testów (etapy 1–4b)

**Rola:** Administrator Platformy / Operator DevOps
**Odniesienia:** Jira IC20-804; zgłoszenie #25 (migracja CI/CD), #428 (warstwa platformy, WP2)
**Powiązane:** `RB-migracja-gitlab.md`, `.gitlab-ci.yml`, `ci/install-tools.sh`, `ci/guard.sh`

> Dokument żywy. Podstawa: **pierwszy realny pipeline GitLab `#9089`** (projekt `ip_cmc/wlb/golden-image`,
> id 62, `ref=main`, 2026-12-07). Służy pi (#428 / domykanie parytetu) i agy (WP7 / raport parytetu).

## 1. Inwentarz runnerów (dostępne dla projektu 62, online 2026-12-07)

| id | Nazwa | Online | Rola (wg nazwy / obserwacji) |
|---|---|---|---|
| 1 | *(bez opisu)* | tak | — |
| 3 | `tanuki-docker-r1` | tak | **docker** — obsłużył etapy 1–4b w `#9089` |
| 6 | `ipcmc-cortex-r1` | tak | ogólny |
| 7 | `ipcmc-cortex-builder` | tak | _[Niezweryfikowane]_ budowa (kandydat na etap 5a) |
| 8 | `ipcmc-cortex-kvm` | tak | _[Niezweryfikowane]_ **KVM** (kandydat na etap 5) |

> _[Niezweryfikowane]_ tagi i faktyczne możliwości (KVM, vCPU, dysk) — endpoint szczegółów runnera
> (`/projects/62/runners/:id`) jest niedostępny tokenem projektowym; role wywnioskowane z nazw.
> **Istotne:** wbrew wcześniejszemu wnioskowi „brak KVM" (dotyczył tylko `tanuki-docker-r1`),
> runner `ipcmc-cortex-kvm` jest **online** — etap 5 nie jest zablokowany brakiem runnera.

## 2. Pierwszy realny pipeline `#9089` (2026-12-07, source=schedule, ref=main)

CI na projekcie 62 był **wyłączony** (`builds_access_level=disabled`); włączony przez Ownera
(`builds_access_level=enabled`, `auto_devops_enabled=false`). Trigger: `source=api` jest odfiltrowany
przez `workflow:rules` → użyto jednorazowego harmonogramu (`source=schedule`, usunięty po odpaleniu).

| Job | Etap | Status | Czas | Runner | Przyczyna porażki |
|---|---|---|---|---|---|
| `changes` | przygotowanie | ✅ success | 27 s | docker | — |
| `lint` | lint | ✅ success | 71 s | `tanuki-docker-r1` | — |
| `build-check` | build | ❌ failed | 95 s | `tanuki-docker-r1` | `ssh-keygen: command not found` (+ brak systemd/rsyslog) |
| `security` | security | ❌ failed | 47 s | docker | `ci/install-tools.sh:109: sudo: command not found` |
| `observability` | security | ❌ failed | 55 s | docker | `Could not find a suitable TLS CA certificate bundle … certifi/cacert.pem` |
| `unit` | test | ❌ failed | 25 s | docker | `E: Unable to locate package kcov` |
| `mutation` | mutacje | ⏭️ skipped | — | — | zależy od `unit` (failed) |

**Wniosek:** wszystkie porażki to **braki pakietów / założenie `sudo`** na minimalnym obrazie
`ubuntu:24.04`, który GitHub Actions (`ubuntu-24.04`) ma preinstalowane. To nie błędy logiki testów.

## 3. Macierz: test → wymaganie środowiska → fix

| Job | Wymaga na runnerze | Źródło braku | Fix |
|---|---|---|---|
| `security` | `sudo` (lub brak założenia sudo) | `ci/install-tools.sh:109` zakłada `sudo` | **guard sudo**: `SUDO=""` gdy root/brak sudo |
| `build-check` | `openssh-client` (`ssh-keygen`) | `before_script` nie instaluje | dodać `openssh-client` |
| `unit` | `kcov` | pakiet spoza domyślnych repo | źródło `universe` lub alternatywa pokrycia |
| `observability` | poprawny bundle CA w venv | `certifi/cacert.pem` nieznaleziony | `REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt` / `PIP_CERT` |
| `build-check` | brak systemd/rsyslog toleruj | kontener bez systemd | `ci/build-check.sh`/`guard.sh` — degradacja (już częściowo w `guard.sh`) |

## 4. Reprodukcja lokalna (bez tanuki) — `gitlab-ci-local`

`gitlab-ci-local` używa **tego samego obrazu** (`ubuntu:24.04`), więc reprodukuje powyższe błędy i
pozwala naprawiać + walidować bez runnera GUMed (Docker + `npx` wystarczą):

```bash
cd wlb-golden-image
npx --yes gitlab-ci-local --list                                          # walidacja schematu + lista jobów
npx --yes gitlab-ci-local changes --variable CI_PIPELINE_SOURCE=merge_request_event
npx --yes gitlab-ci-local lint    --variable CI_PIPELINE_SOURCE=merge_request_event
```

Potwierdzone lokalnie **zielone**: `changes`, `lint` (0 błędów, `symbol_refs` PASS). Pozostałe joby
reprodukują te same braki środowiska co `#9089` — to pętla fix→walidacja bez tanuki.

## 5. Mapowanie etap → runner (plan)

| Etap | Runner docelowy | Uwaga |
|---|---|---|
| 1–4b (lint/build/security/test/mutacje) | `tanuki-docker-r1` (docker) | działa po domknięciu braków pakietów |
| 5 (integracja / budowa obrazu, KVM) | `ipcmc-cortex-kvm` _[Niezweryfikowane]_ | wymaga `/dev/kvm`; runner online |
| 5a (budowa bazy) | `ipcmc-cortex-builder` _[Niezweryfikowane]_ | artefakt bazy ≥6 GB (5a→5) |
| 6a/6b (benchmarki / efemeryczne) | OpenStack / efemeryczny | WP9/WP10 |

## 6. Luki parytetu do zamknięcia (actionable)

1. `ci/install-tools.sh` — **guard `sudo`** (dotyczy każdego runnera bez sudo). _(poza allowlistą #428)_
2. `.gitlab-ci.yml` `before_script` — dodać `sudo openssh-client`; ustawić CA bundle dla venv.
3. `unit` — źródło `kcov` (`universe`) lub zamiennik pokrycia.
4. `build-check`/`guard.sh` — potwierdzić degradację bez systemd (OOM/cgroup — powiązane z WP4/INFRA-75).

## 7. Status bramkowania

Dual-run: **GitHub Actions pozostaje jedyną wymaganą bramką**; status GitLaba jest **niewymagany**,
więc czerwony `#9089` **nie blokuje** pracy — to sygnał diagnostyczny parytetu, nie regresja.
