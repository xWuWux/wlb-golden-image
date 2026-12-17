# RB-runnery-testy: Runnery GitLab CI i parytet testów (etapy 1–5)

**Rola:** Administrator Platformy / Operator DevOps
**Odniesienia:** Jira IC20-804; zgłoszenie #25 (migracja CI/CD), #428 (warstwa platformy, WP2)
**Powiązane:** `RB-migracja-gitlab.md`, `.gitlab-ci.yml`, `ci/install-tools.sh`, `ci/guard.sh`

> **Właściciel:** Administrator Platformy / Operator DevOps. **Ostatnia weryfikacja:** 2026-12-15
> (etapy 0–5, 6a/release/retry na podstawie `.gitlab-ci.yml` + `ci/gitlab_stage5.py`).
> **Aktualizacja wymagana po:** każdym merge do `.gitlab-ci.yml`, zmianie obrazu runnera lub nowym runnerze.
> **Źródło dowodowe:** pipeline `#9089` — `https://tanuki.gumed.edu.pl/ip_cmc/wlb/golden-image/-/pipelines/9089`
> (jeden przebieg `source=schedule`; nie dowodzi stabilności jobów 1–4b). Służy pi (#428) i agy (WP7).

## 1. Inwentarz runnerów (dostępne dla projektu 62, inwentarz 2026-12-07; runner KVM — stan 2026-12-09)

| id | Nazwa | Online | Rola (wg nazwy / obserwacji) |
|---|---|---|---|
| 1 | *(bez opisu)* | tak | — |
| 3 | `tanuki-docker-r1` | tak | **docker** — obsłużył etapy 1–4b w `#9089` |
| 6 | `ipcmc-cortex-r1` | tak | ogólny |
| 7 | `ipcmc-cortex-builder` | tak | joby 1–4b (#449); **nie** 5a |
| 8 | `ipcmc-cortex-kvm` | tak | KVM (etap 5, #451) — specyfikacja niżej |

> Tagi i możliwości runnerów przez API (`/projects/62/runners/:id`) są **niedostępne tokenem projektowym**
> — poniższe pochodzi od właściciela infrastruktury (nie z niezależnej sondy API):
> runner KVM: `tags: [kvm]`, kontener z `/dev/kvm`, **bez** `privileged`, **24 vCPU / 64 GiB / 500 GB**,
> **3 joby naraz po 14 GiB / 7 CPU**, **tylko chronione refy** (bez MR), współdzielony z buildami GUMed.
> Etap 5 (#451) wdrożony; wymaga zielonego przebiegu `5 (general)` na chronionym refie (bramka G2).
> `kvm-probe` (#445) sprawdza `/dev/kvm` i `qemu-system-x86_64 --version`.
> _[Niezweryfikowane]_ `ipcmc-cortex-r1` (rola z nazwy).

## 2. Pierwszy realny pipeline `#9089` (2026-12-07, source=schedule, ref=main)

CI na projekcie 62 był **wyłączony** (`builds_access_level=disabled`); włączony przez Ownera
(`builds_access_level=enabled`, `auto_devops_enabled=false`). Trigger: `source=api` jest odfiltrowany
przez `workflow:rules` → użyto jednorazowego harmonogramu (`source=schedule`, usunięty po odpaleniu).

| Job | Etap | Status | Czas | Runner | Przyczyna porażki |
|---|---|---|---|---|---|
| `changes` | przygotowanie | ✅ success | 27 s | docker | — |
| `lint` | lint | ✅ success | 71 s | `tanuki-docker-r1` | — |
| `build-check` | build | ❌ failed | 95 s | `tanuki-docker-r1` | `ssh-keygen: command not found` (potwierdzona przyczyna; ostrzeżenia systemd/rsyslog **nie** były przyczyną) |
| `security` | security | ❌ failed | 47 s | docker | `ci/install-tools.sh:109: sudo: command not found` |
| `observability` | security | ❌ failed | 55 s | docker | `Could not find a suitable TLS CA certificate bundle … certifi/cacert.pem` |
| `unit` | test | ❌ failed | 25 s | docker | `E: Unable to locate package kcov` |
| `mutation` | mutacje | ⏭️ skipped | — | — | zależy od `unit` (failed) |

**Wniosek:** porażki są dwóch klas (nie wszystkie to „brak pakietu"): (a) **braki pakietów / założenie
`sudo`** na minimalnym obrazie `ubuntu:24.04` (build-check, security, unit) — GitHub Actions ma je
preinstalowane; (b) **konfiguracja** — `observability` padł na bundle CA w venvie (nie brak pakietu).
To nie błędy logiki testów. Uwaga: `kcov` **nie istnieje** w Ubuntu 24.04 (noble) — jest dopiero
w 26.04 (patrz niżej), więc to nie jest kwestia „włączyć universe".

## 3. Macierz: test → wymaganie środowiska → fix

| Job | Wymaga na runnerze | Źródło braku | Fix |
|---|---|---|---|
| `security` | `sudo` (lub brak założenia sudo) | `ci/install-tools.sh:109` zakłada `sudo` | **guard sudo**: `SUDO=""` gdy root/brak sudo |
| `unit` | `image: ubuntu:26.04` (kcov) + `jq`/`openssl`/`psmisc` **[zrobione na main]** | `kcov` nie istnieje w 24.04 — **naprawione** (`image:26.04`, pakiety w `before_script`). **Bieżący bloker:** `kcov` nie może ptrace-attach w kontenerze | **pozostaje** `kcov` ptrace: config runnera (`cap_add:[SYS_PTRACE]`/`seccomp`) lub kcov tolerancyjny |
| `observability` | (1) bundle CA w venv, (2) **Docker** | `certifi/cacert.pem` nieznaleziony; dodatkowo `ci/observability.sh:21,34` przy `CI=true` jest **fail-closed bez Dockera** (FAIL, nie SKIP) | `REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt`; zapewnić Docker (`docker:dind`/gniazdo) **lub** rozdzielić kontrakty statyczne od `wazuh_sample`/`desktop_smoke` |
| `build-check` | `openssh-client` (`ssh-keygen`) | potwierdzona przyczyna `#9089` | dodać `openssh-client`; `sudo` w `build-check.sh` tylko dla `nft -c`/kopii do `/etc/rsyslog.d` → bez sudo **pomijane**, nie FAIL; `rsyslogd -N1` nie wymaga systemd |

## 4. Reprodukcja lokalna (bez tanuki) — `gitlab-ci-local`

`gitlab-ci-local` uruchamia joby na obrazie z `.gitlab-ci.yml` i pozwala naprawiać + walidować **część**
etapów bez runnera GUMed (Docker + `npx`). **To pętla diagnostyczna, nie dowód parytetu:**

```bash
cd wlb-golden-image
npx --yes gitlab-ci-local --list                                          # walidacja schematu + lista jobów
npx --yes gitlab-ci-local changes --variable CI_PIPELINE_SOURCE=merge_request_event
npx --yes gitlab-ci-local lint    --variable CI_PIPELINE_SOURCE=merge_request_event
```

Potwierdzone lokalnie **zielone**: `changes`, `lint` (0 błędów, `symbol_refs` PASS) — to **nie całe 1–4b**.
Zastrzeżenia: `unit`/`mutation` używają `ubuntu:26.04` (`image` job-level), więc to nie „ten sam obraz"
co default `ubuntu:24.04`; `observability` wymaga Dockera i **nie** jest odtwarzany bez niego.

## 5. Mapowanie etap → runner (plan)

| Etap | Runner docelowy | Uwaga |
|---|---|---|
| 1–4b (lint/build/security/test/mutacje) | `ipcmc-cortex-builder` (`tags: [image-build]`) | #449; shared runnery tanuki wyłączone dla projektu |
| 5 (integracja / budowa obrazu, KVM) | `ipcmc-cortex-kvm` (`tags: [kvm]`, tylko chronione refy) | VM 250: 24 vCPU / 64 GiB / 500 GB, 3 joby po 14 GiB / 7 CPU, bez `privileged`; obraz 5a→5 przez `/ci-images` (bez artefaktów GitLaba) — #451 |
| 5a (budowa bazy) | `ipcmc-cortex-kvm` (`build-base` w potoku podrzędnym #451) | obraz + `build/artifacts` + `image_date` do `/ci-images/wlb-golden-image/<id potoku>`; sprzątanie po 2 dniach |
| 6a (benchmarki) | `ipcmc-cortex-kvm` — `perf` w child `ci/gitlab_stage5.py`, stage `perf` | **jest** (#483); opt-in `perf=true`, `needs:[build-base]`, `PERF_ENFORCE=0` (report-only); E2E na GUMed do potwierdzenia |
| release (tag) | `ipcmc-cortex-kvm` — `release` w child, stage `release` | **jest** (#481); tylko tag `vX.Y.Z`, `needs:[integration:general]`; pierwszy E2E pending |
| retry (parent + child) | `ipcmc-cortex-builder` (`retry-scan`, `WLB_RETRY_SCAN=1`) + natywne `retry:` | natywne `max: 1` w `default:` + child stage5; skaner `retry-scan` używa `--token-env GITLAB_RETRY_TOKEN` |
| 6b (efemeryczne) | **Proxmox** (WP10, P4) | **poza sprintem**; GUMed nie ma OpenStacka — bez `OPENSTACK_*`/`OS_*` |

## 6. Luki parytetu do zamknięcia (actionable)

**✅ Zrobione na main (`e555fea`):**
1. `ci/install-tools.sh` — guard `sudo` (root/`sudo -n`) — **#441 scalony**.
2. `.gitlab-ci.yml` `before_script` — `openssh-client`, `jq`, `openssl`, `psmisc` — **dodane**.
3. `unit`/`mutation` — `image: ubuntu:26.04` — **ustawione**.
4. `build-check` — `ssh-keygen` (`openssh-client`) — **naprawione** (`build-check` zielony w `#9195`).

**✅ Rozwiązane przez #449 (pipeline main `#9232` zielony na runnerze `ipcmc-cortex-builder`):**
5. `unit` — `kcov`/ptrace: **przechodzi** na runnerze IP_CMC (kontener dopuszcza ptrace); nie trzeba `cap_add` na współdzielonym runnerze.
6. `security` — cache `venv-lint`: **przechodzi** na runnerze IP_CMC (inne środowisko cache).
7. `observability` — #17/#106: **przechodzi** jako `observability-vnc`/`observability-wazuh` (sondy w obrazie joba, **bez Dockera**).

> Zmiana kluczowa: shared runnery instancji tanuki są **wyłączone dla projektu**; joby jadą na runner IP_CMC
> przez `tags:[image-build]` (#449). To przeniesienie rozwiązało blokery `#9195` bez decyzji D-U/D-O.

## 7. Status bramkowania

Dual-run: **GitHub Actions pozostaje jedyną wymaganą bramką**; status GitLaba jest **niewymagany**,
więc czerwony `#9089` **nie blokuje** pracy — to sygnał diagnostyczny parytetu, nie regresja.
