# RB: Budowa i weryfikacja flavora wlb-pediatria

**Rola:** Administrator Platformy / Operator budowy obrazu
**Odniesienia:** #271 (flavor), #106 (pulpit), #107/#108 (Calc, jamovi), #369/#406 (provisioning PG, DBeaver)
**Co to:** warstwowy obraz `wlb-pediatria` = `wlb-general` + pulpit (rola `desktop`) + lokalny PostgreSQL 16 (rola `postgres`, headless) + DBeaver CE (rola `dbeaver`) + aplikacje biurowe/statystyczne (rola `office_apps`: LibreOffice Calc, jamovi-Flatpak). Obraz bazowy zostaje lekki (`ansible/pediatria.yml:1-12`; `packer/wlb-pediatria.pkr.hcl:1-5`).

## 1. Wymagania wstępne

- KVM i narzędzia: `make doctor` zielone (`Makefile:23-24`; wzór `docs/runbooks/RB-build-wlb-histologia.md:9`).
- **Sieć w trakcie buildu** (gotowa VM jest offline): apt (PostgreSQL 16, LibreOffice, Flatpak), GitHub Releases (`.deb` DBeaver CE), Maven Central + mirror GCS (pgJDBC) oraz **Flathub** (`flathub.org`/`dl.flathub.org` — jamovi i runtime `org.freedesktop.Platform`) (`ansible/group_vars/all.yml:117-121`; `ansible/group_vars/all.yml:283-296`; `ansible/roles/office_apps/tasks/main.yml:10-11`). Na zamkniętej allowliście budowania dopisz Flathub — bez tego instalacja jamovi padnie na braku sieci (`ansible/roles/office_apps/tasks/main.yml:10-11`; `ansible/roles/office_apps/tasks/main.yml:63-68`).
- **Miejsce:** `pediatria_disk_size` = `50G` (`packer/wlb-pediatria.pkr.hcl:15-18`); po cleanupie/fstrim rootfs zajął 11,43 GiB (fstrim zwolnił 36,1 GiB), a 50G daje zapas na bufory apt/OSTree/DBeaver bez wzrostu skompresowanego qcow2 (`packer/wlb-pediatria.pkr.hcl:10-14`). jamovi (app + runtime) to ~2 GB pobrania (`packer/wlb-pediatria.pkr.hcl:10-14`).
- **Czas buildu** bazy i warstwy: `[Do potwierdzenia]` (brak wartości w kodzie).
- Domyślne zasoby maszyny budującej: `build_cpus=4`, `build_memory=6144` (`packer/variables.pkr.hcl:34-43`).

## 2. Przypięte wersje / parametry (w `ansible/group_vars/all.yml`)

- PostgreSQL: `wlb_pg_version: 16`, dane na `/workspace/pgdata` (nasłuch tylko `127.0.0.1`), konta `jupyter-uNN` → rola `uNN`, baza `db_uNN` (`ansible/group_vars/all.yml:263-268`); limity: shared_buffers 256MB, work_mem 16MB, maintenance_work_mem 128MB, max_connections 32, memory_max 1G (`ansible/group_vars/all.yml:269-273`); limity roli: statement_timeout 30min, idle_in_transaction_timeout 10min, temp_file_limit 2GB, connection_limit 5 (`ansible/group_vars/all.yml:274-278`); audyt: `log_statement: ddl`, `log_min_duration_ms: 5000`, pgaudit domyślnie wyłączony (`ansible/group_vars/all.yml:279-281`).
- DBeaver CE: `wlb_dbeaver_version: 26.2.4` z `.deb` po SHA-256 (`ansible/group_vars/all.yml:283-287`); pgJDBC `42.7.14` z SHA-256, pobierany z Maven Central z mirrorem GCS na HTTP 429 (`ansible/group_vars/all.yml:288-295`) i instalowany do `/opt/wlb/drivers/postgres/` (`ansible/group_vars/all.yml:296`).
- Biuro/statystyka: LibreOffice Calc + `libreoffice-gtk3` (`ansible/roles/office_apps/tasks/main.yml:25-33`); jamovi `org.jamovi.jamovi` z Flathub, bez przypięcia wersji w tasku (instalacja `--system` z Flathub; wersja zależy od repozytorium w chwili buildu), dane przez override `filesystem=/workspace` (`ansible/group_vars/all.yml:117-124`; `ansible/roles/office_apps/tasks/main.yml:63-69`; `ansible/roles/office_apps/tasks/main.yml:76-93`).
- Metadane flavora: `/etc/wlb/image-release` nadpisywane w `post_tasks` na `wlb-pediatria` (`ansible/pediatria.yml:14-25`).

