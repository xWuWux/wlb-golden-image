# Polityka bezpieczeństwa

Ten dokument opisuje, jak zgłaszać podatności w obrazie golden image platformy WLB
(Wirtualne Laboratoria Badawcze) oraz czego możesz oczekiwać po zgłoszeniu. Platforma
obsługuje dane badawcze, w tym potencjalnie dane medyczne, dlatego traktujemy zgłoszenia
podatności priorytetowo i prosimy o **nieujawnianie ich publicznie przed wydaniem poprawki**.

## Zgłaszanie podatności

**Nie zgłaszaj podatności przez publiczne Issues ani Pull Requesty.** Publiczne zgłoszenie
ujawnia lukę wszystkim, zanim powstanie poprawka.

Preferowany kanał — **prywatne zgłoszenie bezpieczeństwa GitHub** (Private Vulnerability
Reporting):

- Przejdź do zakładki **Security → Report a vulnerability** repozytorium
  (`https://github.com/xWuWux/wlb-golden-image/security/advisories/new`).
- Mechanizm tworzy prywatne advisory widoczne tylko dla Ciebie i opiekunów repozytorium.
- **Stan na 2026-12-30: mechanizm jest wyłączony w ustawieniach repozytorium** (#261); do czasu
  włączenia ten kanał nie działa.

Jeśli prywatne zgłoszenia GitHub są niedostępne, skontaktuj się bezpośrednio z zespołem
platformy IP_CMC kanałem bezpieczeństwa. **Alias zespołowy nie jest jeszcze ustalony (#261)** —
do tego czasu nie ma działającego kanału zapasowego; opiekun repo uzupełnia tu alias zespołowy, nie adres osobisty.

W zgłoszeniu podaj, jeśli to możliwe:

- opis podatności i wpływu (np. wyciek danych badacza, ominięcie śluzy eksportu, eskalacja
  uprawnień, ominięcie izolacji sesji/VM),
- wersję obrazu (tag `vX.Y.Z`) lub commit, na którym podatność potwierdzono,
- kroki odtworzenia (proof of concept, jeśli istnieje),
- ocenę wagi i ewentualne obejście.

## Zakres

**W zakresie** (to repozytorium):

- obraz golden image i role Ansible (`ansible/`, `packer/`),
- firstboot i konfiguracja laboratorium (`ansible/roles/lab_config/`),
- śluza eksportu i jej kontrole (`ansible/roles/storage/`, dokumentacja `docs/sluza-*`),
- izolacja sesji i kont badaczy (TLJH, SystemdSpawner),
- skrypty i bramki CI (`ci/`, `.github/`, `.gitlab-ci.yml`),
- runbooki operacyjne i dokumentacja (`docs/`).

**Poza zakresem tego repo:**

- podatności w zależnościach zewnętrznych pakietów — są obsługiwane przez skanowanie łańcucha
  dostaw w CI (OSV/SCA, bramka CVE obrazu); jeśli jednak dotyczą konkretnej konfiguracji WLB,
  zgłoś je tutaj,
- repozytoria siostrzane (np. specyfikacja w `wlb-dokumentacja`, viewer DICOM) — zgłaszaj w ich
  właściwych kanałach,
- infrastruktura hostująca (hypervisor, storage, sieć GUMed) — zgłaszaj do zespołu
  infrastruktury IP_CMC.

## Wspierane wersje

Poprawki bezpieczeństwa wydajemy dla **najnowszej wydanej linii obrazu** (najwyższy tag
`vX.Y.Z`; zasady wersjonowania: `docs/wersjonowanie-wydan.md`). Do pierwszego wydania (brak tagów
`vX.Y.Z` na 2026-12-30) wspierana jest wyłącznie gałąź `main`. Starsze obrazy należy
zaktualizować do najnowszej linii zgodnie z `docs/runbooks/RB-05-aktualizacja-i-rollback.md`.
Platforma jest w fazie pilotażu — nie utrzymujemy wielu równoległych linii wsparcia.

## Czego możesz oczekiwać

| Etap | Cel czasowy (dni robocze) |
|---|---|
| Pierwsza odpowiedź (potwierdzenie przyjęcia) | ≤ 3 |
| Wstępna ocena wagi i zakresu | ≤ 7 |
| Plan poprawki lub decyzja o braku działania (z uzasadnieniem) | ≤ 14 |

Są to cele procesu pilotażowego, nie zobowiązanie umowne (SLA). Dla podatności krytycznych
(aktywnie wykorzystywanych lub dotykających danych badaczy) reagujemy szybciej i możemy wydać
poprawkę poza zwykłym cyklem.

## Zasady ujawniania i współpraca

- Pracujemy w modelu **skoordynowanego ujawniania**: prosimy o wstrzymanie publikacji do czasu
  wydania poprawki lub upływu uzgodnionego okna.
- Po wydaniu poprawki publikujemy advisory i — za zgodą zgłaszającego — podziękowanie.
- Incydenty bezpieczeństwa potwierdzone w działającym laboratorium prowadzimy zgodnie z
  `docs/runbooks/RB-09-incydenty.md` (klasyfikacja, zabezpieczenie dowodów, eskalacja do IOD
  dla zdarzeń dotyczących danych osobowych).

## Uwaga dla opiekunów repozytorium

Aby ten dokument działał, w ustawieniach repozytorium musi być włączone **Private Vulnerability
Reporting** (Settings → Code security → Private vulnerability reporting). Zgłoszenie #261 śledzi
włączenie tego mechanizmu oraz decyzję o egzekwowaniu DCO (`Signed-off-by`).
