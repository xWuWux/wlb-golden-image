# Śluza WLB: Podręcznik Kontrolera Eksportu (Output Checker)

> **Odbiorca dokumentu:** Osoba pełniąca operacyjną rolę **Kontrolera Eksportu** (*Output Checker* w modelu *Five Safes / Safe Outputs*) w Wirtualnych Laboratoriach Badawczych (WLB). Dokument nie wymaga głębokiej wiedzy o kodzie repozytorium, lecz podaje ścisłe odwołania techniczne (`plik:linia`) oraz oznaczenia statusu:
> - `[IMPL]` — mechanizm zaimplementowany w kodzie repozytorium,
> - `[TEST]` — pokryty testami automatycznymi w CI (bats, pytest, acceptance),
> - `[PLAN]` — faza planistyczna / propozycja architektury (nieistniejąca w kodzie produkcyjnym),
> - `[Niezweryfikowane]` — wymaga decyzji IOD / Lidera poza repozytorium.
>
> **Status mechanizmu decyzji:** **BRAK AUTOMATYZACJI SOFTWARE'OWEJ**. W systemie **NIE istnieje** zaimplementowany mechanizm zatwierdzania/odrzucania eksportu (brak komend `approve`/`release`, brak panelu UI). Wdrożone są: automatyczne kolejkowanie, migawki integralności, powiadomienia badacza oraz pomocnicze CLI operatorskie `wlb-export` (`list`/`show`/`verify`/`stage`). Formalna decyzja Kontrolera i fizyczne wydanie danych poza maszynę wirtualną (VM) odbywają się według procedury zastępczej (interim).

---

## 1. Rola i odpowiedzialność Kontrolera Eksportu

W architekturze WLB rola **Kontrolera** to rola operacyjnego **Kontrolera Eksportu** (*Output Checker*), a **NIE** Administratora Ochrony Danych (IOD / administratora w rozumieniu RODO).