## 3. Budowa

```bash
# 3.1 Baza (jak zwykle; wzór: docs/runbooks/RB-build-wlb-histologia.md:23-25)
make build
BASE=$(ls -t output/wlb-general-*/wlb-general-*.qcow2 | head -1)

# 3.2 Flavor pediatrii (warstwowo na bazie; wzór: docs/runbooks/RB-build-wlb-histologia.md:27-29)
packer build -only='wlb-pediatria.*' \
  -var image_version=0.1.0 -var base_image="$BASE" packer/
```

`make build` buduje bazę (`Makefile:67-68`); build `wlb-pediatria` wskazuje `iso_url = var.base_image` z `disk_image = true` i `disk_size = var.pediatria_disk_size` (`packer/wlb-pediatria.pkr.hcl:25-29`), uruchamia playbook `ansible/pediatria.yml` (`packer/wlb-pediatria.pkr.hcl:68-78`). Wynik: `output/wlb-pediatria-<wersja>-<data>/wlb-pediatria-<wersja>-<data>.qcow2` (`packer/wlb-pediatria.pkr.hcl:20-23`; `packer/wlb-pediatria.pkr.hcl:56-57`) + kompresja zstd (`packer/wlb-pediatria.pkr.hcl:85-95`) + manifest i SHA-256 (`packer/wlb-pediatria.pkr.hcl:97-114`).

Po udanej budowie `ci/integration.sh` (etap 5) wywołuje `ci/image-size-report.sh "$ped_img" "$ped_full"` przed akceptacją (`ci/integration.sh:741`); opcjonalny próg `WLB_IMAGE_SIZE_MAX_GIB` (ciąg cyfr, GiB) kończy krok przy przekroczeniu alokacji qcow2 (`ci/image-size-report.sh:6-8`; `ci/image-size-report.sh:20-45`).

## 4. Weryfikacja

### 4.1 Automatyczna (akceptacja)

Fragmenty adaptacyjne (aktywne tylko na tym flavorze): `tests/acceptance.d/72-pediatria.sh:2-4` — usługa `postgresql@16-main` (`tests/acceptance.d/72-pediatria.sh:15-17`), nasłuch tylko `127.0.0.1:5432`, bez `0.0.0.0`/IPv6 (`tests/acceptance.d/72-pediatria.sh:19-27`), klaster na `/workspace/pgdata` (`tests/acceptance.d/72-pediatria.sh:29-31`), provisioning zdarzeniowy po spawnie `u01/u02` i aktywny path-unit (`tests/acceptance.d/72-pediatria.sh:33-60`), izolacja peer/scram (`tests/acceptance.d/72-pediatria.sh:62-73`), `.pgpass` 0600 i format (`tests/acceptance.d/72-pediatria.sh:75-89`), offline pgJDBC + `dbeaver.ini` (`tests/acceptance.d/72-pediatria.sh:91-116`), szablon + wrapper (`tests/acceptance.d/72-pediatria.sh:118-123`), gotowość poświadczeń end-to-end i `data-sources.json` (`tests/acceptance.d/72-pediatria.sh:125-178`), połączenie pgJDBC przez TCP/SCRAM (`tests/acceptance.d/72-pediatria.sh:180-304`), kafelek DBeavera (`tests/acceptance.d/72-pediatria.sh:336-346`), idempotencja setupu klastra (`tests/acceptance.d/72-pediatria.sh:348-364`), smoke GUI DBeavera z kontrolą negatywną (`tests/acceptance.d/72-pediatria.sh:366-414`). Ponadto `tests/acceptance.d/48-office-apps.sh:2-6` (Calc i jamovi, `tests/acceptance.d/48-office-apps.sh:9-58`), `tests/acceptance.d/40-pulpit.sh:2-8` (pulpit, VNC, AppArmor), `tests/acceptance.d/41-biuro.sh:2-8`, `tests/acceptance.d/43-kafelki-exec.sh:2-5`, `tests/acceptance.d/45-pulpit-render.sh:2-10`, `tests/acceptance.d/46-gui-launch.sh:2-19`. Uruchom: `make test-up` + `make test` (`Makefile:71-75`; wzór `docs/runbooks/RB-build-wlb-histologia.md:38`).

