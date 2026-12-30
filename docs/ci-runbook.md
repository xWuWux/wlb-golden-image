# Runbook CI: co robić, gdy pipeline nie przechodzi

Etap 4d `make formal-logic` sprawdza dowody w Lean i porównuje decyzję modelu wydania z Pythonem. Zakres twierdzeń, wyzwalacze CI, wymagania do uruchomienia i pomiary opisuje [kontrakt weryfikacji formalnej](../formal/README.md).

## GitHub i GitLab w dual-run

Ten runbook opisuje przede wszystkim GitHub Actions, bo do cutoveru GitHub pozostaje wymaganą bramką. Ten sam kod jest równolegle uruchamiany na GitLabie GUMed; przy awarii GitLaba diagnozę zaczynaj od:

- etapy i child pipeline: [`RB-etapy-ci.md`](runbooks/RB-etapy-ci.md),
- runnery, tagi i KVM: [`RB-runnery-testy.md`](runbooks/RB-runnery-testy.md),
- mostek statusów GitLab→GitHub: [`RB-dual-run-status.md`](runbooks/RB-dual-run-status.md),
- wydanie z tagu: [`RB-wydanie-gitlab.md`](runbooks/RB-wydanie-gitlab.md).

GitLab parent stages: `przygotowanie → lint → build → security → test → mutacje → integracja` + wbudowany `.post` (`telemetry`); child `ci/gitlab_stage5.py`: `baza → integracja → perf → release`. `ci/ci_failures.py` obsługuje GitLaba przez `--platform gitlab` (`diagnose`/`retry`/`scan`), a w `.gitlab-ci.yml` działają natywne `retry:` oraz job `retry-scan` (`WLB_RETRY_SCAN=1`). GitHub Actions pozostaje jedynym wymaganym statusem.

Kiedy PR nie przechodzi, job **„Gotowe do code review”** dołącza sekcję **„Diagnoza przebiegu”**.
Każdy nieudany job ma tam jedną z kategorii opisanych niżej i link do właściwej sekcji tego dokumentu.
Tę samą diagnozę można uruchomić lokalnie:

```bash
GITHUB_TOKEN=$(gh auth token) python3 ci/ci_failures.py diagnose --repo xWuWux/wlb-golden-image --run-id <ID>
gh run view <ID> --log-failed        # logi nieudanych kroków
gh run download <ID> -D build/ci-run # artefakty: integration-logs, security-reports, coverage…
```

Job **„Gotowe do code review”** generuje także **Automatyczną Kartę PR (Pre-Review Inspector)** (`ci/pr_inspector.py`), podsumowującą rozmiar diffu, korelacje z testami, strefy ryzyka bezpieczeństwa i pytania pomocnicze dla recenzenta. Lokalne uruchomienie:
```bash
python3 ci/pr_inspector.py inspect --base origin/main
```

Inspekcja jest pomijana, gdy `GITHUB_BASE_REF` jest pusty (push/merge queue), a błąd `git diff`
kończy CLI kodem 2 zamiast generować kartę `XS/LOW`. Inspekcja pozostaje narzędziem pomocniczym
i nie blokuje bramki gotowości.

## Zasady

1. **Kroki objęte strażnikiem** mają limit czasu. Gdy dostępny jest systemd-run,
   guard może ustawić odrębny limit pamięci. Docker może ograniczać cały job.
   Po zakończeniu polecenia guard dopisuje wynik do `build/ci-logs/guard.jsonl`,
   o ile sam przeżył i katalog jest zapisywalny.
2. **Automatycznie ponawiane są tylko awarie infrastruktury,** jeden raz i tylko dla najnowszego
   commita (`.github/workflows/ci-retry.yml`). Błędów testów, OOM ani przekroczeń czasu nie ponawiamy,
   bo zwykle wynikają z kodu i powtórzą się.
3. **Kroki raportowe nie blokują** (`--optional`), np. skan podatności pakietów w obrazie.
   Ich niepowodzenie jest ostrzeżeniem.
4. **Nie obniżamy progów** (pokrycie, budżety wydajności, limity) po to, żeby przeszedł PR.
   Zmiana progu wymaga uzasadnienia w opisie PR.

## test

**Błąd testu lub narzędzia.** Krok zakończył się kodem różnym od zera.

1. Otwórz nieudany krok. Skrypty `ci/*.sh` kończą się listą „Nie przeszło”, a każda pozycja ma
   komunikat `BŁĄD: …` w logu.
2. Odtwórz błąd lokalnie tym samym poleceniem:

   | Etap | Lokalnie | Typowe przyczyny |
   |---|---|---|
   | 1 | `make lint` (`FIX=1 make lint` poprawia formatowanie) | formatowanie, shellcheck, ansible-lint |
   | 2 | `make check` | składnia Packera/Ansible, schemat cloud-init, reguły nft |
   | 3 | `make security` | nowe CVE w zamrożonych wersjach, licencja spoza polityki |
   | 3.5 | `make observability` | zmieniony format logu bez aktualizacji `observability/contract.yml`, nowa zmienna `lab.env` bez wpisu w `cloud-init/lab.env.example` i w przykładzie user-data |
   | 4 | `make unit` | test jednostkowy, spadek pokrycia poniżej progu |
   | 4b | `make mutation` | mutant przeżył (test nie sprawdza tego, co deklaruje) albo wynik mutacji Pythona poniżej progu |
   | 5 | `make integration` (KVM) | budowanie obrazu, kryterium akceptacji, migracja, dryf locków, SIEM |

3. Dla etapu 5 pobierz artefakt `integration-logs`. W `build/ci-logs/` są:
   `acceptance.log` (wynik każdego kryterium), `migration.log`, `*-journal.log` (dziennik VM),
   `*-serial.log` (konsola VM), `packer.log` (budowanie) i `siem.log` (co dotarło do testowego SIEM).
   Przy nieudanym `wlb-firstboot` jego ostatnie wpisy są też w logu joba.
   W `build/artifacts/<wersja>/` są zamrożone locki z obrazu oraz `conda-env-update.log` — przebieg
   `conda env update`, po którym widać, który menedżer zainstalował pakiet.
   Linia `uwaga: … zmienił menedżera conda → pip, wersja bez zmian` nie jest błędem: to migracja pakietu
   między menedżerami. Failuje dopiero `DRYF:` z różnymi wersjami — wtedy podbij wersję w
   `envs/python/environment.lock.yml` w tym dziale, w którym pokazał ją `conda env export` z obrazu
   (`make freeze` robi to automatycznie).
