# Śluza danych WLB — przewodnik dla badacza

> **Dla kogo.** Dla osoby pracującej w Laboratorium (konto w JupyterHubie, konto systemowe
> `jupyter-<login>`, np. `jupyter-u01` — `tests/lib/remote-common.sh:141-145`), która pierwszy raz
> ma **wynieść wynik** z maszyny i nie wie, co się wtedy dzieje. Zakres: **wejście danych do
> Laboratorium** i **wyjście wyników przez śluzę** oraz **komunikaty zwrotne**, które dostajesz.
>
> **Czego tu nie ma.** Perspektywy Kontrolera (decyzja o eksporcie) szukaj w `docs/sluza-kontroler.md`;
> architektury i wewnętrznych komend operatorskich — w `docs/architektura/sluza-eksportu.md`
> i `docs/runbooks/RB-eksport-kolejka.md`.
>
> **Stan.** Dokument opisuje `main` @ `9153092` (listopad 2026). Każde twierdzenie ma wskazanie
> plik:linia w repo. Czego nie dało się zweryfikować w kodzie, jest jawnie oznaczone
> **[Niezweryfikowane]** albo **[Wniosek]**. Jeśli kod się zmieni, wierz kodowi, nie temu tekstowi.
>
> **Najkrótsza wersja:** piszesz wynik w `~`, kopiujesz **jednym poleceniem** do `/sluza-out`,
> dostajesz **potwierdzenie przyjęcia do kolejki** w `/sluza-potwierdzenia` albo **powód odrzucenia**
> w `/sluza-odrzucone`. Przyjęcie do kolejki **nie jest zgodą na eksport** — o wydaniu decyduje
> człowiek poza maszyną (`ansible/roles/storage/files/wlb-sluza-out-mover:99-100`;
> `docs/runbooks/RB-sluza-zwrot-badaczowi.md:9-13`).

---

## 1. Po co jest śluza

Maszyna Laboratorium jest odizolowana: nie ma dostępu do internetu, a ruch wychodzący jest
domyślnie zablokowany (dozwolone są tylko adresy z allowlisty Laboratorium) — dane **nie mogą** wyjść
„przy okazji” (`docs/architektura/sluza-eksportu.md:17`;
`ansible/roles/storage/files/docs-README.md:68`). Wynik trzeba więc wynieść **jedną, kontrolowaną
i audytowaną drogą**. Tą drogą jest śluza.

Analogia: **śluza powietrzna**. Wrzucasz przesyłkę do przedziału, tracisz ją z oczu, a druga strona
decyduje, czy wypuścić. W WLB:

- **śluza wejściowa** (`/sluza-in`, `/data-mart`) — dane, które **ktoś z zewnątrz** umieścił dla
  Ciebie; Ty tylko je czytasz;
- **śluza wyjściowa** (`/sluza-out`) — jedyne miejsce, z którego wynik może opuścić Laboratorium;
  Ty tylko do niego piszesz.

Wzorzec „safe outputs” z Trusted Research Environments (HDR UK SAFE Outputs, OpenSAFELY airlock,
Genomics England) zakłada, że badacz robi **pierwszy przegląd ujawnienia** jeszcze przed wysłaniem —
w WLB odpowiada temu potwierdzenie z liczbą plików, rozmiarem i sumą `sha256-inventory`, które masz
porównać z oryginałem w `~` (`ansible/roles/storage/files/wlb-sluza-out-mover:98,100`).
**[Kontekst zewnętrzny]** — to porównanie wzorca, nie twierdzenie o certyfikacji WLB.

---

## 2. Słowniczek

| Termin | Znaczenie w WLB |
|---|---|
| **wniosek** | jeden wpis najwyższego poziomu w `/sluza-out`: **plik albo katalog**. Każdy taki wpis to osobny wniosek (`wlb-sluza-out-mover:188`); pliki wewnątrz katalogu są częścią tego samego wniosku. |
| **Kontroler** (Kontroler Przesyłu Danych / Lider) | rola **operacyjna**: decyduje, czy wniosek może opuścić Laboratorium. Nie jest to inspektor ochrony danych. |
| **operator / administrator platformy** | osoba z dostępem `root`/SSH do VM; obsługuje kwarantannę i fizyczne wydanie paczki (`docs/architektura/sluza-eksportu.md:148`). |
| **usługa śluzy (mover)** | automat `wlb-sluza-out.service` działający jako root; przejmuje wpisy z `/sluza-out` i kolejkuje je (`ansible/roles/storage/tasks/main.yml:103-121`). |
| **migawka (snapshot)** | prywatna **kopia** wniosku na nowych i-węzłach + suma SHA-256 + `manifest.json` (`ansible/roles/storage/files/wlb-export-snapshot:276-309`). |
| **kolejka** | `/workspace/.wlb-export-queue` — katalog `root:root 0700`, **niewidoczny** dla Ciebie (`ansible/group_vars/all.yml:41`; `ansible/roles/storage/tasks/main.yml:71-77`). |
| **potwierdzenie** | plik `*.potwierdzenie.*` w `/sluza-potwierdzenia`: metadane przyjęcia do kolejki — **nie zgoda** (`wlb-sluza-out-mover:85-114`). |
| **powód odrzucenia** | plik `*.powod.*` w `/sluza-odrzucone`: dlaczego wpis nie został przyjęty (`wlb-sluza-out-mover:47-77`). |
| **kwarantanna** | wpis `.incoming.*` w kolejce: źródło i ewentualna częściowa kopia po błędzie migawki; **nie** osobny katalog (`wlb-sluza-out-mover:126-130`, `184-186`). |
| **sha256 / sha256-inventory** | suma kontrolna: dla pliku — SHA-256 bajtów; dla katalogu — SHA-256 kanonicznego spisu v1, **nie** `find \| sha256sum` (`wlb-export-snapshot:270-273`; `docs/runbooks/RB-eksport-kolejka.md:82-88`). |
| **settle** | heurystyka „czy zapis już się skończył”: plik — 20 s od ostatniego zapisu + próbka rozmiaru po 1 s; katalog — 120 s bez zmian (`wlb-sluza-out-mover:18,28,31`). |

