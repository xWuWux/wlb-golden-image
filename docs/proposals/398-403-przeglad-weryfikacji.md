# Przegląd #398–#402 i kontynuacja PR #403

[Wniosek] Ocena zawiera wnioski i propozycje, nie certyfikat bezpieczeństwa. Fakty niżej
wynikają z odczytu kodu, zgłoszeń, logów CI i opisanych testów. Nie mogę zweryfikować
zachowania docelowego CephFS, odzyskania działającej VM ani zapasu zasobów produkcji
na podstawie dostępnych przebiegów.

Pierwotny przegląd: 2026-12-01; aktualizacja po recenzji #404: 2026-12-02. Repozytorium: `xWuWux/wlb-golden-image`.
Pierwotnie oceniany HEAD #403: `2593b2d06f47fed5eb87a1bf76976287624a9e9b`.
W trakcie przeglądu autor opublikował `31396a7ecc6c3f50b099ce498c9cb44dc2b64421`;
następnie scalił dokumentacyjny PR #395 z main (HEAD #403: `8871c716bb84040a4f02f6bea4078ffc1fcd2003`).
Kontynuacja opiera się na `8871c71`; oceniany kod nie zmienił się przy tym scaleniu. Oceniana baza main:
`dfa983ffbe88ee9f3bb02461428f8621f8d578cd`. Odwołania do plików oznaczają te rewizje,
a nie dowolny przyszły stan repozytorium.

## Zakres i rzeczywiste pokrycie

Przekazano pięć zgłoszeń, nie cztery. PR #403 dotyczy części #400. Nie implementuje
#398, #399, #401 ani #402. Nie uruchamia jeszcze resetu działającej VM w integracji.