4. Popraw kod. Jeśli znalazłeś nowy rodzaj błędu, dopisz go do listy w `przewodnik-vm.sh bledy`.

## mutation

**Mutant przeżył (stage 4b).** Testy przeszły mimo celowo zmienionego kodu — to luka w testach,
nie w kodzie obrazu. Stage 4b jest **bramkujący**: `tested_percent` poniżej `PYTHON_MUTATION_MIN` (domyślnie 85%),
`total_percent` poniżej `PYTHON_MUTATION_TOTAL_MIN` (domyślnie 85%) albo jakakolwiek przeżyta mutacja
powłoki czerwieni pipeline.

1. Odtwórz lokalnie: `make mutation` (albo `ci/mutation-bash.sh` dla samej powłoki,
   `mutmut run` + `mutmut results --all true` dla Pythona). Artefakt: `build/mutation/`.
2. Python: `python-summary.md` raportuje osobno `killed`, `survived` (`allowed`/`unlisted`),
   `no tests`, `timeout` i nieznane statusy oraz **dwie metryki**:
   - `tested_percent` = `killed / (killed + unlisted + timeout + unknown)` — jakość asercji w kodzie,
     który testy w ogóle wykonują;
   - `total_percent` = `killed / (killed + unlisted + no_tests + timeout + unknown)` — pełne pokrycie
     mutacyjne zakresu; `no tests` NIE znika z mianownika.
   `no tests` jest osobnym błędem i ma zapadkę `--max-no-tests` (`PYTHON_NO_TESTS_MAX`, domyślnie **0**
   — twardy zakaz). `total_percent` ma **własną bramkę** `PYTHON_MUTATION_TOTAL_MIN` (domyślnie 85%),
   więc nawet dopuszczony dług nie chowa się w raporcie. Testy `main()` (argv/capsys) domykają tę lukę.
   Timeout i nieznany status są twardymi błędami. Przeżyty mutant spoza allowlisty = twardy błąd; allowlista
   (`ci/mutations/python-allowlist.txt`) przyjmuje tylko mutanty równoważne i **wymaga uzasadnienia
   po `#`** (brak uzasadnienia = błąd), a wpis, który przestanie przeżywać, jest raportowany jako
   nieaktualny. Mutanty z allowlisty są równoważne, więc nie zaniżają wyniku.
   Komunikaty walidatora są częścią kontraktu CLI (`main()` je wypisuje), dlatego `match=` z anchorami
   celowo zabija mutanty zmieniające tekst — to nie jest „testowanie pod mutanty”, tylko kontrakt. Przeżyty mutant = dopisz asercję w teście (nie obniżaj
   progu); jeśli mutant jest równoważny (nie da się go zabić), uzasadnij to w PR.
3. Powłoka: tabela `ci/mutations/bash-mutations.tsv`. Każdy wiersz ma **baseline**: przed mutacją harness
   uruchamia wybrany test na niezmienionej kopii i wymaga dokładnie 1 zielonego testu — zepsuty test
   nie może udawać „zabitej” mutacji. Allowlisty dla powłoki nie ma: survivor = twardy błąd. Każdy wiersz to celowa zmiana skryptu obrazu
   i test bats, który MUSI ją zabić. Nowy wiersz dodawaj razem z testem; `ci/mutation-bash.sh --check`
   pilnuje, że fragment do mutacji nadal występuje w pliku dokładnie raz (tabela nie może się rozjechać).

## flaky-detect

**Job `4c. Detekcja niestabilności` zgłosił testy flaky lub broken (stage 4c).** Ten lane jest
**NIEBRAMKUJĄCY** (`continue-on-error`, poza `needs` bramki „Gotowe do code review”) — jego czerwień
nigdy nie blokuje merge. Służy tylko do wykrywania niestabilności, a nie do zazielenienia bramki:
celowo nie zamienia porażki na sukces (żadnego retry-do-zielonego).

Jak działa: `ci/flaky_detect.py` uruchamia `tests/unit` kilka razy z różnymi ziarnami `pytest-randomly`
(losowa kolejność testów) i klasyfikuje każdy test:

- `flaky` — różny wynik między ziarnami. Prawie zawsze **zależność od kolejności / stan dzielony**
  (dominująca przyczyna flaky w Pythonie: Gruber i in., ICST 2021). Napraw przyczynę, nie objaw:
  izoluj stan (fixture per-test, rollback), zamień `sleep` na warunek gotowości, nie polegaj na
  kolejności kolekcji. Odtworzenie podane w podsumowaniu: `PYTEST_RANDOMLY_SEED=<seed> pytest -p randomly tests/unit`.
- `broken` — test padł we **WSZYSTKICH** przebiegach (FAIL/ERROR, bez SKIP i bez braków). To **NIE** jest
  flaky, tylko realna porażka (albo test, albo kod). **Nie wolno go kwarantannować ani ukrywać** — napraw
  jak zwykły FAIL.
- `skipped` — SKIP we wszystkich przebiegach; to nie jest dowód PASS.
- `inconclusive` — SKIP zmieszany z PASS/FAIL/ERROR; brak jednoznacznego dowodu stabilności.
- `incomplete` — test brakuje w części przebiegów (brak raportu/wykonania); nie jest PASS.

