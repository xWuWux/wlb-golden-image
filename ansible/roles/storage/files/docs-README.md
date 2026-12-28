# Wirtualne Laboratorium Badawcze — skrót dla badacza

| Katalog      | Co tu jest                                         | Co możesz zrobić        |
|--------------|----------------------------------------------------|-------------------------|
| `~` (`/workspace/jupyter-<login>`) | Twoja przestrzeń robocza, objęta backupem | czytać i zapisywać |
| `/sluza-in`  | dane wejściowe zatwierdzone przez Kontrolera Przesyłu Danych | tylko czytać |
| `/data-mart` | kohorta OMOP przypisana do Laboratorium            | tylko czytać            |
| `/sluza-out` | wyniki do eksportu                                 | tylko zapisywać         |
| `/sluza-odrzucone` | powody odrzuconych wniosków eksportu         | tylko czytać            |
| `/sluza-potwierdzenia` | potwierdzenia przyjęcia wniosków do kolejki | tylko czytać            |
| `/docs`      | dokumentacja platformy i skrypty pomocnicze        | tylko czytać            |

**Eksport wyników — przygotuj najpierw, skopiuj na końcu:**
1. Zapisz **gotowy** wynik w katalogu domowym (`~`).
2. Skopiuj go do `/sluza-out` **jednym poleceniem**, np. `cp ~/wyniki.csv /sluza-out/`.

Po przejęciu plik znika ze śluzy. System przygotowuje osobną kopię do przeglądu;
jej przyjęcie do kolejki **nie jest zgodą na eksport**. Zmiana oryginału nie zmienia kopii.
**Każdy plik to osobny wniosek.** W razie błędu cały wniosek pozostaje w kwarantannie
operatora; nie jest przekazywany częściowo. Brak pliku w śluzie nie potwierdza przyjęcia.
Zachowaj oryginał w katalogu domowym do potwierdzenia przez operatora. Automatyczny
status dla badacza, zgoda Lidera i publikacja pozostają do wdrożenia (#20).

Żeby wynik nie rozpadł się na niekompletne części:

- Nie zapisuj bezpośrednio do `/sluza-out` w wielu krokach (dopisywanie w pętli, nagłówek
  osobno a dane później) — każdy zapis może trafić jako osobny, niepełny wniosek.
- Pliki należące do siebie (np. `.shp`+`.shx`+`.dbf`, model + metadane) spakuj w **jedno**
  archiwum przed kopiowaniem: `tar -czf ~/wynik.tar.gz ~/wyniki/ && cp ~/wynik.tar.gz /sluza-out/`.
- Cały katalog kopiuj w całości jednym `cp -r ~/wyniki /sluza-out/`.
- Nazwy tymczasowe (`.*`, `*.tmp`, `*.part`, `*~`) są pomijane do czasu zmiany nazwy na docelową,
  więc zapis atomowy (plik tymczasowy → zmiana nazwy) nie trafi do kolejki jako niekompletny.

**Ograniczenia eksportu (decyzje operacyjne, IMG-008):**

- **Limit jednego wniosku: 100 GiB i 100 000 plików.** Większy eksport podziel na części albo zgłoś
  operatorowi — transfery ponad limit idą osobnym trybem, nie przez śluzę.
- **Odrzucane są:** dowiązania symboliczne i twarde, pliki specjalne (potoki, urządzenia) oraz wnioski,
  w których pliki mają **różnych właścicieli**. Typowy przypadek: plik skopiowany z `/data-mart` należy
  do `root`, a nie do Ciebie — użyj `cp` (tworzy kopię Twojej własności), nie dowiązania. **Jeden
  niepasujący element odrzuca cały wniosek.**
- **Gdy wniosek zostanie odrzucony**, element znika ze `/sluza-out`, a **powód pojawia się w katalogu
  `/sluza-odrzucone`** (plik `*.powod.*` z wyjaśnieniem). Jeśli plik zniknął, a nie dotarł do operatora —
  zajrzyj tam najpierw.
- **Gdy wniosek zostanie przyjęty do kolejki**, w katalogu `/sluza-potwierdzenia` pojawia się plik
  `*.potwierdzenie.*` z metadanymi: **liczba plików, łączny rozmiar i sha256-inventory** spisu z wniosku
  plus jego identyfikator. **Porównaj liczbę plików, rozmiar i `sha256-inventory` z tym, co policzyłeś
  dla oryginału w `~`** (patrz niżej) — to potwierdza, że wniosek trafił do kolejki w komplecie.
  Potwierdzenie dotyczy wyłącznie przyjęcia do kolejki, **nie zgody na eksport**; czytasz je tylko Ty.
- **Jeśli eksport przestał działać** (nowe pliki nie znikają ze śluzy), wniosek mógł utknąć w kwarantannie
  operatora i wstrzymać kolejkę — **zgłoś to HelpDeskowi**; operator odblokuje.

**Suma SHA-256 — policz przed wysłaniem i porównaj z potwierdzeniem:**
- Dla pliku lub archiwum: `sha256sum ~/wynik.csv` (albo `sha256sum ~/wynik.tar.gz`) — 64 znaki hex.
  Tę samą wartość znajdziesz w potwierdzeniu jako `sha256-inventory`; porównaj ją z oryginałem w `~`.
  Między `sha256sum` a `cp` nie zmieniaj pliku i nie przepakowuj archiwum — nowe `tar -czf` może dać
  inną sumę mimo tej samej treści.
  Dla katalogu `sha256-inventory` to SHA-256 kanonicznego spisu v1, a **nie** `sha256sum` plików ani
  `find | sha256sum` — w obrazie nie ma narzędzia badacza, które to liczy; jeśli chcesz prostej sumy,
  spakuj katalog w jedno archiwum przed kopiowaniem.
- Gdy liczby lub suma się nie zgadzają, wniosek jest niekompletny (np. kopia ucięta w trakcie) —
  zachowaj oryginał w `~` i zgłoś HelpDeskowi; popraw i wyślij ponownie jako jeden plik/archiwum.
- Kontrolerowi / do zgłoszenia eksportu podaj **osobno**: (a) sumę, którą **sam policzyłeś** dla
  oryginału w `~` — tylko ona jest niezależnym dowodem kompletności; (b) `Wniosek` (request_id) i
  `sha256-inventory` z potwierdzenia — do powiązania z wnioskiem. Przepisanie samej sumy z potwierdzenia
  niczego nie sprawdza (liczy ją śluza). Dla katalogu porównanie nie wykryje ucięcia — spakuj go w jedno
  archiwum. Kanał zgłoszenia poza obrazem nie jest zdefiniowany w repo — [Do potwierdzenia].

**Sesja:** serwer notebooków zamyka się po 30 minutach bezczynności, a sesja kończy
się po 12 godzinach niezależnie od aktywności (§9.5 Regulaminu). Zapisuj pracę.

**Sieć:** VM nie ma dostępu do internetu — dozwolone są tylko adresy z allowlisty Laboratorium (patrz konfiguracyjna allowlista proxy i zapora egress). Zasady instalacji pakietów ustawia Administrator Laboratorium i opisuje je `/docs/pakiety.md` (decyzja IMG-004). Wysyłanie danych WLB do zewnętrznych usług, w tym modeli LLM, jest zabronione (§31.3).
