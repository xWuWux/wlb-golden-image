# Śluza WLB: Podręcznik Kontrolera Eksportu (Output Checker)

> **Odbiorca dokumentu:** Osoba pełniąca operacyjną rolę **Kontrolera Eksportu** w Wirtualnych Laboratoriach Badawczych (WLB). Dokument nie wymaga głębokiej wiedzy o kodzie repozytorium, lecz podaje ścisłe odwołania do wdrożonych mechanizmów (`plik:linia`).  
> **Cel dokumentu:** Praktyczny przewodnik po weryfikacji wniosków eksportowych, kryteriach kontroli ujawnienia danych (SDC / Safe Outputs) oraz procedurze podejmowania i dokumentowania decyzji o wypuszczeniu danych ze środowiska badawczego.  
> **Status wdrożenia automatyzacji:** **CZĘŚCIOWY (INTERIM)**. W repozytorium **NIE istnieje** zaimplementowany mechanizm zatwierdzania/odrzucania pojedynczego eksportu przez panel webowy ani polecenia CLI typu `approve`/`release`. Wdrożone są: automatyczne kolejkowanie, migawki integralności, powiadomienia badacza oraz pomocnicze CLI operatorskie `wlb-export` (`list`/`show`/`verify`/`stage`). Formalna decyzja Kontrolera i fizyczne wydanie danych poza maszynę wirtualną (VM) odbywają się według procedury zastępczej (interim).

---

## 1. Rola i odpowiedzialność Kontrolera Eksportu

W architekturze Wirtualnych Laboratoriów Badawczych pojęcie **Kontrolera** oznacza **operacyjnego Kontrolera Eksportu** (w terminologii międzynarodowej: *Output Checker* w ramach modelu *Five Safes* — wymiar *Safe Outputs*), a **NIE** Administratora Ochrony Danych (IOD / administratora w rozumieniu RODO).