### 4.2 Ręczna (w uruchomionej VM, jako root)

```bash
grep -x "WLB_IMAGE_NAME=wlb-pediatria" /etc/wlb/image-release   # tests/acceptance.d/72-pediatria.sh:4
systemctl is-active --quiet postgresql@16-main                   # tests/acceptance.d/72-pediatria.sh:16-17
ss -ltn | grep 127.0.0.1:5432                                    # tests/acceptance.d/72-pediatria.sh:20-21
test -f /workspace/pgdata/PG_VERSION                             # tests/acceptance.d/72-pediatria.sh:30-31
test -f /opt/wlb/drivers/postgres/postgresql-42.7.14.jar         # tests/acceptance.d/72-pediatria.sh:92-94
test -x /usr/local/bin/dbeaver                                   # tests/acceptance.d/72-pediatria.sh:122-123
flatpak info --system org.jamovi.jamovi                          # tests/acceptance.d/48-office-apps.sh:29
```

### 4.3 GUI (przez pulpit)

Zaloguj się do huba, kafelek **„Desktop”** → pulpit XFCE → uruchom **DBeaver** (kafelek `wlb-dbeaver.desktop` z absolutnym `Exec=/usr/local/bin/dbeaver`, `tests/acceptance.d/72-pediatria.sh:336-346`; wrapper instancjonuje profil z `.pgpass`, `ansible/roles/dbeaver/files/dbeaver-wrapper:1-17`, `ansible/roles/dbeaver/files/dbeaver-wrapper:30-80`) oraz **jamovi** (kafelek `wlb-jamovi.desktop`, `ansible/roles/office_apps/tasks/main.yml:98-102`) i **Calc** (`tests/acceptance.d/48-office-apps.sh:12`). Smoke GUI DBeavera jest domyślnie niebramkujący (SKIP), promocja: `WLB_DBEAVER_GUI_GATING=1` (`tests/acceptance.d/72-pediatria.sh:366-411`); artefakty smoke CI zabiera przed stop-local (`ci/integration.sh:331-339`).

## 5. Tryby błędów

