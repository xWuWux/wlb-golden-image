# IMG-017: Brak automatycznych aktualizacji systemu na żywej VM

* **Status:** Przyjęta
* **Data:** 2026-12-22 (wpis do rejestru; wdrożenie początkowe w kodzie: commit `4a69ff5`, 2026-09-25)
* **Autorzy / decyduje:** `[Do potwierdzenia]`
* **Powiązania:** Zgłoszenia/PR: #14, #502, #63 · Pliki: ansible/roles/base/tasks/main.yml:73-80, README.md (@ `bb9aa62`, linia 339)

## Kontekst i problem

`[Rekonstrukcja z README.md @ bb9aa62:339 i ansible/roles/base/tasks/main.yml:73]` WLB działa jako niemutowalny obraz (*golden image*) na odizolowanej VM, która docelowo nie ma wyjścia do archiwów Ubuntu. Automatyczne aktualizacje (`unattended-upgrades`) i demony typu `snapd` nie pasują do tego modelu i mogłyby wprowadzać nieprzewidywalny dryf konfiguracji lub błędy na żywych maszynach.

## Rozważane opcje

`[Rekonstrukcja z README.md @ bb9aa62:339 i ansible/roles/base/tasks/main.yml:73-80]`
1. **Pozostawienie `unattended-upgrades` na żywej VM** — dryf wersji pakietów względem przetestowanego obrazu i brak dostępu do archiwów Ubuntu z odizolowanej VM.
2. **Usunięcie `unattended-upgrades` (oraz `snapd` i `apport`) i dostarczanie poprawek przez nową wersję obrazu** — spójny cykl wydawniczy i brak dryfu na działających VM.

## Decyzja

Usunąć pakiety `unattended-upgrades`, `snapd` oraz `apport` (`state: absent`, `purge: true`) podczas budowy obrazu w ansible/roles/base/tasks/main.yml:76-80. Poprawki bezpieczeństwa i aktualizacje systemu wchodzą wyłącznie przez zbudowanie, przetestowanie i wdrożenie nowej wersji obrazu.

*(Uwaga: `apport` jest usuwany w tym samym zadaniu, ponieważ według komentarza w ansible/roles/base/tasks/main.yml:74-75 ustawia `fs.suid_dumpable=2` i przechwytuje zrzuty pamięci, co koliduje z polityką `#63`.)*

## Odstępstwo od specyfikacji

* **Czy stanowi odstępstwo:** `[Do potwierdzenia]` (brak w repozytorium cytatu ze specyfikacji zewnętrznej nakazującego automatyczne aktualizacje na żywej VM).
* **Uzasadnienie / cytat:** `README.md` (@ `bb9aa62`, linia 339), ansible/roles/base/tasks/main.yml:73.

## Konsekwencje

* **Pozytywne:** wszystkie VM uruchomione z tego samego obrazu mają przewidywalny zestaw pakietów; brak niekontrolowanych aktualizacji i restartów usług w trakcie pracy badacza.
* **Negatywne / dług techniczny:** czas reakcji na podatności zależy od regularnego przebudowywania obrazu, testów i wykonania procedury aktualizacji VM (`docs/runbooks/RB-05-aktualizacja-i-rollback.md`). `[Do potwierdzenia]` formalny harmonogram / SLA wydawania łatek bezpieczeństwa.
* **Świadomie pominięte:** brak mechanizmu patchowania „in-place” przez agenta na żywej VM.