### Rozdział obowiązków (Separation of Duties)
Proces eksportu opiera się na bezwzględnym rozdziale ról operacyjnych ([docs/runbooks/RB-sluza-wydanie-tymczasowe.md:14-23](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/docs/runbooks/RB-sluza-wydanie-tymczasowe.md#L14-L23)):
1. **Badacz (wnioskodawca, konto `uNN`):** Przygotowuje wyniki badawcze i zgłasza je do śluzy wyjściowej (`/sluza-out`). Nie ma uprawnień do samodzielnego pobrania danych na zewnątrz VM ani wglądu w kolejkę administracyjną ([docs/runbooks/RB-sluza-zwrot-badaczowi.md:17-24](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/docs/runbooks/RB-sluza-zwrot-badaczowi.md#L17-L24)).
2. **Kontroler Eksportu (recenzent merytoryczny):** Dokonuje merytorycznej oceny zawartości wniosku pod kątem ryzyka reidentyfikacji i ujawnienia danych (Statistical Disclosure Control — SDC). Wydaje formalną decyzję: zatwierdzenie, warunkowa modyfikacja lub odrzucenie wniosku.
3. **Lider Projektu / Laboratorium:** Udziela zgody na udostępnienie wyników w ramach celów badawczych projektu ([docs/runbooks/RB-sluza-wydanie-tymczasowe.md:28-31](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/docs/runbooks/RB-sluza-wydanie-tymczasowe.md#L28-L31)).
4. **Operator platformy (root / administrator techniczny):** Posiada dostęp administracyjny do VM. Odpowiada za weryfikację techniczną sum kryptograficznych oraz fizyczne wykonanie transferu poza VM wyłącznie na podstawie zatwierdzonej dyspozycji ([docs/runbooks/RB-sluza-wydanie-tymczasowe.md:40-69](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/docs/runbooks/RB-sluza-wydanie-tymczasowe.md#L40-L69)).

> [!IMPORTANT]
> **Zasada zakazu samozatwierdzania:** Nikt nie może zatwierdzić ani wydać własnego wniosku eksportowego ([docs/runbooks/RB-sluza-wydanie-tymczasowe.md:15](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/docs/runbooks/RB-sluza-wydanie-tymczasowe.md#L15)). Jeśli Kontroler prowadzi jednocześnie prace badawcze w danym projekcie, jego wniosek musi zostać zrecenzowany przez innego uprawnionego kontrolera (tzw. zasada czterech oczu / *two-person rule*).

---

## 2. Słowniczek pojęć operacyjnych

* **Śluza wyjściowa (`/sluza-out`):** Katalog buforowy wewnątrz maszyny badawczej o uprawnieniach `1730` (`rwx-wx-t`, grupa `jupyterhub-users`). Badacz może do niego wyłącznie zapisywać pliki; listowanie zawartości jest zablokowane ([ansible/roles/storage/files/wlb-sluza-out-mover:13](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-sluza-out-mover#L13), [docs/runbooks/RB-sluza-zwrot-badaczowi.md:28-29](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/docs/runbooks/RB-sluza-zwrot-badaczowi.md#L28-L29)).
* **Mover (`wlb-sluza-out.service`):** Demon systemowy działający jako `root`, który monitoruje `/sluza-out` za pomocą mechanizmu `inotifywait`, przejmuje pliki, tworzy migawkę i przenosi je do chronionej kolejki ([ansible/roles/storage/files/wlb-sluza-out-mover:1-165](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-sluza-out-mover#L1-L165)).
* **Kolejka eksportu (`/workspace/.wlb-export-queue`):** Chroniony katalog o uprawnieniach `0700 root:root`. Badacze ani standardowi użytkownicy nie mają do niego dostępu ([ansible/roles/storage/files/wlb-sluza-out-mover:14](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-sluza-out-mover#L14), [docs/runbooks/RB-eksport-kolejka.md:3-6](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/docs/runbooks/RB-eksport-kolejka.md#L3-L6)).
* **Pakiet eksportowy (Bundle):** Pojedynczy wniosek w kolejce zapisany w podkatalogu o nazwie formatu `YYYYMMDD_HHMMSS_jupyter-uNN_nazwa` (lub z UUID). Składa się wyłącznie z dwóch elementów: podkatalogu/pliku `payload` oraz metadanych `manifest.json` ([docs/runbooks/RB-eksport-kolejka.md:28-51](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/docs/runbooks/RB-eksport-kolejka.md#L28-L51)).
* **`request_id`:** Identyfikator UUID v4 generowany przez movera podczas przejmowania pliku. Jest jedyną kanoniczną tożsamością wniosku (nazwa pakietu może być skrócona lub zniekształcona) ([docs/runbooks/RB-eksport-kolejka.md:31-33](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/docs/runbooks/RB-eksport-kolejka.md#L31-L33), [ansible/roles/storage/files/wlb-export-snapshot:280](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export-snapshot#L280)).
* **Manifest v1 (`manifest.json`):** Ściśle zdefiniowany plik JSON zawierający metadane techniczne wniosku, weryfikowany przez `validate_manifest` ([ansible/roles/storage/files/wlb-export-snapshot:92-146](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export-snapshot#L92-L146)).
* **Payload:** Rzeczywiste dane zgłoszone do wyeksportowania (pojedynczy plik regularny lub drzewo katalogów). Kopia wykonywana jest na **nowe i-węzły** (deskryptory badacza zostają odcięte) z prawami `0600` dla plików i `0700` dla katalogów, właściciel `root` ([ansible/roles/storage/files/wlb-export-snapshot:203-228](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export-snapshot#L203-L228)).
* **SDC (Statistical Disclosure Control):** Metodyka kontroli ujawnienia statystycznego mająca na celu zapobieganie reidentyfikacji podmiotów danych w publikowanych wynikach zagregowanych i modelach.
* **Supresja (Primary / Secondary Suppression):** Maskowanie komórek tabeli o zbyt niskiej liczności (np. zastąpienie wartości liczbowych symbolem `<5`) oraz komórek uzupełniających, aby uniemożliwić wyliczenie wartości ukrytej z sum brzegowych.

---

## 3. Gdzie trafia zgłoszenie: architektura kolejki i format wniosku

Gdy badacz skopiuje wynik do `/sluza-out`, proces `wlb-sluza-out-mover` wykonuje następujące kroki ([ansible/roles/storage/files/wlb-sluza-out-mover:55-165](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-sluza-out-mover#L55-L165)):
1. Czeka na ustabilizowanie pliku/katalogu (dla plików: minimum 20 s bez zmian rozmiaru/mtime; dla katalogów: 120 s — `DIR_SETTLE_SECONDS=120`, [ansible/roles/storage/files/wlb-sluza-out-mover:18](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-sluza-out-mover#L18)).
2. Przenosi plik do prywatnego katalogu roboczego i uruchamia helper `wlb-export-snapshot create`.
3. Tworzy kopię payloadu na nowych i-węzłach, sprawdzając, czy w drzewie nie występują dowiązania symboliczne, pliki specjalne (gniazda, potoki FIFO) ani pliki nienależące do zgłaszającego badacza ([ansible/roles/storage/files/wlb-export-snapshot:173-251](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export-snapshot#L173-L251)).
4. Oblicza sumy kontrolne SHA-256 (dla pliku: bezpośredni skrót bajtów; dla katalogu: deterministyczny skrót inwentarza `sha256-inventory-v1`, [ansible/roles/storage/files/wlb-export-snapshot:270-274](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export-snapshot#L270-L274)).
5. Zapisuje gotowy pakiet w `/workspace/.wlb-export-queue/<PAKIET>` i generuje log zdarzenia `export_request` do SIEM ([ansible/roles/storage/files/wlb-sluza-out-mover:146](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-sluza-out-mover#L146)).
6. Wystawia badaczowi czytelne dla niego potwierdzenie przyjęcia w `/sluza-potwierdzenia/` ([ansible/roles/storage/files/wlb-sluza-out-mover:147-165](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-sluza-out-mover#L147-L165)).

### Struktura `manifest.json` (wersja kontraktu v1)
Wszystkie pakiety w kolejce spełniają poniższy schemat walidowany w kodzie ([ansible/roles/storage/files/wlb-export-snapshot:92-146](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export-snapshot#L92-L146)):

| Pole | Typ | Wartość / Opis |
|---|---|---|
| `schema_version` | integer | Zawsze `1` ([wlb-export-snapshot:108](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export-snapshot#L108)). |
| `request_id` | string | Unikalny identyfikator UUID v4 ([wlb-export-snapshot:110-112](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export-snapshot#L110-L112)). |
| `state` | string | Wyłącznie `"pending_review"` ([wlb-export-snapshot:114](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export-snapshot#L114)). |
| `created_at` | string | Czas utworzenia w formacie ISO 8601 UTC. |
| `requester.uid` | integer | Identyfikator UID konta zgłaszającego badacza. |
| `requester.username` | string | Nazwa konta systemowego badacza (np. `jupyter-u01`). |
| `original_name` | string | Niezaufana nazwa pliku/katalogu wprowadzona przez badacza. |
| `digest_algorithm` | string | `"sha256-file"` (dla pliku) lub `"sha256-inventory-v1"` (dla katalogu). |
| `sha256` | string | 64-znakowy heksadecymalny skrót SHA-256 payloadu. |
| `entries` | list | Kompletny spis plików: `path`, `type` (`file`/`directory`), `size`, `sha256`. |

> [!CAUTION]
> **Przyjęcie do kolejki to NIE jest zgoda na eksport.**  
> Stan `pending_review` i wystawienie pliku w `/sluza-potwierdzenia` oznaczają jedynie, że plik został poprawnie zabezpieczony w kolejce technicznej ([docs/runbooks/RB-sluza-zwrot-badaczowi.md:9-14](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/docs/runbooks/RB-sluza-zwrot-badaczowi.md#L9-L14)). Żaden bajt nie opuszcza VM bez osobnej decyzji Kontrolera.

---

## 4. Jak przejrzeć zgłoszenie: narzędzia i weryfikacja techniczna

### Co JEST zaimplementowane w CLI (`wlb-export`)
Dla celów inspekcji kolejki i przygotowania wydania wdrożono dedykowane narzędzie CLI [ansible/roles/storage/files/wlb-export](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export) (dostępne pod `/usr/local/bin/wlb-export`, wymaga uprawnień `root` lub `sudo`):

1. **Przegląd listy oczekujących wniosków:**
   ```bash
   sudo wlb-export list
   ```
   *Działanie:* Wypisuje tabelę metadanych wszystkich wniosków w kolejce (`REQUEST_ID`, `BADACZ`, `UTWORZONO`, `PLIKI`, `ROZMIAR`, `STAN`). Czyta nagłówki manifestów w sposób bezpieczny (z limitem rozmiaru, z flagami `O_NONBLOCK | O_NOFOLLOW`, bez ryzyka zablokowania na potoku FIFO) ([ansible/roles/storage/files/wlb-export:71-139](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export#L71-L139)). **Nigdy nie wyświetla zawartości danych badacza.**

2. **Podgląd deskryptora wniosku po `request_id`:**
   ```bash
   sudo wlb-export show <request_id>
   ```
   *Działanie:* Zwraca JSON ze zweryfikowanym identyfikatorem i skrótami kryptograficznymi ([ansible/roles/storage/files/wlb-export:142-158](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export#L142-L158)). Ze względów bezpieczeństwa celowo **nie ujawnia** ścieżek ani nazw plików wewnątrz pakietu.

3. **Sprawdzenie integralności technicznej pakietu:**
   ```bash
   sudo wlb-export verify <request_id>
   ```
   *Działanie:* Weryfikuje pakiet na przypiętym deskryptorze katalogu (`package_fd`, ochrona przed wyścigami TOCTOU). Przelicza sumy SHA-256 wszystkich plików w payloadzie i porównuje ze spisem w `manifest.json`. Zwraca kod wyjścia `0` w przypadku pełnej spójności ([ansible/roles/storage/files/wlb-export:161-165](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export#L161-L165)).

4. **Przygotowanie kopii do inspekcji lub pobrania (`stage`):**
   ```bash
   sudo wlb-export stage <request_id>
   ```
   *Działanie:* Kopiuje zweryfikowany payload do wyodrębnionego katalogu stagingowego `/var/lib/wlb-export-staging/<request_id>/payload` ([ansible/roles/storage/files/wlb-export:168-208](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export#L168-L208)).
   - Prawa do skopiowanych plików otrzymuje użytkownik wywołujący polecenie (`SUDO_USER` / operator SSH).
   - Generuje wpis audytowy `export_staged` w SIEM ([ansible/roles/storage/files/wlb-export:205](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export#L205)).
   - **Retencja jest ręczna:** po zakończeniu przeglądu lub transferu operator **musi** wyczyścić obszar stagingu poleceniem:
     ```bash
     sudo wlb-export staged-clear <request_id>
     ```
     ([ansible/roles/storage/files/wlb-export:211-230](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export#L211-L230)).

### Czego BRAKUJE w kodzie i jak przeglądać zawartość
- **Brak komendy podglądu w CLI:** `wlb-export` nie posiada podkomendy `cat`, `preview` ani `inspect`.
- **Brak panelu graficznego / UI:** W repozytorium nie ma serwera aplikacji webowej ani interfejsu GUI dla Kontrolera.
- **Obecna praktyka przeglądu:** Aby przejrzeć treść eksportowanych plików (np. tabel CSV, raportów tekstowych, kodu), uprawniony operator/kontroler wykonuje `sudo wlb-export stage <request_id>`, a następnie przegląda pliki lokalnie na maszynie w trybie tylko do odczytu (np. `less`, `head`, dedykowane skrypty weryfikacji SDC) lub pobiera je bezpiecznym kanałem SCP na stację kontrolerską ([docs/runbooks/RB-sluza-wydanie-tymczasowe.md:42-58](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/docs/runbooks/RB-sluza-wydanie-tymczasowe.md#L42-L58)).

> [!WARNING]
> **Dane niezaufane:** Zawartość payloadu pochodzi od badacza i jest **niezaufana**. Plików wykonywalnych, makr arkuszy kalkulacyjnych ani skryptów **nie wolno uruchamiać** podczas przeglądu ([docs/runbooks/RB-sluza-wydanie-tymczasowe.md:56](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/docs/runbooks/RB-sluza-wydanie-tymczasowe.md#L56)). Podgląd należy prowadzić wyłącznie w bezpiecznych przeglądarkach tekstu/danych.

---

## 5. Kryteria decyzji merytorycznej: kontrola ujawnienia (SDC) i ocena Safe Outputs

Ocena wniosku przez Kontrolera Eksportu bazuje na międzynarodowych standardach bezpiecznych środowisk badawczych (*Five Safes — Safe Outputs*, przewodniki *OpenSAFELY Airlock*, *HDR UK SAFE Outputs*, wytyczne *SACRO / ACRO*).

Kontroler ocenia **każdy plik** wchodzący w skład wniosku pod kątem następujących kryteriów:

### A. Identyfikatory bezpośrednie (Direct Identifiers)
* **Kryterium bezwzględne:** Całkowity zakaz wynoszenia danych osobowych i jednostkowych identyfikatorów pacjentów/badanych.
* **Elementy zabronione:** Imię, nazwisko, numer PESEL, numer dowodu tożsamości, numer księgi medycznej, identyfikator szpitalny (HIS), adres zamieszkania, numer telefonu, adres e-mail, dokładne daty urodzenia/zgonu/przyjęcia (o ile nie są zagregowane do przedziałów wiekowych/miesięcy).

### B. Identyfikatory pośrednie i quasi-identyfikatory (Indirect Identifiers)
* **Ryzyko łączenia danych:** Kombinacja cech powszechnych, która w małej populacji wskazuje konkretną osobę (np. *kod pocztowy + rzadka jednostka chorobowa + wiek 94 lata*).
* **Zalecenie:** Wymaganie generalizacji (agregacji) cech: zaokrąglanie wieku do przedziałów 5- lub 10-letnich, obcinanie kodów terytorialnych do poziomu województwa/powiatu.

### C. Reguła małych liczności (Threshold Rule / Small Cell Counts)
* **Zasada progowa:** Wszelkie tabele wynikowe, wykresy słupkowe i zestawienia statystyczne muszą spełniać regułę minimalnej liczebności próby w każdej raportowanej komórce.
* **Standard progu:** Liczność w pojedynczej komórce tabeli kontyngencji musi wynosić co najmniej **$k \ge 5$** (w badaniach wysokiego ryzyka / danych genomowych: **$k \ge 10$**).
* **Supresja pierwotna (Primary Suppression):** Wartości komórek poniżej progu ($1 \le n < 5$) muszą zostać zamaskowane (np. oznaczone jako `[C]` / `<5`). Wartości równe 0 mogą wymagać maskowania w zależności od specyfiki danych (ujawnienie braku cechy w grupie).
* **Supresja wtórna (Secondary / Complementary Suppression):** Jeśli w wierszu lub kolumnie zamaskowano tylko jedną komórkę, jej wartość można bez trudu obliczyć, odejmując pozostałe wartości od sumy całkowitej (`Total`). Kontroler **musi** wymagać zamaskowania co najmniej drugiej komórki w tym samym wierszu/kolumnie, aby zapobiec algebraicznemu odzyskaniu wartości ukrytej.

### D. Różnicowe ujawnienie informacji (Differencing)
* **Zagrożenie:** Porównanie dwóch bardzo podobnych zestawień statystycznych generowanych na nieznacznie różniących się podgrupach (np. tabela dla całej grupy badawczej i tabela wykluczająca jedną osobę). Różnica między sumami natychmiast ujawnia cechy wykluczonej osoby.
* **Zadanie Kontrolera:** Sprawdzenie, czy badacz nie zgłasza wielu wariantów tych samych tabel o minimalnych przesunięciach kohorty.

### E. Statystyki resztowe i artefakty modeli uczenia maszynowego (ML / AI)
* **Zagrożenie:** Modele predykcyjne (drzewa decyzyjne, głębokie sieci neuronowe, pamięć modeli sekwencyjnych) mogą zapamiętywać konkretne próbki uczące (*training data memorization*).
* **Weryfikacja:**
  - Zakaz eksportu pełnych zrzutów wag modeli o dużej pojemności pamięciowej bez formalnej analizy prywatności różnicowej (*Differential Privacy*).
  - W modelach regresji/klasyfikacji dopuszczalne są zagregowane metryki ewaluacyjne (AUC-ROC, F1-score, macierz pomyłek o dużych licznościach), natomiast zrzuty pojedynczych wektorów resztowych (*residuals*) są traktowane jak dane jednostkowe i podlegają odrzuceniu.

### F. Ukryte dane surowe w plikach wynikowych
* **Zakamuflowane dane źródłowe:**
  - Pliki wykresów (PDF, SVG) mogą zawierać w metadanych lub w warstwach wektorowych pełne tabele surowych współrzędnych punktów danych.
  - Pliki arkuszy (Excel `.xlsx`) często zawierają ukryte arkusze, kolumny z danymi źródłowymi do tabel przestawnych lub historię zmian.
  - Notebooki Jupyter (`.ipynb` / HTML) mogą zawierać w polach `outputs` zrzuty pierwszych 1000 wierszy bazy medycznej z poleceń typu `df.head(1000)`.
* **Zadanie Kontrolera:** Weryfikacja techniczna struktury plików złożonych pod kątem braku załączonych danych źródłowych.

### Kategorie decyzji Kontrolera
Dla każdego zgłoszenia Kontroler wydaje jeden z trzech werdyktów:
1. **`Approved` (Zatwierdzony):** Wszystkie pliki spełniają kryteria SDC, brak identyfikatorów, bezpieczne wyniki zbiorcze.
2. **`Approved-subject-to-change` (Zatwierdzony warunkowo / do poprawy):** Wynik merytorycznie dopuszczalny, lecz wymaga technicznej korekty (np. nałożenia supresji wtórnej na tabelę 3, usunięcia ukrytego arkusza w pliku Excel). Wniosek wraca do badacza z konkretnymi wytycznymi.
3. **`Rejected` (Odrzucony):** Próba wyniesienia danych surowych, jawnych identyfikatorów lub wyników, których nie da się zanonimizować bez całkowitej utraty sensu.

---

## 6. Jak zatwierdzić lub odrzucić eksport: stan faktyczny vs proces

### Stan faktyczny w kodzie (Stan na bieżący commit)
> [!IMPORTANT]
> **Mechanizm zatwierdzania NIE JEST zaimplementowany w oprogramowaniu VM.**  
> - W narzędziu `wlb-export` nie ma poleceń `approve`, `reject` ani `release` ([ansible/roles/storage/files/wlb-export:237-250](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export#L237-L250)).
> - W module `wlb-export-snapshot` funkcja walidująca manifest dopuszcza wyłącznie stan `state: "pending_review"` ([ansible/roles/storage/files/wlb-export-snapshot:114](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export-snapshot#L114)). Próba wpisania `"approved"` w pliku manifestu powoduje błąd `invalid-state` przy próbie weryfikacji.
> - W obrazie systemu nie istnieje żaden demon ani adapter sieciowy publikujący dane automatycznie poza platformę ([docs/architektura/sluza-eksportu.md:141](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/docs/architektura/sluza-eksportu.md#L141)).

### Obowiązująca procedura operacyjna (Interim — runbook `RB-sluza-wydanie-tymczasowe.md`)
Dopóki nie zostanie wdrożona pełna automatyzacja (#20), proces zatwierdzenia i wydania przebiega według zatwierdzonej procedury zastępczej ([docs/runbooks/RB-sluza-wydanie-tymczasowe.md:33-79](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/docs/runbooks/RB-sluza-wydanie-tymczasowe.md#L33-L79)):

```mermaid
sequenceDiagram
    autonumber
    actor B as Badacz (uNN)
    participant S as Śluza / Mover
    actor K as Kontroler Eksportu
    actor L as Lider Projektu
    actor O as Operator (root)
    participant SIEM as Syslog / SIEM

    B->>S: Kopiuje wynik do /sluza-out
    S->>S: Migawka na nowe i-węzły, SHA-256
    S->>SIEM: Log export_request (authpriv)
    S-->>B: Potwierdzenie przyjęcia (/sluza-potwierdzenia)
    
    Note over K,O: Procedura weryfikacji i decyzji (Interim)
    O->>S: wlb-export stage <request_id>
    S->>SIEM: Log export_staged
    K->>O: Inspekcja zawartości payloadu (SDC)
    L->>K: Zgoda na udostępnienie w ramach projektu
    
    alt Decyzja: ODRZUCENIE
        K-->>B: Informacja pisemna o odrzuceniu i przyczynie SDC
        O->>S: wlb-export staged-clear <request_id>
        S->>SIEM: Log export_staged_cleared
    else Decyzja: ZATWIERDZENIE
        K->>O: Pisemna decyzja zatwierdzenia (związana z request_id i sha256)
        O->>S: wlb-export verify <request_id>
        O->>O: Bezpieczny transfer (SCP) do zatwierdzonego kanału
        O->>S: wlb-export staged-clear <request_id>
        S->>SIEM: Log export_staged_cleared
        O-->>B: Potwierdzenie wydania danych
    end
```

#### Kroki operacyjne Kontrolera:
1. **Odebranie zgłoszenia:** Kontroler identyfikuje wniosek po kanonicznym **`request_id`** (UUID) oraz nazwie wnioskodawcy (`uNN`).
2. **Inspekcja zawartości:** We współpracy z operatorem (wykonującym `wlb-export stage <request_id>`) Kontroler dokonuje oceny merytorycznej plików pod kątem SDC (rozdział 5).
3. **Wydanie decyzji:**
   - **W przypadku odmowy:** Kontroler formułuje pisemne uzasadnienie ze wskazaniem konkretnych naruszeń (np. komórki $n < 5$, zrzut danych jednostkowych) i przekazuje badaczowi wytyczne do poprawy.
   - **W przypadku akceptacji:** Kontroler sporządza pisemny protokół decyzji (w systemie ticketowym lub rejestrze wydań) zawierający: `request_id`, obliczony skrót `sha256`, tożsamość badacza, cel udostępnienia, zatwierdzonego odbiorcę zewnętrznego oraz podstawę prawno-organizacyjną.
4. **Dyspozycja dla operatora:** Operator na podstawie pisemnej decyzji weryfikuje integralność (`wlb-export verify <request_id>`), kopiuje dane do zatwierdzonego przez IOD kanału wyjściowego (np. dedykowany nośnik nadzorowany / bezpieczny transfer SFTP), potwierdza sumę u odbiorcy i usuwa kopię roboczą (`wlb-export staged-clear <request_id>`).

---

## 7. Ślad audytowy i obserwowalność (SIEM)

Wszystkie kluczowe zdarzenia śluzy eksportowej są rejestrowane przez podsystem `syslog` na poziomie `authpriv.notice` i przekazywane do centralnego systemu SIEM platformy:

1. **Przyjęcie do kolejki (`export_request`):**
   - Źródło: [ansible/roles/storage/files/wlb-sluza-out-mover:146](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-sluza-out-mover#L146)
   - Format: `wlb-sluza-out: export_request user=<badacz> uid=<uid> entry=<nazwa> sha256=<hash> queued_as=<katalog_pakietu>`
   - *Znaczenie dla audytu:* Dowód, kiedy i jaki plik został zgłoszony oraz jaki jest jego wyjściowy skrót kryptograficzny.
2. **Odrzucenie na wejściu śluzy (`export_rejected`):**
   - Źródło: [ansible/roles/storage/files/wlb-sluza-out-mover:47](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-sluza-out-mover#L47)
   - Format: `wlb-sluza-out: export_rejected user=<badacz> uid=<uid> entry=<nazwa> reason=<powod>`
   - *Znaczenie dla audytu:* Rejestracja prób przesłania plików o błędnych uprawnieniach, dowiązań symbolicznych lub naruszeń limitu.
3. **Awaria migawki (`snapshot_failed`):**
   - Źródło: [ansible/roles/storage/files/wlb-sluza-out-mover:137, 143](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-sluza-out-mover#L137)
   - Format: `wlb-sluza-out: snapshot_failed request_id=<uuid> reason=<publish_error|sync_error>`
   - *Znaczenie dla audytu:* Błąd zapisu na dysku lub błąd atomowego przeniesienia pakietu.
4. **Przygotowanie kopii roboczej (`export_staged`):**
   - Źródło: [ansible/roles/storage/files/wlb-export:205](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export#L205)
   - Format: `wlb-export: export_staged request_id=<uuid> sha256=<hash> operator=<user> owner=<user> dest=<sciezka>`
   - *Znaczenie dla audytu:* Dowód, kto i kiedy wyodrębnił dane z kolejki w celu inspekcji/wydania.
5. **Usunięcie kopii roboczej (`export_staged_cleared`):**
   - Źródło: [ansible/roles/storage/files/wlb-export:228](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export#L228)
   - Format: `wlb-export: export_staged_cleared request_id=<uuid> dest=<sciezka>`
   - *Znaczenie dla audytu:* Dowód posprzątania obszaru stagingowego po inspekcji.

---

## 8. Limity operacyjne, fail-stop i obsługa awarii (#162 / IMG-008)

Decyzje operacyjne dotyczące odporności śluzy zostały uregulowane w dokumencie architektonicznym [docs/adr/IMG-008-decyzje-operacyjne-eksportu.md](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/docs/adr/IMG-008-decyzje-operacyjne-eksportu.md):

### Twarde limity pakietu (kod `wlb-export-snapshot`)
* **Maksymalny łączny rozmiar wniosku:** **100 GiB** (`MAX_BYTES = 100 * 1024**3`, [ansible/roles/storage/files/wlb-export-snapshot:73](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export-snapshot#L73)). Wnioski przekraczające ten rozmiar są odrzucane; obsługa zbiorów >100 GiB wymaga odrębnego procesu operatorskiego ([IMG-008 pkt 1](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/docs/adr/IMG-008-decyzje-operacyjne-eksportu.md#L34-L37)).
* **Maksymalna liczba elementów w paczce:** **100 000** plików/katalogów (`MAX_ENTRIES = 100_000`, [ansible/roles/storage/files/wlb-export-snapshot:74](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export-snapshot#L74)).
* **Maksymalna głębokość zagnieżdżenia katalogów:** **64** poziomy (`MAX_DEPTH = 64`, [ansible/roles/storage/files/wlb-export-snapshot:75](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export-snapshot#L75)).

### Polityka Fail-Stop vs Kwarantanna (#162 / IMG-008 pkt 2)
1. **Tryb domyślny (`RESEARCHERS_PER_VM = 1`):**
   - Mover działa sekwencyjnie. Jeśli proces przetwarzania zostanie gwałtownie przerwany (np. restart maszyny, błąd wejścia/wyjścia), w kolejce pozostaje tymczasowy katalog `.incoming.*`.
   - Zgodnie z decyzją architektoniczną mover stosuje zasadę **fail-stop**: zatrzymuje dalsze przetwarzanie śluzy, nie dopuszczając do uszkodzenia danych ani niespójności ([ansible/roles/storage/files/wlb-sluza-out-mover:141-144](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-sluza-out-mover#L141-L144), [IMG-008 pkt 2](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/docs/adr/IMG-008-decyzje-operacyjne-eksportu.md#L39-L44)).
   - Dla maszyny z jednym badaczem jest to w pełni bezpieczne, gdyż awaria dotyczy wyłącznie jego własnego transferu i generuje alert SIEM dla operatora.
2. **Wymóg kwarantanny dla środowisk współdzielonych (`RESEARCHERS_PER_VM > 1`):**
   - Włączenie obsługi wielu badaczy na jednej maszynie bez mechanizmu izolacji uszkodzonego wniosku stwarza ryzyko blokady kolejki (Head-of-Line blocking / DoS na innych użytkowników).
   - [IMG-008 pkt 2](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/docs/adr/IMG-008-decyzje-operacyjne-eksportu.md#L42-L44) formułuje twardy warunek: wdrożenie automatycznej kwarantanny per-wniosek jest warunkiem koniecznym przed uruchomieniem maszyn wieloosobowych.

---

## 9. Zestawienie: stan obecny (interim) a stan docelowy (#20)

| Obszar | Stan obecny (zaimplementowany w kodzie) | Stan docelowy (propozycja planu #20) |
|---|---|---|
| **Kolejkowanie danych** | Automatyczne przez mover (`wlb-sluza-out-mover`). Prywatna kopia, odcięcie deskryptorów, manifest v1. | Bez zmian (kontrakt v1 pozostaje stabilny). |
| **Dostęp Kontrolera** | Brak osobnego konta w obrazie. Przegląd realizowany przez roota/operatora SSH lub po `wlb-export stage`. | Dedykowany interfejs webowy/portal spraw (etap E3) bez konieczności uprawnień root i logowania SSH do VM. |
| **Weryfikacja techniczna** | CLI `wlb-export verify <request_id>` po stronie operatora VM. | Automatyczna weryfikacja asynchroniczna zintegrowana z widokiem wniosku w portalu. |
| **Rejestracja decyzji** | `[Brak w kodzie]` Pisemna decyzja poza systemem (ticket / rejestr papierowy / e-mail). Manifest dopuszcza wyłącznie `pending_review`. | Rejestr decyzji (etap E2) z podpisem tożsamości decydenta (Entra ID, rejestr #102) i statusem `approved`/`rejected`. |
| **Fizyczne wydanie poza VM** | `[Brak w kodzie]` Ręczne kopiowanie przez operatora SSH (runbook `RB-sluza-wydanie-tymczasowe.md`). | Kontrolowany jednokierunkowy adapter egress (etap E4) publikujący dane do zatwierdzonego odbiornika dopiero po zatwierdzeniu. |
| **Powiadomienie badacza** | Automatyczne powiadomienia o przyjęciu/odrzuceniu technicznym w `/sluza-*`. Informacja o wydaniu przekazywana ręcznie. | Automatyczny zwrot statusu w portalu badacza na każdym etapie cyklu życia wniosku. |

---

## 10. Źródła i dokumenty powiązane

* [docs/architektura/sluza-eksportu.md](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/docs/architektura/sluza-eksportu.md) — kompleksowa architektura przepływu śluzy wyjściowej.
* [docs/runbooks/RB-sluza-wydanie-tymczasowe.md](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/docs/runbooks/RB-sluza-wydanie-tymczasowe.md) — procedura zastępcza ręcznego wydania eksportu do czasu wdrożenia #20.
* [docs/runbooks/RB-sluza-zwrot-badaczowi.md](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/docs/runbooks/RB-sluza-zwrot-badaczowi.md) — zasady komunikacji statusu wniosku z badaczem.
* [docs/runbooks/RB-eksport-kolejka.md](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/docs/runbooks/RB-eksport-kolejka.md) — techniczny opis formatu kolejki, manifestu v1 i zachowania w stanach awaryjnych.
* [docs/adr/IMG-008-decyzje-operacyjne-eksportu.md](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/docs/adr/IMG-008-decyzje-operacyjne-eksportu.md) — decyzje operacyjne dotyczące limitów, fail-stop i kwarantanny (#162).
* [docs/proposals/20-plan-wydania-eksportu.md](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/docs/proposals/20-plan-wydania-eksportu.md) *(gałąź `docs/20-controlled-export-plan`)* — plan etapów E0–E7 docelowego kontrolowanego wydania eksportu.
* [ansible/roles/storage/files/wlb-export](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export) — implementacja operatorskiego CLI `wlb-export`.
* [ansible/roles/storage/files/wlb-export-snapshot](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-export-snapshot) — silnik migawek, walidator manifestu i czytnik `resolve_request`.
* [ansible/roles/storage/files/wlb-sluza-out-mover](file:///home/wojtek/Projects/WLB-Wirtualne_Laboratoria_Badawcze/wlb-golden-image/ansible/roles/storage/files/wlb-sluza-out-mover) — usługa monitorująca i przenosząca dane ze `/sluza-out`.