---

## 3. Co widzisz na dysku

Prawa katalogów nadaje Ansible (`ansible/group_vars/all.yml:24-41`;
`ansible/roles/storage/tasks/main.yml:49-58`), a na żywej VM potwierdza je test akceptacyjny
(`tests/acceptance-remote.sh:103-151`).

| Ścieżka | Prawa (właściciel:grupa) | Co możesz zrobić | Co to jest |
|---|---|---|---|
| `~` = `/workspace/jupyter-<login>` | `0700`, Twoje | czytać i pisać | Twoja trwała przestrzeń robocza (dysk roboczy, przeżywa wymianę obrazu — `ansible/roles/tljh/files/launcher/pomoc.md:22-27`) |
| `/projekt` | `2770` root:`jupyterhub-users` | czytać i pisać | wspólny katalog zespołu (`all.yml:37`) |
| `/sluza-in` | `0750` root:`jupyterhub-users` | **tylko czytać** | dane wejściowe dostarczone przez operatora |
| `/data-mart` | `0750` root:`jupyterhub-users` | **tylko czytać** | dane kohorty przypisanej do Laboratorium |
| `/sluza-out` | `1730` root:`jupyterhub-users` | **tylko pisać** (bez listowania) | skrzynka nadawcza eksportu |
| `/sluza-odrzucone` | `0750` root:`jupyterhub-users` | listować; czytać **własne** powody (`0640`) | zwrotka: dlaczego odrzucono |
| `/sluza-potwierdzenia` | `0750` root:`jupyterhub-users` | listować; czytać **własne** potwierdzenia (`0640`) | zwrotka: co przyjęto do kolejki |
| `/docs` | `0755` root:root | czytać | dokumentacja platformy; skrót dla badacza to `/docs/README.md` (`ansible/roles/storage/tasks/main.yml:79-83`) |
| `/workspace/.wlb-export-queue` | `0700` root:root | **brak dostępu** | kolejka przeglądu (`tests/acceptance-remote.sh:130`) |

Dwie konsekwencje, które najczęściej zaskakują:

1. **`/sluza-out` nie da się „otworzyć” ani wylistować** — i to jest **poprawne** zachowanie, nie błąd.
   Masz prawo zapisu i przejścia przez katalog, ale nie odczytu spisu (`1730`; test
   `tests/acceptance-remote.sh:120`). Działa `cp ~/plik /sluza-out/` oraz `ls -l /sluza-out/<dokładna-nazwa>`.
2. **Kolejki nie widzisz wcale** — Twoje pliki tam są, ale katalog jest `0700` root
   (`tests/acceptance-remote.sh:130`). To nie ukrywanie czegoś przed Tobą: to separacja ról.

---

## 4. Wniesienie danych do Laboratorium (śluza wejściowa)

**Uczciwie: nie ma samoobsługowego kanału wniesienia danych.** W obrazie istnieją tylko katalogi
tylko-do-odczytu i **żadnej usługi importu**:

- `/sluza-in` i `/data-mart` są montowane **read-only** z udziału sieciowego w wzorcowej konfiguracji
  cloud-init (`cloud-init/lab-user-data.example.yaml:33-47`), a w obrazie mają tryb `0750` root:`jupyterhub-users`
  (`ansible/group_vars/all.yml:28,33`);
- zapis jest odrzucany — test: `tests/acceptance-remote.sh:104-110`;
- nie ma żadnego skryptu/usługi obsługującej `/sluza-in` — jedyne wystąpienia w rolach Ansible to prawa
  katalogu, wpis w allowliście „tylko odczyt” (`all.yml:38`) i dane **testowe** obrazu
  (`ansible/roles/lab_config/files/wlb-firstboot:945-949`, wyłącznie w trybie lokalnego testu obrazu);
- import jest **planowany**, nie wdrożony: `docs/architektura/README.md:13`
  („Śluza wejściowa (import `/sluza-in`) — _planowane_”) oraz
  `docs/architektura/sluza-eksportu.md:150-151` („Kolejne etapy: import (`/sluza-in`)”).

**Jak więc dane trafiają do środka?** To **proces operatorski poza obrazem**: administrator/operator
umieszcza pliki na udziale Laboratorium, a VM widzi je jako read-only — na to wskazuje wzorcowa
konfiguracja montowania (`cloud-init/lab-user-data.example.yaml:33-47`) i to, że w obrazie nie ma
żadnego komponentu importu (`docs/architektura/README.md:13`).
**[Niezweryfikowane z perspektywy obrazu]**: repo nie zawiera procedury operatora dla wniesienia
(ani skryptu, ani runbooka importu), więc **nie mogę zweryfikować**, kto dokładnie, kiedy i z jaką
kontrolą tam trafia, ani czy jest to audytowane po stronie udziału. W kodzie obrazu tego nie ma.

**Co możesz zrobić Ty:** przeczytać zawartość (`cat`, `ls`) i — jeśli czegoś brakuje — zgłosić to
**HelpDeskowi** lub **Administratorowi Klienta** swojego Laboratorium
(`ansible/roles/tljh/files/launcher/pomoc.md:5-9,73`).

---

## 5. Eksport wyników — krok po kroku

### Krok 1 — przygotuj wynik u siebie

Zapisz gotowy wynik w `~`. Nie pisz bezpośrednio do `/sluza-out` w wielu krokach (nagłówek osobno,
dane dopiero potem, dopisywanie w pętli) — **każdy** zapis najwyższego poziomu może zostać przejęty
jako osobny, niepełny wniosek (`ansible/roles/storage/files/docs-README.md:24-27`).

Pliki, które muszą jechać razem (np. `.shp` + `.shx` + `.dbf`, model + metadane), **spakuj w jedno
archiwum**:

```sh
tar -czf ~/wynik.tar.gz ~/wyniki/ && cp ~/wynik.tar.gz /sluza-out/
```

albo skopiuj cały katalog **jednym** poleceniem:

