# Śluza WLB: pokrycie #20/#33, krytyka porównania TRE i kontrprzykłady

[Wniosek — raport zawiera ocenę i propozycje, a nie potwierdzenie bezpieczeństwa wdrożenia.]

Przegląd z 2026-11-30. Baza kodu: `019ccc1e68bde73313997cd9a2cbf237d68437a8`.
Uzupełnienie po recenzji: 2026-12-01, gałąź po aktualizacji z main: `64957a3`.
Zakres wybrany przez użytkownika: **C — analiza i testy istniejącego mechanizmu**.
Ten PR nie zmienia kodu produkcyjnego ani uprawnień, nie dodaje Submit i nie zamyka #20/#33.
Nie wykonano eksportu rzeczywistych danych. Testy używają danych syntetycznych.

## Co dostarcza ten PR

| W zakresie #392 | Poza zakresem #392 |
|---|---|
| Raport z oceną kodu i wskazaniem źródeł cytatów | Wybór i wdrożenie protokołu Submit w [#33](https://github.com/xWuWux/wlb-golden-image/issues/33) |
| Pięć testów: trzy strict XFAIL i dwie kontrole dodatnie | Usunięcie dokumentowanych luk i odbiór na VM/storage |
| Wpis #33 w mapie testów; archiwum fragmentów porównania użytkownika | Decyzje, autoryzacja i wydanie w [#20](https://github.com/xWuWux/wlb-golden-image/issues/20), projekt [#393](https://github.com/xWuWux/wlb-golden-image/issues/393) |

Kryteria odbioru tego PR-a: cytaty mają wskazane źródło, trzy kontrprzykłady ujawniają
opisane przedwczesne przyjęcie, pozostałe błędy nie są maskowane przez XFAIL, dwie kontrole
przechodzą, a diff względem main nie zmienia produkcji. Kryteria przyszłego procesu
w końcowej części raportu nie są kryteriami ukończenia #392.

## Materiał i granice przeglądu

Sprawdzono zgłoszenia i komentarze, mover, snapshot/resolver, operatorskie CLI, konfigurację
storage, testy, instrukcje, plan wydania i granice modelu Lean. Nie jest to audyt wszystkich
komponentów repozytorium. Wersji uruchomionej na research-01, skutecznych ACL udziałów,
zatwierdzenia procedury i kanału odbiorczego **nie mogę tego zweryfikować** na podstawie repozytorium.
Oryginalnej „Analizy wymagań platformy” z BP-VL-3.3 nie udostępniono; dostępne są cytaty
w komentarzach. Załączony Regulamin odczytano bez rozstrzygania jego obowiązywania prawnego.
Porównanie TRE pochodzi natomiast z wiadomości użytkownika; jego krytykowane fragmenty
zapisano w [osobnym materiale wejściowym U1–U7](33-zrodlo-porownania-tre.md).
Nie należy przypisywać tej tabeli nieudostępnionej analizie BP-VL-3.3.

## Ile już obejmują zgłoszenia?

Nie ma uczciwej podstawy do procentu ukończenia: postulaty mają różną wagę, a komentarz nie
jest wdrożeniem. Poniżej sześć priorytetów z [porównania TRE, U2](33-zrodlo-porownania-tre.md#u2--sześć-priorytetów-dla-wlb).

| Postulat | #20 / #33 — zapis potrzeby | Kod na wskazanym commicie | Pozostała praca |
|---|---|---|---|
| Jawny Submit | Wariant C w komentarzach #33; powiązany z #20 | Automatyczne przyjęcie nazw nietymczasowych; brak polecenia badacza | Protokół zgłoszenia, UX, reguły migracji starej ścieżki |
| Seal / odrębna kopia | Rozwinięte w komentarzach #20 i PR #147 | Nowe i-węzły, prywatny bundle, manifest, verify, fd-relative odczyt | Nie dowodzi to ukończenia pracy producenta ani spójnego punktu w czasie całego drzewa |
| Stabilność pliku | #33 wymienia jako opcję; PR #379 scalony | Domyślnie wiek mtime 20 s, druga próbka rozmiaru/mtime po 1 s, fuser przed próbkami | Pozostają długie pauzy i opisane niżej okna; katalog nadal ma inną heurystykę |
| Manifest | Konkretny postulat w komentarzach #20 | v1: UUID, czas UTC, UID/login, nazwa, typy/ścieżki/rozmiary/sumy, algorytm, pending_review | Cel/odbiorca, tożsamość osoby/projekt i decyzje wymagają osobnego kontraktu |
| Kontroler bez pełnego root | #20: potrzeba narzędzia; później plan E0–E7 | `wlb-export list/show/verify/stage/staged-clear` dla operatora | Uwierzytelnienie, uprawnienia projektowe, decyzje, kontrolowany podgląd i publikacja |
| SDC/ACRO | Komentarze #20 opisują kontrolę anonimizacji | Brak integracji ACRO w przejrzanej ścieżce śluzy | Polityka merytoryczna i dowody kontroli; automatyzacja może być późniejsza |

Źródła lokalne: [mover](../../ansible/roles/storage/files/wlb-sluza-out-mover),
[snapshot](../../ansible/roles/storage/files/wlb-export-snapshot),
[CLI](../../ansible/roles/storage/files/wlb-export),
[plan #20](20-plan-wydania-eksportu.md), [granice Lean](../../formal/README.md).
Źródła procesu: [#20](https://github.com/xWuWux/wlb-golden-image/issues/20),
[#33](https://github.com/xWuWux/wlb-golden-image/issues/33).

[Wniosek] Z sześciu postulatów trzy mają istotny odpowiednik techniczny: kopia, heurystyka
stabilności i manifest. Żaden z tych trzech nie realizuje pełnego procesu autoryzowanego wydania.
Opisy zgłoszeń są krótsze i starsze niż komentarze; większość wymagań procesu już zaproponowano.
Nowa lista tych samych funkcji ma mniejszą wartość niż konsolidacja kryteriów odbioru i ich wykonanie.

## Problemy tekstu i konkretne zamienniki

Poniższe poprawione sformułowania są **propozycjami**, nie podmianą wpisu użytkownika.
U1–U7 oznaczają fragmenty wiadomości użytkownika. Osobno oznaczono cytaty z komentarzy GitHub.

| Fragment / miejsce | Problem i dowód | Proponowane brzmienie / rozwiązanie |
|---|---|---|
| [U1/U2](33-zrodlo-porownania-tre.md): tabela „Heurystyka `fuser` + (dla katalogów) stabilność mtime”; manifest „Już proponowane w #20” | Nieaktualny punkt odniesienia. Mover ma próbkowanie plików; snapshot tworzy manifest v1. PR #379 jest scalony. | „Na main@019ccc1 istnieją manifest i odrębna kopia; pliki przechodzą heurystykę wieku i dwóch próbek. Nadal brakuje jawnego zgłoszenia oraz pełnej autoryzacji wydania”. |
| [U2, pkt 2](33-zrodlo-porownania-tre.md#u2--sześć-priorytetów-dla-wlb): „natychmiast `mv` + zmiana uprawnień + obliczenie sumy” | Przeniesienie i zmiana praw nie cofają wcześniej otwartego deskryptora. Istniejący `test_open_writer_cannot_modify_snapshot` sprawdza odrębną kopię; proponowany skrót cofałby tę ochronę. | „Zachować kopię na nowych i-węzłach w prywatnej kolejce; decyzje wiązać z manifestem tej kopii. Zweryfikować ponownie bajty przy wydaniu”. |
| [U2/U3](33-zrodlo-porownania-tre.md): „Eliminuje problem Thunara / niedokończonych zapisów”; „Deterministyczna kompletność” | Submit deklaruje zamiar. Nadal możliwe: zmiana źródła podczas kopiowania, zbyt wczesny Submit, awaria kopii, kilka niespójnych plików. | „Współpracujący klient udostępnia zgłoszenie dopiero po zakończeniu kopii i utrwaleniu danych. Przyjęcie odnosi się do konkretnego spisu i digestu; semantyczna kompletność badania pozostaje odpowiedzialnością autora”. |
| [U2, pkt 3](33-zrodlo-porownania-tre.md#u2--sześć-priorytetów-dla-wlb) oraz [komentarz #20](https://github.com/xWuWux/wlb-golden-image/issues/20#issuecomment-7130757518): „Okno stabilności usuwa przyczynę” | Przerwa dłuższa niż próg i okno próbki nadal przechodzi. Wiek mtime nie jest obserwacją niezmienności przez 20 s. Nowy test pokazuje przyjęcie prefiksu. | „20 s + próbka ogranicza część przedwczesnych przyjęć; nie dowodzi końca zapisu. `.part` + rename jest protokołem współpracy nadawcy, nie zabezpieczeniem przed złośliwym nadawcą”. |
| Komentarz #33: „Mover ‘nigdy częściowy’”; brak uchwytów przez cały T_settle | Kod pyta fuser jeden raz i próbkuje rozmiar dwukrotnie; nie obserwuje wszystkich stanów między próbkami. Testowanie tego samego modelu z błędnym założeniem nie dowodzi mocniejszej własności. | „Testować osobno obserwowaną stabilność, niezmienność kopii po przyjęciu i zgodność z deklaracją producenta. Dla ostatniej własności wymagać protokołu nadawcy”. |
| Komentarz #33: „To nie jest luka bezpieczeństwa” | Brak podstaw do wykluczenia skutku bezpieczeństwa. Fragment może utracić kontekst konieczny do SDC; prywatność może zależeć od łącznej historii wydań. Nie wykazano tu eksfiltracji przez ten błąd. | „Potwierdzono błąd integralności procesu; wpływ na poufność należy ocenić dla kontroli wyników i ich łączenia. Nie klasyfikować go wyłącznie jako wygody użytkownika”. |
| [U4](33-zrodlo-porownania-tre.md#u4--aridhia-osoby-zatwierdzające): „4-eyes principle (dwie osoby muszą zatwierdzić).” | Nie definiuje ról ani niezależności. AIRAlock opisuje badacza i administratora; OpenSAFELY dwóch niezależnych checkerów. | „WLB osobno wymaga zgody Lidera oraz decyzji Kontrolera dla tej samej wersji wyniku. Regułę łączenia ról i zakaz samozatwierdzania zapisać jawnie”. |
| [U5](33-zrodlo-porownania-tre.md#u5--azure-audyt): „Pełny audit” | Brak zakresu i dowodu trwałości. Sukces lokalnego loggera nie jest potwierdzeniem SIEM. WLB loguje przyjęcie, CLI staging; nie ma produkcyjnego rejestru dwóch zgód. | „Wyliczyć zdarzenia i ich producentów; decyzja i dyspozycja w jednej transakcji, dostarczenie audytu przez outbox, alarm na zaległości, polityka awarii uzgodniona z IMG-007”. |
| [U1](33-zrodlo-porownania-tre.md#u1--tabela-azurewlb), skan: „Brak (tylko SHA-256)” | Suma jest kontrolą integralności, malware kontrolą złośliwego kodu, SDC kontrolą ujawnienia. Nie zastępują się. | „Oddzielić trzy kontrole i dla każdej określić wynik: pass/fail/unknown, wersję narzędzia/polityki i reakcję na awarię”. |
| [U2, pkt 6](33-zrodlo-porownania-tre.md#u2--sześć-priorytetów-dla-wlb): „Opcjonalnie: SDC / ACRO”, „Na później” | Automatyzacja może poczekać; merytoryczna kontrola ujawnienia nie powinna być odkładana wraz z biblioteką. | „Od pierwszego rzeczywistego wydania obowiązuje udokumentowana kontrola wyników. ACRO dostarcza dodatkowy raport, a nie zgodę na eksport dowolnego pliku”. |
| [U6](33-zrodlo-porownania-tre.md#u6--google-porównanie-dojrzałości): „mniej dojrzałego egress workflow niż Azure/AWS” | Brak metryki porównania, wersji i właściwego zakresu produktu. Cloud, konkretna instalacja TRE i usługa TEE to różne rzeczy. | „Zweryfikowano reguły VPC Service Controls; nie są workflow recenzji wyników. Dojrzałości wszystkich rozwiązań Google względem Azure/AWS nie mogę zweryfikować”. |
| [U7](33-zrodlo-porownania-tre.md#u7--pytanie-o-praktyki): „Czy wykorzystuje wszystkie powszechnie stosowane praktyki programistyczne?” | Nie istnieje zamknięta, uniwersalna lista, której odhaczenie dowodzi bezpieczeństwa. | „Ocenić nazwane zagrożenia, niezmienniki, koszty i dowody dla tego wdrożenia. Wymagać traceability: wymaganie → punkt wymuszenia → test”. |

Istotne komentarze: [długa analiza #33](https://github.com/xWuWux/wlb-golden-image/issues/33#issuecomment-5868214867),
[postulat własności](https://github.com/xWuWux/wlb-golden-image/issues/33#issuecomment-7221209722),
[twierdzenie o oknie stabilności](https://github.com/xWuWux/wlb-golden-image/issues/20#issuecomment-7130757518).

[Wniosek] Struktura zgłoszeń wymaga jednego aktualizowanego opisu: **stan bazowy, problem,
niezmienniki, zakres i wyłączenia, kryteria odbioru, decyzje otwarte**. Historia komentarzy powinna
pozostać historią. Nie należy jednocześnie nazywać tej samej zmiany „docelową” i „heurystyką”.
Priorytety zależą od ryzyka; liczba dostawców stosujących wzorzec nie jest testem jego wdrożenia w WLB.

## Odtworzone i widoczne w kodzie luki

1. **Ponowne otwarcie podczas próbkowania.** `sweep()` wywołuje fuser, potem sleep i stat,
   następnie `queue_entry()`. Przy ponownym otwarciu bez zapisu próbki pozostają identyczne.
   Nowy test odtwarza taki harmonogram przez atrapy fuser/sleep.
   [Wniosek] Mała przyszła poprawka: dodatkowa obserwacja fuser po próbce. Nadal pozostaje wyścig
   po ostatnim sprawdzeniu; nie nazywać tego blokadą ani seal.
2. **Podmiana obiektu pomiędzy próbkami.** Identyczny rozmiar i mtime przechodzą, mimo innego
   i-węzła. Snapshot weryfikuje już nowy obiekt; nie jest to w tym teście wyjście poza uprawnienia,
   lecz błąd utożsamienia dwóch próbek z niezmiennością jednego pliku.
   [Wniosek] Porównywać urządzenie, inode, rozmiar, mtime/ctime z podsekundową precyzją
   i odrzucać zmianę. To wciąż filtr, nie wykluczenie współbieżnego zapisu.
3. **Długa pauza producenta.** Prefiks jest akceptowany, zanim nastąpi zaplanowany późniejszy zapis.
   [Wniosek] Tego nie usuwa zwiększenie 20 s do 60 s ani trzeci odczyt stat. Potrzebny sygnał
   ukończenia od współpracującego producenta lub jawne ograniczenie obsługiwanych zapisów.
4. **Zatrzymanie całej kolejki przez kwarantannę.** `sweep()` wraca, gdy istnieje dowolny
   `.incoming.*`; istniejący test sprawdza ten efekt. Chroni to przed bezmyślnym retry częściowej
   kopii, ale inne wnioski czekają na operatora.
   [Wniosek] Potrzebne alarm/stare żądania/SLO i procedura wznowienia. Izolację błędów per
   wniosek wdrażać dopiero z trwałym stanem przejęcia; proste pominięcie `.incoming` grozi duplikacją.
5. **Przyjęcie nie jest autoryzacją.** CLI `stage` weryfikuje pakiet i przygotowuje kopię operatora;
   nie sprawdza dwóch zgód. Ścieżka jest uprzywilejowana i opisana jako interim, a nie bezpieczne API.
   [Wniosek] Nie udostępniać jej przez ograniczone sudo Kontrolerowi, zakładając, że to egzekwuje
   workflow. Późniejszy adapter ma wykonywać autoryzowaną dyspozycję po request_id/destination_id.
6. **Zbyt silne twierdzenia o potwierdzeniach.** Instrukcje nazywają zgodność rozmiaru/liczby
   plików dowodem kompletności. Te same liczby mogą opisywać inne bajty. Etykieta
   `sha256-inventory` występuje również dla pojedynczego pliku, dla którego manifest używa
   `sha256-file`. Nazwy potwierdzeń są listowalne przez grupę według runbooka.
   [Wniosek] Pokazywać nazwany algorytm; porównywać digest z niezależnie zmierzonym źródłem.
   Użyć prywatnego statusu per osoba/projekt, także dla nazw. Obecny UID/login to konto systemowe,
   nie historyczna tożsamość osoby.
7. **Nieustalony margines zasobów.** Limit 100 GiB/100 000 wpisów/głębokość 64 ogranicza
   pojedynczy snapshot. Nie stanowi budżetu całej kolejki ani pomiaru czasu obsługi.
   [Wniosek] Policzyć jednoczesne źródła, kopie i staging; przydzielić rezerwę przestrzeni,
   limity per użytkownik/projekt i budżet I/O. Zmierzyć na docelowym storage, również przy ENOSPC.
8. **Ograniczenie dowodów formalnych.** `ExportDecision.lean` jest modelem decyzji i trwałej
   dyspozycji przy założeniach o autoryzacji i trwałości. `formal/README.md` jawnie podaje brak
   produkcyjnego konsumenta modelu. Nie dowodzi kompletności movera ani kontroli anonimizacji.
   [Wniosek] Utrzymać tę granicę w opisach testów i później sprawdzać zgodność implementacji
   rejestru z modelem. Nie utożsamiać zielonego Lean z bezpieczną śluzą end-to-end.

[Wniosek] Model uprawnień kolejki chroni przed badaczem bez uprawnień administracyjnych.
Root może zmieniać payload i manifest. SHA-256 obok danych nie jest podpisem ani ochroną
przed administratorem, który zmieni oba. Silniejsza granica wymaga odrębnej tożsamości usługi,
zewnętrznego rejestru decyzji/dowodów i oceny kanałów operatorskich. Samo chmod nie daje WORM.

## Co rzeczywiście potwierdzają wzorce zewnętrzne?

Źródła odczytano 2026-11-30. Dokumentacja producenta opisuje funkcję, nie wynik niezależnego
audytu konkretnej instalacji. Nie kopiujemy cudzych polityk jako automatycznie właściwych dla WLB.

| Źródło | Zweryfikowane | Ograniczenie / zastosowanie dla WLB |
|---|---|---|
| [Azure TRE Airlock — unreleased](https://microsoft.github.io/AzureTRE/unreleased/azure-tre-overview/airlock/) | Dwa konta storage; draft, kopia przy Submit i usunięcie writable draft; skan opcjonalny; ręczny review; kopia między kontami przy approve | Wzorzec oddzielenia zapisywalnego wejścia od recenzowanej wersji. `unreleased` jest ruchomą dokumentacją, nie dowodem produkcyjnego wdrożenia WLB. „SAS traci ważność” precyzyjniej: token nie daje już dostępu do usuniętego draftu; nie musi upłynąć jego czas ważności |
| [AWS DRTC](https://aws.amazon.com/blogs/publicsector/data-ingress-and-egress-through-trusted-research-environments-and-other-secure-enclaves/) | Wniosek, kwarantanna S3, opcjonalne kontrole automatyczne, pierwszy reviewer i do trzech dodatkowych, DataSync po zgodzie, CloudTrail/CloudWatch | Komponent/architektura złożona z usług; nie sama usługa DataSync. Artykuł nie ustanawia Amazon Macie jako obowiązkowego elementu DRTC. Nie dowodzi atomowej widoczności całego pakietu u odbiorcy |
| [Aridhia AIRAlock](https://aridhia.com/blog/four-eyes-output-checking-in-the-aridhia-dre-with-airalock-31/) i [Inbound](https://knowledgebase.aridhia.io/workspaces/data-and-files/uploading-data/inbound-airlock-and-inbox/) | Kontrola badacza, następnie administratora; raporty i manifest z sumami; inbound skanuje malware | Nie utożsamiać tego podziału osób z dwiema niezależnymi zgodami instytucjonalnymi WLB. Automatyczne sprawdzenia wspierają człowieka |
| [OpenSAFELY](https://docs.opensafely.org/outputs/output-checking/) i [uprawnienia](https://docs.opensafely.org/using-opensafely/viewing-and-releasing-outputs/viewing-and-releasing-with-airlock/explanation/workflow-and-permissions/) | Dwóch niezależnych przeszkolonych checkerów; zakaz zatwierdzania własnego wniosku; approve/request changes/reject | Bardziej konkretny wzorzec rozdziału uprawnień niż ogólne hasło four-eyes. Potrzebne także dane pomocnicze do kontroli, które nie muszą być wydawane |
| [Our Future Health](https://ourfuturehealth.org.uk/news/the-5-principles-that-keep-our-volunteers-data-safe/) | Wniosek i ręczny przegląd wyników; wydawane wyniki mają być efektywnie anonimowe | Z tej strony nie wynika wymóg dwóch zatwierdzających. Twierdzenia „tylko agregaty” i „4-eyes” wymagają dokładnej wersji polityki |
| [Lifebit](https://lifebit.ai/blog/what-is-an-automated-airlock/) | Producent opisuje automatyczne reguły SDC, suppression, dominance i residual disclosure | Opis możliwości, nie dowód poprawności dla każdego formatu. Skuteczności wszystkich tych kontroli w rzeczywistym wdrożeniu nie mogę zweryfikować |
| [Google VPC Service Controls](https://docs.cloud.google.com/vpc-service-controls/docs/ingress-egress-rules) | Reguły dostępu przez granicę perymetru dla tożsamości, usług, metod i zasobów | Kontrola połączeń/API nie zastępuje recenzji wyniku. Brak podstaw do rankingu dojrzałości TRE wszystkich dostawców |
| [Apache Camel File](https://camel.apache.org/components/4.18.x/file-component.html) | `readLock` i `doneFileName`; dokumentacja ostrzega przed ograniczeniami wykrywania trwającego zapisu | Analogiczny problem istnieje poza TRE. Marker lub temp+rename są użyteczne przy współpracy producenta; nie są kryptograficznym potwierdzeniem ani zgodą na eksport |

Badanie [Preen i in., A Multi-Language Toolkit for the Semi-Automated Checking of Research Outputs,
wersja 4 / IEEE Transactions on Privacy 2025](https://arxiv.org/html/2212.02935v4) opisuje ACRO/SACRO
jako wsparcie pracy badaczy i osób kontrolujących wyniki: wykrywanie ryzyka, opcjonalne mitygacje
i raporty. Nie traktuje półautomatycznej kontroli jako zastępstwa człowieka.
[Wniosek] Raport SDC należy wiązać z dokładnym payloadem, konfiguracją i wersją narzędzia;
wynik „nie sprawdzono” nie może być utożsamiany z „bezpieczny”. Ocena modeli ML i dokumentów
z ukrytymi arkuszami wymaga innych kontroli niż prostych tabel.

[Smith i in., Safe machine learning model release from Trusted Research Environments:
The SACRO-ML package, v4, 2025](https://arxiv.org/abs/2212.01233) opisują kontrolę przed
treningiem i empiryczne sprawdzanie ryzyka po treningu za pomocą symulowanych ataków.
[Wniosek] Wynik takich ataków jest dowodem dotyczącym sprawdzonych scenariuszy, a nie
uniwersalnym certyfikatem braku ujawnienia. Modele ML wymagają osobnej ścieżki oceny.

[SATRE](https://satre-specification.readthedocs.io/en/stable/) rozdziela governance, technologię,
zarządzanie danymi i zdolności operacyjne. [Wniosek] To lepsza struktura przeglądu niż sama
lista funkcji storage. Zgodności całego WLB z SATRE w tym przeglądzie nie oceniono.

## Poza zakresem #392: propozycje kontynuacji #20/#33

[Wniosek] Zachować obecny snapshot i bajty manifestu v1. Nie dopisywać `approved` do
**schematu v1**: jego walidator przyjmuje tylko `pending_review`. To rekomendacja
kompatybilności, nie zakaz zaprojektowania osobnego schematu v2. Zamiast nowego dużego stosu chmurowego najpierw
ustalić jeden protokół nadawania, jeden rejestr spraw i jeden adapter do zatwierdzonego celu.
Wybór konkretnego portalu, silnika rejestru i transportu pozostaje otwarty.

### Relacja do propozycji #393

[Zgłoszenie #393](https://github.com/xWuWux/wlb-golden-image/issues/393) proponuje v2;
[pierwszy komentarz](https://github.com/xWuWux/wlb-golden-image/issues/393#issuecomment-7278445847)
rozwija ten projekt, a [kolejna krytyka](https://github.com/xWuWux/wlb-golden-image/issues/393#issuecomment-7278950856)
preferuje osobny artefakt decyzji. Nie traktujemy propozycji jako już wdrożonego kontraktu.
Model [ExportDecision](../../formal/ExportDecision.lean) określa semantykę atomowej decyzji
i trwałej dyspozycji; **nie wybiera formatu pliku ani silnika rejestru**.

| Wariant przyszłej implementacji | Konsekwencja i wymagany dowód |
|---|---|
| Niezmienny manifest v1 + osobny rejestr decyzji | [Wniosek] Preferowany: dotychczasowe digests manifestu pozostają użyteczne. Trzeba transakcyjnie zapisać decyzję i dyspozycję oraz związać je z request_id, projektem, manifestem i odbiorcą. Sam plik sidecar nie daje tej własności ani odporności na roota. |
| Manifest v2 ze zmiennym stanem | [Wniosek] Możliwy po zaprojektowaniu wersjonowania, zachowania bazowego dowodu oraz migracji wszystkich czytników. Nowy czytnik akceptujący v1 nie oznacza, że stary czytnik zaakceptuje v2. Nadal wymagane są atomowa dyspozycja, serializacja decyzji i recovery. |

[Wniosek] Przed implementacją #393 trzeba usunąć następujące luki w propozycji:

- `validate_manifest(value)` może ocenić spójność pojedynczego dokumentu, lecz nie historię
  przejść. Zapis decyzji musi porównywać poprzedni stan w tej samej transakcji/sekcji
  krytycznej; dwa procesy nie mogą niezależnie zatwierdzić tej samej starej rewizji.
- `temp+rename` dotyczy jednego pliku; deskryptor katalogu nie serializuje decyzji.
  Trzeba wskazać punkt trwałego zatwierdzenia decyzji razem z dyspozycją oraz sposób
  odzyskania po błędzie zapisu, audytu i restarcie. Samo wysłanie do loggera nie jest
  potwierdzeniem zapisu w SIEM.
- Pierwszy komentarz podaje dwie różne kolejności `published` i kopii. Należy odróżnić
  przygotowanie stagingu od potwierdzonego odbioru; terminalny sukces przed kopią jest
  błędny, a sukces kopii do stagingu nadal nie dowodzi odbioru. Utrata ACK wymaga uzgodnienia
  stanu z odbiorcą, nie dopisania `published` na podstawie samego uruchomienia komendy.
- Równość dwóch pól SHA w jednym zapisywalnym dokumencie nie uwierzytelnia zatwierdzającego.
  Dowolny `--controller` i zmienne środowiskowe są deklaracją, nie niezależnym dowodem osoby.
  Opcjonalna druga recenzja nie zastępuje wymaganej zgody Lidera i decyzji Kontrolera.
- Zmiana bajtów manifestu zmienia `manifest_sha256` używany przez obecne verify/stage.
  Sam hash bazowy bez zachowania weryfikowalnego bazowego dokumentu nie wystarczy do jego
  późniejszej kontroli. Wariant v2 potrzebuje jawnego kontraktu dowodu i testów migracji.

To są warunki przyszłej implementacji. #392 nie dodaje typów `Decision`/`Published`,
zmiennych dual-review ani nowych poleceń produkcyjnych; nie rozstrzyga za właściciela
wyboru formatu w #393.

### Wybór zakresu #33 i przyszłe kryteria procesu

| Decyzja o #33 | Konsekwencja | Stan w tej pracy |
|---|---|---|
| A — opcjonalne polecenie temp+rename | Prostsze nadawanie dla jego użytkowników; drag-and-drop nadal heurystyczny. Bez nowego sudo dla badacza | Nie wybrano |
| B — obowiązkowy Submit | Można wymagać ukończonego przekazania przed kolejką; trzeba zmigrować GUI, skrypty i stare wpisy. Nadal osobno spójność źródła i seal | Nie wybrano |
| C — analiza i testy | Zachowanie aplikacji bez zmian; znane problemy pozostają jawne i odtwarzalne | **Wybrano; wykonane w tym PR** |

Proponowane późniejsze kryteria:

- Zgłoszenie obejmuje konkretną wersję zestawu danych. Przy równoległej zmianie źródła odrzucenie
  lub ponowne zgłoszenie; nie obietnica spójnego snapshotu aplikacji z samego kopiowania drzewa.
- Zgoda Lidera i decyzja Kontrolera dotyczą identycznego request_id, projektu, digestu, celu,
  odbiorcy i wersji polityki; actor pochodzi z uwierzytelnienia. Kontrola historii wydań wspiera
  wykrywanie disclosure przez różnicowanie wyników.
- Zgodnie z kontraktem z PR #385 atomowa jest **decyzja wraz z trwałą dyspozycją**. Dostawa
  może być późniejsza. Nie dodawać nieuzgodnionego wymagania atomowej widoczności wszystkich bajtów.
- Prywatny staging, idempotentne operation_id, pokwitowanie odbiorcy. Po utracie odpowiedzi
  `publication_unknown` i uzgodnienie stanu, także po restore; brak ślepego ponowienia.
- Podgląd tylko w uprawnionej strefie, bez wykonywania makr/skryptów/aktywnych zasobów;
  ograniczenia rozpakowywania, zaszyfrowanych archiwów, formatów nieobsługiwanych i czasu analizy.
- Testy dwóch tożsamości/projektów, brak jednej zgody, zmieniony payload, duplikat, dwa workery,
  awaria przed/po commit, ENOSPC, SIEM offline, utracone ACK i restore starego rejestru.
- Odbiór na docelowym storage: GIO/Thunar z pauzami i zachowanym mtime, katalogi z wieloma
  plikami, restart usługi/VM; równolegle notebook, RStudio i pulpit nadal użyteczne.

Załączony Regulamin §14 wymienia osobno Lidera i Kontrolera, zakaz eksportu danych źródłowych
i ograniczenie urządzeń osobistych. Nie znaleziono w samym §14 jawnego pola „cel/odbiorca”;
te pola są propozycją kontraktu i występują w dyskusji, nie należy przypisywać ich wprost temu
paragrafowi. Ustępy 4 i 9 odmiennie mówią o uzasadnieniu odmowy. [Wniosek] Właściciel dokumentu
powinien to ujednolicić przed automatyzacją decyzji.

## Testy i typy dodane w tym PR

[Plik testów](../../tests/unit/test_mover_readiness_counterexamples.py) uruchamia prawdziwy
mover i snapshot; tylko obserwacje fuser, sleep, clock i logger są atrapami.
Nie jest to odtworzenie przyczyny incydentu na VM ani test kernela/GIO.

| Symbol | Typ / argumenty / wynik | Cel |
|---|---|---|
| `MOVER` | `Path`, absolutna ścieżka skryptu z tego repo | Bez dowolnej komendy wejściowej |
| `PrematureClaim` | podklasa `AssertionError` | Tylko ten błąd kwalifikuje się jako oczekiwany XFAIL |
| `MoverCase` | dataclass: source/queue/stubs: `Path`, env: `dict[str, str]` | Izolowane pliki i środowisko każdego testu |
| `tool(name: str, body: str) -> None` | Stałe wartości z testu | Zapis wykonywalnej atrapy polecenia |
| `run() -> None` | `--once`, timeout 10 s | Awaria procesu nie jest ukrywana jako znany błąd |
| `require_deferred(expected: bytes) -> None` | Sprawdza stan bundle, payload i brak kwarantanny | XFAIL tylko po dowodzie faktycznego przyjęcia wskazanych bajtów |
| `case(tmp_path: Path) -> MoverCase` | fixture pytest | Izolacja; 20 s/1 s dla pliku, 120 s dla katalogu; stały zegar |
| `TEST_SOURCE` | `str`, ścieżka pliku syntetycznego | Komunikacja atrap sleep/fuser z testem; nie zmienna produkcyjna |

Trzy testy `xfail(strict=True, raises=PrematureClaim)` dokumentują **niespełnione** własności.
Nie są pomijane. Błąd setupu, crash lub zła treść kopii jest zwykłą porażką. Po przyszłej
poprawce nieoczekiwany sukces zatrzyma test (XPASS strict) i wymaga usunięcia odpowiedniego xfail.
Dwa dodatnie testy kontrolne sprawdzają przyjęcie po temp+rename i odroczenie przy wzroście pliku.

Wyniki na niezmienionym kodzie produkcyjnym śluzy, powtórzone 2026-12-01 po aktualizacji
gałęzi do `64957a3` (pytest i Bats):

- `pytest -q -rxX tests/unit/test_mover_readiness_counterexamples.py tests/unit/test_wlb_export_snapshot.py tests/unit/test_wlb_export_resolve.py`: **108 passed, 3 xfailed**.
- `pytest --runxfail -q tests/unit/test_mover_readiness_counterexamples.py`: **3 failed, 2 passed** — zamierzone ujawnienie luk, nie wynik zielony.
- `bats tests/unit/wlb-sluza-out-mover.bats tests/unit/wlb-export.bats`: **45/45 passed**.
- Ruff check/format nowego pliku: zaliczone.

Wersje są przypisane do środowiska, a nie wspólne dla wszystkich uruchomień:

| Środowisko | Wersje i pochodzenie |
|---|---|
| Lokalny venv autora, ponownie sprawdzony 2026-12-01 | Python 3.12.14, pytest 9.2.0, Hypothesis 6.170.26 (importowany przez conftest); Bats 1.13.0 |
| Środowisko recenzenta | [Niezweryfikowane niezależnie] Hypothesis 6.170.17 według [recenzji](https://github.com/xWuWux/wlb-golden-image/pull/392#issuecomment-7277881742); brak dostępu do tego środowiska |

Polecenie kontroli w aktywnym venv: `python -c 'import sys, pytest, hypothesis; print(sys.version); print(pytest.__version__); print(hypothesis.__version__)'`.
Nie zamieniamy historycznego wyniku autora wersją pochodzącą z innego środowiska.
W środowisku roboczym ustawiono TMPDIR/BATS_TMPDIR na istniejący, kanoniczny
katalog. Pierwsza próba Bats z `..` w ścieżce tymczasowej dała osiem odmów `unsafe_entry`
w resolverze; po ustawieniu kanonicznej ścieżki wszystkie 45 testów przeszło. Nie zmieniano
resolvera ani testów, by obejść to sprawdzanie. Pełnego CI, KVM, Lean ani pomiaru obciążenia
aplikacji nie wykonano lokalnie. Wyniki nie stanowią odbioru produkcyjnego.

Zdalny przebieg [CI #1418](https://github.com/xWuWux/wlb-golden-image/actions/runs/46418967298)
dla `64957a3` ma wynik success. Późniejszy [CI #1420](https://github.com/xWuWux/wlb-golden-image/actions/runs/46422346053)
dla tego samego SHA ma failure: joby security i flaky-detect zakończyły instalację zależności
błędem połączenia/HTTP 503 do repozytoriów Ubuntu; testy jednostkowe zostały pominięte.
To zapis historii konkretnych przebiegów, nie wynik CI dla kolejnych commitów tego PR-a.

Kontrola `symbol_refs --scope docs --gate` zgłasza istniejące odwołanie `/var/tmp` w
`docs/architektura/cykl-wydania-obrazu.md:156`; ten dokument i skaner są niezmienione względem
bazy. W tym środowisku `/var/tmp` jest niedostępne. Nie oznaczamy całego lint/CI jako zielonego.
Generator mapy testów uruchomiono, lecz bez dostępnych metadanych zgłoszeń usuwał istniejące
tytuły/statusy. Zachowano je i przeniesiono tylko nowy wpis #33 z jawnym oznaczeniem XFAIL.

## Priorytety przyszłych prac — poza kryteriami odbioru #392

1. **P1:** skonsolidować opisy #20/#33, odwołując się do kontrprzykładów z tego PR-a;
   rozdzielić gotowość producenta, integralność kopii oraz zgodę na wydanie.
2. **P1:** zdefiniować kontrakt zgłoszenia #33 i wybrać A/B przed wdrożeniem nowej ścieżki;
   późniejszy recheck fuser i pełniejsza sygnatura są tylko ograniczeniem znanych okien.
3. **P1:** zrealizować rejestr dwóch zgód i dyspozycji #20, tożsamość/projekt i kontrolowany
   adapter odbiorcy, zachowując manifest v1 i istniejącą izolację kopii.
4. **P1:** odebrać recovery, limity całej kolejki, alarm kwarantanny i scenariusze awarii
   na docelowym storage wraz z regresją notebooków/RStudio/pulpitu.
5. **P2:** wdrażać automatyczne SDC i skanowanie jako dodatkowe dowody; od początku utrzymać
   ręczną kontrolę, prywatny status, retencję i historię wydań.
