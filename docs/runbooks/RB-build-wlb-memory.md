# RB: Budowa i weryfikacja flavora wlb-memory

**Rola:** Administrator Platformy / Operator budowy obrazu
**Odniesienia:** #105 (aplikacje GUI), #106 (pulpit), #108 (RStudio / statystyka GUI), #109 (LabPlot), #63/#65 (utwardzenie, AppArmor)
**Co to:** warstwowy obraz `wlb-memory` = `wlb-general` + pulpit (rola `desktop`) + RStudio Server przez `jupyter-rsession-proxy` (rola `rstudio`) + aplikacje GUI „pod pamięć” (rola `memory_apps`: LibreOffice Calc, LabPlot). Obraz bazowy zostaje lekki (`ansible/desktop.yml:1-17`; `packer/wlb-memory.pkr.hcl:1-4`).

## 1. Wymagania wstępne

- KVM i narzędzia: `make doctor` zielone (`Makefile:23-24`; wzór `docs/runbooks/RB-build-wlb-histologia.md:9`).
- **Sieć w trakcie buildu** (gotowa VM jest offline): apt (LibreOffice Calc, `libreoffice-gtk3`, LabPlot), S3 (`s3.amazonaws.com` — `.deb` RStudio Server) oraz pip (`jupyter-rsession-proxy` w `/opt/tljh/user`) (`ansible/group_vars/all.yml:104-107`; `ansible/roles/rstudio/tasks/main.yml:4-10`; `ansible/roles/rstudio/tasks/main.yml:18-26`; `ansible/roles/memory_apps/tasks/main.yml:18-34`).
- **Miejsce:** `memory_disk_size` = `40G` (`packer/wlb-memory.pkr.hcl:19-22`), podczas gdy dysk bazy to `30G` (`packer/variables.pkr.hcl:28-32`). Komentarz w szablonie mówi, że pulpit + GUI wymagają więcej niż 30G, a „docelowy flavor z jamovi/LabPlot (#108/#109) wymaga podbicia” (`packer/wlb-memory.pkr.hcl:17-18`) — rozjazd komentarza z domyślnym `40G` i testem `labplot2`: **`[Do potwierdzenia]`** (bez zmian kodu w tym PR; szczegóły w §5). W CI krok „Miejsce na dysku (obraz + VM testowe)” usuwa preinstalacje runnera przed budową — komentarz odnotowuje „No space left” po ~22 GB przy wlb-memory + bazie + konwersjach qemu-img (`.github/workflows/ci.yml:615-624`).
- **Czas buildu** bazy i warstwy: `[Do potwierdzenia]` (brak wartości w kodzie).
- Domyślne zasoby maszyny budującej: `build_cpus=4`, `build_memory=6144` (`packer/variables.pkr.hcl:34-43`).

## 2. Przypięte wersje / parametry (w `ansible/group_vars/all.yml`)

- RStudio Server: `rstudio_server_deb_url` przypina `.deb` `rstudio-server-2026.09.0-174-amd64.deb` (`ansible/group_vars/all.yml:104-107`); `rstudio_rsession_proxy_spec: jupyter-rsession-proxy` (`ansible/group_vars/all.yml:107`); instalacja `.deb` ponawia 3× co 30 s (`ansible/roles/rstudio/tasks/main.yml:4-10`), samodzielna usługa `rstudio-server` jest wyłączona i zatrzymana (`ansible/roles/rstudio/tasks/main.yml:12-16`).
- Pulpit: `wlb_desktop_enabled: false` i `desktop_proxy_spec: jupyter-remote-desktop-proxy` w bazie; warstwa `desktop.yml` nakłada role `desktop`, `rstudio`, `memory_apps` bezpośrednio (`ansible/group_vars/all.yml:109-112`; `ansible/desktop.yml:1-4`; `ansible/desktop.yml:14-17`).
- Aplikacje GUI: LibreOffice Calc + `libreoffice-gtk3` (`ansible/roles/memory_apps/tasks/main.yml:18-26`); LabPlot z apt — pakiet `labplot` (komentarz roli: LabPlot 2.12.1 w Ubuntu noble) (`ansible/roles/memory_apps/tasks/main.yml:28-34`); test akceptacyjny wymaga binarki `labplot2` i kafelka `org.kde.labplot2.desktop`/`labplot2.desktop` (`tests/acceptance.d/45-memory.sh:13-18`).
- Odrzucone na tym flavorze: jamovi/JASP (tylko Flatpak) i RKWard (ABI R: obraz ma R z CRAN 4.6.x, a rkward z Ubuntu wymaga `r-graphics-engine-16` = R 4.4) (`ansible/desktop.yml:6-9`; `ansible/roles/memory_apps/tasks/main.yml:6-8`).
- Metadane flavora: `/etc/wlb/image-release` nadpisywane w `post_tasks` na `wlb-memory` (`ansible/desktop.yml:19-31`).

## 3. Budowa

```bash
# 3.1 Baza (jak zwykle; wzór: docs/runbooks/RB-build-wlb-histologia.md:23-25)
make build
BASE=$(ls -t output/wlb-general-*/wlb-general-*.qcow2 | head -1)

# 3.2 Flavor wlb-memory (warstwowo na bazie; wzór: docs/runbooks/RB-build-wlb-histologia.md:27-29)
packer build -only='wlb-memory.*' \
  -var image_version=0.1.0 -var base_image="$BASE" packer/
```

`make build` buduje bazę (`Makefile:67-68`); build `wlb-memory` przyjmuje `base_image` (`iso_url = var.base_image`, `disk_image = true`, `disk_size = var.memory_disk_size`) (`packer/wlb-memory.pkr.hcl:8-15`; `packer/wlb-memory.pkr.hcl:31-36`), uruchamia playbook `ansible/desktop.yml` (`packer/wlb-memory.pkr.hcl:75-85`). Wynik: `output/wlb-memory-<wersja>-<data>/wlb-memory-<wersja>-<data>.qcow2` (`packer/wlb-memory.pkr.hcl:26-29`; `packer/wlb-memory.pkr.hcl:63-64`) + kompresja zstd (`packer/wlb-memory.pkr.hcl:92-102`) + manifest i SHA-256 (`packer/wlb-memory.pkr.hcl:104-121`).

**Raport rozmiaru i próg:** `ci/integration.sh` **nie wywołuje** `ci/image-size-report.sh` w `memory_flavor` (`ci/integration.sh:746-774`) — w odróżnieniu od pediatrii (`ci/integration.sh:741`), radiologii (`ci/integration.sh:710`) i histologii (`ci/integration.sh:802`). Brak progu `WLB_IMAGE_SIZE_MAX_GIB` dla memory w kodzie: **`[Do potwierdzenia]`** (bez zmian kodu w tym PR). Ręcznie można uruchomić `ci/image-size-report.sh OBRAZ.qcow2 [ETYKIETA]` (`ci/image-size-report.sh:5-8`; `ci/image-size-report.sh:13-19`); semantyka progu i błędu pomiaru: `ci/image-size-report.sh:20-45`.

## 4. Weryfikacja

### 4.1 Automatyczna (akceptacja)

Fragment adaptacyjny (aktywny tylko na tym flavorze): `tests/acceptance.d/45-memory.sh:2-5` — LibreOffice (binarka, kafelek Calc, plugin VCL GTK3) (`tests/acceptance.d/45-memory.sh:6-11`), LabPlot 2 (`labplot2` + kafelek) (`tests/acceptance.d/45-memory.sh:13-18`), konwersja Calc CSV→ODS headless (`tests/acceptance.d/45-memory.sh:20-32`), RStudio (binarka `rserver`, samodzielna usługa wyłączona, `jupyter_rsession_proxy` w TLJH) (`tests/acceptance.d/45-memory.sh:34-42`). Ponadto wspólne fragmenty pulpitu: `tests/acceptance.d/40-pulpit.sh:2-8` (XFCE/VNC/AppArmor), `tests/acceptance.d/41-biuro.sh:2-8` (standard biurowy pulpitu), `tests/acceptance.d/43-kafelki-exec.sh:2-5` (Exec kafelków), `tests/acceptance.d/45-pulpit-render.sh:2-10` (render-smoke), `tests/acceptance.d/46-gui-launch.sh:2-19` (GUI-launch LibreOffice). Uruchom: `make test-up` + `make test` (`Makefile:71-75`; wzór `docs/runbooks/RB-build-wlb-histologia.md:38`).

### 4.2 Ręczna (w uruchomionej VM, jako root)

```bash
grep -x "WLB_IMAGE_NAME=wlb-memory" /etc/wlb/image-release      # tests/acceptance.d/45-memory.sh:4
test -x /usr/bin/libreoffice                                     # tests/acceptance.d/45-memory.sh:6
command -v labplot2                                              # tests/acceptance.d/45-memory.sh:16
test -x /usr/lib/rstudio-server/bin/rserver                      # tests/acceptance.d/45-memory.sh:38
systemctl is-enabled rstudio-server                              # tests/acceptance.d/45-memory.sh:39-40 (ma być WYŁĄCZONA)
/opt/tljh/user/bin/python -c "import jupyter_rsession_proxy"     # tests/acceptance.d/45-memory.sh:41-42
```

### 4.3 GUI (przez pulpit)

Zaloguj się do huba, kafelek **„Desktop”** → pulpit XFCE → uruchom **Calc** (stockowy kafelek `libreoffice-calc.desktop`, `tests/acceptance.d/45-memory.sh:9`) i **LabPlot** (kafelek `org.kde.labplot2.desktop`/`labplot2.desktop`, `tests/acceptance.d/45-memory.sh:17-18`). **RStudio** to osobny kafelek **„RStudio”** w Launcherze JupyterLab (proxy, nie pulpit) (`docs/runbooks/RB-build-wlb-histologia.md:51`; `tests/acceptance.d/45-memory.sh:34-37`; `tests/acceptance.d/45-memory.sh:41-42`). Render-smoke i GUI-launch są domyślnie niebramkujące: promocja `WLB_RENDER_SMOKE_GATING=1` (`tests/acceptance.d/45-pulpit-render.sh:2-10`) i `WLB_GUILAUNCH_GATING=1` (`tests/acceptance.d/46-gui-launch.sh:18-19`).

## 5. Tryby błędów

| Objaw | Przyczyna / naprawa |
|---|---|
| jamovi/JASP/RKWard niedostępne | świadomie odrzucone na wlb-memory: Flatpak oraz ABI R (R 4.6.x vs R 4.4 dla rkward); statystykę GUI pełni RStudio (`ansible/desktop.yml:6-9`; `ansible/roles/memory_apps/tasks/main.yml:6-8`) |
| LabPlot: brak binarki `labplot2`/kafelka | w Ubuntu noble nazwy mają sufiks „2”; nie zakładać gołego `labplot` (`tests/acceptance.d/45-memory.sh:13-15`) |
| rozmiar dysku / komentarz packera | komentarz `packer/wlb-memory.pkr.hcl:17-18` mówi o podbiciu pod jamovi/LabPlot, a domyślny dysk to `40G` (`packer/wlb-memory.pkr.hcl:19-22`) i test wymaga `labplot2` (`tests/acceptance.d/45-memory.sh:13-18`) — **`[Do potwierdzenia]`**, bez zmian kodu w tym PR |
| `No space left` w buildzie / na runnerze | podbij `memory_disk_size` (`packer/wlb-memory.pkr.hcl:19-22`; wzór `docs/runbooks/RB-build-wlb-histologia.md:62`); w CI runner czyści duże katalogi (`No space left` po ~22 GB, #203) (`.github/workflows/ci.yml:615-624`) |
| LibreOffice renderuje się brzydko (fallback „gen”) | brak pluginu VCL GTK3 — wymagany `libreoffice-gtk3` (`ansible/roles/memory_apps/tasks/main.yml:23-25`; test `tests/acceptance.d/45-memory.sh:10-11`) |
| licznik AppArmor complain > 0 po instalacji | LibreOffice/LabPlot wnoszą profile w complain — rola ustawia enforce wszystkich nowych profili (`ansible/roles/memory_apps/tasks/main.yml:36-81`; test `tests/acceptance.d/40-pulpit.sh:13-22`) |
| samodzielna usługa `rstudio-server` aktywna | dostęp tylko przez hub (`jupyter-rsession-proxy`); rola wyłącza i zatrzymuje usługę (`ansible/roles/rstudio/tasks/main.yml:1-3`; `ansible/roles/rstudio/tasks/main.yml:12-16`; test `tests/acceptance.d/45-memory.sh:39-40`) |
| natywna apka GUI pod XFCE: „Failed to open display” | domyślny `xstartup` nie eksportuje `XAUTHORITY`; fix w `/opt/wlb/desktop/wlb-desktop-xstartup` (`tests/acceptance.d/46-gui-launch.sh:4-8`) |
| render-smoke / GUI-launch FAIL | testy runtime wrażliwe na czas — domyślnie SKIP; promocja zmiennymi `WLB_RENDER_SMOKE_GATING=1` / `WLB_GUILAUNCH_GATING=1` (`tests/acceptance.d/45-pulpit-render.sh:2-10`; `tests/acceptance.d/46-gui-launch.sh:18-19`) |

## 5a. Bramka CI (opt-in, #105)

Flavor jest budowany i testowany w etapie 5 **tylko na żądanie** (`ci/changes.sh:155-169`; `.github/workflows/ci.yml:661-663`):
- etykieta **`build-memory`** na PR, **albo**
- zmiana plików flavora (`ansible/roles/{memory_apps,desktop}`, `ansible/desktop.yml`, `packer/wlb-memory.pkr.hcl`, `tests/acceptance.d/{40-pulpit,41-biuro,45-memory}.sh`) — `ci/changes.sh:73-80`, **albo**
- nocny pełny build (`ci/changes.sh:22-24`; `ci/changes.sh:162-164`) lub ręczny `workflow_dispatch` (`ci/changes.sh:165-166`).

Wtedy `ci/integration.sh` po bazie buduje memory (`memory_flavor`, `ci/integration.sh:746-774`) i uruchamia akceptację: `packer build -only='wlb-memory.*'` z `base_image` (`ci/integration.sh:763-768`), `acceptance_with_kernel ... acceptance-memory` (`ci/integration.sh:773`). **Uwaga:** w tej funkcji nie ma wywołania `ci/image-size-report.sh` (`ci/integration.sh:746-774`) — inaczej niż w pediatrii (`ci/integration.sh:741`), radiologii (`ci/integration.sh:710`) i histologii (`ci/integration.sh:802`); próg rozmiaru dla memory: **`[Do potwierdzenia]`**. Dystrybucja wariantów: `ci/integration.sh:865-866` oraz w `all`: `ci/integration.sh:890`; przy `WLB_BUILD_MEMORY=0` i pojedynczym jobie flavora skrypt zgłasza desync (`ci/integration.sh:750-757`).

## 6. Uwagi

- RStudio Server realizuje warstwę statystyki z GUI (#108) przez `jupyter-rsession-proxy` zamiast jamovi/JASP/RKWard (`ansible/desktop.yml:6-9`; `ansible/roles/memory_apps/tasks/main.yml:6-8`).
- Rola `rstudio` jest celowo przed `memory_apps`: finalny task AppArmor enforce w `memory_apps` obejmuje też pakiety RStudio (`ansible/desktop.yml:10`).
- To warstwa: zmiana ról/aplikacji = edycja roli + ponowny build warstwy, baza bez zmian (`packer/wlb-memory.pkr.hcl:1-4`; wzór `docs/runbooks/RB-build-wlb-histologia.md:76`).
- Target E2E jest wyliczany z profilu budowy: `wlb_enable_e2e_target` przepuszczane jako `local.wlb_e2e_target_enabled` (`packer/wlb-memory.pkr.hcl:83`; `packer/variables.pkr.hcl:73-77`); CI buduje z `wlb_build_profile=test` i `wlb_enable_e2e_target=true` (`ci/integration.sh:768`), produkcja ma `false` (`packer/variables.pkr.hcl:53-57`).
- Czasy buildów: `[Do potwierdzenia]` (brak wartości w kodzie).