```sh
cp -r ~/wyniki /sluza-out/
```

(`docs-README.md:28-30`; `ansible/roles/tljh/files/launcher/pomoc.md:83-84`).

**Policz sumę SHA-256 oryginału, zanim skopiujesz.** Dla pliku lub archiwum:

```sh
sha256sum ~/wynik.csv          # albo: sha256sum ~/wynik.tar.gz
```

Wartość (64 małe znaki hex) zachowaj — przy pojedynczym pliku/archiwum to zwykły SHA-256 bajtów,
a po przyjęciu zobaczysz go w potwierdzeniu jako `sha256-inventory`. Dla katalogu `sha256-inventory`
to suma kanonicznego spisu v1, a **nie** zwykłe `sha256sum` plików — patrz Krok 4.

**Między `sha256sum` a `cp` nie zmieniaj pliku** (nie zapisuj do niego z notebooka ani skryptu) i
**nie przepakowuj archiwum** po policzeniu sumy — ponowne `tar -czf` może dać inną sumę mimo tej samej
treści (metadane archiwum). Jeśli plik jest jeszcze zapisywany, poczekaj na koniec zapisu albo zrób
kopię (`cp ~/wynik.csv ~/wynik-eksport.csv`) i licz sumę oraz wysyłaj właśnie ją.

### Krok 2 — skopiuj jednym poleceniem

```sh
cp ~/wynik.csv /sluza-out/
```

To wszystko, co robisz ręcznie. Dalej działa automat.

### Krok 3 — co się dzieje po skopiowaniu

| # | Co robi system | Dowód |
|---|---|---|
| 1 | Usługa śluzy budzi się na zdarzenie (`close_write`, `moved_to`, `create`), a jeśli zdarzenia nie ma — **przegląda katalog co 30 s** | `wlb-sluza-out-mover:242-247` |
| 2 | Pomija nazwy tymczasowe (`.*`, `*.tmp`, `*.part`, `*~`) — zapis atomowy (tmp → rename) nie wejdzie jako niekompletny | `wlb-sluza-out-mover:119-124` |
| 3 | Czeka, aż plik będzie **zamknięty** przez Twoje procesy (`fuser`) | `wlb-sluza-out-mover:193-194` |
| 4 | Czeka na **stabilizację**: plik — 20 s od ostatniego zapisu **i** ta sama długość/mtime po 1 s; katalog — 120 s bez zmian | `wlb-sluza-out-mover:18,28,31,201-218` |
| 5 | Nadaje `request_id` (UUID v4) i **przenosi** wpis do prywatnego `.incoming` w kolejce — **wpis znika z `/sluza-out`** | `wlb-sluza-out-mover:137-139` |
| 6 | Robi **kopię na nowych i-węzłach** + SHA-256 per plik + `manifest.json` ze stanem `pending_review` | `wlb-export-snapshot:276-309` |
| 7 | Publikuje paczkę do kolejki (`rename` + `sync`) i loguje `export_request …` do syslog/SIEM | `wlb-sluza-out-mover:155-167` |
| 8 | Zapisuje **potwierdzenie** dla Ciebie (jeśli `manifest.json` da się odczytać) | `wlb-sluza-out-mover:168-176` |

**Ile to trwa.** Typowo kilkadziesiąt sekund. Górna granica przyjęta w teście akceptacyjnym to
**60 s** dla pliku („20 s settle + cykl 30 s + 1 s próbki ≈ 51 s”, `tests/acceptance-remote.sh:114-120`).
Dla **katalogu** dochodzi 120 s bezczynności, więc licz raczej ~2–3 min (`wlb-sluza-out-mover:18,214-218`).

**Uwaga o udziale sieciowym.** W produkcji `/sluza-out` jest montowany z CephFS/NFS
(`cloud-init/lab-user-data.example.yaml:40-43`), a kolejka leży na lokalnym dysku roboczym
(`ansible/group_vars/all.yml:41`) — to **różne systemy plików**. Na takich systemach plików `inotify`
może nie dostarczać zdarzeń — wtedy wykrycie opiera się na przeglądzie co 30 s, bo usługa nie kończy
pracy błędem, gdy `inotifywait` zawiedzie (`wlb-sluza-out-mover:247`). **[Wniosek]**: na produkcji licz
się z opóźnieniem do ~30 s ponad podane wyżej progi, a samo „przejęcie” może być kopiowaniem, nie
atomowym `rename` (kod wprost zakłada możliwość częściowej kopii przy EXDEV —
`wlb-sluza-out-mover:140-143`). ADR IMG-008 wymaga osobnego testu E2E na docelowym storage, bo
NFS/Ceph zmieniają semantykę `inotify`/`flock`/`rename`/`mv` (`docs/adr/IMG-008-decyzje-operacyjne-eksportu.md:40-41`).

### Krok 4 — sprawdź potwierdzenie (to Twój pierwszy przegląd ujawnienia)

```sh
ls /sluza-potwierdzenia/
cat /sluza-potwierdzenia/*wynik.csv.potwierdzenie.*
```

Plik zawiera (`wlb-sluza-out-mover:92-100`):

```text
Wniosek eksportu został przyjęty do kolejki.

Element:            wynik.csv
Czas (UTC):         20261129T183000Z
Wniosek:            3f2c…            (request_id)
Liczba plików:      1
Łączny rozmiar:     48213 B
sha256-inventory:   <64 znaki hex>
Status:             przyjęto do kolejki — oczekuje na decyzję Kontrolera

Porównaj liczbę plików i rozmiar z tym, co zamierzałeś wysłać. …
```

