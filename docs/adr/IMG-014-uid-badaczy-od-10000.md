# IMG-014: Zakres UID badaczy ≥ 10000 (10000–59999)

* **Status:** Przyjęta
* **Data:** 2026-12-22 (wpis do rejestru; wdrożenie początkowe w kodzie: commit `4a69ff5`, 2026-09-25)
* **Autorzy / decyduje:** `[Do potwierdzenia]`
* **Powiązania:** Zgłoszenia/PR: #14, #502, #318 · Pliki: ansible/group_vars/all.yml:26-30, ansible/roles/storage/tasks/main.yml:32-35, ansible/roles/audit/templates/50-wlb.rules.j2:2,27-33, ansible/roles/tljh/templates/80-wlb-session.py.j2:41,112-117, ansible/roles/lab_config/files/wlb-firstboot:298-303,511, cloud-init/lab-user-data.example.yaml:12, tests/acceptance.d/50-hooki-sesji.sh:91, README.md (@ `bb9aa62`, linie 329–330)

## Kontekst i problem

`[Rekonstrukcja z README.md @ bb9aa62:329-330 i ansible/group_vars/all.yml:26-29]` Reguły audytu oraz zapory sieciowej muszą jednoznacznie odróżniać procesy badaczy od kont administratorów platformy (w przykładowym `user-data` konto administracyjne ma `uid: 1001` — cloud-init/lab-user-data.example.yaml:12). Przy standardowym zakresie UID systemowych/użytkowych oba typy kont mogłyby się mieszać w regułach filtrowania.

## Rozważane opcje

`[Rekonstrukcja z README.md @ bb9aa62:329-330 i ansible/group_vars/all.yml:26-29]`
1. **Domyślny zakres UID (od 1000)** — brak prostego rozdzielenia badaczy od administratorów platformy (`uid: 1001`) w regułach audytu i `nftables`.
2. **Dedykowany zakres `10000–59999` dla badaczy** — separacja po zakresie liczbowym UID współdzielonym przez `login.defs`, audyt, hooki sesji i `wlb-firstboot`.

## Decyzja

Przydzielać badaczom (konta tworzone przez TLJH w grupie `jupyterhub-users`) UID z zakresu `10000–59999` (`wlb_researcher_uid_min: 10000`, `wlb_researcher_uid_max: 59999` w ansible/group_vars/all.yml:28-30). Zakres jest wymuszany i używany przez:
- konfigurację tworzenia kont w ansible/roles/storage/tasks/main.yml:32-35 (`UID_MIN`/`UID_MAX`, `GID_MIN`/`GID_MAX`),
- reguły audytu `execve` i odmów dostępu w ansible/roles/audit/templates/50-wlb.rules.j2:2,27-33,
- hooki sesji w ansible/roles/tljh/templates/80-wlb-session.py.j2:41,112-117,
- odtwarzanie kont przy pierwszym boocie w ansible/roles/lab_config/files/wlb-firstboot:298-303,
- regułę zapory egress badaczy (`meta skuid … jump researcher_egress`) w ansible/roles/lab_config/files/wlb-firstboot:511.

Weryfikacja akceptacyjna: tests/acceptance.d/50-hooki-sesji.sh:91.

## Odstępstwo od specyfikacji

* **Czy stanowi odstępstwo:** `[Do potwierdzenia]` (brak w repozytorium cytatu ze specyfikacji zewnętrznej narzucającej inny zakres UID).
* **Uzasadnienie / cytat:** `README.md` (@ `bb9aa62`, linie 329–330), ansible/group_vars/all.yml:26-27.

## Konsekwencje

* **Pozytywne:** proste i jednoznaczne filtrowanie zdarzeń audytu (`euid>=10000`) oraz reguł sieciowych bez ręcznego utrzymywania list użytkowników; ochrona przed kolizją z kontem administratora platformy (`uid: 1001`).
* **Negatywne / dług techniczny:** stała `_WLB_UID_MIN = 10000` w `ansible/roles/tljh/templates/80-wlb-session.py.j2:41` wymaga ręcznego zachowania spójności z `ansible/group_vars/all.yml:28-29`. Migracja istniejących katalogów domowych spoza zakresu jest pomijana z ostrzeżeniem (ansible/roles/lab_config/files/wlb-firstboot:298-299).
* **Świadomie pominięte:** nie przydzielamy osobnych zakresów UID per projekt na jednej VM (`[Do potwierdzenia]`).
