# Kontrakt sondy HTTPS runnera (#419, #420)

`ci/net-preflight.sh` wykonuje GET do statycznej listy URL-i z runnera CI.
Nie instaluje pakietów, nie wykonuje pobranego kodu i nie modyfikuje VM badacza.
Odpowiedź HTTP, także 401/403/404, oznacza tutaj wyłącznie osiągalność endpointu;
nie oznacza prawa dostępu do pliku, poprawnej wersji, integralności ani udanej instalacji.
HTTP 408/429/5xx oznacza degradację. Niezerowy kod curl ma pierwszeństwo przed HTTP:
np. 200 z timeoutem lub urwanym ciałem odpowiedzi nie jest sukcesem sondy.

## Konfiguracja

Brak nowych zmiennych środowiskowych. Istniejące wejścia mają jawny kontrakt:

| Zmienna | Typ i dozwolone wartości | Domyślnie | Odbiorca |
|---|---|---|---|
| `WLB_NET_SOURCES` | string, czytelna ścieżka; względna wobec korzenia repo | `ci/net-sources.txt` | walidacja TSV, migawka w tablicach |
| `WLB_NET_TIMEOUT` | integer 1..999, sekundy jednej próby | `10` | `curl --max-time` |
| `WLB_NET_RETRIES` | integer 0..9, liczba dodatkowych prób | `2` | `curl --retry` |
| `WLB_NET_TIERS` | CSV enum `reference,base,radiologia,pediatria,histologia,memory`; bez pustych pól; każdy wybrany tier musi istnieć w manifeście | pusty = wszystkie | `in_scope`; reference zawsze włączony |
| `WLB_NET_GATING` | enum string `0` lub `1` | `0` | końcowa polityka kodu wyjścia |
| `WLB_NET_CURL` | string, wykonywalna nazwa/ścieżka bez argumentów; zaufane wejście operatora/testu | `curl` | `probe` |

TSV zawiera dokładnie trzy niepuste pola: tier, URL HTTPS, opis. Wymaga co najmniej
jednego wpisu reference. Walidator przyjmuje nazwy hostów DNS/IPv4, opcjonalny port
i statyczną ścieżkę; odrzuca userinfo, query i fragment. Nie jest to allowlista hostów
ani ochrona przed SSRF. Manifest jest recenzowanym plikiem repo, nie wejściem od badacza.
Nie umieszczać w nim sekretów ani tokenów w ścieżce. Wiersze puste i zaczynające się
od `#` są ignorowane; ostatni wiersz nie musi mieć LF. Całość jest walidowana przed
pierwszym żądaniem i używana z jednej migawki, również przy filtrowaniu.

Curl ignoruje plik `.curlrc` (`-q` jako pierwszy argument), sprawdza certyfikat,
dopuszcza tylko HTTPS także po przekierowaniu i ogranicza przekierowania do pięciu.
Zachowuje ustawienia proxy i CA ze środowiska runnera. Niedostępny curl, wadliwa
konfiguracja lokalnego CA lub niepoprawne metryki narzędzia są błędami sondy.

## Wynik i interfejsy wewnętrzne

| Wynik procesu | Znaczenie |
|---|---|
| `0` | raport ukończony bez błędu wymagającego rc 1/2; może zawierać awarie zewnętrzne |
| `1` | nieudany transfer reference albo problem sieciowy/HTTP w trybie `WLB_NET_GATING=1` |
| `2` | konfiguracja lub narzędzie nie spełnia kontraktu; brak wiarygodnego pełnego wyniku |

HTTP 5xx/408/429 reference pozostaje degradacją (rc 0 bez pełnego bramkowania),
tak jak w #420. Polityka reference jest zachowana; nie jest dowodem braku całego egresu.
Job nie jest zależnością innych jobów. Ochrona merge jest osobną konfiguracją GitHub.

- `config_error(message: string)` wypisuje bezpieczny opis i kończy proces rc 2.
- `valid_tier(tier: string) -> status 0|1` waliduje enum wspólny dla TSV i filtra.
- `probe(url: string)` ustawia `P_STATUS: reachable|degraded|unreachable|error`,
  `P_DETAIL: string`, `P_SPEED: numeric string` (używany do formatowania wyłącznie po
  udanym transferze i walidacji wyniku). Nie zmienia polityki końcowego rc.
- `mibps(bytes_per_second: nonnegative number) -> string` wypisuje MiB/s tej odpowiedzi.
- `source_tiers`, `source_urls`, `source_descriptions`: równoległe `array[string]`
  o wspólnych indeksach; migawka wejścia. `reference_count`, `reference_failed`,
  `probe_errors`: liczniki/flaga nieujemna, używane przez walidację i końcowy status.

## Testy i granice zakresu

`bats tests/unit/net-preflight.bats` sprawdza politykę, manifest i błędy narzędzia.
`python3 -m unittest discover -s tests/unit -p test_net_preflight_transport.py -v`
używa prawdziwego curl, serwera na loopback i tymczasowego certyfikatu wygenerowanego
przez OpenSSL. Obejmuje urwany transfer, timeout po 200, pętlę redirectów, downgrade
HTTPS→HTTP, obcy CA mimo `insecure` w `.curlrc`, poprawny redirect HTTPS. Testy są
wykrywane przez istniejący etap 4 (Bats/pytest); brak narzędzi to błąd testu, nie skip.

Nie ma tu budżetu całej sondy ani limitu bajtów. `--max-time` dotyczy pojedynczej próby;
retry/backoff/Retry-After mogą wydłużyć wykonanie. Limit joba 5 minut może przerwać raport
(GitHub `timeout-minutes: 5`; GitLab CI `timeout: 5m`, #458).
Prędkość małej strony HTML nie mierzy przepustowości łącza. Osobny runner nie odtwarza
DNS, proxy, CA i zapory VM Packera. Dostępność zmienia się także po wykonaniu sondy.

Dalszy zakres #419: wspólny budżet czasu i rozmiaru z wynikiem `not_tested`, testy
rzeczywistych małych plików/metadanych, weryfikacja schematu/hashu i użycie tego samego
kontekstu sieciowego co pobieranie. Przyjęcie pobranej konfiguracji wymaga osobnego
kontraktu walidacji i atomowego zastąpienia; wynik tej sondy go nie zastępuje.