**Co porównujesz:** `Liczba plików`, `Łączny rozmiar` i `sha256-inventory` z tym, co policzyłeś
dla oryginału w `~`. `Liczba plików` liczy **tylko pliki** (katalogi nie są liczone —
`wlb-sluza-out-mover:171`). Jeśli liczby lub suma się nie zgadzają, wniosek jest niekompletny (np.
kopia ucięta w trakcie kopiowania — #33): popraw i wyślij ponownie jako jeden plik/archiwum.

**Jak policzyć i porównać sumę SHA-256:**

- **Pojedynczy plik albo archiwum** (`digest_algorithm: sha256-file`): policz `sha256sum ~/wynik.csv`
  (albo `sha256sum ~/wynik.tar.gz`) i porównaj z `sha256-inventory` z potwierdzenia. Muszą być
  identyczne — to ta sama suma bajtów (`ansible/roles/storage/files/wlb-export-snapshot:270-273,298`;
  `ansible/roles/storage/files/wlb-sluza-out-mover:98,175`; test
  `tests/unit/wlb-sluza-out-mover.bats:122-140` — sprawdza sumę payloadu i logu względem źródła,
  a w samym potwierdzeniu tylko rozmiar).
- **Katalog** (`digest_algorithm: sha256-inventory-v1`): `sha256-inventory` to SHA-256 **kanonicznego
  JSON spisu v1**, a **nie** `sha256sum` plików ani `find | sha256sum`
  (`docs/runbooks/RB-eksport-kolejka.md:82-88`; `ansible/roles/storage/files/wlb-export-snapshot:153-155,270-273`).
  W obrazie **nie ma** narzędzia badacza, które liczy tę sumę (helpery `wlb-sluza-out-mover`,
  `wlb-export-snapshot`, `wlb-export` instaluje Ansible z prawami `0750` root —
  `ansible/roles/storage/tasks/main.yml:85-101`), więc samodzielne wyliczenie oczekiwanej sumy dla
  katalogu jest **[Do potwierdzenia]**. Najprościej: spakuj pliki należące do siebie w jedno archiwum
  przed kopiowaniem (`tar -czf ~/wynik.tar.gz ~/wyniki/`) — wtedy suma to zwykły `sha256sum` archiwum,
  a `Liczba plików` = 1.
- **Gdzie podać sumę:** Kontrolerowi / do zgłoszenia eksportu przekaż **dwie wartości osobno**:
  (a) sumę, którą **sam policzyłeś** dla oryginału w `~` (Krok 1) — tylko ona jest niezależnym dowodem,
  że do kolejki trafiło to, co zamierzałeś wysłać; (b) `Wniosek` (request_id) i `sha256-inventory` z
  potwierdzenia — do powiązania z wnioskiem. Samo przepisanie `sha256-inventory` z potwierdzenia niczego
  nie sprawdza: Kontroler porównałby wtedy sumę wyliczoną przez śluzę z nią samą. Dla katalogu nie
  policzysz (a) — porównanie nie wykryje ucięcia; spakuj katalog w jedno archiwum. W obrazie nie ma automatycznego
  kanału ani pola na sumę od badacza — manifest v1 ma tylko `sha256` wyliczone przez śluzę
  (`ansible/roles/storage/files/wlb-export-snapshot:34-43`; `docs/runbooks/RB-eksport-kolejka.md:35-50`),
  a kanał zgłoszenia jest poza obrazem — **[Do potwierdzenia]**. Jeśli suma z potwierdzenia nie zgadza
  się z Twoim oryginałem w `~`, zgłoś to HelpDeskowi (`ansible/roles/tljh/files/launcher/pomoc.md:5-9`)
  i zachowaj oryginał.

Trzy uwagi do etykiet:

- `Element` to nazwa **oczyszczona**: znaki spoza `a-zA-Z0-9._-` zamieniane są na `_`, a nazwa jest
  ucinana do 120 znaków (`wlb-sluza-out-mover:50-51,88-89`);
- etykieta `sha256-inventory` jest **stała**, ale wartość zależy od rodzaju wniosku: dla pojedynczego
  pliku to SHA-256 jego bajtów, dla katalogu — SHA-256 kanonicznego spisu
  (`wlb-export-snapshot:270-273,298`);
- tę samą wartość Kontroler widzi w kolejce (`payload_digest` z `wlb-export show`) i w logu
  `export_request` (`sha256=…`) — porównuje ją z sumą podaną przez Ciebie
  (`docs/sluza-kontroler.md`, podsekcja o porównaniu sumy SHA-256).

**Czego to nie znaczy:** to **nie** zgoda na eksport i **nie** informacja, że dane opuściły VM
(`wlb-sluza-out-mover:99-100`; `docs/runbooks/RB-sluza-zwrot-badaczowi.md:9-13`).

**Samo zniknięcie pliku ze `/sluza-out` też niczego nie potwierdza.** Wpis znika już przy przejęciu do
kolejki (`wlb-sluza-out-mover:139`), a dopiero potem powstaje migawka — jeśli migawka padnie, plik
też zniknął, ale wniosek **nie** został przyjęty. Przyjęcie potwierdza **wyłącznie** plik
w `/sluza-potwierdzenia` (`ansible/roles/storage/files/docs-README.md:20`;
`docs/runbooks/RB-sluza-zwrot-badaczowi.md:60-61`).

### Krok 5 — dalej nic nie robisz

Wniosek czeka w kolejce. Decyzję podejmuje **człowiek poza maszyną**, a wydanie jest dziś
**procedurą operatorską** — nie automatem w obrazie (`docs/architektura/sluza-eksportu.md:8,141`;
`docs/runbooks/RB-sluza-wydanie-tymczasowe.md:1-7`, status **DRAFT**). Zachowaj oryginał w `~` do czasu
potwierdzenia wydania (`docs-README.md:21-22`).

---

## 6. Co oznaczają komunikaty

### Potwierdzenie przyjęcia (`/sluza-potwierdzenia/*.potwierdzenie.*`)

- nazwa pliku: `<czas UTC>_<nazwa>.potwierdzenie.<losowy przyrostek>` (`wlb-sluza-out-mover:108`);
- treść `0640`, właściciel = Ty → **tylko Ty** ją odczytasz (`wlb-sluza-out-mover:105-106`;
  test `tests/acceptance-remote.sh:163-175`);
- zawiera wyłącznie **metadane** Twojego wniosku — **nigdy treści pliku**
  (test: `tests/acceptance-remote.sh:174-175`).

### Powód odrzucenia (`/sluza-odrzucone/*.powod.*`)

```text
Eksport przez śluzę wyjściową został odrzucony.

Element:    wynik.csv
Czas (UTC): 20261129T183000Z
Powód:      unsupported_type | snapshot_error
<hint: co najprawdopodobniej poszło nie tak>
```

(`wlb-sluza-out-mover:64-70`; mover wywołuje zwrotkę tylko z dwiema wartościami `Powód` — `wlb-sluza-out-mover:149,223`; funkcja ma jeszcze gałąź zapasową `*)` z ogólnym hintem, `wlb-sluza-out-mover:60-62`).

| `Powód` | Znaczenie | Typowa naprawa |
|---|---|---|
| `unsupported_type` | wpis najwyższego poziomu był dowiązaniem symbolicznym, potokiem nazwanym lub plikiem specjalnym | wyślij **zwykły plik albo katalog z kopią danych** (nie dowiązanie) (`wlb-sluza-out-mover:54-56`; `wlb-export-snapshot:241`) |
| `snapshot_error` | nie udało się przygotować kopii wniosku | najczęściej: przekroczony limit (100 GiB / 100 000 plików), **dowiązanie twarde**, albo **różni właściciele** w jednym wniosku (`wlb-sluza-out-mover:57-59`) |

**Ważne i niewygodne:** `snapshot_error` jest **jednym, wspólnym** powodem dla kilku różnych przyczyn
(`hardlink`, `limit_exceeded`, `mixed_owner`, `source_changed` — `wlb-export-snapshot:186-200,193-197,
210,221,237,243-245`). Kod migawki zna dokładny powód, ale mover przekazuje do zwrotki tylko
`snapshot_error` (`wlb-sluza-out-mover:147-149`) — **nie dowiesz się z pliku, który konkretnie element
zawinił**. Dlatego w zwrotce jest lista najbardziej prawdopodobnych przyczyn; przy wątpliwościach
zgłoś sprawę operatorowi.

### Kiedy **nie dostajesz żadnego** komunikatu

To realne luki, nie „chyba się udało”:

- błąd przeniesienia (`transfer_error`), publikacji (`publish_error`) lub `sync` (`sync_error`) —
  **tylko wpis w logu/SIEM**, bez powodu dla Ciebie (`wlb-sluza-out-mover:142,158,164`);
- jeśli `manifest.json` nie da się odczytać, potwierdzenie **nie powstaje** po cichu
  (`wlb-sluza-out-mover:168-176`);
- jeśli zapis potwierdzenia się nie powiedzie, wniosek i tak jest przyjęty, ale **potwierdzenia nie ma**
  (`wlb-sluza-out-mover:101-113`);
- przy zablokowanej kwarantannie nowe wpisy **w ogóle nie są przejmowane** — zostają w `/sluza-out`
  bez żadnej zwrotki (`wlb-sluza-out-mover:184-186`).

W takich przypadkach: sprawdź `/sluza-odrzucone`, a potem zgłoś HelpDeskowi
(`ansible/roles/tljh/files/launcher/pomoc.md:99-101`).

---

## 7. Limity

### Limit jednego wniosku (twardy sufit implementacji)

| Limit | Wartość | Gdzie |
|---|---|---|
| rozmiar wniosku | **100 GiB** | `wlb-export-snapshot:85` |
| liczba wpisów w wniosku | **100 000** | `wlb-export-snapshot:83` |
| głębokość drzewa katalogów | **64** | `wlb-export-snapshot:84` |

Przekroczenie → `limit_exceeded` → **cały wniosek odrzucony** (`wlb-export-snapshot:186-187,199-200`;
`wlb-sluza-out-mover:149`). To **sufity bezpieczeństwa implementacji, nie polityka eksportu** — tak
mówi komentarz w kodzie (`wlb-export-snapshot:82`) i decyzja IMG-008 (`docs/adr/IMG-008-decyzje-operacyjne-eksportu.md:12,27`).
Transfery większe niż 100 GiB **nie idą przez śluzę** — obsługuje je osobny proces operatorski
(`docs-README.md:36-37`; `IMG-008:27`).

### Budżet zasobów usługi śluzy (#149)

To limity **automatu**, nie Twoich danych:

| Parametr | Domyślnie |
|---|---|
| `MemoryHigh` / `MemoryMax` | 192 MiB / 256 MiB |
| `MemorySwapMax` | 0 |
| `TasksMax` | 32 |
| `IOWeight` | 50 (względna waga, **nie** limit MB/s — `docs/sluza-resources.md:35-37`) |
| `OOMPolicy` / `KillMode` | `stop` / `control-group` |

(`ansible/group_vars/all.yml:43-48`; `ansible/roles/storage/templates/60-resources.conf.j2:3-14`;
walidacja wartości: `ansible/roles/storage/tasks/main.yml:1-15`).

Konsekwencja dla Ciebie: jeśli automat padnie na OOM, usługa wstaje ponownie (`Restart=always`,
`ansible/roles/storage/tasks/main.yml:116-117`), ale wniosek może zostać w kwarantannie i **nie jest
odzyskiwany automatycznie** (`docs/sluza-resources.md:39-44`). Zgłoś to operatorowi.

### Limity sesji (nie dotyczą śluzy, ale dotyczą Twojej pracy)

- bezczynność: serwer notebooków zamyka się po **30 min** (`ansible/group_vars/all.yml:60`);
- sesja: **12 h** maksymalnie, niezależnie od aktywności (§9.5;
  `ansible/group_vars/all.yml:61`; `ansible/roles/tljh/files/launcher/pomoc.md:38-41`).
- Pliki w `~` **zostają** po zamknięciu sesji, restarcie i wymianie obrazu (`pomoc.md:22-27`).

### Czego limitów **nie ma**

- **Brak sprawdzania wolnego miejsca przed przyjęciem wniosku.** Decyzja IMG-008 wymaga „kontroli
  zapasu miejsca przed przyjęciem” (`IMG-008:27`), ale w moverze **nie ma** żadnego `df`/`statvfs`
  (sprawdzone: brak w `wlb-sluza-out-mover`). Skutek: przy braku miejsca (ENOSPC) błąd wychodzi
  dopiero w trakcie kopii, wniosek idzie do kwarantanny, a Ty nie dostajesz powodu
  (`wlb-sluza-out-mover:140-143`).

---

## 8. Co nie przejdzie (i co się wtedy dzieje)

| Wniosek zawiera | Wynik | Dowód |
|---|---|---|
| dowiązanie symboliczne (na najwyższym poziomie) | odrzucone `unsupported_type`, dowiązanie **usunięte**, cel nietknięty | `wlb-sluza-out-mover:219-224`; test `tests/acceptance-remote.sh:135-143` |
| dowiązanie symboliczne **w środku** katalogu | cały wniosek odrzucony — zwrotka `snapshot_error` (próba otwarcia dowiązania kończy się błędem, nie „typem”) | `wlb-export-snapshot:188`; test `tests/unit/test_wlb_export_snapshot.py:56-75` |
| dowiązanie **twarde** (`st_nlink != 1`) | cały wniosek odrzucony (`hardlink` → zwrotka `snapshot_error`) | `wlb-export-snapshot:195-197` |
| potok nazwany / urządzenie / socket — na najwyższym poziomie | odrzucone `unsupported_type`, wpis usunięty | `wlb-sluza-out-mover:219-224` |
| potok nazwany / urządzenie / socket — w środku katalogu | cały wniosek odrzucony (`unsupported_type`) | `wlb-export-snapshot:240-241` |
| pliki o **różnych właścicielach** w jednym wniosku | cały wniosek odrzucony (`mixed_owner`) | `wlb-export-snapshot:190-194` |
| przekroczony limit rozmiaru/liczby/głębokości | cały wniosek odrzucony (`limit_exceeded`) | `wlb-export-snapshot:186-187,199-200` |
| drzewo zmienia się w trakcie kopiowania | cały wniosek odrzucony (`source_changed`) | `wlb-export-snapshot:210,221,237,243-245` |

**Zasada:** *jeden niepasujący element odrzuca cały wniosek* — nie ma eksportu „reszty”
(`docs/runbooks/RB-eksport-kolejka.md:19`; `docs-README.md:38-41`).

**Gdzie trafia zawartość po odrzuceniu?** Nigdy z powrotem do Ciebie:

- odrzucenie typu na najwyższym poziomie — wpis jest usuwany z `/sluza-out`, a Ty dostajesz tylko powód;
- błąd migawki — źródło i ewentualna częściowa kopia zostają w `.incoming.*` (kolejka, `0700`)
  **do operatora** (`wlb-sluza-out-mover:126-130`). **Nie odzyskasz tego sam** — dlatego trzymaj
  oryginał w `~`.

---

## 9. Częste błędy i obejścia

| Objaw | Przyczyna | Co zrobić |
|---|---|---|
| „Nie mogę otworzyć `/sluza-out`, Permission denied przy `ls`” | tryb `1730`: zapis + przejście, **bez listowania** | to poprawne; używaj dokładnej nazwy: `cp ~/plik /sluza-out/`, `ls -l /sluza-out/plik` (`all.yml:29`; `tests/acceptance-remote.sh:120`; `RB-sluza-zwrot-badaczowi.md:28-29`) |
| „Plik zniknął i nie wiem, co dalej” | wpis został przejęty; brak potwierdzenia albo jest powód | `ls /sluza-potwierdzenia/` → potem `ls /sluza-odrzucone/` (`docs-README.md:42-49`) |
| „Powód: `snapshot_error`, ale nie wiem który plik” | mover nie przekazuje konkretnego kodu przyczyny | usuń podejrzane elementy: dowiązania twarde, pliki z `/data-mart` (właściciel `root`), podziel wniosek; w razie wątpliwości HelpDesk (`wlb-sluza-out-mover:57-59,147-149`) |
| „Skopiowałem plik z `/data-mart` dowiązaniem i odrzucono” | dowiązanie + mieszany właściciel | skopiuj **`cp`** (powstaje kopia Twojej własności), nie `ln` (`docs-README.md:39-41`; `pomoc.md:85-88`) |
| „Shapefile rozpadł się na 3 wnioski” | każdy wpis najwyższego poziomu to osobny wniosek | pakuj razem: `tar -czf ~/wynik.tar.gz ~/wyniki/` (`docs-README.md:28-29`) |
| „Pisałem do `/sluza-out` w pętli i mam śmieciowe wnioski” | każdy zapis to osobny wniosek | pisz w `~`, kopiuj **raz** (`docs-README.md:26-27`) |
| „Plik z kropką na początku nazwy nie został wyeksportowany” | nazwy `.*` są traktowane jak tymczasowe i **pomijane** | nie zaczynaj nazw wyników od kropki; jeśli potrzebujesz pliku ukrytego — zmień nazwę przed kopiowaniem (`wlb-sluza-out-mover:119-124`) |
| „Duży plik został przejęty w połowie kopiowania” | heurystyka settle: przestój zapisu dłuższy niż 20 s może ją oszukać | zapisuj jako `*.part` i **przemianuj** na końcu — nazwy tymczasowe są pomijane (`wlb-sluza-out-mover:19-31,119-124`; `CHANGELOG.md:55-60`) |
| „Nowe pliki nie znikają ze śluzy, eksport stoi” | zablokowany `.incoming.*` wstrzymuje **wszystkie** kolejne przyjęcia (fail-stop) | zgłoś HelpDeskowi/operatorowi; nie ponawiaj w kółko (`wlb-sluza-out-mover:184-186`; `pomoc.md:99-101`; `docs/sluza-resources.md:39-44`) |
| „Mam wynik > 100 GiB” | limit wniosku | podziel albo zgłoś operatorowi — większe transfery idą osobnym trybem (`docs-README.md:36-37`; `IMG-008:27`) |
| „Brak potwierdzenia i brak powodu” | możliwy błąd transferu/publikacji (tylko log) albo nieudany zapis potwierdzenia | sprawdź `/sluza-odrzucone`, zachowaj oryginał, zgłoś HelpDeskowi (`wlb-sluza-out-mover:142,158,164,168-176`) |

---

## 10. Diagram — jak wygląda eksport z Twojej perspektywy

```mermaid
sequenceDiagram
    actor B as Badacz (jupyter-login)
    participant H as ~ (katalog domowy)
    participant SO as /sluza-out (1730)
    participant M as Usługa śluzy (root)
    participant SN as Migawka + SHA-256
    participant Q as Kolejka (root 0700, niewidoczna)
    participant FB as /sluza-potwierdzenia, /sluza-odrzucone
    participant K as Kontroler / operator (poza VM)

    B->>H: pisze wynik, pakuje powiązane pliki (tar)
    B->>SO: cp ~/wynik /sluza-out/  (jedno polecenie)
    Note over SO,M: nazwy tymczasowe pomijane,<br/>plik: 20 s + próbka 1 s,<br/>katalog: 120 s bez zmian
    M->>SO: przejmuje wpis (znika z /sluza-out)
    M->>SN: kopia na nowych i-węzłach + SHA-256 + manifest (pending_review)
    alt wniosek poprawny
        SN-->>M: gotowa paczka
        M->>Q: publikuje paczkę (rename + sync)
        M->>FB: potwierdzenie: liczba plików, rozmiar, sha256, status
        FB-->>B: porównaj liczby — to przyjęcie, NIE zgoda
    else wniosek niepoprawny (typ, hardlink, właściciele, limit, zmiana w trakcie)
        SN-->>M: błąd
        M->>Q: zostawia w kwarantannie .incoming (dla operatora)
        M->>FB: powód (unsupported_type / snapshot_error + hint)
        FB-->>B: popraw i wyślij ponownie
    end
    Note over Q,K: decyzja i wydanie poza VM — proces operatorski (#20),<br/>w obrazie NIE ma automatu zgody ani publikacji
    K-->>B: wynik wydany poza Laboratorium (poza ścieżką software'ową w obrazie)
```

---

## 11. Czego śluza **nie** gwarantuje

Lista jest długa, bo to uczciwy obraz stanu — nie lista życzeń:

1. **Nie ma automatu zgody na eksport.** Manifest ma **wyłącznie** stan `pending_review`; walidacja
   odrzuca każdy inny (`wlb-export-snapshot:37,102-103,294`). Stany `approved`/`rejected`/`published`
   są dopiero **planem** (`schema_version: 2` — `docs/adr/IMG-008-decyzje-operacyjne-eksportu.md:35`).
2. **Potwierdzenie ≠ zgoda.** To metadane przyjęcia do kolejki (`wlb-sluza-out-mover:99-100`).
3. **Nie dostajesz statusu decyzji ani powiadomienia o wydaniu.** W obrazie nie ma kanału zwrotnego po
   decyzji (`docs/runbooks/RB-sluza-zwrot-badaczowi.md:9-13`). Wydanie to procedura **DRAFT**
   (`docs/runbooks/RB-sluza-wydanie-tymczasowe.md:1-7`), więc nie jest zatwierdzoną instrukcją.
4. **Nie ma kanału wniesienia danych.** `/sluza-in` i `/data-mart` są tylko do odczytu; import jest
   planowany (`docs/architektura/README.md:13`). Jak dane tam trafiają — **[Niezweryfikowane]**.
5. **Śluza nie ocenia treści.** Nie robi anonimizacji, nie skanuje malware, nie sprawdza, czy eksport
   jest zgodny z Regulaminem — kopiuje i liczy sumy (`wlb-export-snapshot:276-309`). Ocena należy do
   człowieka (Kontrolera).
6. **Kompletność wniosku jest heurystyką, nie dowodem.** Próg 20 s + próbka 1 s może zawieść przy
   dłuższym przestoju zapisu (I/O throttling) — mówi to wprost komentarz w kodzie
   (`wlb-sluza-out-mover:19-27`) i CHANGELOG (`CHANGELOG.md:55-60`). Twarda gwarancja wymagałaby
   sygnału od nadawcy (temp+rename albo manifest) — świadomie poza zakresem. Twoja kontrola to
   porównanie `Liczba plików`, `Łączny rozmiar` i `sha256-inventory` z oryginałem w `~` (dla pliku
   lub archiwum `sha256sum`; Krok 4) — to wykrywa ucięcie kopii.
7. **Fail-stop: jeden utknięty wniosek wstrzymuje wszystkie kolejne.** Każdy `.incoming.*` blokuje
   sweep (`wlb-sluza-out-mover:184-186`). Zaakceptowane tylko przy **1 badaczu na VM**
   (`RESEARCHERS_PER_VM` domyślnie 1 — `ansible/roles/lab_config/files/wlb-firstboot:229`;
   `IMG-008:29-32`). Kwarantanna per-wniosek to **plan** (`IMG-008:57-58`).
8. **Brak automatycznych ponowień.** Po EXDEV/ENOSPC częściowa kopia **nie** jest usuwana ani
   ponawiana (`wlb-sluza-out-mover:140-143,182-183`).
9. **Brak gwarancji dostarczenia.** Po kolejce wszystko zależy od procesu operatora; w kodzie nie ma
   SLA ani mechanizmu publikacji.
10. **To nie WORM, nie podpis cyfrowy, nie szyfrowanie** (`docs/runbooks/RB-eksport-kolejka.md:21-24`;
    `IMG-008:46-47`). `verify` sprawdza spójność spisu/sum, **nie** autentyczność metadanych ani zgodę.
11. **Powód odrzucenia jest zbiorczy.** `snapshot_error` nie mówi, który element zawinił
    (`wlb-sluza-out-mover:147-149`).
12. **Ciche porażki.** Błędy transferu/publikacji/sync i nieudany zapis potwierdzenia nie dają Ci
    żadnego sygnału (`wlb-sluza-out-mover:142,158,164,168-176`).
13. **Log do SIEM ≠ potwierdzony odbiór w SIEM.** Kod wysyła zdarzenie do `logger`
    (`wlb-sluza-out-mover:41,167`), ale nie ma potwierdzenia dostarczenia do SIEM.
14. **Brak sprawdzania wolnego miejsca przed przyjęciem** — wymóg IMG-008 (`IMG-008:27`) nie jest
    zaimplementowany w moverze (brak `df`/`statvfs`).
15. **Dokumentacja lokalna bywa niekompletna.** `/docs/README.md` odsyła do `/docs/pakiety.md` (`ansible/roles/storage/files/docs-README.md:68`), ale takiego pliku **nie ma**
    w repo — **[Niezweryfikowane]**, czy istnieje na produkcji.
16. **Nie mogę zweryfikować**, czy na produkcji prawa katalogów są egzekwowane identycznie jak
    w obrazie: na udziale CephFS/NFS egzekwuje je serwer (`cloud-init/lab-user-data.example.yaml:33-47`).
    Testy akceptacyjne potwierdzają tryby na lokalnym systemie plików VM. **[Wniosek]**

---

## 12. Gdzie zgłosić problem

- **HelpDesk IT GUMed:** `helpdesk@gumed.edu.pl`, dni robocze 8:00–16:00
  (`ansible/roles/tljh/files/launcher/pomoc.md:5-9`).
- **Co podać:** Laboratorium i login, co robiłeś i co się stało (treść komunikatu), data i godzina,
  wersja obrazu z `/etc/wlb/image-release` (`pomoc.md:11-18`).
- **Gdy eksport „przestał działać”** (nowe pliki nie znikają ze śluzy): zgłoś — wniosek mógł utknąć
  w kwarantannie operatora i wstrzymać kolejkę (`pomoc.md:99-101`).

---

## 13. Mapa źródeł (dla utrzymujących dokument)

| Twierdzenie | Źródło |
|---|---|
| prawa i rola katalogów `/sluza-*`, `/data-mart`, `/docs`, `/projekt`, kolejka | `ansible/group_vars/all.yml:24-41`; `ansible/roles/storage/tasks/main.yml:49-77` |
| potwierdzenie trybów na żywej VM | `tests/acceptance-remote.sh:103-151` |
| potwierdzenie: treść i „nie zgoda” | `ansible/roles/storage/files/wlb-sluza-out-mover:85-114` |
| suma SHA-256: log `export_request`, potwierdzenie, `wlb-export show` | `ansible/roles/storage/files/wlb-sluza-out-mover:147,167,175`; `ansible/roles/storage/files/wlb-export:142-158` |
| powód odrzucenia: treść i hinty | `ansible/roles/storage/files/wlb-sluza-out-mover:47-77` |
| settle (20 s / 1 s / 120 s) i pomijanie nazw tymczasowych | `ansible/roles/storage/files/wlb-sluza-out-mover:18,28,31,119-124,201-218` |
| przejęcie, kolejka, publikacja, log `export_request` | `ansible/roles/storage/files/wlb-sluza-out-mover:131-178` |
| fail-stop na `.incoming.*` | `ansible/roles/storage/files/wlb-sluza-out-mover:184-186` |
| limity wniosku 100 GiB / 100 000 / 64 (sufity, nie polityka) | `ansible/roles/storage/files/wlb-export-snapshot:82-85,186-200` |
| odrzucenia: hardlink, symlink/typ, mieszany właściciel, zmiana źródła | `ansible/roles/storage/files/wlb-export-snapshot:186-245` |
| manifest `pending_review` tylko; v2 = plan | `wlb-export-snapshot:37,102-103,294`; `docs/adr/IMG-008-decyzje-operacyjne-eksportu.md:35` |
| budżet usługi (#149) i OOMPolicy | `ansible/group_vars/all.yml:43-48`; `ansible/roles/storage/templates/60-resources.conf.j2:3-14`; `docs/sluza-resources.md:39-44` |
| brak kanału ingress (tylko RO katalogi, import planowany) | `cloud-init/lab-user-data.example.yaml:33-47`; `docs/architektura/README.md:13`; `docs/architektura/sluza-eksportu.md:150-151` |
| dane testowe tylko w trybie lokalnego testu | `ansible/roles/lab_config/files/wlb-firstboot:945-949` |
| audyt śluzy (auditd) i zdarzenia/metryki SIEM | `ansible/roles/audit/templates/50-wlb.rules.j2:6-11`; `observability/contract.yml:44-95,319-321` |
| limity sesji 30 min / 12 h | `ansible/group_vars/all.yml:60-61`; `ansible/roles/tljh/files/launcher/pomoc.md:38-41` |
| stan procesu wydania (DRAFT, #20) | `docs/runbooks/RB-sluza-wydanie-tymczasowe.md:1-7`; `docs/runbooks/RB-sluza-zwrot-badaczowi.md:9-13` |
| wzorzec „safe outputs” (kontekst zewnętrzny) | HDR UK SAFE Outputs, OpenSAFELY airlock, Genomics England — **[Kontekst zewnętrzny]**, nie dowód w repo |

**Jak sprawdzić samemu** (na VM, jako Ty):

```sh
stat -c '%a %U %G %n' /sluza-out /sluza-in /data-mart /sluza-odrzucone /sluza-potwierdzenia
ls -l /sluza-out/<dokładna-nazwa>          # tylko dokładna nazwa, nie ls katalogu
cat /sluza-potwierdzenia/*<nazwa>.potwierdzenie.*
cat /sluza-odrzucone/*<nazwa>.powod.*
```

> **Czego nie sprawdzisz sam:** kolejki (`0700` root) i logów usługi. Czy `journalctl -t wlb-sluza-out`
> jest dostępny dla konta badacza — **[Niezweryfikowane]** (nie znalazłem reguły dodającej badaczy do
> grup `systemd-journal`/`adm`); jeśli odmówi dostępu, to oczekiwane zachowanie, a ślad i tak jest w SIEM.