### Rozdział obowiązków (Separation of Duties)
Proces eksportu opiera się na rozdziale ról operacyjnych ([docs/runbooks/RB-sluza-wydanie-tymczasowe.md:14-23](./runbooks/RB-sluza-wydanie-tymczasowe.md#L14-L23)):
1. **Badacz (wnioskodawca):** Konto w systemie o formacie `jupyter-<login>` (np. `jupyter-u01`; docelowy model stanowiskowy `uNN` z [IMG-002](./adr/IMG-002-model-kont-badaczy.md) jest jeszcze `[PLAN]`). Przygotowuje wyniki badawcze i zgłasza je do śluzy wyjściowej (`/sluza-out`). Nie ma uprawnień do samodzielnego pobrania danych na zewnątrz VM ani wglądu w kolejkę ([docs/runbooks/RB-sluza-zwrot-badaczowi.md:17-24](./runbooks/RB-sluza-zwrot-badaczowi.md#L17-L24)).
2. **Kontroler Eksportu (recenzent merytoryczny):** Dokonuje merytorycznej oceny zawartości wniosku pod kątem ryzyka reidentyfikacji i ujawnienia danych (Statistical Disclosure Control — SDC). Wydaje formalną decyzję: zatwierdzenie, warunkowa modyfikacja lub odrzucenie wniosku.
3. **Lider Projektu / Laboratorium:** Udziela zgody na udostępnienie wyników w ramach celów badawczych projektu ([docs/runbooks/RB-sluza-wydanie-tymczasowe.md:28-31](./runbooks/RB-sluza-wydanie-tymczasowe.md#L28-L31)).
4. **Operator platformy (root / administrator techniczny):** Posiada dostęp administracyjny do VM. Odpowiada za weryfikację techniczną sum kryptograficznych oraz fizyczne wykonanie transferu poza VM wyłącznie na podstawie zatwierdzonej dyspozycji ([docs/runbooks/RB-sluza-wydanie-tymczasowe.md:40-69](./runbooks/RB-sluza-wydanie-tymczasowe.md#L40-L69)).

> [!IMPORTANT]
> **Zasada zakazu samozatwierdzania:** Nikt nie może zatwierdzić ani wydać własnego wniosku eksportowego ([docs/runbooks/RB-sluza-wydanie-tymczasowe.md:15](./runbooks/RB-sluza-wydanie-tymczasowe.md#L15)). Jeśli Kontroler prowadzi jednocześnie prace badawcze w danym projekcie, jego wniosek musi zostać zrecenzowany przez innego uprawnionego kontrolera (tzw. zasada czterech oczu / *two-person rule*).

---

## 2. Słowniczek pojęć operacyjnych i mapa katalogów

Struktura katalogów śluzy oraz uprawnienia są zdefiniowane w konfiguracji Ansible `[IMPL]` ([ansible/group_vars/all.yml:24-41](../ansible/group_vars/all.yml#L24-L41), [ansible/roles/storage/tasks/main.yml:49-78](../ansible/roles/storage/tasks/main.yml#L49-L78)) i weryfikowane testami akceptacyjnymi `[TEST]` ([tests/acceptance-remote.sh:108-166](../tests/acceptance-remote.sh#L108-L166)):

| Ścieżka | Właściciel:Grupa | Prawa | Status | Znaczenie operacyjne |
|---|---|---|---|---|
| `/sluza-out` | `root:jupyterhub-users` | `1730` (`rwx-wx-t`) | `[IMPL+TEST]` | **Zapis, sticky bit, BEZ listowania**. Badacz wrzuca plik/katalog jednym poleceniem (`cp`); otwarcie katalogu w GUI/JupyterLab daje błąd odmowy (to zamierzone zachowanie). |
| `/sluza-in` | `root:jupyterhub-users` | `0750` (`rwxr-x---`) | `[IMPL+TEST]` | **Tylko do odczytu dla badacza**. Bufor na dane wejściowe. |
| `/data-mart` | `root:jupyterhub-users` | `0750` (`rwxr-x---`) | `[IMPL+TEST]` | **Tylko do odczytu dla badacza**. Źródłowe repozytorium danych badawczych. |
| `/sluza-odrzucone` | `root:jupyterhub-users` | `0750` (`rwxr-x---`) | `[IMPL+TEST]` | **Katalog zwrotny odrzuceń technicznych**. Badacz listuje katalog i czyta powody (`0640` `root:jupyterhub-users`) odrzuceń przez movera (#162/IMG-008). |
| `/sluza-potwierdzenia` | `root:jupyterhub-users` | `0750` (`rwxr-x---`) | `[IMPL+TEST]` | **Katalog potwierdzeń przyjęcia**. Badacz listuje katalog; treść pliku (`0640` `<badacz>:jupyterhub-users`) odczyta **wyłącznie właściciel** wniosku (#208). |
| `/workspace/.wlb-export-queue` | `root:root` | `0700` (`rwx------`) | `[IMPL+TEST]` | **Kolejka eksportu**. Niewidoczna i niedostępna dla badacza (`/workspace` ma `0711`). Miejsce odkładania zabezpieczonych pakietów. |

### Kluczowe definicje:
* **Mover (`wlb-sluza-out.service`) `[IMPL+TEST]`:** Usługa systemowa działająca jako `root`, monitorująca `/sluza-out` (`inotifywait` + cykliczny przegląd co 30 s, `flock`), zabezpieczona cgroup (#149, `MemoryMax=256M`, `OOMPolicy=stop`).
* **Pakiet eksportowy (Bundle) `[IMPL+TEST]`:** Podkatalog w kolejce o nazwie formatu `YYYYMMDDTHHMMSSZ_jupyter-<login>_<nazwa>` (lub z UUID przy kolizji). Zawiera dokładnie dwa elementy: `manifest.json` oraz `payload`.
* **`request_id` `[IMPL+TEST]`:** Identyfikator UUID v4 generowany przez movera. Stanowi jedyną kanoniczną tożsamość wniosku (nazwa pakietu może być skrócona do 120 znaków lub sanitizowana).
* **Manifest v1 (`manifest.json`) `[IMPL+TEST]`:** Metadane techniczne wniosku o ścisłym schemacie.
* **Payload `[IMPL+TEST]`:** Kopia danych badacza wykonana na **nowe i-węzły** z prawami `0600` dla plików i `0700` dla katalogów (`root:root`).
* **SDC (Statistical Disclosure Control):** Metodyka kontroli ujawnienia statystycznego (supresja, progi liczności, kontrola reszt modeli).
* **„Kwarantanna” w stanie obecnym:** W obecnym kodzie kwarantanna to **pozostawione katalogi robocze `.incoming.*`** wewnątrz `/workspace/.wlb-export-queue`, a **nie** osobny wydzielony folder.

---

## 3. Ingress i Egress: przepływ danych i stan wdrożenia

### Ingress (Zewnątrz $\to$ Badacz): `[BRAK KANAŁU / UNKNOWN]`
W obrazie maszyny **nie ma zaimplementowanej żadnej usługi ani demona importu (ingress)** ([docs/architektura/sluza-eksportu.md:150-151](./architektura/sluza-eksportu.md#L150-L151)).
- `/sluza-in` oraz `/data-mart` to statyczne katalogi tylko do odczytu (`0750`).
- Sposób wprowadzenia danych badawczych do tych katalogów to proces operatorski/infrastrukturalny **całkowicie poza kodem repozytorium**.
- Jedyne pliki pojawiające się w tych katalogach w repozytorium to syntetyczne pliki testowe tworzone lokalnie podczas pierwszego uruchomienia w trybie testowym ([ansible/roles/lab_config/files/wlb-firstboot:946-949](../ansible/roles/lab_config/files/wlb-firstboot#L946-L949)). Automatyzacja importu to faza `[PLAN]`.

### Egress (Badacz $\to$ Kolejka): `[IMPL+TEST]`
Gdy badacz zapisze wynik w `/sluza-out`:
1. **Filtrowanie i stabilizacja:** Mover ignoruje pliki tymczasowe (`.tmp`, `.part`, `~`). Czeka na zwolnienie deskryptora zapisu przez proces badacza (dla pojedynczych plików) lub 120 s braku zmian mtime (`DIR_SETTLE_SECONDS=120` dla katalogów, [ansible/roles/storage/files/wlb-sluza-out-mover:18](../ansible/roles/storage/files/wlb-sluza-out-mover#L18)).
2. **Atomowe przejęcie:** Mover wykonuje `mv -T` do prywatnego `.incoming.*/source`. **W tym momencie plik bezpowrotnie znika z `/sluza-out`**.
3. **Migawka i sprawdzenie reguł:** Skrypt `wlb-export-snapshot create` kopiuje bajty na nowe i-węzły. Weryfikuje reguły bezpieczeństwa ([ansible/roles/storage/files/wlb-export-snapshot:173-251](../ansible/roles/storage/files/wlb-export-snapshot#L173-L251)):
   - Odrzuca dowiązania symboliczne i twarde (`st_nlink != 1`), gniazda, potoki FIFO (`O_NOFOLLOW`).
   - Odrzuca wnioski o mieszanych właścicielach (np. gdy badacz skopiował plik z `/data-mart` należący do `root` bez zmiany uprawnień — błąd `mixed_owner`).
   - Odrzuca wnioski przekraczające sufity implementacji.
4. **Publikacja do kolejki:** Pakiet trafia do `/workspace/.wlb-export-queue/<PAKIET>` ze stanem manifestu `pending_review`.
5. **Audyt:** Log do `syslog` na poziomie `authpriv.notice`:
   ```text
   export_request user=jupyter-<login> uid=<uid> entry=<nazwa> sha256=<hash> queued_as=<katalog>
   ```
6. **Informacja zwrotna dla badacza:**
   - **Sukces przyjęcia (#208):** W `/sluza-potwierdzenia/` pojawia się plik `...potwierdzenie...` (`0640` dla badacza) zawierający liczbę plików, łączny rozmiar, skrót SHA-256 oraz status: *„przyjęto do kolejki — oczekuje na decyzję Kontrolera (to potwierdzenie nie stanowi zgody na eksport)”*.  
     > [!WARNING]
     > Fraza *„oczekuje na decyzję Kontrolera”* to **deklaracja procesu organizacyjnego out-of-band**, a **NIE** działający krok w oprogramowaniu.
   - **Odrzucenie techniczne (#162):** W `/sluza-odrzucone/` pojawia się plik `...powod...` (`0640`) zawierający wyłącznie kod błędu technicznego (np. `unsupported_type`, `mixed_owner`, `limit_exceeded`). Treść odrzuconych danych nie jest zwracana.
   - Awaria zapisu potwierdzenia lub odrzucenia nigdy nie zatrzymuje działania movera ([ansible/roles/storage/files/wlb-sluza-out-mover:46](../ansible/roles/storage/files/wlb-sluza-out-mover#L46)).

---

## 4. Krok zatwierdzania przez Kontrolera: stan faktyczny vs plan docelowy

### Stan obecny: Krok zatwierdzania NIE JEST zbudowany jako software
> [!CAUTION]
> W systemie **NIE MA** mechanizmu programowego, którym Kontroler zatwierdza eksport:
> 1. **Brak poleceń w CLI:** [ansible/roles/storage/files/wlb-export:237-250](../ansible/roles/storage/files/wlb-export#L237-L250) posiada tylko `list`, `show`, `verify`, `stage`, `staged-clear`. Brak komend `approve`, `reject`, `release`.
> 2. **Twarde odrzucenie innych stanów:** Manifest v1 dopuszcza **wyłącznie** `state: Literal["pending_review"]` ([ansible/roles/storage/files/wlb-export-snapshot:37](../ansible/roles/storage/files/wlb-export-snapshot#L37)). Próba wpisania `"approved"` powoduje wyrzucenie wyjątku `SnapshotError("unsupported_manifest")` ([ansible/roles/storage/files/wlb-export-snapshot:102-103](../ansible/roles/storage/files/wlb-export-snapshot#L102-L103)).
> 3. **Brak panelu UI:** Nie istnieje żaden interfejs graficzny ani panel webowy do klikania zgód.
> 4. **Stany `approved`/`rejected`/`published`:** Stanowią `[PLAN]` zarezerwowany dla `schema_version: 2` ([IMG-008 pkt 3](./adr/IMG-008-decyzje-operacyjne-eksportu.md#L34-L35)).

### Jak Kontroler i Operator działają obecnie (Procedura Interim)
Dopóki nie powstanie pełny mechanizm #20, wydanie realizowane jest według **procedury zastępczej**:
> [!WARNING]
> Runbook [docs/runbooks/RB-sluza-wydanie-tymczasowe.md](./runbooks/RB-sluza-wydanie-tymczasowe.md) posiada formalny status **DRAFT** — wymaga zatwierdzenia przez IOD i Lidera przed użyciem operacyjnym. Nie jest bezpiecznym API ani kanałem sudo.

Ścieżka operacyjna (`verify -> stage -> scp -> audyt`):
1. **Przegląd kolejki (Operator / Kontroler):**
   ```bash
   sudo wlb-export list
   ```
   Wypisuje listę oczekujących wniosków (ID, badacz, data, liczba plików, rozmiar).
2. **Weryfikacja integralności technicznej i porównanie sumy SHA-256:**
   ```bash
   sudo wlb-export verify <request_id>
   sudo wlb-export show <request_id>
   ```
   `verify` sprawdza spójność kryptograficzną pakietu w kolejce (kod 0 przy zgodności spisu, rozmiarów i sum; [ansible/roles/storage/files/wlb-export:161-165](../ansible/roles/storage/files/wlb-export#L161-L165)), a `show` wypisuje zweryfikowany deskryptor z `payload_digest`, `digest_algorithm` i `manifest_sha256` ([ansible/roles/storage/files/wlb-export:142-158](../ansible/roles/storage/files/wlb-export#L142-L158)). **Skąd wziąć sumę i jak porównać ją z sumą badacza** opisuje podsekcja poniżej.
3. **Kopia do obszaru stagingu (przygotowanie do inspekcji SDC):**
   ```bash
   sudo wlb-export stage <request_id>
   ```
   Kopiuje payload do `/var/lib/wlb-export-staging/<request_id>/payload` z uprawnieniami operatora SSH (`SUDO_USER`). Polecenie to **nie podejmuje decyzji o eksporcie**, lecz umożliwia wgląd w treść ([ansible/roles/storage/files/wlb-export:171-172](../ansible/roles/storage/files/wlb-export#L171-L172)).
4. **Merytoryczna ocena Kontrolera (SDC):** Kontroler weryfikuje treść wyodrębnionych plików według kryteriów z Rozdziału 5 (bezpieczny podgląd, bez uruchamiania kodu badacza).
5. **Decyzja out-of-band:**
   - **Odrzucenie:** Kontroler pisemnie informuje badacza o brakach SDC. Operator czyści staging: `sudo wlb-export staged-clear <request_id>`.
   - **Zatwierdzenie:** Kontroler sporządza pisemny protokół decyzji (ticket/rejestr) powiązany z `request_id` i `sha256`.
6. **Ręczne wyniesienie (SCP) i zamknięcie audytowe:**
   Operator kopiuje dane poza VM na zatwierdzony przez IOD nośnik/kanał, potwierdza sumę SHA-256 u odbiorcy, odnotowuje wydanie w rejestrze i sprząta staging:
   ```bash
   sudo wlb-export staged-clear <request_id>
   ```

### Porównanie sumy SHA-256 z sumą podaną przez badacza (#33)

> **Stan:** porównanie jest **procedurą ręczną** — brak automatu. Manifest v1 nie ma pola na sumę deklarowaną przez badacza (schemat pól: [ansible/roles/storage/files/wlb-export-snapshot:34-43](../ansible/roles/storage/files/wlb-export-snapshot#L34-L43), nieznane pola są odrzucane: [ansible/roles/storage/files/wlb-export-snapshot:98-99](../ansible/roles/storage/files/wlb-export-snapshot#L98-L99); format zamrożony w [IMG-008](./adr/IMG-008-decyzje-operacyjne-eksportu.md#L46-L47)), a CLI `wlb-export` ma wyłącznie `list`/`show`/`verify`/`stage`/`staged-clear` — brak komendy porównującej lub odrzucającej ([ansible/roles/storage/files/wlb-export:233-259](../ansible/roles/storage/files/wlb-export#L233-L259)).

**Skąd wziąć sumę payloadu (tę, którą porównujesz z sumą badacza):**

| Źródło | Co dokładnie zwraca | Czy to suma payloadu? |
|---|---|---|
| `sudo wlb-export show <request_id>` | JSON z polami `request_id`, `payload_digest`, `digest_algorithm`, `manifest_sha256` ([ansible/roles/storage/files/wlb-export:142-158](../ansible/roles/storage/files/wlb-export#L142-L158); test [tests/unit/wlb-export.bats:47-56](../tests/unit/wlb-export.bats#L47-L56) sprawdza `manifest_sha256` i brak treści/nazw — nie pola `payload_digest`) | **Tak**: `payload_digest` (wraz z `digest_algorithm`). `manifest_sha256` to skrót samego `manifest.json` — **nie porównuj** go z sumą badacza. |
| log `export_request` (journald/SIEM) | `export_request user=… entry=… sha256=<hash> queued_as=…` ([ansible/roles/storage/files/wlb-sluza-out-mover:167](../ansible/roles/storage/files/wlb-sluza-out-mover#L167)) | **Tak**: `sha256` to wynik `wlb-export-snapshot create` ([ansible/roles/storage/files/wlb-sluza-out-mover:147](../ansible/roles/storage/files/wlb-sluza-out-mover#L147); CLI drukuje `manifest["sha256"]`: [ansible/roles/storage/files/wlb-export-snapshot:579](../ansible/roles/storage/files/wlb-export-snapshot#L579)), czyli `payload_digest` ([ansible/roles/storage/files/wlb-export-snapshot:536](../ansible/roles/storage/files/wlb-export-snapshot#L536)). |
| `manifest.json` w kolejce | pole `sha256` ([docs/runbooks/RB-eksport-kolejka.md:45](./runbooks/RB-eksport-kolejka.md#L45)) | **Tak**: ten sam `payload_digest` ([ansible/roles/storage/files/wlb-export-snapshot:299](../ansible/roles/storage/files/wlb-export-snapshot#L299)). |
| potwierdzenie badacza `/sluza-potwierdzenia` | `sha256-inventory: <hash>` ([ansible/roles/storage/files/wlb-sluza-out-mover:98](../ansible/roles/storage/files/wlb-sluza-out-mover#L98)) | **Tak**: ten sam `$sha` co w logu ([ansible/roles/storage/files/wlb-sluza-out-mover:175](../ansible/roles/storage/files/wlb-sluza-out-mover#L175); test [tests/unit/wlb-sluza-out-mover.bats:356-358](../tests/unit/wlb-sluza-out-mover.bats#L356-L358)). |
| `sudo wlb-export verify <request_id>` | `OK: <request_id> zweryfikowany (sha256=<hash>)` ([ansible/roles/storage/files/wlb-export:161-165](../ansible/roles/storage/files/wlb-export#L161-L165)) | **Nie**: wypisywane `sha256=` to `manifest_sha256` (SHA-256 bajtów `manifest.json`, [ansible/roles/storage/files/wlb-export-snapshot:535](../ansible/roles/storage/files/wlb-export-snapshot#L535)), nie suma payloadu. Kod 0 potwierdza natomiast spójność pakietu (spis, rozmiary, suma, algorytm — [ansible/roles/storage/files/wlb-export-snapshot:333-348](../ansible/roles/storage/files/wlb-export-snapshot#L333-L348)). |
| log `export_staged` (`wlb-export stage`) | `export_staged request_id=… sha256=<hash> …` ([ansible/roles/storage/files/wlb-export:183](../ansible/roles/storage/files/wlb-export#L183), [ansible/roles/storage/files/wlb-export:205](../ansible/roles/storage/files/wlb-export#L205)) | **Nie**: to `manifest_sha256` (`sha = bundle.manifest_sha256` w `stage`, [ansible/roles/storage/files/wlb-export:183](../ansible/roles/storage/files/wlb-export#L183)); nie porównuj z sumą badacza. |

**Porównanie krok po kroku:**
1. Ustal `request_id` wniosku (np. z potwierdzenia lub decyzji; decyzja musi być powiązana z `request_id`, nie z nazwą paczki — [docs/runbooks/RB-sluza-wydanie-tymczasowe.md:43,49](./runbooks/RB-sluza-wydanie-tymczasowe.md#L43-L49)).
2. `sudo wlb-export verify <request_id>` — musi zwrócić kod 0. Błąd (np. `integrity_mismatch`) oznacza niespójny pakiet: **nie wydawać** ([docs/runbooks/RB-sluza-wydanie-tymczasowe.md:18-19,117](./runbooks/RB-sluza-wydanie-tymczasowe.md#L18-L19); CLI zwraca 1 i wypisuje `<komenda> NIEUDANE dla <request_id>: <kod>` — [ansible/roles/storage/files/wlb-export:250-256](../ansible/roles/storage/files/wlb-export#L250-L256); przy błędnym formacie UUID: `nieprawidłowy request_id: …`, kod 1 — [ansible/roles/storage/files/wlb-export:93-97](../ansible/roles/storage/files/wlb-export#L93-L97)).
3. `sudo wlb-export show <request_id>` — odczytaj `payload_digest` i `digest_algorithm`. `show`/`verify`/`list` nie modyfikują kolejki i nie ujawniają treści ani nazw plików ([tests/unit/wlb-export.bats:47-56](../tests/unit/wlb-export.bats#L47-L56), [tests/unit/wlb-export.bats:71-77](../tests/unit/wlb-export.bats#L71-L77)).
4. **Porównaj `payload_digest` z sumą, którą badacz sam policzył dla oryginału** (nie z `sha256-inventory` przepisanym z potwierdzenia — tę wartość liczy śluza, więc porównanie z `payload_digest` niczego nie sprawdza) — muszą być identyczne (64 małe znaki hex; [ansible/roles/storage/files/wlb-export-snapshot:148-150](../ansible/roles/storage/files/wlb-export-snapshot#L148-L150)). Porównuj w powłoce, nie wzrokowo:
   ```sh
   expected='<64 hex od badacza>'; actual='<payload_digest z wlb-export show>'
   [ "${#expected}" -eq 64 ] && [ "$expected" = "$actual" ] && echo OK || echo NIEZGODNE
   ```
 Sprawdź też, czy `digest_algorithm` pasuje do rodzaju wniosku ([ansible/roles/storage/files/wlb-export-snapshot:298](../ansible/roles/storage/files/wlb-export-snapshot#L298)):
   - **plik / archiwum:** `sha256-file` — SHA-256 bajtów pliku, czyli `sha256sum` oryginału z `~` ([ansible/roles/storage/files/wlb-export-snapshot:270-273](../ansible/roles/storage/files/wlb-export-snapshot#L270-L273); test [tests/unit/wlb-sluza-out-mover.bats:122-140](../tests/unit/wlb-sluza-out-mover.bats#L122-L140));
   - **katalog:** `sha256-inventory-v1` — SHA-256 kanonicznego JSON spisu v1, **nie** `sha256sum` plików ani dawny `find | sha256sum` ([docs/runbooks/RB-eksport-kolejka.md:82-88](./runbooks/RB-eksport-kolejka.md#L82-L88); [ansible/roles/storage/files/wlb-export-snapshot:153-155](../ansible/roles/storage/files/wlb-export-snapshot#L153-L155)). Badacz nie ma narzędzia, by tę sumę policzyć niezależnie — dla katalogu porównanie z sumą badacza nie wykrywa ucięcia.
5. **Kontrola krzyżowa:** `sha256=` z logu `export_request` i pole `sha256` w `manifest.json` muszą być równe `payload_digest` (patrz tabela wyżej; test zgodności logu z potwierdzeniem: [tests/unit/wlb-sluza-out-mover.bats:356-358](../tests/unit/wlb-sluza-out-mover.bats#L356-L358)). Log `export_request` nie zawiera `request_id` — ma `entry`, `sha256` i `queued_as` ([ansible/roles/storage/files/wlb-sluza-out-mover:167](../ansible/roles/storage/files/wlb-sluza-out-mover#L167)). **Korelacja nie zawsze jest jednoznaczna:** `entry` jest sanityzowane i ucinane do 120 znaków ([ansible/roles/storage/files/wlb-sluza-out-mover:153-154](../ansible/roles/storage/files/wlb-sluza-out-mover#L153-L154)), `queued_as` dostaje sufiks `.<request_id>` tylko przy kolizji nazwy ([ansible/roles/storage/files/wlb-sluza-out-mover:155-156](../ansible/roles/storage/files/wlb-sluza-out-mover#L155-L156)), a `wlb-export show` nie wypisuje nazwy pakietu ([ansible/roles/storage/files/wlb-export:142-158](../ansible/roles/storage/files/wlb-export#L142-L158)). Przy dwóch wnioskach o tej samej sumie lub nazwie ustal pakiet po `request_id`: `sudo wlb-export-snapshot resolve /workspace/.wlb-export-queue <request_id> --show-path` wypisuje ścieżkę pakietu, czyli `queued_as` ([ansible/roles/storage/files/wlb-export-snapshot:557-576](../ansible/roles/storage/files/wlb-export-snapshot#L557-L576); kolejka domyślna: [ansible/roles/storage/files/wlb-export:41](../ansible/roles/storage/files/wlb-export#L41)).
6. **Przed `scp` ze stagingu:** `wlb-export stage` sprawdza sumę kopii w chwili kopiowania ([ansible/roles/storage/files/wlb-export:192-193](../ansible/roles/storage/files/wlb-export#L192-L193)), ale potem przekazuje pliki operatorowi ([ansible/roles/storage/files/wlb-export:199-204](../ansible/roles/storage/files/wlb-export#L199-L204)) i nie ma komendy ponownego sprawdzenia. Dla pliku/archiwum policz `sha256sum` kopii w `/var/lib/wlb-export-staging/<request_id>/payload` tuż przed `scp` i u odbiorcy, i porównaj z `payload_digest`. Dla katalogu zwykłe `sha256sum` nie odtworzy `sha256-inventory-v1` — tam porównanie u odbiorcy w [RB-sluza-wydanie-tymczasowe.md:87](./runbooks/RB-sluza-wydanie-tymczasowe.md#L87) jest **[Do potwierdzenia]**. Sposób policzenia i podania sumy przez badacza: [docs/sluza-badacz.md](./sluza-badacz.md).

**Gdy suma się nie zgadza (albo badacz jej nie podał):**
- **Nie wydawać** wniosku: wydanie jest dozwolone wyłącznie, gdy paczka przeszła `verify`, a jej spis, rozmiar i sumy zgadzają się z decyzją ([docs/runbooks/RB-sluza-wydanie-tymczasowe.md:18-19,67,117](./runbooks/RB-sluza-wydanie-tymczasowe.md#L18-L19); runbook ma status **DRAFT** — [docs/runbooks/RB-sluza-wydanie-tymczasowe.md:3-7](./runbooks/RB-sluza-wydanie-tymczasowe.md#L3-L7)).
- **Wrócić do Kontrolera** i nie modyfikować `manifest.json` ani payloadu; nie „naprawiać” wniosku ([docs/runbooks/RB-sluza-wydanie-tymczasowe.md:113,120](./runbooks/RB-sluza-wydanie-tymczasowe.md#L113-L120)).
- **Incydent / odrzucenie — [Do potwierdzenia]:** ani RB-09, ani IMG-008 nie definiują wprost postępowania przy rozbieżności sumy (IMG-008 dotyczy limitów, fail-stop, informacji zwrotnej, rejestru i storage — [docs/adr/IMG-008-decyzje-operacyjne-eksportu.md:24-47](./adr/IMG-008-decyzje-operacyjne-eksportu.md#L24-L47), a format v1 jest zamrożony — [docs/adr/IMG-008-decyzje-operacyjne-eksportu.md:46-47](./adr/IMG-008-decyzje-operacyjne-eksportu.md#L46-L47)). RB-09 wymienia „ominięcie śluzy eksportu” jako incydent krytyczny ([docs/runbooks/RB-09-incydenty.md:24,48](./runbooks/RB-09-incydenty.md#L24-L48)) i nakazuje w razie wątpliwości traktować zdarzenie jak incydent do klasyfikacji ([docs/runbooks/RB-09-incydenty.md:27-28](./runbooks/RB-09-incydenty.md#L27-L28)); jeśli rozbieżność może wskazywać na ingerencję w kolejkę, naruszenie bezpieczeństwa lub dotyczy danych osobowych — zabezpiecz dowody i powstrzymaj eksport wg RB-09 ([docs/runbooks/RB-09-incydenty.md:30-42,55-67](./runbooks/RB-09-incydenty.md#L30-L42)).
- **Odrzucenie wniosku** to decyzja pisemna poza systemem: nie ma komendy `reject`/`release`, a manifest dopuszcza wyłącznie `pending_review` ([ansible/roles/storage/files/wlb-export-snapshot:37,102-103](../ansible/roles/storage/files/wlb-export-snapshot#L37-L103)). Po decyzji operator sprząta staging: `sudo wlb-export staged-clear <request_id>` ([ansible/roles/storage/files/wlb-export:211-230](../ansible/roles/storage/files/wlb-export#L211-L230)). Techniczny krok/rejestr dla odrzuconego wniosku, który nie był stagingowany ani wydany — **[Do potwierdzenia]**.

---

## 5. Kryteria decyzji merytorycznej: kontrola ujawnienia (SDC) i ocena Safe Outputs

Ocena wniosku przez Kontrolera Eksportu bazuje na standardach *Five Safes — Safe Outputs* (praktyki *OpenSAFELY Airlock*, *HDR UK*, wytyczne *SACRO / ACRO*). Kontroler weryfikuje **każdy plik** pod kątem:

### A. Identyfikatory bezpośrednie (Direct Identifiers)
* **Zasada twarda:** Całkowity zakaz wynoszenia danych jednostkowych pacjentów/badanych.
* **Elementy zabronione:** Imię, nazwisko, PESEL, numer dowodu tożsamości, numer historii choroby (HIS), adres zamieszkania, telefon, e-mail, dokładne daty dzienne (urodzenia, zgonu, hospitalizacji).

### B. Identyfikatory pośrednie (Quasi-Identifiers)
* **Ryzyko:** Kombinacja powszechnych cech identyfikująca osobę w małej populacji (np. *kod pocztowy + wiek 98 lat + rzadka choroba*).
* **Zalecenie:** Wymaganie agregacji: wiek w przedziałach 5- lub 10-letnich, kody pocztowe ucięte do poziomu powiatu/województwa.

### C. Reguła małych liczności (Threshold Rule / Small Cell Counts)
* **Standard progu:** Wszelkie raportowane komórki tabel statystycznych, punktów wykresów i macierzy muszą obejmować co najmniej **$k \ge 5$** podmiotów (w badaniach wysokiego ryzyka: **$k \ge 10$**).
* **Supresja pierwotna (Primary Suppression):** Wartości komórek poniżej progu ($1 \le n < 5$) muszą zostać zamaskowane (np. jako `[C]` / `<5`).
* **Supresja wtórna (Secondary / Complementary Suppression):** Jeśli w wierszu/kolumnie zamaskowano tylko jedną wartość, można ją odliczyć od sumy całkowitej (`Total`). Kontroler **musi** wymagać zamaskowania co najmniej drugiej komórki w tym samym wierszu i kolumnie.

### D. Różnicowe ujawnienie informacji (Differencing)
* **Ryzyko:** Porównanie dwóch zestawień o niemal identycznym składzie (np. tabela dla całej grupy i tabela wykluczająca 1 pacjenta). Różnica sum brzegowych natychmiast ujawnia cechy wykluczonej osoby.
* **Zadanie:** Weryfikacja, czy badacz nie składa wielu nakładających się wniosków o nieznacznie przesuniętych filtrach.

### E. Modele uczenia maszynowego (ML / AI) i statystyki resztowe
* **Zagrożenie:** Modele o dużej pojemności mogą zapamiętywać konkretne rekordy uczące (*training data memorization*).
* **Weryfikacja:** Zakaz eksportu pełnych wag modeli bez dowodu prywatności różnicowej (*Differential Privacy*). Zrzuty pojedynczych wektorów resztowych (*residuals*) traktowane są jak dane jednostkowe i podlegają odrzuceniu.

### F. Ukryte dane surowe w plikach złożonych
* **Wykresy wektorowe (PDF, SVG):** Sprawdzenie, czy warstwy wektorowe nie zawierają pełnych tabel surowych punktów pomiarowych.
* **Arkusze kalkulacyjne (`.xlsx`):** Sprawdzenie obecności ukrytych arkuszy, kolumn pomocniczych oraz danych źródłowych tabel przestawnych.
* **Notebooki Jupyter (`.ipynb` / HTML):** Sprawdzenie, czy w sekcjach `outputs` nie zapisano zrzutów tabel z poleceń typu `df.head(1000)`.

### Kategorie decyzji Kontrolera:
1. **`Approved` (Zatwierdzony):** Dane w pełni zagregowane, spełniają progi SDC, brak danych surowych.
2. **`Approved-subject-to-change` (Zatwierdzony warunkowo):** Wymaga nałożenia supresji wtórnej lub usunięcia ukrytej zakładki w arkuszu przed ostatecznym wydaniem.
3. **`Rejected` (Odrzucony):** Próba wyniesienia danych surowych, identyfikatorów bezpośrednich lub wyników niemożliwych do zanonimizowania.

---

## 6. Limity bezpieczeństwa, fail-stop i obsługa awarii (#162 / IMG-008)

Decyzje operacyjne dotyczące śluzy reguluje dokument [docs/adr/IMG-008-decyzje-operacyjne-eksportu.md](./adr/IMG-008-decyzje-operacyjne-eksportu.md):

### Sufity techniczne implementacji `[IMPL+TEST]`
Wartości zdefiniowane w kodzie [ansible/roles/storage/files/wlb-export-snapshot:82-86](../ansible/roles/storage/files/wlb-export-snapshot#L82-L86) to **sufity techniczne implementacji**, a nie zatwierdzone limity regulaminowe:
* `MAX_BYTES = 100 * 1024**3` (100 GiB na wniosek),
* `MAX_ENTRIES = 100_000` (maksymalna liczba plików/katalogów),
* `MAX_DEPTH = 64` (maksymalna głębokość drzewa katalogów),
* `CHUNK_SIZE = 1024**2` (bufor transferu 1 MiB).
Przekroczenie któregokolwiek limitu powoduje natychmiastowe odrzucenie całego wniosku (`limit_exceeded`). Wnioski >100 GiB wymagają osobnej procedury operatorskiej poza śluzą ([IMG-008 pkt 1](./adr/IMG-008-decyzje-operacyjne-eksportu.md#L26-L27)).

### Polityka Fail-Stop a Kwarantanna `[IMPL vs PLAN]`
1. **Fail-stop dla `RESEARCHERS_PER_VM = 1` `[IMPL+TEST]`:**  
   Jeśli proces tworzenia migawki zostanie przerwany (np. restart VM), w kolejce pozostaje tymczasowy katalog roboczy `.incoming.*`. Mover napotykając taką pozostałość **zatrzymuje przetwarzanie kolejnych wniosków (fail-stop)** ([ansible/roles/storage/files/wlb-sluza-out-mover:184-186](../ansible/roles/storage/files/wlb-sluza-out-mover#L184-L186)). Przy 1 badaczu na maszynę blokuje to wyłącznie jego własne transfery.
   > [!CAUTION]
   > **[PLAN] — brak sygnału:** w obecnym kodzie zablokowany `.incoming.*` **nie generuje żadnego zdarzenia** — sweep kończy się cicho (`return 0`, mover:184-186). **Alarm SIEM na zablokowaną kolejkę to wymóg jeszcze NIEZREALIZOWANY** (poz. `[ ]` w długu technicznym [IMG-008](./adr/IMG-008-decyzje-operacyjne-eksportu.md#L57), pkt 2, [IMG-008 #L29-L32](./adr/IMG-008-decyzje-operacyjne-eksportu.md#L29-L32)). Zablokowaną kolejkę trzeba wykrywać proaktywnie, nie czekać na alert.
2. **Kwarantanna per-wniosek `[PLAN]`:**  
   Dla konfiguracji wieloosobowych (`RESEARCHERS_PER_VM > 1`) fail-stop powodowałby zablokowanie kolejki innym badaczom (Head-of-Line blocking / DoS). Dlatego [IMG-008 pkt 2](./adr/IMG-008-decyzje-operacyjne-eksportu.md#L29-L32) stawia warunek: wdrożenie kwarantanny per-wniosek jest twardym wymogiem przed produkcyjnym uruchomieniem maszyn multi-user.
3. **Częściowe kopie i błędy EXDEV:**  
   Mover i snapshot nigdy nie usuwają automatycznie częściowo skopiowanych danych przy błędzie zapisu/przeniesienia ani nie ponawiają operacji w pętli ([ansible/roles/storage/files/wlb-sluza-out-mover:141](../ansible/roles/storage/files/wlb-sluza-out-mover#L141)). Wymagana jest interwencja operatora.

---

## 7. Ślad audytowy i obserwowalność (SIEM) `[IMPL]`

Zdarzenia śluzy rejestrowane są przez `logger` w kanale `authpriv.notice` i przekazywane przez `rsyslog` do SIEM ([observability contract](../observability/contract.yml)):
* `export_request` — przyjęcie do kolejki ([wlb-sluza-out-mover:167](../ansible/roles/storage/files/wlb-sluza-out-mover#L167)),
* `rejected` (kontrakt: `sluza_out.rejected`) — odrzucenie techniczne ([wlb-sluza-out-mover:222](../ansible/roles/storage/files/wlb-sluza-out-mover#L222)),
* `snapshot_failed` — awaria tworzenia migawki lub synchronizacji dysku ([wlb-sluza-out-mover:142-164](../ansible/roles/storage/files/wlb-sluza-out-mover#L142-L164)),
* `export_staged` — wyodrębnienie danych do stagingu ([wlb-export:205](../ansible/roles/storage/files/wlb-export#L205)),
* `export_staged_cleared` — usunięcie plików ze stagingu ([wlb-export:228](../ansible/roles/storage/files/wlb-export#L228)).

> [!NOTE]
> **Zastrzeżenie audytowe:** Zgodnie z analizą bezpieczeństwa sam fakt wywołania polecenia `logger` w kodzie oznacza wysłanie komunikatu do lokalnego demona, a **nie stanowi twardego dowodu odebrania zdarzenia przez centralny SIEM** (w przypadku zaniku sieci lub awarii bufora logów).

---

## 8. Zestawienie: stan obecny (interim) a stan docelowy (#20)

| Obszar | Stan obecny (interim) `[IMPL]` | Stan docelowy (#20) `[PLAN]` |
|---|---|---|
| **Kolejkowanie danych** | Automatyczne przez mover (`wlb-sluza-out-mover`). Prywatna kopia, nowe i-węzły, manifest v1. | Bez zmian (kontrakt kolejki v1 pozostaje stabilny). |
| **Konto badacza** | `jupyter-<login>` (konto systemowe z NSS). | Stanowiskowy model tożsamości `uNN` + rejestr powiązań osoba $\leftrightarrow$ konto (#102). |
| **Dostęp Kontrolera** | Brak konta w obrazie VM; brak dedykowanego narzędzia inspekcji. Przegląd przez operatora SSH (`wlb-export stage`). | Dedykowany portal spraw (etap E3) w przeglądarce bez konieczności dostępu root ani SSH do VM. |
| **Weryfikacja techniczna** | CLI `wlb-export verify <request_id>` wywoływane lokalnie przez operatora. | Automatyczna weryfikacja asynchroniczna zintegrowana z widokiem wniosku w portalu. |
| **Rejestracja decyzji** | **Brak w kodzie**. Decyzja pisemna poza systemem (ticket / rejestr). Manifest dopuszcza tylko `pending_review`. | Rejestr decyzji (etap E2) z podpisem tożsamości decydenta (Entra ID) i stanami `approved`/`rejected` (`schema_version: 2`). |
| **Wydanie poza VM** | **Brak w kodzie**. Ręczny transfer SCP przez operatora SSH (runbook `RB-sluza-wydanie-tymczasowe.md` o statusie DRAFT). | Jednokierunkowy, kontrolowany adapter publikacji (etap E4) wysyłający dane do zatwierdzonego odbiornika po decyzji w rejestrze. |
| **Informacja dla badacza** | Pliki w `/sluza-potwierdzenia` i `/sluza-odrzucone`. Zwrot o wydaniu przekazywany ręcznie. | Automatyczny zwrot statusu sprawy w portalu badacza w czasie rzeczywistym. |

---

## 9. Źródła i powiązania w dokumentacji

Dokument ten jest komplementarny wobec istniejącej dokumentacji repozytorium:
* `docs/sluza-badacz.md` — **perspektywa badacza** (wniesienie danych, eksport wyniku, komunikaty); druga połowa tej pary dokumentów (osobny PR).
* [docs/architektura/sluza-eksportu.md](./architektura/sluza-eksportu.md) — dokumentacja **architektury** (diagramy przepływu Mermaid, słownik ról).
* [ansible/roles/storage/files/docs-README.md](../ansible/roles/storage/files/docs-README.md) (na VM jako `/docs/README.md`) — przewodnik operacyjny dla **badacza**.
* [docs/runbooks/RB-eksport-kolejka.md](./runbooks/RB-eksport-kolejka.md) — kontrakt techniczny kolejki i komendy niskopoziomowe dla **operatora**.
* [docs/runbooks/RB-sluza-wydanie-tymczasowe.md](./runbooks/RB-sluza-wydanie-tymczasowe.md) — procedura zastępcza (DRAFT) ręcznego wydania eksportu.
* [docs/runbooks/RB-sluza-zwrot-badaczowi.md](./runbooks/RB-sluza-zwrot-badaczowi.md) — poradnik dla **administratora klienta / helpdesku** jak odpowiadać badaczowi na pytania o status.
* [docs/adr/IMG-008-decyzje-operacyjne-eksportu.md](./adr/IMG-008-decyzje-operacyjne-eksportu.md) — decyzje architektoniczne dotyczące limitów, fail-stop i kwarantanny (#162).
* [docs/proposals/20-plan-wydania-eksportu.md](./proposals/20-plan-wydania-eksportu.md) — plan etapów E0–E7 docelowego kontrolowanego wydania eksportu (#20).