| Objaw | Przyczyna / naprawa |
|---|---|
| task `Instalacja jamovi z Flathub` timeout/sieć | build wymaga dostępu do `flathub.org`/`dl.flathub.org` — dopisz do allowlisty/proxy (`ansible/roles/office_apps/tasks/main.yml:10-11`); instalacja ponawia 3× co 30 s (`ansible/roles/office_apps/tasks/main.yml:63-69`) |
| akceptacja: `sandbox bwrap startuje (userns)` FAIL | nieuprzywilejowane userns ograniczone przez AppArmor; profil `flatpak` musi dopuszczać `bwrap` (`ansible/roles/office_apps/tasks/main.yml:13-17`; test `tests/acceptance.d/48-office-apps.sh:38-53`) |
| brak `.pgpass` / path-unit `FAILED` po `start-limit-hit` | nie dodawaj `After=`/`Requires=` do path-unit ani `PathExistsGlob` (pętli usługę); path-unit ma tylko `PathChanged` (`ansible/roles/postgres/templates/wlb-postgres-provision.path.j2:3-25`; regresja `tests/acceptance.d/72-pediatria.sh:49-60`, `tests/acceptance.d/72-pediatria.sh:125-134`) |
| restart `wlb-postgres-setup` zatrzymuje PostgreSQL | drop-in nie może mieć `Requires=wlb-postgres-setup`; setup działa jako `ExecStartPre` każdego startu PG (`ansible/roles/postgres/templates/60-wlb.conf.j2:9-13`; test `tests/acceptance.d/72-pediatria.sh:348-357`) |
| pgJDBC: HTTP 429 z Maven Central | rola schodzi na mirror GCS, awaryjnie na apt `libpostgresql-jdbc-java` (`ansible/group_vars/all.yml:293-295`; `ansible/roles/dbeaver/tasks/main.yml:32-37`) |
| stary/pusty profil DBeavera | wrapper tworzy `data-sources.json` tylko gdy nie istnieje — usuń plik profilu przed ponownym testem (`ansible/roles/dbeaver/files/dbeaver-wrapper:30-80`; `tests/acceptance.d/72-pediatria.sh:133-134`) |
| smoke GUI DBeavera FAIL/SKIP | test runtime wrażliwy na czas — domyślnie SKIP; promocja `WLB_DBEAVER_GUI_GATING=1` (`tests/acceptance.d/72-pediatria.sh:366-411`) |
| `No space left` w buildzie | podbij `pediatria_disk_size` (`packer/wlb-pediatria.pkr.hcl:15-18`; wzór `docs/runbooks/RB-build-wlb-histologia.md:62`) |

## 5a. Bramka CI (opt-in, #271)

Flavor jest budowany i testowany w etapie 5 **tylko na żądanie** (`ci/changes.sh:187-201`; `.github/workflows/ci.yml:667-669`):
- etykieta **`build-pediatria`** na PR, **albo**
- zmiana plików flavora (`ansible/roles/{postgres,dbeaver,office_apps,desktop}`, `ansible/pediatria.yml`, `packer/wlb-pediatria.pkr.hcl`, `tests/acceptance.d/{40-pulpit,41-biuro,48-office-apps,72-pediatria}.sh`, `tests/dbeaver-gui-smoke.sh`, `tests/lib/WlbJdbcPing.java`) — `ci/changes.sh:92-101`, **albo**
- nocny pełny build (`ci/changes.sh:22-24`; `ci/changes.sh:194-196`) lub ręczny `workflow_dispatch` (`ci/changes.sh:197-198`).

Wtedy `ci/integration.sh` po bazie buduje pediatrię (`pediatria_flavor`, `ci/integration.sh:719-744`) i uruchamia akceptację: `packer build -only='wlb-pediatria.*'` z `base_image` (`ci/integration.sh:732-737`), raport rozmiaru (`ci/integration.sh:741`), `acceptance_with_kernel ... acceptance-pediatria` (`ci/integration.sh:743`). Dystrybucja wariantów: `ci/integration.sh:874-875`; przy `WLB_BUILD_PEDIATRIA=0` i pojedynczym jobie flavora skrypt zgłasza desync (`ci/integration.sh:720-727`).

## 6. Uwagi

- Rola `office_apps` jest współdzielona z `wlb-histologia`; RStudio nie należy do tego flavora (`ansible/pediatria.yml:3-4`; `ansible/roles/office_apps/tasks/main.yml:1-3`).
- To warstwa: zmiana ról/aplikacji = edycja roli + ponowny build warstwy, baza bez zmian (`packer/wlb-pediatria.pkr.hcl:1-5`; wzór `docs/runbooks/RB-build-wlb-histologia.md:76`).
- Rola `postgres` jest headless i base-eligible (`ansible/roles/postgres/tasks/main.yml:2-3`), ale na tym flavorze ląduje razem z pulpitem i DBeaverem (`ansible/pediatria.yml:8-12`).
- Pełny scenariusz wymiany dysku systemowego (PG_VERSION bez CONFDIR + seed configu) jest pokryty jednostkowo i wymaga oddzielnej walidacji na VM (`tests/acceptance.d/72-pediatria.sh:348-353`).
