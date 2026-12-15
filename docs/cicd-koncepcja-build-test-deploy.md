# CI/CD WLB ideowo: które elementy potoku odpowiadają jakim etapom

**Dla kogo:** każdy, kto chce zrozumieć *po co* jest każdy etap potoku, bez wchodzenia w komendy.
**Warstwa techniczna:** szczegóły „co dokładnie uruchamia który etap" są w [`testy-pipeline.md`](testy-pipeline.md)
i [`runbooks/RB-etapy-ci.md`](runbooks/RB-etapy-ci.md); diagnostyka awarii — w [`ci-runbook.md`](ci-runbook.md).

---

## 1. Punkt wyjścia: klasyczne „build → test → deploy"

Typowy potok CI/CD ma trzy myślowe fazy:

- **Build** — zbuduj artefakt z kodu źródłowego.
- **Test** — udowodnij, że artefakt jest poprawny i bezpieczny.
- **Deploy** — wprowadź artefakt do użytku.

W praktyce dochodzi czwarta, często zlewana z deployem: **Release** — zapakuj artefakt tak, żeby dało się
go zaufać, odtworzyć i wydać. WLB ma wszystkie cztery, tylko rozpisane na więcej etapów (0–6b) niż zwykła
aplikacja. Ten dokument pokazuje, **który etap WLB realizuje którą ideę**.

## 2. Co właściwie budujemy (to zmienia sens wszystkiego)

WLB **nie buduje aplikacji** — buduje **złoty obraz maszyny wirtualnej** (golden image, plik `.qcow2`) dla
wirtualnych laboratoriów badawczych. To przesuwa znaczenie każdej fazy:

| Pojęcie | W zwykłej aplikacji | W WLB |
|---|---|---|
| **Artefakt** | binarka / kontener / paczka | **obraz VM** (`.qcow2`) z całym środowiskiem badawczym |
| **Build** | kompilacja | **upieczenie obrazu** przez Packer + Ansible |
| **Test** | testy jednostkowe/integracyjne kodu | + **uruchomienie obrazu w VM** i sprawdzenie kryteriów akceptacji, bezpieczeństwa, zgodności |
| **Deploy** | wdrożenie usługi | **postawienie laboratorium** z wydanego obrazu (często poza potokiem — robi to operator) |

Ponieważ artefaktem jest całe środowisko badaczy (dane, izolacja, zgodność, odtwarzalność), **faza „test"
jest w WLB wyjątkowo rozbudowana** — stąd tyle etapów.

## 3. Mapa: etapy WLB → fazy build/test/deploy

### 🔨 BUILD — „czy z przepisu powstaje obraz?"

Idea: z przepisu (Packer + role Ansible) ma deterministycznie powstać obraz.

| Etap | Pytanie, na które odpowiada | Element |
|---|---|---|
| **0. Net-preflight** | Czy w ogóle dociągniemy źródła komponentów (apt/pip/GitHub/…)? | `ci/net-preflight.sh` |
| **1. Lint, format, sekrety** | Czy przepis jest poprawnie napisany i nie wyciekają w nim sekrety? | `ci/lint.sh` |
| **2. Build test** | Czy przepis się „składa" (składnia Packera/Ansible, cloud-init, reguły sieci)? | `ci/build-check.sh` |
| **5a. Budowa bazy** | Właściwe **upieczenie** obrazu bazowego na runnerze KVM. | `ci/integration.sh build-base` |

> Etapy 0–2 to tani „build check" bez uruchamiania VM; dopiero **5a** faktycznie buduje obraz (drogie: na
> GitLabie tylko na chronionych refach, na GitHubie w `main`/harmonogramie lub PR z etykietą `run-integration`).

### 🧪 TEST — „czy obraz jest poprawny i bezpieczny?"

Idea: zanim obraz trafi do badaczy, musi przejść przez kolejne, coraz mocniejsze dowody poprawności.

| Etap | Pytanie, na które odpowiada | Element |
|---|---|---|
| **3. Security & compliance** | Czy nie ma podatności, złych licencji, luk hardeningu? | `ci/security.sh` |
| **3.5. Kontrakty obrazu** | Czy obraz loguje i udostępnia dokładnie to, co deklaruje? | `ci/observability.sh` |
| **4. Testy jednostkowe** | Czy logika narzędzi potoku (skrypty CI) działa i jest pokryta? | `ci/unit.sh` |
| **4b. Testy mutacyjne** | Czy testy **naprawdę** sprawdzają to, co deklarują (a nie tylko zielenią)? | `ci/mutation.sh` |
| **4c. Detekcja niestabilności** | Czy testy są stabilne, czy „flaky" (zależne od kolejności/stanu)? | `ci/flaky_detect.py` |
| **4d. Modele wydania** | Czy decyzja o wydaniu/eksporcie zgadza się z dowodem formalnym (Lean)? | `make formal-logic` |
| **5. Integracja** | **Odpal obraz w VM** i sprawdź kryteria akceptacji, migrację, SIEM. | `ci/integration.sh` |
| **6a. Benchmarki** | Czy obraz startuje i działa w założonym budżecie wydajności? | `ci/perf.sh` |

> To jest „serce" WLB: **5. Integracja** jest testem end-to-end obrazu (realna VM), a 3/3.5/4/4b/4c/4d to
> warstwy dowodu *zanim* zapłacimy za budowę i uruchomienie VM.

