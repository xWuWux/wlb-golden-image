# IMG-012: TLJH 2.0.0 (JupyterHub 5) zamiast 1.x

* **Status:** Przyjęta
* **Data:** 2026-12-22 (wpis do rejestru; wdrożenie początkowe w kodzie: commit `4a69ff5`, 2026-09-25)
* **Autorzy / decyduje:** `[Do potwierdzenia]`
* **Powiązania:** Zgłoszenia/PR: #14, #502, #421 · Pliki: ansible/group_vars/all.yml:60, ansible/roles/tljh/tasks/main.yml:61-78, README.md (rewizja `bb9aa62`, linia 322)

## Kontekst i problem

`[Rekonstrukcja z README.md @ bb9aa62:322 i komentarzy w ansible/roles/tljh/tasks/main.yml:61-78]` Obraz WLB wymagał wyboru wydania The Littlest JupyterHub (TLJH) do uruchamiania JupyterHub na VM Laboratorium. W `README.md` (@ `bb9aa62`, linia 322) zapisano wybór „TLJH 2.0.0 (JupyterHub 5) zamiast 1.x” jako „aktualne wydanie” z wersją przypiętą w konfiguracji Ansible.

## Rozważane opcje

`[Rekonstrukcja z README.md @ bb9aa62:322]`
1. **TLJH 2.0.0 (JupyterHub 5)** — aktualne wydanie; wersja przypięta w `ansible/group_vars/all.yml:60`.
2. **TLJH 1.x** — starsza linia wydań; szczegółowe porównanie techniczne nie zostało utrwalone w repozytorium (`[Do potwierdzenia]`).

## Decyzja

Przypiąć instalator TLJH do wersji `2.0.0` (`tljh_version: "2.0.0"` w ansible/group_vars/all.yml:60) i uruchamiać `tljh-bootstrap.py --version {{ tljh_version }}` w ansible/roles/tljh/tasks/main.yml:61-78.

## Odstępstwo od specyfikacji

* **Czy stanowi odstępstwo:** `[Do potwierdzenia]` (brak w repozytorium pełnego cytatu ze specyfikacji zewnętrznej wskazującego konkretną wersję TLJH).
* **Uzasadnienie / cytat:** nie dotyczy / `[Do potwierdzenia]`.

## Konsekwencje

* **Pozytywne:** powtarzalny wybór wydania przez przypięcie wersji `2.0.0` w `ansible/group_vars/all.yml:60`; kompatybilność z `oauthenticator` 17 używanym w `ansible/roles/tljh/files/wlb_entra_auth.py:3`.
* **Negatywne / dług techniczny:** bootstrap TLJH wymaga dodatkowych ograniczeń `PIP_CONSTRAINT` dla wąskiej allowlisty pakietów, aby nie wprowadzał wersji spoza locka Pythona (`#421`, ansible/roles/tljh/tasks/main.yml:70-73). Aktualizacja do nowszych wersji głównych JupyterHub w CI jest wstrzymywana w `.github/dependabot.yml:19-22` do czasu zmiany wersji TLJH w obrazie.
* **Świadomie pominięte:** brak automatycznego podbijania wersji TLJH przy budowie obrazu (`[Do potwierdzenia]` polityki aktualizacji do przyszłych wydań TLJH).