Opt-in: nocny pełny build (wt., cron `0 3 * * 2`), ręcznie (`workflow_dispatch`) lub etykieta PR
`flaky-detect`. W GitLab CI (#458) harmonogram odpala 4c **tylko** gdy ma zmienną `WLB_FLAKY_DETECT=1`
(ustawianą na harmonogramie wtorkowym, nie globalnie) — inaczej nocny 4c nie biegnie; `web`/`api` i
etykieta MR działają jak na GitHubie. Artefakty: `flaky-detect.json` oraz per-run raporty JUnit XML `flaky-detect-seed*.xml`.
Lokalnie: `.tools/venv-flaky/bin/python ci/flaky_detect.py --target tests/unit --runs 5` (dodaj
`--gate` dla niezerowego kodu wyjścia przy broken (kod 1) / flaky, inconclusive, incomplete (kod 2) —
tylko lokalnie, nigdy w CI).
Parametry bezpieczeństwa wykonawcy (`RunResult`): `--timeout` (domyślnie 600s, zabija grupę procesów `SIGKILL`),
`--min-tests` (domyślnie 1, chroni przed fałszywym GREEN przy błędach kolekcji/pustym raporcie) oraz czyszczenie starych raportów XML.

Uwaga bezpieczeństwa: test z bramki bezpieczeństwa/izolacji, który „zzieleniał po innym ziarnie”,
mógł przejść **dlatego, że inny test zostawił stan** — to sygnał złamanej izolacji, nie kosmetyka.
Takich testów nie kwarantannujemy (patrz #349, kategorie `tier:security|compliance|isolation`).

## oom

**Ustal zakres zdarzenia.** Wpis OOM oznacza wynik jednostki systemd lub wzrost licznika
zabitych procesów w obserwowanej grupie podczas kroku. Wspólna grupa obejmuje także inne
procesy i potomków. Sam przyrost nie wskazuje ofiary ani tego, czy zadziałał limit kontenera,
czy zabrakło pamięci w całym węźle. Zestaw wynik z logami runnera i przyczyną zatrzymania kontenera.

### GitLab: OOM kontenera, nie runnera

Na GitLabie limit pamięci joba egzekwuje Docker (np. runner KVM: 14 GiB na job). Przekroczenie kończy się OOM-killem **kontenera** i kodem **137**; runner żyje dalej, ale job i jego artefakty mogą zniknąć. Guard w GitLabie zwykle nie ma `systemd-run` (`cgroup=false`), więc jeśli krok dostał `--memory` (w `.gitlab-ci.yml` jest `--memory auto`), próbkuje `/sys/fs/cgroup/.../memory.events` przed i po poleceniu. Licznik `oom_kill` jest czytelny bez `privileged`; jego wzrost daje `status=OOM` i `oom_evidence=memory.events`. Sam kod 137 bez wzrostu licznika to `FAIL` z `oom_evidence=exit_137_only` — nie zakładaj OOM. `guard.jsonl` zawiera `category`, `cgroup`, `infra`, `oom_evidence` i `guard_exit_code`; przy obowiązkowym OOM `guard_exit_code` jest niezerowy nawet gdy polecenie zwróciło 0. `--require-cgroup` nie jest włączony w `.gitlab-ci.yml` — brak `systemd-run` nie jest tam kategorią INFRA.

Guard czyta wyłącznie cgroup v2: `cgroup_dir()` w `ci/guard.sh` bierze `0::` z `/proc/self/cgroup`; nie ma fallbacku do v1, więc bez mapowania v2 `oom_evidence=unavailable`. Nie wszystkie joby GitLaba są pod guardem i mają artefakt `guard.jsonl`: `net-preflight`, `kvm-probe`, `observability-wazuh`, `observability-vnc` i `telemetry` nie używają guarda/`guard_failure` — dla nich oceń logi joba/runnera, nie oczekuj `guard.jsonl`.

1. Porównaj `exit_code` (integer, kod polecenia pod timeoutem lub systemd) z `guard_exit_code`
   (integer, kod zwracany do CI). Przy OOM w kroku obowiązkowym surowe 0 daje 1, pozostałe
   kody niezerowe są zachowane. OOM ma pierwszeństwo przed `--ok-codes`. Krok `--optional`
   zachowuje kategorię i zwraca 0. Dla INFRA przed startem surowe 0 jest wartością historyczną.
2. Odczytaj `oom_evidence` (string, enum poniżej). Nie ponawiaj automatycznie awarii na podstawie
   samego 137 lub brakującego raportu. Przy 137 sprawdź też eskalację timeoutu do SIGKILL.
3. Sprawdź ustawienia runnera oraz ograniczenia kontenera i jego przodków, w tym `memory.max`.
   `cgroup` (boolean) mówi, czy guard wybrał systemd-run. `false` nie rozstrzyga o limicie Dockera.
   `--memory auto` wylicza wartość z MemTotal minus 1 GiB. Bez własnego scope parametru nie
   stosuje się do kontenera. Brak OOM nie dowodzi braku limitu. `--require-cgroup` nadal
   wymaga systemd-run, a przy jego braku raportuje INFRA (domyślnie 75).
   `--infra-exit-code` przyjmuje liczby 1–255 bez zer wiodących. Odrzucamy m.in. 0 i 256,
   które w Bash zwracają sukces. Błędna konfiguracja kończy się kodem 2 przed startem.
4. Jeśli zginął guard lub cały kontener, wpis może nie powstać. Sprawdź wynik joba i dane
   z runtime poza kontenerem. W GitLabie joby z guardem deklarują log na wypadek błędu,
   ale timeout całego joba może przerwać publikację. Brak danych nie jest sukcesem testu OOM.

| `oom_evidence` | Interpretacja |
|---|---|
| `systemd` | Jednostka polecenia zwróciła Result=oom-kill. |
| `memory.events` | W trybie bez systemd i z żądaniem pamięci wzrósł oom_kill grupy. |
| `no_event` | Licznik był stały lub odczytany wynik jednostki nie wskazał OOM. |
| `unavailable` | Brak wiarygodnej pary odczytów, reset licznika lub niedostępny wynik systemd. |
| `not_checked` | Bez pomiaru, np. bez --memory, z GUARD_NO_CGROUP=1 lub przed startem. |
| `exit_137_only` | Kod 137 bez potwierdzenia OOM. Kategoria FAIL niezależnie od deklaracji pamięci. |

`cgroup_dir()` nie przyjmuje argumentów i wypisuje katalog v2 albo zwraca błąd.
`cgroup_oom_kill_count(dir: string)` wypisuje pojedynczy nieujemny licznik dziesiętny
(do 18 cyfr, aby zmieścić się w arytmetyce Bash) albo zwraca błąd. `oom_before` i `oom_after`
są porównywane tylko po dwóch prawidłowych odczytach z tej samej ścieżki `events_dir`.
`WLB_CGROUP_ROOT` i `WLB_CGROUP_PATH` to istniejące nadpisania testowe (ścieżki tekstowe).
Przy braku czytelnego mapowania cgroup v2 nie przypisuj zdarzeń z przypadkowej grupy.

**Próba odbiorowa na odizolowanym runnerze.** Bez sekretów i bez privileged, w jednorazowym
kontenerze z małym, potwierdzonym limitem i bez współbieżnych obciążeń porównaj kontrolny
sukces, zwykłe zakończenie 137, timeout i rzeczywisty OOM potomka. Zapisz SHA, identyfikator
joba, źródło dowodu, kod guarda i dostępność artefaktu. Osobno sprawdź utratę całego
kontenera z obserwatorem poza jobem. Dla kroku obowiązkowego z potwierdzonym OOM oczekuj
niepowodzenia, braku automatycznego retry i braku uruchomienia publikacji zależnej od sukcesu.
Same testy ze sztucznym licznikiem nie wystarczą do odebrania tej próby.

Przykład: `osv-scanner` dla `dpkg-status` (około 1000 pakietów Ubuntu) przekraczał 3 GB w niecałą minutę.
Na runnerze z 7 GB zabijał agenta GitHub Actions („The operation was canceled”, brak artefaktów).
Bisekcja wskazała jeden pakiet źródłowy, `linux` (jądro, około 4000 rekordów podatności), zgłoszony jako
[google/osv-scanner#3105](https://github.com/google/osv-scanner/issues/3105). Rozwiązanie:
`ci/osv-scanner-image.toml` pomija pakiet źródłowy `linux`. Override musi używać nazwy z pola `Source:`,
a nie `Package:`. Skan 1066 pakietów trwa wtedy 19 s przy szczycie 1,3 GB. CVE jądra obsługujemy
aktualizacją jądra w każdej wersji obrazu.

## timeout

**Przekroczony limit czasu** (adnotacja `TIMEOUT: <etap>` albo `timeout-minutes` joba).

1. W logu znajdź ostatni wypisany krok. Tam proces utknął.
2. Typowe przyczyny w etapie 5: VM nie wstaje (zob. `*-serial.log`), `cloud-init` czeka na sieć,
   pobieranie pakietów z zewnętrznego serwera jest bardzo wolne.
3. Podnoś limit tylko wtedy, gdy krok naprawdę potrzebuje więcej czasu. Uzasadnienie wpisz w PR.
   Telemetria CI (`ci-telemetry`, p90 czasu jobów) pokazuje, czy czas rośnie stopniowo.

### Eksport OTLP (Loki)

`ci/ci_telemetry.py` zawsze zapisuje artefakt `build/ci-telemetry/`. Gdy `OTEL_EXPORTER_OTLP_ENDPOINT` jest ustawiony:

- `WLB_OTEL_LOGS_ONLY=1` (domyślnie) wysyła tylko `/v1/logs` — Loki `:3100` ma tylko ten odbiornik;
- `WLB_OTEL_LOGS_ONLY=0` wysyła także `/v1/traces` i `/v1/metrics`; ich 404 jest traktowane jako brak odbiornika i nie daje `::warning::`;
- 404 dla `/v1/logs` nadal jest błędem i warningiem.

Bez `OTEL_EXPORTER_OTLP_ENDPOINT` telemetria zostaje tylko w artefakcie. `GITLAB_TOKEN` (`read_api`) jest potrzebny do odczytu pipeline'u GitLaba; bez niego job `telemetry` jest zielonym no-op.

## infra

**Awaria infrastruktury.** Runner przerwał job bez błędu testu: „The operation was canceled”,
utrata runnera, krok oznaczony jako `cancelled`, choć nikt przebiegu nie anulował. Do tej kategorii
należą też runner bez KVM (adnotacja `INFRA:` z `ci/enable-kvm.sh`) oraz przejściowe błędy usług zewnętrznych, np. HTTP 504 z `releases.hashicorp.com`
przy instalacji Packera, timeouty, błędy DNS czy limity API. Narzędzia CI pobiera `ci/install-tools.sh`,
który sam ponawia pobieranie (`curl --retry-all-errors`) i sprawdza sumy SHA-256.

1. **Nic nie rób od razu.** `ci-retry.yml` ponawia nieudane joby automatycznie, jeden raz.
2. Jeśli ponowienie też padnie, awaria się powtarza, więc to raczej nie przypadek:
   - uruchom etap lokalnie pod strażnikiem i zmierz pamięć (zob. [oom](#oom)). Brak pamięci całej
     maszyny wygląda z zewnątrz dokładnie jak awaria infrastruktury,
   - sprawdź stan GitHub Actions: https://www.githubstatus.com,
   - ręczne ponowienie: `gh run rerun <ID> --failed`.
3. Jeśli awaria dotyczy ciągle tego samego kroku, oznacz go jako problem do zbadania (issue)
   i dopisz obejście do przewodnika.

### Retry na GitLabie (stan)

- `ci/ci_failures.py` (`diagnose`/`retry`/`scan`) klasyfikuje joby GitLaba przez `--platform gitlab`; `should_retry` dopuszcza **tylko** kategorię `infra`, tylko dla najnowszego SHA i maksymalnie raz. `ci/ci_gitlab.py` czyta `failure_reason`, `guard.jsonl` (dla `script_failure`), bridges child pipeline i wykrywa wcześniejszy retry po duplikacie nazwy joba w `jobs?include_retried=true` (tanuki 19.6.1 nie zwraca pola `retried`).
- Natywne `retry: {max: 1, when: [runner_system_failure, api_failure, scheduler_failure]}` działa zarówno w `default:` w `.gitlab-ci.yml` (parent), jak i w child `ci/gitlab_stage5.py` dla `build-base`, `integration:*` i `wazuh-siem:*`; **nigdy** dla `script_failure`, timeoutu ani OOM.
- Job `retry-scan` w `.gitlab-ci.yml` uruchamia się na chronionym `main` w harmonogramie lub ręcznie (`WLB_RETRY_SCAN=1`, wycisza pozostałe joby) i wywołuje `python3 ci/ci_failures.py scan --platform gitlab --token-env GITLAB_RETRY_TOKEN --limit 10`.
- **Izolacja tokenów (`--token-env`):** w `ci_gitlab.py` jawny `token_env` (domyślnie `GITLAB_RETRY_TOKEN` dla `retry`/`scan`) nie spada do projektowego `GITLAB_TOKEN` (`read_api`), więc brak tokenu `api` kończy się czytelnym błędem zamiast `403 Forbidden`. Dla uruchomienia okresowego potrzebny jest harmonogram z `WLB_RETRY_SCAN=1` po stronie GitLaba.

> **Uwaga o nazwie „INFRA-75”:** to **nie** ticket Jira i **nie** nazwa kodu — skrót z planu WP4
> oznaczający właśnie kategorię `infra` („INFRA” w `ci/ci_failures.py`, ponowienie w
> `.github/workflows/ci-retry.yml`). Kody 124/137 zwraca `ci/guard.sh` (timeout lub 137 o niejednoznacznej przyczynie), więc nie są
> identyfikatorem ticketu.

## cancelled

**Anulowane.** Nowszy commit w PR przerwał poprzedni przebieg (`cancel-in-progress`) albo ktoś
anulował go ręcznie. Nic nie trzeba robić, liczy się najnowszy przebieg.
Jeśli nie chcesz przerywać długiego etapu 5, wypychaj zmiany dopiero po jego zakończeniu.

## code-scanning

**Publikacja SARIF w GitHub Code scanning (job „3r. Publikacja Code scanning”, #257).**
Etap 3 zapisuje raporty `semgrep` i `checkov`, a osobny job wysyła je do zakładki *Security → Code
scanning* (kategorie `semgrep` i `checkov`). PR-y dostają adnotacje w diffie, a alerty mają historię
i triage.

**Polityka: raport, nie druga bramka.** Znaleziska blokuje wyłącznie `ci/security.sh` (job
„3. Security & compliance”), z tymi samymi regułami co dotąd. Code scanning nie dodaje drugiego progu
podatności i nie jest wymaganym sprawdzeniem reguł ochrony gałęzi. Job publikacji jest za to
**kontrolą infrastrukturalną**: jeśli raport nie dotarł (brak, niepoprawny albo odrzucony), „Gotowe do
code review” jest czerwone, bo zielony wynik bez publikacji byłby fałszywym „czysto”.

Trzy wyniki są rozdzielone i każdy ma własne miejsce w podsumowaniu przebiegu:

| Co się stało | Gdzie widać | Stan |
|---|---|---|
| skan wykrył problem | job 3 czerwony, tabela „Raporty SARIF” | `findings` — raport i tak jest publikowany |
| skaner zwrócił kod 0, ale raport ma aktywne wyniki (np. soft-fail lub próg w konfiguracji narzędzia) | job 3 zielony, tabela „Raporty SARIF” | `findings` — tylko alert w Code scanning (semgrep z `--error` przy aktywnych wynikach zwraca 1, niezależnie od severity) |
| skaner nie wykonał analizy (awaria, timeout, brak/uszkodzony raport) | job 3 czerwony, tabela „Raporty SARIF” | `error` / `not_run` — **niczego nie publikujemy**; brak raportu nie zamyka starych alertów |
| raport nie został dostarczony | job 3r czerwony, tabela „Publikacja Code scanning” | `failed` / `cancelled` |

Stany skanera (`ci/sarif_report.py`): `clean` (kod 0, brak aktywnych wyników), `findings` (aktywne
wyniki), `error` (kod ≥ 2, niespójny kod wyjścia lub raport odrzucony przez walidator), `not_run`
(brak `build/sca/<narzędzie>.exit`, np. skaner zabity przez strażnika). Raport jest też `error`, gdy
skaner zgłosił w nim notyfikację `level: error` (analiza niekompletna) — nawet przy kodzie 0 i zerze
wyników nie publikujemy wtedy pustego zamiennika. Stany publikacji: `processed` (krok „Potwierdzenie
przetworzenia” odczytał z API terminalny status `complete` dla konkretnego `sarif-id`; sam zielony
`upload-sarif` nie wystarcza, bo po własnym limicie oczekiwania akcja tylko ostrzega), `failed`
(upload nieudany albo status `failed`/`pending` po terminie 5 minut), `cancelled`,
`pending` (brak terminalnego statusu w terminie — blokuje), `unsupported` (kontekst bez publikacji — niżej). Wyniki wyciszone w kodzie (`# nosemgrep`,
`checkov:skip`) nie liczą się do `findings` i **nie są publikowane**: GitHub ignoruje pole SARIF
`suppressions` i pokazałby je jako otwarte alerty, choć bramka ich nie liczy, a uzasadnienie jest w
kodzie. Ich liczbę podaje manifest (`suppressed_count`).

**Konteksty zdarzeń.** SHA i ref analizy pochodzą z kontekstu przebiegu, nigdy z raportu.

| Zdarzenie | Publikacja |
|---|---|
| `pull_request` (także fork i Dependabot) | tak — ref `refs/pull/N/merge`; GitHub przyjmuje upload z `pull_request` mimo tokena tylko do odczytu |
| `push` do `main`, `schedule`, `workflow_dispatch` | tak — ref gałęzi |
| `merge_group` | `unsupported` — ref kolejki znika po scaleniu, a analiza kolejki nie może uchodzić za wynik `main` |
| przebieg `dependabot[bot]` poza `pull_request`, także `push` commitu jego autorstwa (squash-merge) | `unsupported` — token tylko do odczytu |

W kontekście `unsupported` job kończy się sukcesem z jawnym powodem w podsumowaniu, a raporty
(po eksporcie) zostają w artefakcie `code-scanning-sarif`. Nie obchodzimy odmowy tokena przez PAT,
`pull_request_target` ani `workflow_run`.

**Uprawnienia.** `security-events: write` ma wyłącznie job 3r. Nie uruchamia on skryptów z repo,
lokalnych actions ani instalacji: pobiera artefakt `code-scanning-sarif` z tego samego przebiegu,
sprawdza, że manifest wskazuje ten sam przebieg i SHA (`run_id`, `sha`), robi checkout bez zapisanych
poświadczeń (tylko do mapowania ścieżek i fingerprintów), wywołuje `upload-sarif` i odpytuje API o status
przetworzenia (`curl` + `jq`). Job skanujący zostaje tylko do odczytu. Pilnuje tego test
`tests/unit/test_code_scanning_workflow.py`, który także wykonuje skrypty kroków joba 3r.

**Zakres ochrony eksportu (prywatność).** Repozytorium jest publiczne: kod, logi CI i artefakty może
czytać każdy zalogowany użytkownik, a Code scanning — osoby z uprawnieniami do alertów. Skanery
widzą dopasowany kod, więc przy `p/secrets` mogłyby wynieść wykryty sekret poza historię Git.
Ustalony zakres:

| Kanał | Co trafia | Ochrona |
|---|---|---|
| Code scanning i artefakt `code-scanning-sarif` | raport po `export_sarif` | **jawny schemat (allowlista pól)**: reguły narzędzia, `ruleId`, poziom, `uri` + linie/kolumny, `partialFingerprints`. Treść wyniku (`message`) zastąpiona tekstem reguły (semgrep wkleja w nią dopasowane metazmienne); bez `snippet`, `contextRegion`, `relatedLocations`, `codeFlows`, `fingerprints`, `properties`; notyfikacje narzędzia tylko z identyfikatorem |
| artefakt `security-reports` | `build/sca/` **bez `*.sarif`** | surowe SARIF nie opuszczają runnera |
| log joba 3 | semgrep: tylko `reguła plik:linia`; bandit: `plik:linia test poziom`; checkov `--compact` (bez bloków kodu) | stdout semgrepa idzie do `/dev/null` |
| manifest, podsumowanie, `GITHUB_OUTPUT` | liczniki, wersje, skróty, powody błędów | nigdy treść raportu |

Testy z sekretem-canary (`tests/unit/test_sarif_report.py`) wstawiają go w pola spoza allowlisty i w
treść wyniku; nie może się pojawić w żadnym z kanałów. Pełną treść znaleziska (z kodem) zobaczysz
lokalnie: `make security` albo w kodzie pod wskazaną linią. Wykryty sekret trzeba unieważnić —
usunięcie pliku nie usuwa go z historii Git. Do repozytorium nie wolno wkładać danych badaczy.

**Powtarzalność.** Manifest (`manifest.json` w artefakcie) wiąże raporty z `run_id`, `run_attempt`, SHA i
refem oraz zapisuje wersję skanera, skrót każdego publikowanego pliku (`sha256`, sprawdzany w jobie 3r)
i `sarif_rules_metadata_digest` — skrót **metadanych** reguł z SARIF. To nie jest dowód wersji
implementacji reguł: semgrep pobiera zestawy `p/*` z rejestru, więc ten sam SHA repo może po czasie dać
inny wynik, a zmiana wzorca przy tych samych metadanych nie zmieni skrótu; zestaw deskryptorów checkova
zależy od zgłoszonych wyników. Ponowienie joba 3r publikuje ten sam raport; nowy skan (z bieżącymi
regułami) to nowy przebieg etapu 3.

**Ograniczenia skanu.** Liczba reguł nie mówi, ile plików zbadano. Semgrep pomija domyślnie m.in. katalogi
`tests/` i `build/` oraz pliki, których nie sparsuje (notyfikacje `warning` w raporcie: np. szablony
Jinja/Ansible, część skryptów powłoki). Checkov `--framework secrets` w używanej wersji nie zgłasza
checków — sekrety pokrywają gitleaks (etap 1) i semgrep `p/secrets`. Dlatego etap 3 ma sprawdzenie
**„Kontrakt SARIF na przypiętych skanerach”**: te same wersje semgrep i checkov skanują
`tests/fixtures/sarif-contract/` (celowy sekret-canary i workflow z `write-all`), a `prepare` musi dać
`findings` z oczekiwanymi regułami, bez canary w publikowanym SARIF, manifeście i logu. Po aktualizacji
narzędzia czerwony kontrakt oznacza zmianę formatu wyjścia albo pokrycia — zbadaj przed podbiciem.
Walidator przyjmuje jawny podzbiór SARIF 2.1.0 używany przez te dwa narzędzia (dokładne nazwy
narzędzi, jeden przebieg, limity rozmiaru i zagnieżdżenia), nie deklaruje pełnej zgodności ze schematem.

### Co zrobić

1. **Job 3 czerwony, w tabeli `findings`.** Zwykła ścieżka [test](#test): popraw kod albo uzasadnij
   wyjątek. Alert w Code scanning jest tym samym znaleziskiem z historią.
2. **`error` / `not_run`.** Skaner nie dał wiarygodnego wyniku (także: notyfikacja `level: error`, czyli
   analiza niekompletna). Sprawdź log kroku skanera
   (`build/sca/<narzędzie>.exit`, `reason` w manifeście). Nie podkładaj pustego raportu.
3. **Job 3r `failed` / `pending`.** Status `forbidden` (401/403) przy odczycie statusu przetwarzania to brak
   uprawnień, nie sukces; `unavailable` (429/5xx) i `pending` — usługa GitHuba nie potwierdziła w terminie.
   Etap 3 nie jest powtarzany: „Re-run failed jobs” uruchamia tylko job 3r, który
   publikuje **ten sam** artefakt z tego przebiegu (nie skanuje od nowa). Powtarzający się błąd
   uprawnień (403) albo odrzucenie SARIF zgłoś jako issue; nie dopisuj `continue-on-error`.
4. **Brak adnotacji w PR.** Adnotacja pojawia się tylko dla wyniku w zmienionych liniach i gdy
   gałąź bazowa ma analizę tej samej kategorii. Wynik poza diffem sprawdzaj w rekordzie analizy:
   `gh api repos/{owner}/{repo}/code-scanning/analyses --jq '.[] | {category, ref, commit_sha, results_count}'`.

**Triage.** Alerty przegląda właściciel repozytorium (tymczasowo; docelowo zespół bezpieczeństwa).
Zamknięcie alertu jako *false positive* / *won't fix* wymaga komentarza z uzasadnieniem; wyciszenie w
kodzie (`# nosemgrep: <reguła>`, `# checkov:skip=<id>: <powód>`) zawsze z powodem. Termin reakcji
na nowy alert ustala właściciel projektu (do potwierdzenia w #257).

## actions-pins

**Polityka GitHub Actions (#258).** Repozytorium wymaga `allowed_actions=selected`
(`github_owned_allowed=true`, `verified_allowed=false`, `patterns_allowed=[]`) oraz
`sha_pinning_required=true` (ustawienia API zaktualizowane 2026-12-30). Akcje należące do GitHub
(`actions/*`, `github/codeql-action/*`) muszą być przypięte do pełnego 40-znakowego SHA commitu;
zalecany jest komentarz `# vX.Y.Z` dla czytelności i aktualizacji Dependabota (`.github/dependabot.yml:4-9`),
ale `ci/check_actions_pins.py` nie wymusza komentarza.

**Kontrola w etapie 1 (`ci/check_actions_pins.py`).** `actionlint` nie wymusza pinowania do SHA,
dlatego etap 1 (`ci/lint.sh`) uruchamia osobny check offline na wszystkich plikach
`.github/workflows/*.yml` i `*.yaml` (`jobs.<id>.uses` oraz `jobs.<id>.steps[*].uses`).
Dla reusable workflows (`jobs.<id>.uses`) check wymaga pełnego SHA tak samo jak dla akcji —
jest więc celowo surowszy niż polityka platformy GitHub.
Ograniczenie AST: check nie rozwija klucza merge YAML (`<<: *anchor`).

```bash
python3 ci/check_actions_pins.py --root .
```

Kody wyjścia: `0` — wszystkie wpisy poprawne (pełny 40-znakowy mały hex SHA, ścieżka `./` albo
`docker://<obraz>@sha256:<64 hex>`), `1` — znaleziono nieprzypięty lub niepoprawny wpis `uses:`,
`2` — błąd argumentów, brak katalogu `.github/workflows/` lub błąd parsowania YAML.

**Dodawanie nowego wydawcy do `selected-actions`.**
1. Uzasadnij w opisie PR, dlaczego nie wystarczają akcje GitHub-owned ani prosty krok w skrypcie.
2. Przypnij nową akcję do pełnego 40-znakowego SHA (zalecany komentarz `# vX.Y.Z`) i zweryfikuj minimalne `permissions:`.
3. Właściciel repozytorium dopisuje jawny wzorzec (np. `org/akcja@*`, nie `*`) do `patterns_allowed`:
   `PUT /repos/xWuWux/wlb-golden-image/actions/permissions/selected-actions`.
   *(Uwaga wg dokumentacji GitHub REST API: `patterns_allowed` dotyczy wyłącznie repozytoriów publicznych —
   przy zmianie widoczności repozytorium na prywatne ta procedura przestanie działać.)*
4. Sprawdź przebieg `ci.yml` oraz zachowanie aktualizacji w Dependabot.

## dependabot-sca

**Stage 3 SCA rzuca CVE, którego łata jest już na `main`.** PR Dependabota (lub dowolny inny bot)
utworzony przed scaleniem fixu widzi starszy lockfile i failuje osv-scanner. Objaw: w „Diagnozie
przebiegu" kategoria `test`, błąd `BŁĄD: SCA: podatności zależności (osv-scanner)`, a w tabeli CVE
kolumna „Fixed Version" jest niższa lub równa wersji na `main`.

1. Potwierdź, że fix jest na `main`:
   ```bash
   git fetch origin --prune
   git checkout main && git pull --ff-only
   rg -n "<pakiet>" envs/python/environment.lock.yml envs/python/environment.yml
   ```
   Jeśli wersja na `main` jest starsza niż „Fixed Version" z tabeli CVE — fix nie istnieje. Najpierw
   utwórz `fix/<pakiet>-cve-<wersja>`, scal, a potem wróć do tej procedury.

2. Znajdź gałąź PR i pobierz ją lokalnie:
   ```bash
   gh pr list --state open --author "app/dependabot" \
     --json number,title,headRefName
   git fetch origin <headRefName>:pr-<num>
   git checkout pr-<num>
   ```

3. Zrebase'uj na `main` i zweryfikuj lokalnie:
   ```bash
   git rebase origin/main
   python3 ci/sca_requirements.py envs/python/environment.lock.yml build/sca/requirements.txt
   grep -n "^<pakiet>==" build/sca/requirements.txt
   osv-scanner scan source --no-resolve --format markdown \
     -L envs/r/renv.lock -L build/sca/requirements.txt
   ```
   Oczekiwane: wersja pakietu zgodna z `main`, „No issues found". Alternatywnie pełny Stage 3:
   `./ci/guard.sh --name "3. Security" --timeout 25m --memory auto -- ci/security.sh`.

4. Wypchnij z `--force-with-lease` (bezpieczne dla gałęzi Dependabota) i obserwuj CI:
   ```bash
   git push --force-with-lease origin pr-<num>:<headRefName>
   gh pr checks <num> --watch
   ```

5. Po zielonym CI wyczyść lokalną gałąź: `git checkout main && git branch -D pr-<num>`.

**Pułapki.** `git push --force` bez `--with-lease` nadpisuje bez sprawdzenia — zawsze z `--with-lease`.
Cherry-pick zamiast rebase tworzy duplikat commitu fixującego i po scaleniu PR wywoła konflikt na
`main`. `build/sca/requirements.txt` to artefakt — ręczna edycja nie przetrwa, fix musi trafić do
`envs/python/environment.lock.yml`. PR już merge'owany z `main` nie wymaga rebase — sprawdź
`git log origin/main..HEAD` (jeśli puste, gałąź ma już wszystko).

**Case study: PR #103 (2026-10-20).** Dependabot `actions/upload-artifact 7.0.1 → 7.0.2` zablokowany
przez 3 CVE w `aiohttp 3.14.3` (GHSA-2g87 8.7, GHSA-494j, GHSA-5wr8 8.2). Fix już na `main` w commicie
`503a0d0` (PR #119, `fix/aiohttp-cve-3144`). Naprawa: `git rebase origin/main` + `push --force-with-lease`.
Czas z runbookiem: ~8 min (wcześniej ~30 min diagnozy).

**Kiedy nie stosować.** CVE jest świeże, a fixu nie ma na `main` — utwórz PR z bumpem zależności.
Zależność zablokowana constraint w `pyproject.toml` — wymaga zmiany constraint-u. Podatności w
`renv.lock` — `renv::update()`, inne pliki. Podatności w pakietach conda — `conda update` + `conda-lock`.

### Macierz kontraktów etapu 4b (#340)

`make mutation` publikuje wynik każdej pary w `build/mutation/contracts.json`.
Przy czerwonym wyniku znajdź logi `<kontrakt>.<mutacja>.<konsument>.{base,mutant}.log`.
Popraw najpierw baseline lub selektor. Przy `survived` sprawdź osiągalność zmienionego
fragmentu i niezależną asercję efektu. Błąd procesu, timeout i pominięty test blokują bramkę.
Wynik wymagany dla każdego pliku macierzy to 100% par. Zakres i odpowiedzialność opisuje
[macierz kontraktów](mutation-abstractions.md).

## Telemetria testów niestabilnych (flaky) — Phase 1 (#349)

W ramach Phase 1 procesu zarządzania testami niestabilnymi (#349) potok CI zbiera ustrukturyzowane wyniki per-test z etapu 4 (testy jednostkowe bats i pytest) oraz etapu 5 (akceptacja VM).

1. **Gdzie leżą artefakty:**
   - W każdym przebiegu CI job `unit` zapisuje `build/ci-logs/flaky.json` i publikuje go jako artefakt `test-results-<attempt>` (retencja 90 dni).
   - Surowe raporty JUnit XML (`build/test-reports/bats/report.xml`, `build/test-reports/pytest.xml`) są publikowane jako artefakt `test-reports` (retencja 14 dni).
   - W podsumowaniu joba GitHub Actions (`Step Summary`) generowana jest tabela z liczbą testów, passed, failed, skipped oraz szczegółami ewentualnych błędów.

2. **Czego NIE robi Phase 1:**
   - **Brak kwarantanny testów:** na tym etapie żaden test nie jest wyciszany ani pomijany; kwarantanna i polityka wygaszania wejdą w kolejnych fazach po zebraniu danych bazowych (baseline).
   - **Brak zmian w bramkach wdrożeń:** wszystkie dotychczasowe bramki jakościowe i bezpieczeństwa pozostają bez zmian.

3. **Lokalne generowanie raportu:**
   ```bash
   make unit
   python3 ci/flaky_report.py collect --reports build/test-reports --out build/ci-logs/flaky.json
   ```

### Property-based testing etapu 4 (#351)

Testy właściwościowe Hypothesis działają w istniejącym etapie 4, bez osobnego joba:

```bash
python3 -m pytest -q tests/unit/test_verify_platform_images_properties.py tests/unit/test_image_identity_properties.py
```

Zakres: walidator manifestu wydania (`verify_platform_images`) oraz parser/walidator tożsamości OS
(`image_identity`). Profile Hypothesis są w `tests/conftest.py`: `ci` = 50 przykładów, `deadline=None`
(I/O na współdzielonym runnerze nie może dawać fałszywego `DeadlineExceeded`); `dev` = 15 przykładów,
`deadline=5000`. Profil wybiera `CI` albo `HYPOTHESIS_PROFILE`.
Testy mają własność idempotencji, niezależności kolejności, wykrywania zmiany payloadu/wersji/base,
odrzucania brakujących/nadmiarowych/pustych/symlinkowanych obrazów oraz fail-closed dla dowolnego kształtu i uszkodzonego tekstu JSON.

Przy czerwonym wyniku Hypothesis wypisuje zminimalizowany kontrprzykład. Odtwarzanie:

1. seed z logu — to samo wywołanie pytest, które wykonuje `ci/unit.sh` (`python_tests`),
   z jawnym profilem CI i seedem:
   ```bash
   CI=1 HYPOTHESIS_PROFILE=ci coverage run --branch \
     --data-file=build/coverage/.coverage \
     --include='ci/*.py,ansible/roles/tljh/files/*,ansible/roles/storage/files/wlb-export-snapshot,ansible/roles/monitoring/files/wlb-health' \
     -m pytest -q -p no:cacheprovider --hypothesis-seed=<seed_z_logu> \
     tests/unit/test_verify_platform_images_properties.py
   ```
   Dla lokalnego profilu `dev` użyj `HYPOTHESIS_PROFILE=dev` bez `CI=1`.
2. dekorator wygenerowany przez Hypothesis: dodaj `@reproduce_failure(...)` nad daną funkcją testową.

Lokalna baza `.hypothesis/` jest ignorowana przez Git; w CI nie polega na trwałości bazy.
Budżet: lokalnie oba pliki ~0,3 s, w CI ~1,4 s dla 50 przykładów; nowe własności nie mogą
wydłużać etapu 4 bez świadomej zmiany profilu.
