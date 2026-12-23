# IMG-016: Baza danych JupyterHub na trwałym dysku roboczym `/workspace`

* **Status:** Przyjęta
* **Data:** 2026-12-22 (wpis do rejestru; wdrożenie początkowe w kodzie: commit `cd76d56`, 2026-09-25; kopia online #8)
* **Autorzy / decyduje:** `[Do potwierdzenia]`
* **Powiązania:** Zgłoszenia/PR: #14, #502, #8 · Pliki: ansible/group_vars/all.yml:61-68, ansible/roles/tljh/templates/10-wlb.py.j2:7, ansible/roles/tljh/tasks/main.yml:340,400-419, ansible/roles/lab_config/files/wlb-firstboot:183,289-303,924,946, ci/integration.sh:494-496, tests/migration-remote.sh:32,35-36, README.md (@ `bb9aa62`, linie 340–349)

## Kontekst i problem

`[Rekonstrukcja z README.md @ bb9aa62:340-349 i ansible/group_vars/all.yml:61-63]` Dysk systemowy VM Laboratorium jest wymieniany przy aktualizacji do nowej wersji obrazu (traktowany jako jednorazowy). Gdyby baza SQLite JupyterHub pozostała na dysku systemowym, każda wymiana obrazu usuwałaby konta i hasła zapisane w hubie.

## Rozważane opcje

`[Rekonstrukcja z README.md @ bb9aa62:340-343]`
1. **Domyślna lokalizacja bazy SQLite na dysku systemowym** — utrata kont huba przy wymianie dysku systemowego na nową wersję obrazu.
2. **Przeniesienie bazy huba na trwały dysk roboczy `/workspace/.wlb-hub/jupyterhub.sqlite`** — baza przeżywa wymianę obrazu i jest objęta kopią zapasową razem z `/workspace`.

## Decyzja

Przechowywać bazę danych JupyterHub w `/workspace/.wlb-hub/jupyterhub.sqlite` (`tljh_hub_db_path` w ansible/group_vars/all.yml:63; `c.JupyterHub.db_url` w ansible/roles/tljh/templates/10-wlb.py.j2:7), wymuszając start usługi dopiero po zamontowaniu katalogu roboczego (`RequiresMountsFor` w ansible/roles/tljh/tasks/main.yml:340). Dodatkowo `wlb-firstboot` odtwarza konta systemowe badaczy z tym samym UID co właściciel katalogu domowego (ansible/roles/lab_config/files/wlb-firstboot:289-303) oraz nie nadpisuje haseł istniejących kont huba (w tym Administratora Klienta `a01`) po wymianie obrazu (ansible/roles/lab_config/files/wlb-firstboot:924,946), a timer `wlb-hub-db-backup.timer` wykonuje cykliczną kopię online `sqlite3 .backup` (`#8`, ansible/roles/tljh/tasks/main.yml:400-419, ansible/group_vars/all.yml:66-68).

## Odstępstwo od specyfikacji

* **Czy stanowi odstępstwo:** `[Do potwierdzenia]` (brak w repozytorium cytatu ze specyfikacji zewnętrznej narzucającej lokalizację bazy huba).
* **Uzasadnienie / cytat:** `README.md` (@ `bb9aa62`, linie 340–343), ansible/group_vars/all.yml:61-62.

## Konsekwencje

* **Pozytywne:** konta i hasła huba (w tym hasło Administratora Klienta `a01`) przeżywają wymianę dysku systemowego bez zmiany (ansible/roles/lab_config/files/wlb-firstboot:924,946) i są objęte backupem `/workspace`; spójna kopia online zabezpiecza przed niespójnym snapshotem działającego pliku SQLite (`#8`). Zachowanie po wymianie obrazu weryfikuje test migracji w etapie 5 (ci/integration.sh:494-496 → `tests/migration.sh`, tests/migration-remote.sh:32,35-36: logowanie badacza i Administratora Klienta `a01` starymi hasłami).
* **Negatywne / dług techniczny:** `jupyterhub.service` zależy od poprawnego zamontowania `/workspace` (`RequiresMountsFor`). Kolejność i procedura odtwarzania bazy są opisane w `docs/runbook-kopia-bazy-huba.md`.
* **Świadomie pominięte:** nie przenosimy bazy huba do zewnętrznego silnika DB (`PostgreSQL`) w ramach MVP (`[Do potwierdzenia]` przy skali wielowęzłowej).
