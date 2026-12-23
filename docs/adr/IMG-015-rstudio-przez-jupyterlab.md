# IMG-015: RStudio Server uruchamiany przez JupyterLab (`jupyter-rsession-proxy`)

* **Status:** Przyjęta
* **Data:** 2026-12-22 (wpis do rejestru; wdrożenie początkowe w kodzie: commit `4a69ff5`, 2026-09-25)
* **Autorzy / decyduje:** `[Do potwierdzenia]`
* **Powiązania:** Zgłoszenia/PR: #14, #502, #108 · Pliki: ansible/roles/rstudio/tasks/main.yml:1-26, ansible/group_vars/all.yml:106-107, README.md (@ `bb9aa62`, linie 331–333)

## Kontekst i problem

`[Rekonstrukcja z README.md @ bb9aa62:331-333 i ansible/roles/rstudio/tasks/main.yml:1-3]` Badacze potrzebują środowiska RStudio w przeglądarce. Konta użytkowników tworzone przez TLJH nie mają jednak haseł systemowych, więc klasyczne logowanie PAM do samodzielnego RStudio Server na osobnym porcie nie zadziała.

## Rozważane opcje

`[Rekonstrukcja z README.md @ bb9aa62:331-333 i ansible/roles/rstudio/tasks/main.yml:1-3]`
1. **Samodzielny RStudio Server na osobnym porcie z logowaniem PAM** — nie działa dla kont TLJH bez haseł systemowych i wymagałby osobnego uwierzytelniania oraz zarządzania sesją.
2. **RStudio Server uruchamiany za JupyterLab przez `jupyter-rsession-proxy`** — uwierzytelnianie idzie przez JupyterHub, bez osobnego portu.

## Decyzja

Uruchamiać RStudio Server (pakiet przypięty w ansible/group_vars/all.yml:106) wyłącznie jako sesję proxy z poziomu JupyterLab za pomocą `jupyter-rsession-proxy` (ansible/group_vars/all.yml:107, ansible/roles/rstudio/tasks/main.yml:1-26).

## Odstępstwo od specyfikacji

* **Czy stanowi odstępstwo:** `[Do potwierdzenia]` (brak w repozytorium cytatu ze specyfikacji zewnętrznej nakazującego osobny port RStudio).
* **Uzasadnienie / cytat:** `README.md` (@ `bb9aa62`, linie 331–333), ansible/roles/rstudio/tasks/main.yml:1-3.

## Konsekwencje

* **Pozytywne:** jedno uwierzytelnianie przez JupyterHub; limity sesji i `idle culling` obejmują również sesje RStudio (ansible/roles/rstudio/tasks/main.yml:2).
* **Negatywne / dług techniczny:** `jupyter-rsession-proxy` jest instalowany z PyPI poza plikiem `envs/python/environment.yml` (ansible/roles/rstudio/tasks/main.yml:19); ewentualna izolacja kanałów transferu plików w panelu RStudio Files wymaga osobnego śledzenia (`#292`).
* **Świadomie pominięte:** nie konfigurujemy samodzielnego logowania PAM ani osobnego wystawienia portu HTTP RStudio na zewnątrz VM.