### 📦 RELEASE — „zrób z obrazu wydanie, któremu można zaufać"

Idea: wydanie to **opieczętowany, odtwarzalny** artefakt — nie samo „działa u mnie".

| Element | Pytanie, na które odpowiada |
|---|---|
| `ci/release.sh` (metadane/SBOM/`SHA256SUMS`) + `ci/gitlab_release.sh` (publikacja); job `release`, tag `v*` | Czy obraz ma proweniencję, SBOM (SPDX), changelog i sumy, i czy jest opublikowany (GitLab Release + Generic Package Registry; upload qcow2 domyślnie wyłączony `WLB_RELEASE_UPLOAD_QCOW2=0`)? |

> Release jest **osobny od deploy**: najpierw powstaje zaufana paczka, dopiero potem ktoś ją wdraża.

### 🚀 DEPLOY — „postaw działające laboratorium"

Idea: z wydanego obrazu powstaje realne środowisko dla badaczy.

| Element | Pytanie, na które odpowiada |
|---|---|
| **6b. Wdrożenie tymczasowe** (docelowo Proxmox) | Czy z obrazu da się postawić działające laboratorium (test wdrożeniowy)? |
| Provisioning laboratoriów (operator, poza potokiem) | Właściwe postawienie laboratorium z wydanego obrazu. |

> W WLB deploy jest **częściowo poza potokiem** — bo artefaktem jest obraz, a nie usługa, którą CI samo
> utrzymuje w ruchu. Potok dowozi *zaufany obraz*; postawienie laboratorium to krok operatora.

## 4. Elementy przekrojowe (nie należą do jednej fazy)

Te mechanizmy obsługują **cały** potok, niezależnie od fazy:

| Element | Idea |
|---|---|
| **Bramka merge** (GitHub: „Gotowe do code review"; GitLab: `only_allow_merge_if_pipeline_succeeds`) | Nic nie wchodzi do `main`, dopóki wymagane fazy nie są zielone. (Joby `allow_failure:true` nie blokują; na GitLab Free bramka nie wymusza aprobaty recenzenta — to osobna bramka CI #59.) |
| **Strażnik** (`ci/guard.sh`) | Każdy ciężki krok ma limit czasu i pamięci; awaria kroku nie zabija runnera, tylko sam krok. |
| **Retry** (`ci/ci_failures.py`) | Odróżnij **awarię infrastruktury** (ponów raz) od **błędu kodu** (nie ponawiaj — powtórzy się). |
| **Telemetria potoku** (`ci/ci_telemetry.py`) | Mierz czasy i wyniki jobów, żeby widzieć **trend** (czy coś stopniowo spowalnia), a nie zgadywać. |
| **Co się uruchamia** (`ci/changes.sh`) | Nie każdy push potrzebuje pełnego potoku — zmiana decyduje, które drogie etapy (5/6) się odpalą. |
| **Parytet dual-run** (`ci/dual_run_parity.py`) | W trakcie migracji ten sam potok biegnie na GitHub i GitLab i musi być **zgodny z kontraktem parytetu** — kontrakt dopuszcza asymetrie platform (`gl_rules_gated`, `github_only` dla 3r/ready, 3 joby observability↔1), nie 1:1 każdego statusu. |

## 5. Dlaczego WLB ma więcej etapów niż zwykłe „build-test-deploy"

1. **Artefaktem jest całe środowisko badawcze**, nie aplikacja — więc „test" to nie tylko kod, ale
   bezpieczeństwo, zgodność, hardening, kontrakty obrazu i realne uruchomienie VM.
2. **Odtwarzalność i zaufanie** są wymagane (dane badaczy, audyt) — stąd osobna faza release z proweniencją,
   SBOM i sumami kontrolnymi.
3. **Dowód zamiast obietnicy** — mutacje (4b) sprawdzają testy, Lean (4d) dowodzi decyzji wydania; to warstwy
   „czy naprawdę", nie tylko „czy zielono".
4. **Migracja dwuplatformowa** — przez okres przejściowy potok działa na dwóch platformach (parytet), co dokłada
   elementy przekrojowe (mostek statusów, parytet).

## 6. Jedno zdanie na fazę

- **Build** (0,1,2,5a): *z przepisu powstaje obraz.*
- **Test** (3,3.5,4,4b,4c,4d,5,6a): *obraz jest udowodniony — bezpieczny, poprawny, wydajny.*
- **Release** (`release`): *obraz staje się zaufanym, odtwarzalnym wydaniem.*
- **Deploy** (6b + operator): *z wydania powstaje działające laboratorium.*
- **Przekrojowe** (bramka, strażnik, retry, telemetria, parytet): *potok jest szczelny, odporny i mierzalny.*

---

**Zobacz też:** [`testy-pipeline.md`](testy-pipeline.md) (przepływ i szczegóły etapów),
[`runbooks/RB-etapy-ci.md`](runbooks/RB-etapy-ci.md) (co robi każdy etap i czego wymaga),
[`ci-runbook.md`](ci-runbook.md) (co robić, gdy pada), [`runbooks/RB-cutover-gitlab.md`](runbooks/RB-cutover-gitlab.md)
(migracja na GitLab jako źródło prawdy).