| Zgłoszenie | Pokrycie przez #403 | Brakujący dowód |
|---|---|---|
| [#398](https://github.com/xWuWux/wlb-golden-image/issues/398): bramki kanałów | Brak zmian | Required FAIL blokuje ready; brak oczekiwanego narzędzia nie przechodzi jako SKIP; macierz flavorów |
| [#399](https://github.com/xWuWux/wlb-golden-image/issues/399): CVE | Brak zmian | Decyzja dla konkretnego obrazu, kompletne dane, walidowane wyjątki i wymuszenie na chronionej ścieżce |
| [#400](https://github.com/xWuWux/wlb-golden-image/issues/400): awarie firstboot | Pięć znaczników, klient QMP, testy atrap i wybranych stanów częściowych | Reset VM, odzysk realnej bazy/kont, ciągła obserwacja zapory, integracja runnera |
| [#401](https://github.com/xWuWux/wlb-golden-image/issues/401): wrogie obiekty FS | Brak zmian | Budżety miejsca/inodów/czasu, uczciwa obsługa kolejki, semantyka sparse na wspieranych FS |
| [#402](https://github.com/xWuWux/wlb-golden-image/issues/402): egress | Brak zmian | Reguły i testy runtime metadata/metryk/DNS, pozytywne testy usług |

[Wniosek] Nie ma podstaw do procentowego „pokrycia programu” na podstawie liczby
testów. Asercja emisji znacznika, asercja resetu i asercja odzysku aplikacji dowodzą
różnych rzeczy. Przyjęte decyzje pozostają: CVE na PR raportowe, na main/merge_group
blokujące; stub DNS dozwolony; trzy strict XFAIL kompletności śluzy pozostają.

## PR #403 i #400: problemy oraz konkretne zamienniki

| Priorytet, miejsce i fragment | Problem / dowód | Proponowany zapis lub zmiana |
|---|---|---|
| P1, `qmp_fault.py:inject`, „re-emisja faz po reboocie” | Stary kod rozpoznaje tylko nazwę fazy. Bufor zawierający `accounts_created` i `hub_db_ready` z tego samego bootu wywołuje dwa resety. Ignorowanie powtórzonego `accounts_created` nie potwierdza nowego bootu. Regresja odtworzona. | „Każda iniekcja ma znany `boot_id`; następna faza musi pochodzić z bootu, w którym nie wykonano jeszcze resetu”. Zaimplementowane w kontynuacji. |
| P1, `QmpClient.execute`, sukces po `return` | Pierwotny klient ignoruje wszystkie eventy i nie koreluje odpowiedzi identyfikatorem. Test atrapy potwierdza wysłanie polecenia, nie zdarzenie resetu. | Wymagać odpowiedzi z ID polecenia oraz `RESET` z `guest=false`, `reason=host-qmp-system-reset`, w dowolnej kolejności. Wyłączne gniazdo QMP jest warunkiem testu, bo event nie zawiera ID polecenia. Zaimplementowane. |
| P1, `run`/`follow_lines`, odczyt od offsetu 0 | Niepusty log poprzedniego eksperymentu może wyzwolić reset nowej VM. Zmiana pliku lub obcięcie nie mają jawnej semantyki. | Harness tworzy nieistniejący log przez O_EXCL i zachowuje deskryptor; czytnik sprawdza jego device/inode od pierwszego odczytu. Każda istniejąca ścieżka jest błędem. [Testy](../../tests/unit/test_qmp_fault.py): `test_serial_swap_before_first_read_is_rejected`, `test_run_does_not_adopt_existing_serial_path`. Zmienione po recenzji #404. |
| P1, `QmpClient.connect`, `follow_lines` | Timeout klienta był niezależny od czasu całego eksperymentu; ciągły strumień eventów może przedłużać pracę. Nieograniczone `read()` i bufor niedomkniętej linii powiększają pamięć. | Jeden skończony dodatni budżet czasu, sprawdzany również dla buforowanych eventów; odczyty i rekordy ograniczone do 64 KiB. Brak dowodu = kod 1, błędna konfiguracja = 2. Zaimplementowane. |
| P2, `inject`, kontrola pustej listy wewnątrz `for` | Po ostatnim resecie pętla prosi iterator o jeszcze jedną linię, zanim zauważy pustą listę. Może czekać do timeoutu mimo zakończenia iniekcji. | Zwrócić wynik od razu po ostatnim potwierdzonym resecie. Regresja i poprawka w kontynuacji. |
| P1, #400 „deterministycznie na znaczniku”, #403 „deterministycznie na danej fazie” | Obserwacja logu jest asynchroniczna: gość wykonuje dalsze instrukcje między emisją, odczytem i obsługą QMP. Znacznik nie jest barierą wykonania. | „Reset wyzwalany po zaobserwowaniu fazy. Dowód zawiera fazę, boot ID i potwierdzenie QMP; nie dowodzi dokładnego miejsca przerwania”. Do ścisłych granic osobny kontrolowany mechanizm synchronizacji w środowisku testowym; nie dodawać blokującej bariery do produkcji bez projektu. |
| P1, #400 kryteria zapory / `firstboot.done` | Reset VM nie jest utratą zasilania hosta/storage. `mv` znacznika daje inną własność niż trwałość po utracie zasilania. Konfiguracja zapory fazy 2 jest zapisywana przed `done`; same końcowe asercje nie obserwują całego restartu. | Osobno nazwać model awarii: proces, reset VM, host/storage. W E2E obserwować dostępność portu od początku ponownego bootu oraz sprawdzać reguły runtime. [Wniosek] Okno przed ponownym zamknięciem zapory wymaga sprawdzenia; nie jest tu potwierdzoną eksploatacją. |
| P1, #403 „Odzysk gorącego dziennika jest już pokryty tam, gdzie należy” | `wlb-hub-db-restore.bats` przenosi stary journal i odtwarza backup. Nie testuje normalnego otwarcia bazy przez firstboot po resecie. Atrapa `wlb-hub-user` nie weryfikuje SQLite. | „Restore backupu ma osobny test. Recovery realnej bazy po przerwanym firstboot pozostaje w etapie 2”. Poprawiono komentarz testów; potrzebny nadal scenariusz E2E. |
| P2, #403 „brak dublowania kont uNN” | Test usunięcia `done` sprawdza niezmienność hasła i ponowną emisję znacznika; nie liczy rekordów realnej bazy. | „Test zachowania hasła przy ponowieniu z atrapą”. W E2E sprawdzić zbiór i liczność kont OS/Hub, identyfikatory, prawa workspace i brak kont osieroconych. `integrity_check=ok` nie zastępuje tych asercji. |
| P2, #400 „brak testów brudnych stanów częściowych” | W `wlb-firstboot.bats` były już m.in. przerwania między utworzeniem konta a zapisem hasła i testy ponowienia. | „Brakuje resetu VM i następujących niepokrytych stanów: …”. Zestawienie ma wskazywać brakującą asercję, nie deklarować pusty obszar. |
| P2, #403 „nigdy nie traci śladu” | `>>` nie obcina poprzednich wpisów zwykłego pliku, ale błąd zapisu jest celowo tłumiony. Brak miejsca, restart i niedostępna konsola pozostają możliwe. | „Dopisuje do zwykłego pliku; błędy konsoli nie przerywają firstboot. Brak znacznika unieważnia eksperyment”. |
| P2, #400 „Brak flakiness: 5 kolejnych przebiegów zielonych”, koszt „+5–8 min” | Pięć sukcesów nie dowodzi braku niestabilności. Brak pomiaru kosztu scenariusza jeszcze niepodłączonego do CI. | „Pięć przebiegów to minimalny smoke test; raportować liczbę prób, awarie, powody retry i rozkład czasu na wskazanym runnerze. Budżet ustalić po pomiarze”. |
| P2, #403 „awaria mirrora apt … wszystkich otwartych PR-ów” | Dla SHA `2593b2d` run `46629929408` kończył się na ShellCheck SC2030/SC2031. To nie awaria apt. Nowszy `31396a7` zmienia setup Bats i przechodzi lint w run `46632120409`. | „CI oceniać dla wskazanego SHA, joba i logu”. Historyczną usterkę lint uznać za usuniętą w bazie; nie przypisywać tej poprawki kontynuacji. |

## #398: bramkowanie musi obejmować brak dowodu

| Fragment | Dlaczego to problem | Konkretny zamiennik |
|---|---|---|
| „zostawić SKIP przy braku narzędzi” | W `44-copy-lockdown.sh` są ścieżki SKIP przed właściwą bramką; samo ustawienie flagi ich nie zmienia. Zniknięcie oczekiwanego narzędzia na obrazie z pulpitem może wyglądać tak samo jak poprawny brak pulpitu na general. | „Capabilities wynikają z katalogu flavoru. Brak funkcji z założenia → NOT_APPLICABLE z powodem; brak oczekiwanej zależności albo awaria wykonania → ERROR blokujący required”. Testy obu przypadków. |
| „triage na jednym flavorze (general)” | General bez X11 nie wykonuje testu blokady schowka. Nie stanowi baseline dla flavorów z pulpitem. Lista required w helperze kanałów i katalog `tests/channels.yaml` mogą się rozjechać. | Baseline general + co najmniej jeden flavor desktop przed włączeniem; pełna macierz zgodnie z kontraktem. Jedno źródło required/known_open i test zgodności jego konsumentów. |
| Domyślna flaga przez `vars.… || '1'` | Repo variable ustawiona na `'0'` nadal może wyłączyć gate. „Domyślnie” i „obowiązkowo na chronionej ścieżce” to różne wymagania. | „Na chronionej ścieżce wyłączenie wymaga jawnego, audytowanego wyjątku; raport zawiera efektywny tryb, pochodzenie konfiguracji i zastosowanie do każdego required kanału”. Nie zmieniać polityki known_open na blokującą ukradkiem. |

## #399: wynik skanera, VEX i wyjątek ryzyka to odrębne dane

| Fragment | Dlaczego to problem | Konkretny zamiennik |
|---|---|---|
| „waiver”, „OpenVEX”, „zamroź baseline w OpenVEX” | OpenVEX opisuje wpływ podatności na produkt. Akceptacja realnej podatności przez właściciela nie czyni produktu `not_affected`. Sam baseline nie jest uzasadnieniem wyjątku. | Zachować poprawne statusy VEX. Osobny walidowany rejestr akceptacji: podatność, digest obrazu/zakres produktu, właściciel, zatwierdzenie, powód, daty UTC, wygaśnięcie ≤30 dni. Nie wkładać dowolnych pól do dokumentu bez sprawdzenia zgodności ze schematem. |
| „HIGH+exploit”, KEV starszy niż 14 dni tylko warning | Nie ma pełnej definicji źródła `has_exploit` ani obsługi brakującej severity/aliasów CVE–GHSA. Nieobecność w KEV nie dowodzi braku exploita. | Raportować `yes/no_evidence/unknown`, źródło, datę i hash feedu. Zdefiniować mapowanie aliasów i precedence severity. Zachować uzgodniony warning dla starego KEV, ale ujawnić ograniczenie wyniku; brak danych nie jest „brak podatności”. |
| „kernel_stale z OVAL” | `ci/oval_summary.py` używa wersji metapakietu `linux-image-virtual` i maksymalnego ABI z regexu. Brak dopasowań daje `-1`, a następnie komunikat „Jądro aktualne”. Nie wystarcza do bramkowania pełnych wersji pakietu ani uruchomionego kernela. | Najpierw kontrakt `current/stale/unknown`, poprawny status instalacji i wersje zgodne z pakietami/serią obrazu; w runtime osobno kernel uruchomiony. Testy: brak metapakietu, puste/uszkodzone OVAL, brak serii, poprawka tej samej ABI. Dopiero potem decyzja gate. |
| „main/merge_group=blokada” + warunkowy etap integracji | Obecność kodu gate nie wystarcza, jeśli workflow nie uruchamia skanu dla danej zmiany. Zmiany polityki wyjątków też muszą uruchamiać walidację. Obecny obrazowy SCA general nie dowodzi stanu dodatkowych pakietów wszystkich flavorów. | Decyzja wymagana dla konkretnego wydawanego digestu i flavoru; ewentualne ponowne użycie raportu wymaga zgodności digestu oraz limitu wieku. Brak raportu na enforce = błąd. Mode override nie może potajemnie osłabiać chronionej ścieżki. |

Nie proponuję zmiany uzgodnionego PR=report. Walidacja błędnego/przeterminowanego
wyjątku ma nadal blokować także PR, zgodnie ze zgłoszeniem.

## #401: limity zasobów i sparse

| Fragment | Dlaczego to problem | Konkretny zamiennik |
|---|---|---|
| „SEEK_HOLE … fallback … traktuj jak brak dziur” | System plików może legalnie zawsze zwracać EOF. Brak obsługi nie jest dowodem braku dziur. `lseek` przesuwa też offset FD: nieuwzględnienie tego przed kopiowaniem może dać pustą/uciętą kopię. | „Odrzucamy wykryte dziury; niewykrycie nie zwalnia z limitu logicznego rozmiaru, bajtów i czasu”. Dla twardego zakazu sparse potrzebny jawnie wspierany i sprawdzony backend; dla unsupported wynik jawny, nie „no holes”. Przywrócić offset lub użyć odczytu niezależnego od niego. |
| „statvfs … suma st_size + margines” | Odczyt wolnego miejsca nie rezerwuje go. Konkurencyjne zapisy, rosnący plik i wyczerpanie inodów pozostają. Nie podano wielkości marginesu ani sposobu ustalenia. | Precheck + limit bajtów podczas kopii + globalny budżet kolejki/inodów + obsługa ENOSPC i odtwarzanie stanu. Margines policzyć z maksymalnego dopuszczonego transferu, współbieżności i zasobów operacyjnych; nie wpisywać arbitralnej wartości bez pomiarów. |
| „limit per sweep … logować odrzucenie nadmiaru” | Limit pracy nie jest powodem odrzucenia danych. Pierwsze 500 wpisów powtarzanych w każdym skanie może głodzić pozostałe; rozwinięcie globu nadal obejmuje cały katalog. `sweep()` zatrzymuje się także na dowolnym `.incoming.*`. | Oddzielić odroczenie od odrzucenia. Zdefiniować postęp między skanami, limity per użytkownik i budżet enumeracji/czasu. Osobno stan kwarantanny i procedura jego rozwiązania; nie usuwać dowodów awarii dla pozornej dostępności. Test: legalny plik poza pierwszą partią zostaje obsłużony w zadanym budżecie. |
| „daemon żyje i dalej przetwarza legalny plik” | Żywy proces nie dowodzi postępu; globalna kwarantanna może celowo wstrzymać przyjęcia. Specjalny obiekt i błąd snapshotu trzeba rozróżnić. | Testować zarówno odrzucenie przed przejęciem, jak i awarię po przejęciu. Każdy ma określony stan końcowy, zwrotkę, alarm oraz warunek wznowienia; watchdog nie może produkować kolejnych częściowych kopii. |
| „100 G … albo kopia z dziurami”, „nie na tmpfs” | Pierwsze przeczy wybranej polityce odrzucania; tmpfs obsługuje SEEK_HOLE w Linuksie. Taki test bez izolacji budżetu może obciążyć runner. | Wyłącznie fixture sparse przez truncate na izolowanym FS z budżetem; mierzyć przyrost alokacji, czas i przyczynę wyniku. Nie materializować 100 GiB. Osobne testy wspierania operacji dla backendów. |

Trzy XFAIL z #392 nie są zmieniane. [Wniosek] Ochrona przed obiektami FS nie rozwiązuje
kompletności danych producenta. To osobny kontrakt #33, zgodnie z decyzją właściciela.

## #402: test musi dowodzić właściwej ścieżki pakietu

| Fragment | Dlaczego to problem | Konkretny zamiennik |
|---|---|---|
| „getent hosts localhost … działa (stub)” | NSS może użyć `/etc/hosts`; resolved syntetyzuje localhost. Sukces nie dowodzi zapytania do stubu/upstreamu. | Jako badacz: unikalny FQDN kontrolowanej strefy, znana odpowiedź, `dig @127.0.0.53`, dowód nonce po stronie kontrolowanego DNS; dodatkowo test normalnej ścieżki NSS aplikacji. Stub pozostaje dozwolony. |
| `curl http://169.254.169.254/` i kod !=0 | Curl może dziedziczyć proxy. Niezerowy kod i brak odpowiedzi metadata w QEMU nie dowodzą trafienia w nft. | `--noproxy '*'`, limit czasu, unikalny port źródłowy, właściwy UID i korelacja celu/portu/okna czasu w nft. Wymagać trafienia reguły, nie samego timeoutu. |
| Metadata drop w `researcher_egress` | W `output` akceptacja established poprzedza skok do tego łańcucha. [Wniosek] Sama nowa reguła nie wystarcza dla wcześniej nawiązanego przepływu. | Test nowego i istniejącego przepływu; jeśli zakaz ma objąć oba, reguła przed established albo kontrolowane wygaszenie właściwego stanu. Nie usuwać całego conntrack dla wygody testu. |
| „skuid >= 10000” vs `${MIN}-${MAX}` | Dwa różne zbiory UID. Nie jest określone, czy konta powyżej MAX mają podlegać tej samej polityce. | Ujednolicić kontrakt na skonfigurowany zakres badaczy; testy MIN−1, MIN, MAX, MAX+1 oraz root/usługa. Rozszerzenie poza zakres wymaga jawnej decyzji, nie cichej zmiany implementacji. |
| `log prefix … drop/reject` bez limitu logów | Wiele pakietów może generować wiele logów. Dodanie limitu do jednej wspólnej reguły wraz z werdyktem może z kolei ograniczyć także wykonywanie zakazu. | Oddzielić rate-limited log od bezwarunkowego drop/reject; sprawdzić odmowę również po wyczerpaniu limitu logowania. Pozytywny test root/health→9100 i funkcjonalny Hub pozostają wymagane. |

[Wniosek] Nazwanie DNS „ryzykiem residualnym” nie jest kontrolą techniczną. Raport ma
wskazać właściciela, konfigurację i dowód kontroli sieci Laboratorium albo jawnie
odnotować ich brak. Reguła dla jednego adresu IPv4 nie jest twierdzeniem o wszystkich
endpointach metadanych wszystkich chmur.

## Struktura zgłoszeń i opisów

[Wniosek] Każde zgłoszenie powinno mieć jeden kontrakt: zagrożenie → niezmiennik →
scenariusz awarii → oczekiwany stan → dowód → gate. Obecnie „Co zrobić”, „Weryfikacja”
i checkboxy częściowo powtarzają się i miejscami przeczą sobie (sparse, UID, DNS).
Komendy demonstracyjne muszą testować to samo co kryteria odbioru.

Konkretna struktura do zastosowania w kolejnych PR:

1. Rewizja bazowa i lista istniejących asercji — nie ocena „brak testów” bez sprawdzenia.
2. Tabela scenariuszy z wymaganym statusem PASS/FAIL/ERROR/NOT_APPLICABLE; SKIP nie oznacza PASS.
3. Decyzje polityki, ich właściciel i zakres; osobno mechanika implementacji.
4. Weryfikacja rozdzielona na lokalną, CI i docelową VM/FS; link do przebiegu i SHA.
5. Zmierzone koszty, pozostałe ograniczenia i warunki zamknięcia zgłoszenia.

W bazowej `.github/workflows/ci.yml` pełny harmonogram wtorkowy jest już obecny
(`0 3 * * 2`). Nie opierać planu na starszym opisie „harmonogram wyłączony”.

## Badania i analogiczne rozwiązania

Źródła pierwotne odczytane podczas przeglądu, nie dowód zachowania WLB:

- [QMP specification](https://www.qemu.org/docs/master/interop/qmp-spec.html) i
  [QMP reference](https://www.qemu.org/docs/master/interop/qemu-qmp-ref.html):
  odpowiedzi poleceń mają identyfikatory, zdarzenia są asynchroniczne; RESET opisuje
  przyczynę. [Wniosek] WLB powinno przechowywać oba rodzaje dowodu i nie utożsamiać ACK z recovery.
- [Mohan i in., OSDI 2018: CrashMonkey/ACE](https://www.usenix.org/system/files/osdi18-mohan.pdf):
  ograniczone sekwencje operacji, symulowane awarie zasilania i kontrola odzyskanego
  stanu. [Wniosek] Przenieść metodę małych scenariuszy i jawnego oczekiwanego stanu,
  nie statystyki skuteczności z cudzych systemów ani twierdzenie, że reset QMP zastępuje storage fault.
- [Yuan i in., OSDI 2014](https://www.usenix.org/conference/osdi14/technical-sessions/presentation/yuan):
  analiza awarii systemów rozproszonych wskazuje wartość testów obsługi błędów.
  [Wniosek] Priorytetem WLB są brak odpowiedzi, błędna odpowiedź, ENOSPC, brak zależności
  i przerwany zapis. Publikacja nie określa prawdopodobieństwa awarii tego repozytorium.
- [AWS Fault Injection Service: stop conditions](https://docs.aws.amazon.com/fis/latest/userguide/stop-conditions.html):
  próg alarmu związany ze zdefiniowanym stanem usługi może zatrzymać eksperyment.
  [Wniosek] WLB potrzebuje ograniczonego czasu eksperymentu, izolowanej VM i osobnych
  warunków odzysku; nie ma potrzeby kupowania FIS do lokalnego harnessu QMP.
- [Azure Chaos Studio Workspaces](https://learn.microsoft.com/en-us/azure/chaos-studio/chaos-studio-workspaces-overview):
  rozdzielone scenariusze, wykonania i statusy akcji. [Wniosek] Przydatny wzorzec
  rozliczania eksperymentu: wybór celu, próba iniekcji, wynik, ograniczenia i dowód.
- [Amazon Inspector: suppression rules](https://docs.aws.amazon.com/inspector/latest/user/findings-managing-supression-rules.html)
  oraz [OpenVEX spec](https://github.com/openvex/spec/blob/main/OPENVEX-SPEC.md):
  ukrycie znaleziska i opis jego wpływu są odrębne od usunięcia podatności.
  [Wniosek] Nie zmieniać realnego `affected` w `not_affected` tylko z powodu zatwierdzonego waivera.
- [Linux lseek(2)](https://man7.org/linux/man-pages/man2/lseek.2.html):
  FS nie musi ujawniać wszystkich dziur, SEEK_HOLE może zwracać EOF; tmpfs jest na
  liście wspieranych FS. [Wniosek] Detekcja nie zastępuje budżetu zasobów.
- [systemd-resolved](https://www.freedesktop.org/software/systemd/man/259/systemd-resolved.service.html):
  opisuje syntetyczne rekordy localhost i odrębne interfejsy resolvera.
  [Wniosek] Pozytywny wynik localhost nie wystarcza jako test stubu DNS.

## Zaimplementowana kontynuacja: kontrakty i typy

Zakres to wiarygodność etapu 1 #400, nie implementacja wszystkich pięciu zgłoszeń.
Nie zmieniono reguł zapory, kont, snapshotu śluzy ani polityki CVE.

| Element | Typ / argumenty / wartości i interakcja |
|---|---|
| `emit_phase_marker` | Bash, `$1`: jedna z pięciu nazw faz. Lokalne `boot_id`: string odczytany z `/proc/sys/kernel/random/boot_id`, awaryjnie `unknown`; `marker`: string. Logger i konsola dostają ten sam format. Błąd konsoli pozostaje nieblokujący. |
| Format | `WLB_FIRSTBOOT_PHASE=<phase> boot_id=<canonical UUID>`. Nie zmieniono znaczeń faz. `unknown` pozwala działać firstboot, ale jest błędem dowodu w harnessie. UUID nie jest sekretem ani uwierzytelnieniem. |
| `parse_marker(line: str) -> tuple[str, str] \| None` | Pełny rekord dopasowany przez `MARKER_RE: re.Pattern[str]`; raw, numeryczny timestamp kernela albo `wlb-firstboot:`. Znana faza i kanoniczny UUID; zwykła linia → None; rozpoznany niepoprawny znacznik → `QmpError`. Stary format bez UUID nie jest akceptowany do iniekcji. |
| `parse_crash_phases(raw: str) -> list[str]` | Lista niepusta, unikalna, tylko `VALID_PHASES: tuple[str, ...]`; błędne wartości → ValueError. `done_written` tylko na końcu. Fazy wcześniejsze mogą wystąpić w dowolnej kolejności między różnymi bootami. Pusty eksperyment jest błędem. |
| `positive_seconds(raw: str) -> float` | Dodatnia skończona liczba; odrzuca 0, ujemne, NaN, infinity, tekst nienumeryczny. |
| `QmpClient(sock: socket.socket, deadline: float)` | `deadline` to absolutny czas `time.monotonic()`. `_buf: bytes`, `_command_id: int`, `_deadline: float`. Jeden oczekujący request, tylko kontrolowane komendy capabilities/reset. |
| `connect(path: str, timeout: float=30.0) -> QmpClient` | Timeout obejmuje connect, greeting i capabilities. Błąd zamyka socket. `run` przekazuje pozostały budżet eksperymentu. |
| `_remaining() -> float`, `_read_json() -> dict` | Pozostały czas lub QmpError; odczyt obiektu JSON z ograniczeniem rekordu. Niepoprawny JSON/EOF/brak czasu to brak dowodu, nie sukces. |
| `execute(command: str, *, require_reset: bool=False) -> dict` | Integer ID rośnie w ramach połączenia. Tylko dopasowana odpowiedź; gdy require_reset=True dodatkowo poprawny host RESET. `system_reset() -> None` ustawia tę flagę. `close() -> None` zamyka zasób. |
| `MAX_RECORD_BYTES: int = 65536` | Limit pojedynczej linii serial i QMP; małe, oczekiwane rekordy kontrolne. Przekroczenie kończy eksperyment błędem, zamiast dowolnego wzrostu bufora. |
| `follow_lines(path: str, deadline: float, poll: float=0.2, *, expected: SerialIdentity \| None=None) -> Iterator[str]` | `pos: int`, `pending: bytes`, `SerialIdentity = tuple[int,int]` dla device/inode, `identity` inicjalizowane przez `expected`. W `run` expected jest obowiązkowo przekazywane, FD pozostaje otwarty. Czytnik bez expected może czekać na plik. Poll musi być dodatni i skończony. Zaufany log append-only jest warunkiem, nie własnością wymuszaną na innych procesach. |
| `inject(lines: Iterable[str], phases: list[str], reset: Callable[[],None]) -> list[str]` | `reset_boots: set[str]`, `pending: list[str]`. Callback musi rzucać przy braku dowodu. Jedna iniekcja na boot; zwrot pustej listy natychmiast po ostatniej iniekcji. Zwrócona lista niepusta oznacza niewykonane fazy. |
| `run(serial: str, qmp_socket: str, phases: list[str], timeout: float) -> int` | 0 = potwierdzono wszystkie iniekcje, 1 = brak dowodu/błąd I/O/timeout, 2 = błędna konfiguracja. Tworzy log 0600 przez O_EXCL; emituje `serial ready` po fstat. Nie sprawdza rebootu/recovery; pozostawia log jako dowód. |
| `main(argv: list[str] \| None=None) -> int` | Zachowuje CLI/env: `WLB_SERIAL_LOG`, `WLB_QMP_SOCKET`, `WLB_CRASH_PHASES`, `WLB_CRASH_TIMEOUT`. Domyślnie dwie fazy `accounts_created,hub_db_ready`, 600 s. Żadnej nowej zmiennej środowiskowej. |

Ograniczenia: wymagane pole `RESET.reason` jest dostępne w QEMU od 4.0; brak pola
oznacza błąd, nie ciche osłabienie dowodu. Harness wymaga zaufanego logu i wyłącznego
kontrolera QMP. Obcięcie i ponowny zapis ponad poprzedni offset między odczytami
nie musi zostać wykryte. Orkiestrator etapu 2 musi podać nową, nieistniejącą ścieżkę w zaufanym katalogu
i poczekać na `qmp_fault: serial ready` przed uruchomieniem zapisu gościa. Sam proces uruchomiony „w tle”
nie stanowi takiej bariery. Nie wdrożono jeszcze tego orkiestratora.

## Weryfikacja pierwotnej wersji z 2026-12-01

- Sześć nowych regresji uruchomionych na pierwotnym harnessie zakończyło się błędem:
  stare fazy jednego bootu, dodatkowy odczyt po ostatnim resecie, znacznik bez boot ID,
  odtworzenie starego logu oraz rotacja/obcięcie logu (dwa warianty).
- Nowy harness: **40 passed, 2 deselected** lokalnie. Dwa testy serwera z bind Unix
  blokuje sandbox (`EPERM`); nie zostały oznaczone SKIP w kodzie i pozostają w CI.
  Testy protokołu przez `socketpair` wykonano; obejmują obie kolejności ACK/RESET,
  brak dowodu, zły ID/przyczynę/typ odpowiedzi, ciszę, nadmiar eventów i limit rekordu.
- Firstboot: **117 passed, 2 skipped** z 119 testów przy jawnym
  `NO_PROXY=localhost,127.0.0.1`. Dwa istniejące SKIP wymagają nieobecnego lokalnie
  `oauthenticator`. Pierwszy przebieg bez tej konfiguracji miał błąd istniejącej
  asercji `no_proxy` przez dziedziczenie środowiska; nie był to błąd markerów.
- Po aktualizacji bazy o zmianę autora ponownie uruchomiono sześć testów faz i stanów
  częściowych. Kontrole zmienionych plików: Ruff check/format, ShellCheck,
  shfmt dla skryptu produkcyjnego oraz `git diff --check`.
- Nie wykonano lokalnego QEMU/KVM E2E, produkcyjnego recovery ani testów CephFS.
  Nie deklaruję pełnego przejścia CI ani zamknięcia #400 na podstawie tych wyników.

Polecenia odtwarzające testy (na hoście obsługującym Unix sockets uruchomić cały pytest):

```sh
pytest -q tests/unit/test_qmp_fault.py
NO_PROXY=localhost,127.0.0.1 bats tests/unit/wlb-firstboot.bats
ruff check tests/lib/qmp_fault.py tests/unit/test_qmp_fault.py
ruff format --check tests/lib/qmp_fault.py tests/unit/test_qmp_fault.py
shellcheck ansible/roles/lab_config/files/wlb-firstboot tests/unit/wlb-firstboot.bats
shfmt -d -i 2 -ci ansible/roles/lab_config/files/wlb-firstboot
git diff --check
```

## Aktualizacja po recenzji #404 — 2026-12-02

[Wniosek] Recenzja jest częściowo zasadna. Poniżej rozdzielono odtworzone usterki,
zmiany kontraktu i zalecenia, których nie uzasadnia aktualny kod.

Korekta: Wcześniej przedstawiłem niezweryfikowane twierdzenie. Było ono nieprawidłowe
i powinno zostać oznaczone. Chodzi o zbyt szerokie „odrzuca stary log”: wcześniejszy
test pokrywał log istniejący przed `run`, ale nie podmianę przed pierwszym odczytem.

| Cytat z recenzji / stan | Ocena i konkretna decyzja | Dowód |
|---|---|---|
| „wyścig TOCTOU” — poprawione | O_EXCL, odczyt tożsamości przed dopuszczeniem producenta, utrzymany FD do końca eksperymentu. To nie ochrona przed złośliwym autorem tego samego pliku; katalog i producent są zaufane. | [test_qmp_fault.py](../../tests/unit/test_qmp_fault.py): `test_serial_swap_before_first_read_is_rejected`, `test_run_does_not_adopt_existing_serial_path`, `test_run_creates_log_before_writer_and_reports_injection_only` |
| „Jedna faza nie dowodzi nowego bootu” — doprecyzowanie, wariant C | Zgadza się, ale dotychczasowy kontrakt potwierdzał iniekcję, nie końcowy reboot. Dwie fazy też nie dowodzą rebootu po ostatnim resecie. Wynik jawnie mówi `reboot and recovery not verified`; nie dodano trybu `require_reboot`. Wariant A ogranicza prawidłowe pojedyncze próby, B wymaga innego dowodu po `done_written` i rozszerza zakres o E2E. | `test_last_reset_does_not_consume_another_line`, `test_run_creates_log_before_writer_and_reports_injection_only` |
| „Parser akceptuje marker w środku dowolnej linii” — poprawione | Jeden parser fullmatch; usunięto nieużywaną poza testami funkcję `parse_phase`. Nieznany envelope, dwa markery, echo i dodatkowa treść to błąd dowodu. Dodano zgodność katalogu faz z emitterami produkcyjnymi. | `test_marker_rejects_embedded_or_ambiguous_evidence`, `test_marker_accepts_only_supported_envelopes`, `test_phase_catalog_matches_production_emitters` |
| „walidować indeksy … ściśle rosnące” — częściowo odrzucone | `done_written` przed następną fazą odrzucamy. Rosnąca kolejność całej listy nie wynika z algorytmu: każdy następny cel dotyczy innego bootu. Brak dowodu, że ogólna blokada jest potrzebna. | `test_done_written_cannot_precede_another_requested_phase`, `test_reverse_phase_order_can_target_separate_boots` (model algorytmu, nie dowód realnego rebootu) |
| „MAX_BUFFER_BYTES = 2 * MAX_RECORD_BYTES” — odrzucone | Czytnik nie robi recv, gdy ma pełny rekord; recv pobiera najwyżej 4096 B. Obecny limit jest kontrolowany po każdym odczycie. Dopisano test krótkich rekordów przed zbyt dużym, zamiast drugiej redundantnej stałej. | `test_many_short_qmp_records_do_not_hide_oversized_record` przechodzi również na ocenianej wersji. |
| „TIMEOUT … także przy EOF serialu” — niepotwierdzone w `run` | `follow_lines` śledzi tymczasowy EOF i kończy generator dopiero przy deadline; brak linii nie kończy eksperymentu natychmiast. Zmieniono tekst diagnostyczny na `deadline reached; unreached phases`. | Istniejące `test_follow_lines_yields_complete_lines`, `test_follow_lines_tolerates_missing_file` |
| „poll > 0” — poprawione | Walidacja odrzuca 0, liczby ujemne, NaN i infinity; brak cichego korygowania błędnej konfiguracji. | `test_follow_lines_rejects_invalid_poll` |
| „zmiana schematu … bez testu konsumenta” — dodano próbki | Reguła 100116 jest w `observability/siem/wazuh/wlb_rules.xml` i dopasowuje `wlb.app`. Nie ma w niej zakotwiczenia końca starej linii. Zachowano pojedynczy rekord z boot_id. Dodano syntetyczne próbki root oraz podszycia UID 10000 do istniejącego prawdziwego wazuh-logtest w etapie 3.5. Zewnętrznych modyfikacji SIEM nie mogę zweryfikować. | [siem-sample.log](../../tests/fixtures/siem-sample.log), [reguła](../../observability/siem/wazuh/wlb_rules.xml), [wywołanie CI](../../ci/observability.sh) |
| „dwa testy Unix … jeśli … deselectowane” — rozstrzygnięte artefaktem | JUnit dla run 46880150181 zawiera 42 przypadki QMP, w tym oba testy Unix bez failure/error/skipped. Nie dodano drugiego uruchomienia tych samych testów w workflow. | Artefakt `test-reports` ID 15603389599, `pytest.xml`: `test_qmp_client_handshake_and_reset`, `test_qmp_client_raises_on_error_response` |
| „CI czerwone”, „Draft” — opis nieaktualny | Run 46880150181 dla 7acbfd8 zakończył się success, w tym 5a, integracja general i ready. PR jest skierowany do main i nie jest draftem. Opis trzeba odnieść do bieżącego SHA; zielony przebieg sprzed poprawek nie zatwierdza nowego commita. | [run 46880150181](https://github.com/xWuWux/wlb-golden-image/actions/runs/46880150181) |
| „mapa edytowana ręcznie; brak CHANGELOG” — poprawione | Pełna regeneracja skryptem `--offline`, z zachowaniem nazw/statusów z poprzedniej mapy jako cache, nie bieżącego stanu GitHuba. Dodano CHANGELOG. Nowy globalny gate `--check` pozostaje poza tym PR: wymaga polityki daty i kompletności metadanych. | [test_mapa_testy.py](../../tests/unit/test_mapa_testy.py), `python3 ci/mapa-testy.py --offline` |
| „Dokument … osobny deliverable” — pozostawiony z jawnym statusem | Użytkownik zamówił analizę i kod; dokument pozostaje. Ta tabela oddziela wdrożone zmiany od odrzuconych sugestii i E2E. Osobny PR zmniejszyłby diff kodu, ale rozdzieliłby dostarczony kontekst. To wybór redakcyjny, nie luka wykonania. | Niniejsza sekcja i nazwy testów w tabeli |

Dodatkowy interfejs generatora: `cached_issues(path: str = DOC) ->
tuple[dict[int, str], dict[int, str]]` odczytuje wyłącznie display metadata poprzedniej
mapy; brak pliku daje dwa puste słowniki. `main(argv: list[str] | None = None) -> None`
obsługuje `--offline` (`bool`, domyślnie false). Offline nie pyta GitHuba, nie pomija
nowych numerów z testów i nie ogłasza aktualności zachowanych statusów. Brak dostępu
przez gh automatycznie używa tego samego cache. Nie dodano zmiennych środowiskowych.

### Wyniki i odtwarzanie

- Nowe scenariusze na `7acbfd8`: 14 failed / 1 passed w wybranym zestawie 15 przypadków;
  trailing text już był odrzucany. Po zmianie wszystkie 15 przechodzi.
- Cały moduł QMP: 59 przypadków; lokalnie 57 passed, dwa testy socket nadal EPERM.
- QMP + generator mapy + kontrakty obserwowalności/Wazuh: **99 passed, 2 deselected**.
  Statyczny kontrakt, Ruff i formatowanie przeszły. Nowe próbki prawdziwego Wazuh wymagają CI.
- Ponownie odtworzono sześć pierwotnych regresji na `8871c71`: wszystkie sześć failed.
  Lista: `test_buffered_phases_from_previous_boot_do_not_trigger_reset`,
  `test_last_reset_does_not_consume_another_line`,
  `test_marker_without_boot_identity_is_not_reset_evidence`,
  `test_old_serial_log_is_not_replayed`,
  `test_changed_serial_log_is_not_replayed[False]` oraz `[True]`.
- Nie wykonano lokalnego QEMU/KVM E2E. Test producenta piszącego po gotowości używa
  kontrolowanej atrapy QMP; nie jest testem bootu VM. Nie zamyka etapu 2 #400.

Porównanie testów z historycznym harnessiem bez zmiany kodu roboczego:

```sh
python3 - <<'PYTEST'
import subprocess, sys, types
import pytest
source = subprocess.check_output(["git", "show", "8871c71:tests/lib/qmp_fault.py"])
module = types.ModuleType("qmp_fault")
sys.modules["qmp_fault"] = module
exec(compile(source, "8871c71:tests/lib/qmp_fault.py", "exec"), module.__dict__)
raise SystemExit(pytest.main(["-q", "tests/unit/test_qmp_fault.py", "-k",
    "test_buffered_phases_from_previous_boot_do_not_trigger_reset or "
    "test_last_reset_does_not_consume_another_line or "
    "test_marker_without_boot_identity_is_not_reset_evidence or "
    "test_old_serial_log_is_not_replayed or test_changed_serial_log_is_not_replayed"]))
PYTEST
# Oczekiwane: 6 failed na baseline; te same selektory bez podmiany modułu: 6 passed.
```

[Wniosek] Źródła ponownie sprawdzone przy tej recenzji: QMP spec/reference rozdzielają
odpowiedź, RESET i stan gościa; `open(2)` dokumentuje O_EXCL i trwałość tożsamości
otwartego FD; CrashMonkey/ACE bada odzysk stanu po awarii; AWS FIS definiuje warunki
zatrzymania przez metryki usługi. Z tych wzorców wynika potrzeba osobnych dowodów
iniekcji, bootu i poprawnego stanu aplikacji, nie potrzeba dodania wszystkich
proponowanych przełączników do jednego harnessu.
Źródła: [open(2)](https://man7.org/linux/man-pages/man2/open.2.html), pozostałe linki
w sekcji badań powyżej. Nie są to wyniki eksperymentów na WLB.

## Priorytety odbioru

1. **Rzetelny dowód eksperymentu:** zatwierdzić poprawki klienta i testów QMP dopiero
   po CI; nie przedstawiać znacznika/ACK jako dokładnej granicy crashu ani recovery.
2. **Realne E2E #400:** świeża VM i log, orkiestracja resetów, baza/konta oraz zapora
   obserwowana przez restart. Osobny zakres dla awarii storage; bez tego #400 pozostaje otwarte.
3. **Zamknięcie fałszywie zielonych bramek #398/#399:** required bez dowodu blokuje;
   VEX oddzielony od waiverów, wynik związany z obrazem i kompletnością danych.
4. **Budżety i postęp #401:** logiczny rozmiar, bajty, inody, czas i kwarantanna;
   SEEK_HOLE/statvfs są pomocnicze. Zachować trzy strict XFAIL kompletności.
5. **Dowody sieciowe #402:** właściwy UID i ścieżka bez proxy, nonce DNS, korelacja nft,
   kolejność reguł oraz testy pozytywne usług i ograniczenia logowania.
