# IMG-013: Administratorzy huba bez uprawnień sudo

* **Status:** Przyjęta
* **Data:** 2026-12-22 (wpis do rejestru; wdrożenie początkowe w kodzie: commit `4a69ff5`, 2026-09-25)
* **Autorzy / decyduje:** `[Do potwierdzenia]`
* **Powiązania:** Regulamin: §21, §24.c (z komentarzy w kodzie i `README.md`) · Zgłoszenia/PR: #14, #502 · ADR powiązane: [IMG-003](IMG-003-zakres-admina-klienta.md) · Pliki: ansible/group_vars/all.yml:73, ansible/roles/tljh/tasks/main.yml:342-346, ansible/roles/tljh/templates/10-wlb.py.j2:47, README.md (@ `bb9aa62`, linie 323–324)

## Kontekst i problem

`[Rekonstrukcja z README.md @ bb9aa62:323-324 i ansible/group_vars/all.yml:73]` TLJH domyślnie nadaje administratorom huba pełne uprawnienia `sudo` w systemie operacyjnym (plik `/etc/sudoers.d/jupyterhub-admins`). Pozostawienie tego uprawnienia pozwoliłoby Administratorowi Klienta modyfikować logi (§21) oraz instalować oprogramowanie (§24.c).

## Rozważane opcje

`[Rekonstrukcja z README.md @ bb9aa62:323-324 i ansible/group_vars/all.yml:73]`
1. **Domyślne zachowanie TLJH (sudo dla adminów huba)** — sprzeczne z ograniczeniem ingerencji w logi (§21) i instalację oprogramowania (§24.c).
2. **Odebranie `sudo` administratorom huba** — usunięcie `/etc/sudoers.d/jupyterhub-admins` oraz wyłączenie `sudo` w sesjach spawnera (`disable_user_sudo = True`).

## Decyzja

Wyłączyć uprawnienia `sudo` dla administratorów huba flagą `tljh_admins_have_sudo: false` (ansible/group_vars/all.yml:73), usuwać plik `/etc/sudoers.d/jupyterhub-admins` (ansible/roles/tljh/tasks/main.yml:342-346) oraz utrzymywać `c.SystemdSpawner.disable_user_sudo = True` w sesjach użytkowników (ansible/roles/tljh/templates/10-wlb.py.j2:47).

## Odstępstwo od specyfikacji

* **Czy stanowi odstępstwo:** Nie (`[Do potwierdzenia]` wobec zewnętrznego OPZ — w repozytorium decyzja jest motywowana wymogami §21 i §24.c Regulaminu WLB).
* **Uzasadnienie / cytat:** `README.md` (@ `bb9aa62`, linie 323–324) oraz komentarz w ansible/group_vars/all.yml:73.

## Konsekwencje

* **Pozytywne:** Administrator Klienta zarządza hubem w zakresie określonym w [IMG-003](IMG-003-zakres-admina-klienta.md) bez możliwości modyfikowania logów systemowych ani instalacji pakietów jako `root`.
* **Negatywne / dług techniczny:** czynności wymagające uprawnień systemowych (`root`) muszą być wykonywane przez Administratora Platformy lub zautomatyzowane w obrazie / `wlb-firstboot`.
* **Świadomie pominięte:** nie tworzymy częściowych reguł `sudoers` dla administratorów huba (`[Do potwierdzenia]`, jeśli wymagane byłyby wybrane operacje administracyjne w przyszłości).
