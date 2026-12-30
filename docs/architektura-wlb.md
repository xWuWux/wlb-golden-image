# Architektura i cykl życia WLB

**Rewizja bazowa przeglądu** `bb9aa622a8be6069a89ace20941d5f2832b75c13` (2026-12-22). Poprzedni przegląd opierał się na `09c8b298e0d385cf31ac4601d9b43e91c548f8ca` (2026-11-09) i `ef1ee0f7bc8567819c7e4e3a7576d22bcd1e91b6`.

Zakres obejmuje repozytorium obrazu, jego CI (dual-run GitHub Actions i GitLab CI) oraz procedury opisane w repozytorium. Inwentarz zewnętrznych usług, środowisk produkcyjnych i repozytoriów wymaga potwierdzenia (`[Do potwierdzenia]` w [#224](https://github.com/xWuWux/wlb-golden-image/issues/224)). Właściciel aktualizacji dokumentu: zespół platformy (`[Do potwierdzenia]` imiennego opiekuna).

Oznaczenie **Plan** wskazuje etap zależny od decyzji lub odbioru, w tym UAT i PROD. Przy działających mechanizmach i procedurach odsyłacze wskazują kod, test lub runbook. Wynik próby należy powiązać z konkretnym przebiegiem.

[Komponenty i kontrakty](#komponenty-i-kontrakty) · [Przepływy](#przepływy) · [Sekwencje](#sekwencje) · [Macierz odbioru](#macierz-odbioru) · [Decyzje](#decyzje)

## Komponenty i kontrakty

```mermaid
flowchart TD
    C["CI i repozytorium obrazu"] --> V["VM Laboratorium · dysk systemowy"]
    R["Badacz · przeglądarka"] --> V
    V --> W["Trwały dysk roboczy /workspace"]
    V --> S["Udziały projektu · granica storage"]
    V --> L["SIEM · granica sieci"]
```

CI działa dwuplatformowo (dual-run `#25`): GitHub Actions ([`.github/workflows/ci.yml`](../.github/workflows/ci.yml)) oraz GitLab CI ([`.gitlab-ci.yml`](../.gitlab-ci.yml), potok podrzędny etapu 5: [`ci/gitlab_stage5.py`](../ci/gitlab_stage5.py)). Buduje obraz przez [Packer](../packer/) i [Ansible](../ansible/site.yml). Operator dostarcza konfigurację konkretnego Laboratorium przez [cloud-init](../cloud-init/lab-user-data.example.yaml). JupyterHub (domyślnie Native Authenticator; wdrożony także kod `AUTH_MODE=entra` według [IMG-011](adr/IMG-011-logowanie-entra-id.md) — status: **Proponowana**) i narzędzia działają na VM, a dane na dysku roboczym i udziałach mają osobny cykl życia. Dostęp przeglądarki zależy od konfiguracji TLS i zapory. Eksport przechodzi przez śluzę, logi mogą być przekazywane do SIEM, a metryki przez `prometheus-node-exporter` i `wlb-health` (`MONITORING_CIDR` według [IMG-010](adr/IMG-010-monitoring.md) — status: **Proponowana**). Docelowy backend storage, aktywny tryb logowania i wartości produkcyjne (`MONITORING_CIDR`, `SIEM_HOST`) są `[Do potwierdzenia]`. [Konfiguracja startowa](../ansible/roles/lab_config/files/wlb-firstboot) · [Kontrakt obserwowalności](../observability/contract.yml)

### Model pojęciowy

Encje poniżej porządkują identyfikatory używane w odbiorze. Część relacji opisuje przyszły rejestr przypisań i manifest platformy. Implementację struktur kodu wskazuje tabela pod diagramem.

```mermaid
classDiagram
    direction TB
    Projekt "1" --> "0..*" Laboratorium
    Laboratorium "1" --> "0..*" VM
    Osoba "1" --> "0..*" Przypisanie
    Konto "1" --> "0..*" Przypisanie
    Przypisanie "1" --> "0..*" Sesja
    Sesja "1" --> "0..*" WniosekEksportu
    WniosekEksportu "1" --> "0..*" Decyzja
    Wydanie "1" --> "1..*" RewizjaKomponentu
    Wydanie "1" --> "1..*" Obraz
    Obraz "1" --> "0..*" WynikTestu
    VM --> Obraz
```

Przypisanie ma historię. Ponowne użycie `u01` tworzy kolejne przypisanie, a wcześniejsze zdarzenia zachowują związek z poprzednią osobą. Manifest eksportu v1 zawiera UID i login. Przejście z tego zapisu do historycznego przypisania wymaga rejestru #102. Sesja w modelu pojęciowym wskazuje kontekst użycia, podczas gdy manifest v1 sam nie rejestruje powiązania z konkretną sesją. [IMG-002](adr/IMG-002-model-kont-badaczy.md) · [Kontrakt kolejki](runbooks/RB-eksport-kolejka.md)

| Kontrakt | Typ i źródło | Odbiorca i warunek awarii | Dowód |
|---|---|---|---|
| `WLB_GIT_COMMIT` | Tekst, pełny SHA z `image_provenance`; commit budowanego checkoutu | Metadane obrazu i `ci/release.sh`; niezgodność z tagiem zatrzymuje pakowanie | [Wersjonowanie](wersjonowanie-wydan.md), [testy wydania](../tests/unit/release.bats) |
| `verify(version, manifest, directory) -> None` | Wersja `str` bez `v`, dwa `Path`; katalog wariantów w repozytorium | CLI zwraca 0 lub 1. Wymaga zgodnych wersji, zestawu, deklaracji bazy i sum plików. Zaufany zapis wejścia warstwy jest osobnym dowodem | [Kod](../ci/verify_platform_images.py), [katalog](../release/image-catalog.json), [testy](../tests/unit/test_verify_platform_images.py) |
| `WLB_EXPORT_QUEUE` | Ścieżka tekstowa w `/etc/wlb/image.conf`, generowana z konfiguracji obrazu | Mover przekazuje prywatny pakiet do kolejki. Operator weryfikuje montowanie, wolne miejsce i stan przerwanego transferu | [Runbook kolejki](runbooks/RB-eksport-kolejka.md), [test movera](../tests/unit/wlb-sluza-out-mover.bats) |
| `create(source: Path, destination: Path, original_name: str, request_id: str) -> Manifest` | Prywatne źródło i nowa ścieżka docelowa. `original_name` to niezaufana nazwa źródłowa zapisywana w manifeście. `request_id` to tekst UUID; `state` w v1 przyjmuje `pending_review` | Mover tworzy prywatną kopię. `SnapshotError` lub `OSError` oznacza porażkę CLI. `verify(bundle: Path) -> Manifest` weryfikuje integralność kopii | [Kod](../ansible/roles/storage/files/wlb-export-snapshot), [testy](../tests/unit/test_wlb_export_snapshot.py) |
| `MAX_SESSION_HOURS` | Opcjonalna wartość konfiguracji Laboratorium; domyślna sesja 12 h, opisany limit do 48 h | Operator wyznacza okno aktualizacji i sprawdza aktywne zadania przed odcięciem dostępu | [RB-05](runbooks/RB-05-aktualizacja-i-rollback.md), [RB-sesja-48h](runbooks/RB-sesja-48h.md) |

## Przepływy

### Od commita do wydania i VM

```mermaid
flowchart TD
    A["Tag obrazu vX.Y.Z"] --> B["Dual-run CI · GH ci.yml / GL .gitlab-ci.yml"]
    B --> C{"Testy i pakowanie zakończone sukcesem"}
    C -->|"Tak (GH)"| D["GitHub Release · metadane obrazu"]
    C -->|"Tak (GL)"| DG["GitLab etap-5 release · ci/gitlab_stage5.py"]
    C -->|"Nie"| E["Brak publikacji metadanych"]
    D --> F["Plan · manifest pełnego kandydata"]
    DG --> F
    F --> G{"Plan · zgodne bajty, odbiór wariantów, podpis i decyzja"}
    G -->|"Tak"| H["Plan · promocja tego samego zestawu"]
    G -->|"Brak dowodu"| I["Wstrzymanie promocji"]
    H --> J["Osobna decyzja o wdrożeniu do Laboratorium"]
```

Obecny release z tagu publikuje metadane obrazu na GitHubie ([`.github/workflows/release.yml`](../.github/workflows/release.yml)); na GitLabie tag `vX.Y.Z` uruchamia pipeline (`.gitlab-ci.yml:18`) z jobem `release` w potoku podrzędnym (`ci/gitlab_stage5.py:161-192`, `image_version()` z tagu w `ci/gitlab_stage5.py:44-49`, upload `qcow2` domyślnie wyłączony `WLB_RELEASE_UPLOAD_QCOW2=0` do czasu `#12b`). Walidator spójności jest osobnym punktem wejścia. Katalog (`release/image-catalog.json:1-7`) obejmuje **5 wariantów**: `wlb-general` (baza), `wlb-memory`, `wlb-radiologia`, `wlb-histologia` oraz `wlb-pediatria` (`ansible/pediatria.yml:8-12`: `desktop`, `postgres`, `dbeaver`, `office_apps`). Pełny proces platformowy wymaga dowodu źródła bazowego qcow2, wyników wszystkich obowiązkowych prób, podpisu i powiązania decyzji z digestem manifestu. Błąd, brak lub pominięcie obowiązkowej próby powinny wstrzymać promocję. Zmiana bajtów wymaga nowego kandydata. [Workflow](../.github/workflows/release.yml) · [GitLab etap 5](../ci/gitlab_stage5.py) · [#224](https://github.com/xWuWux/wlb-golden-image/issues/224)

**Próba śledzenia na danych syntetycznych.** Dla planowanego wydania `1.2.0` recenzent odczytuje pełny SHA komponentu i digest bazowego `wlb-general` z manifestu kandydata. Rekord `wlb-memory` wskazuje ten digest jako wejście i ma osobną sumę qcow2. Weryfikator przelicza sumy plików stagingu. Rejestr wdrożeń powinien powiązać ten sam digest wariantu z identyfikatorem `vm-demo-01`, wynikiem odbioru i decyzją. Odczyt `/etc/wlb/image-release` na VM pozwala porównać wersję oraz commit, natomiast powiązanie z konkretnymi bajtami wymaga dowodu od operatora lub hypervisora. Ten ostatni krok jest wymaganiem procesu z #224.

### Od przyznania dostępu do zamknięcia

```mermaid
flowchart TD
    A["Decyzja o dostępie i przypisanie stanowiska"] --> B["Operator uruchamia VM i montuje dane"]
    B --> C{"Gotowość kont, montowań i dostępu"}
    C -->|"Potwierdzona"| D["Sesja badacza i praca"]
    C -->|"Błąd"| E["Wstrzymanie dostępu i naprawa operatora"]
    D --> F["Prywatna kopia eksportu · pending_review"]
    D --> G["Okno aktualizacji lub odtworzenie"]
    F --> H["Plan · decyzja i potwierdzenie wydania wyniku"]
    G -->|"Odbiór po migracji"| D
    G -->|"Projekt zakończony"| I["RB-08 · warunki decyzji i storage"]
```

Gotowość w diagramie to warunek odbioru. Błąd montowania i gotowość sieci po restarcie mają własne scenariusze w [#143](https://github.com/xWuWux/wlb-golden-image/issues/143) i [#251](https://github.com/xWuWux/wlb-golden-image/issues/251). Aktywacja narzędzia na działającej VM jest osobnym procesem proponowanym w [#193](https://github.com/xWuWux/wlb-golden-image/issues/193). Zamknięcie według RB-08 ma warunek potwierdzenia IOD oraz zależność od storage. [RB-08](runbooks/RB-08-zamkniecie-laboratorium.md)

## Sekwencje

| Rola | Odpowiedzialność w tym widoku |
|---|---|
| Administrator danych | Uczestnik procesu nadania dostępu do danych. Punkt decyzji i kanał wymagają potwierdzenia właściciela procesu |
| Administrator Klienta | Ograniczone zarządzanie kontami i serwerami w hubie według IMG-003 |
| Administrator Platformy | Wykonanie konfiguracji VM, odbiór techniczny i odtworzenie |
| Lider Projektu i Kontroler Przesyłu Danych | Odrębne role w procesie eksportu. Kolejność i zakres decyzji do potwierdzenia w #20 |
| Product Owner | Zatwierdzenie promocji konkretnego obrazu według #71. Decyzja dla manifestu platformy jest propozycją #224 |
| Badacz | Wniosek o dostęp, praca w sesji, przekazanie wyniku i odbiór statusu |

### Dostęp i pierwszy start

```mermaid
sequenceDiagram
    actor B as Badacz
    participant P as Proces projektu
    actor O as Administrator Platformy
    participant V as VM WLB
    B->>P: Wniosek o dostęp · kanał do potwierdzenia
    P->>O: Zatwierdzone przypisanie · rejestr wymagany
    O->>V: cloud-init · konfiguracja VM
    V-->>O: Wynik inicjalizacji i odbioru
    O-->>B: Kontrolowane wydanie dostępu po odbiorze
    B->>V: Logowanie do JupyterHub
```

Administrator danych, Lider Projektu i Administrator Klienta pozostają odrębnymi rolami. To, kto zatwierdza konkretny wniosek i w jakim kanale, musi potwierdzić właściciel procesu. Administrator Platformy wykonuje czynności na VM. Administrator Klienta ma ograniczoną rolę w hubie zgodnie z IMG-003. W modelu kont stanowiskowych operator potrzebuje rejestru historycznego i kontrolowanego przekazania dostępu. [IMG-002](adr/IMG-002-model-kont-badaczy.md) · [IMG-003](adr/IMG-003-zakres-admina-klienta.md) · [#102](https://github.com/xWuWux/wlb-golden-image/issues/102)

### Eksport i decyzja

```mermaid
sequenceDiagram
    actor B as Badacz
    participant Q as Śluza i kolejka
    actor O as Operator
    participant K as Proces decyzji
    B->>Q: Zapis do /sluza-out
    Q->>Q: Prywatna kopia i manifest pending_review
    O->>Q: Weryfikacja pakietu według request_id
    O->>K: Plan · przekazanie zweryfikowanego wniosku
    alt Zgoda według procesu
        K-->>B: Plan · potwierdzenie po wykonaniu eksportu
    else Odmowa lub doprecyzowanie
        K-->>B: Plan · status i powód po bezpiecznym kanale
    end
```

Dla syntetycznego pliku `wynik-demo.csv` recenzent znajduje manifest według `request_id` i weryfikuje kopię, UID oraz digest. To daje dowód oczekiwania na przegląd. Do powiązania z wynikiem potrzebne są decyzje Lidera i Kontrolera zgodnie z uzgodnionym procesem oraz oddzielny dowód publikacji. Kanał potwierdzenia, odbiór duplikatu i obsługa ponowienia po timeout pozostają częścią projektu #20. Przy przerwanym transferze operator postępuje według runbooka kolejki. [#20](https://github.com/xWuWux/wlb-golden-image/issues/20) · [IMG-008](adr/IMG-008-decyzje-operacyjne-eksportu.md)

### Wydanie i wdrożenie

```mermaid
sequenceDiagram
    participant C as CI
    participant M as Magazyn artefaktów
    actor P as Product Owner
    actor O as Administrator Platformy
    participant V as VM docelowa
    C->>M: Plan · manifest kandydata i dowody per digest
    P->>M: Plan · decyzja promocji dla digestu manifestu
    O->>M: Plan · pobranie zweryfikowanego wariantu
    O->>V: Osobna decyzja i wdrożenie do Laboratorium
    V-->>O: Odbiór wersji, montowań i usług
```

Magazyn i rejestr decyzji w tym diagramie to role procesu. Kanał, tożsamość podpisującego, zaufanie konsumenta i potwierdzenie aktualizacji pozostają do ustalenia. [#71](https://github.com/xWuWux/wlb-golden-image/issues/71) · [#224](https://github.com/xWuWux/wlb-golden-image/issues/224)

### Aktualizacja, odroczenie i powrót

```mermaid
sequenceDiagram
    actor B as Badacz
    actor O as Administrator Platformy
    participant V as VM i JupyterHub
    participant S as Trwały storage
    O-->>B: Okno serwisowe i prośba o zapis wyników
    alt Aktywne zadanie bez uzgodnionego przerwania
        O-->>B: Odroczenie aktualizacji
    else Uzgodnione zatrzymanie
        O->>S: Kopia bazy i migawka przed migracją
        O->>V: Wymiana obrazu systemowego
        V->>S: Start i migracja schematu bazy
        alt Odbiór pozytywny
            O-->>B: Przywrócenie dostępu
        else Błąd migracji
            O->>V: Zatrzymanie usług
            O->>S: Przywrócenie zgodnej kopii bazy
            O->>V: Start poprzedniego obrazu i odbiór
        end
    end
```

Wymiana dysku systemowego przerywa procesy działające w pamięci. Pliki zapisane na właściwym dysku roboczym mają przeżyć wymianę. W razie awarii operator rozlicza zmiany bazy i danych od punktu kopii oraz stan kolejki. Przywrócenie całego wolumenu może cofnąć późniejsze wyniki i wymaga osobnej decyzji odtworzeniowej. Poprzedni obraz i zgodna kopia bazy są punktami powrotu. [RB-05](runbooks/RB-05-aktualizacja-i-rollback.md) · [RB-07](runbooks/RB-07-odtworzenie-po-awarii.md)

## Macierz odbioru

Macierz grupuje próby według scenariusza. Wykaz powiązań zgłoszeń z testami utrzymuje [generowana mapa testów](mapa-testy-zgloszenia.md).

| Scenariusz | Dowód obecny w repozytorium | Warunek i luka |
|---|---|---|
| Budowa, błędny digest i brak wariantu | [Testy walidatora](../tests/unit/test_verify_platform_images.py), [workflow wydania](../.github/workflows/release.yml) | Niezgodny zestaw odrzucony. Próbę podpisanej promocji na tych samych bajtach śledzi #224 |
| Start, TLS i dostęp badacza | [Testy firstboot](../tests/unit/wlb-firstboot.bats), [akceptacja VM](../tests/acceptance-remote.sh) | Konto i sesja działają po poprawnej konfiguracji. Brak storage lub błąd audytu wymagają próby odmowy na VM |
| Eksport, zmiana źródła i awaria kolejki | [Testy snapshotu](../tests/unit/test_wlb_export_snapshot.py), [testy movera](../tests/unit/wlb-sluza-out-mover.bats) | Weryfikowalna prywatna kopia. Potrzebny test na docelowym storage oraz dowód decyzji i publikacji |
| Aktualizacja, rollback i zapisane dane | [Harness migracji](../tests/migration.sh), [RB-05](runbooks/RB-05-aktualizacja-i-rollback.md) | Osobna próba z dwoma rzeczywistymi wersjami huba i opcją `--rollback`; sprawdzić UID, logowanie, kolejkę i zgodność schematu |
| Zamknięcie i odtworzenie | [RB-08](runbooks/RB-08-zamkniecie-laboratorium.md), [IMG-006](adr/IMG-006-zamkniecie-laboratorium-usuwanie.md) | Decyzja i potwierdzenie IOD, dowód backendu storage oraz próba respektowania zamknięcia po odtworzeniu |

## Decyzje

| Decyzja i status | Konsekwencja | Alternatywa lub warunek zmiany |
|---|---|---|
| Stanowiska `uNN` i ograniczony `a01` według IMG-002/003 | Stabilne stanowiska wymagają historii przypisań, rozliczenia danych i wycofania dostępu poprzednika | Osobne konto na przypisanie upraszcza historię kosztem liczby kont. Kod `AUTH_MODE=entra` jest już w repo (`ansible/roles/tljh/files/wlb_entra_auth.py:58`, `ansible/roles/lab_config/files/wlb-firstboot:719,796-807`), ale [IMG-011](adr/IMG-011-logowanie-entra-id.md) ma status **Proponowana** (lokalizacja rejestru do potwierdzenia przez IOD w `#102`; aktywny tryb wdrożeń `[Do potwierdzenia]`) |
| IMG-010, **Proponowana** (monitoring metryk VM) | Wdrożono `MONITORING_CIDR` (`ansible/roles/lab_config/files/wlb-firstboot:93,125,994-998`) oraz kolektor `wlb-health` (`ansible/roles/monitoring/files/wlb-health:13,172`, `ansible/roles/monitoring/tasks/main.yml:64-84`); formalna akceptacja modelu ekspozycji oczekuje na decyzję | Wartości produkcyjne `MONITORING_CIDR` i odbiorca metryk `[Do potwierdzenia]` |
| Dual-run CI GitHub / GitLab (`#25`, IC20-804) | Równoległe potoki `.github/workflows/ci.yml` i `.gitlab-ci.yml` (`net-preflight:105`, `formal-logic:265`, `flaky-detect:314`, `etap-5:401`, `telemetry:453`, `retry-scan:489`) oraz tagowy `release` (`ci/gitlab_stage5.py:161-192`) | Docelowy hypervisor dla `6b`: OpenStack wykluczony 2026-12-09, Proxmox VE oczekuje na decyzję platformy (`docs/adr/IMG-020-platforma-wirtualizacji.md`); martwy wariant OpenStack w `.github/workflows/ci.yml:739-743` |
| IMG-008, warunkowy fail-stop kolejki w MVP | Przerwany wniosek może zatrzymać kolejne. Wymagane alarm i reakcja operatora | Kwarantanna per wniosek przed wieloma badaczami na VM, osobny wolumen przed produkcją |
| IMG-006, do potwierdzenia przez IOD | Zamknięcie zależy od możliwości storage, polityki kopii i dowodu usunięcia | Wstrzymanie czynności nieodwracalnych do rozstrzygnięcia retencji i wyjątków archiwizacji |
| Promocja zestawu według #224, plan | Jeden manifest wiąże decyzję z kompletem wersji, zwiększa koszt odbioru | Wydania poszczególnych komponentów można utrzymać z macierzą kompatybilności. Promocja całego zestawu wymaga osobnej decyzji |

## Aktualizacja dokumentu

- Przy zmianie `release/image-catalog.json` sprawdź widok wydania, przykład śledzenia digestu i wiersz odbioru wariantów.
- Przy zmianie roli lub przydziału kont sprawdź model pojęciowy, słownik ról oraz sekwencje dostępu i eksportu.
- Przy zmianie bramki wydania, storage lub rollbacku sprawdź odpowiednią ścieżkę awarii i dowód w macierzy odbioru.
- Po przeglądzie kontraktów zapisz SHA sprawdzonej rewizji. Sprawdź linki oraz podgląd zmienionych diagramów.
