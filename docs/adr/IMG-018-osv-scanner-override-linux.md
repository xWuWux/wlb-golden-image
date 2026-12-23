# IMG-018: Pominięcie pakietu źródłowego `linux` w `osv-scanner` (`ci/osv-scanner-image.toml`)

* **Status:** Przyjęta
* **Data:** 2026-12-22 (wpis do rejestru; wdrożenie w kodzie: commit `d88fe01`, 2026-09-26, aktualizacja `cfb211e`, 2026-09-28)
* **Autorzy / decyduje:** `[Do potwierdzenia]`
* **Powiązania:** Zgłoszenia/PR: #2, #3, #14, #502 · Problem zewnętrzny: `google/osv-scanner#3105` · Pliki: ci/osv-scanner-image.toml:1-12, ci/integration.sh:590-595, ci/sbom.sh:7,34

## Kontekst i problem

`[Rekonstrukcja z ci/osv-scanner-image.toml:3-6 i commitu d88fe01]` Podczas skanu CVE pakietów systemowych obrazu (etap 5, `image-sca`) `osv-scanner` dopasowujący podatności dla pakietu źródłowego `linux` (`linux-libc-dev`, `linux-headers-*`, `linux-image-*`) zużywał ponad 6 GB pamięci (~4000 rekordów podatności jądra), co kończyło się zabiciem runnera GitHub Actions przez OOM (`google/osv-scanner#3105`, zgłoszenie `#2`).

## Rozważane opcje

`[Rekonstrukcja z ci/osv-scanner-image.toml:3-8]`
1. **Pełny skan pakietu źródłowego `linux` w `osv-scanner`** — nieprzewidywalne zużycie pamięci (>6 GB) i ubijanie runnera CI (`#2`).
2. **Wykluczenie nazwy źródłowej `linux` przez `[[PackageOverrides]]` w `ci/osv-scanner-image.toml`** — umożliwia skanowanie pozostałych pakietów systemowych obrazu bez OOM na runnerze CI.

## Decyzja

Pomijać pakiet źródłowy `linux` (pole `Source:` w `dpkg status`) w konfiguracji ci/osv-scanner-image.toml:9-12, przekazywanej do `osv-scanner scan source --no-resolve --config ci/osv-scanner-image.toml` w ci/integration.sh:595 oraz ci/sbom.sh:34. Podatności jądra mają być obsługiwane przez aktualizacje jądra w kolejnych wersjach obrazu (`ci/osv-scanner-image.toml:7`).

## Odstępstwo od specyfikacji

* **Czy stanowi odstępstwo:** `[Do potwierdzenia]` (brak w repozytorium cytatu ze specyfikacji zewnętrznej; jest to świadome ograniczenie techniczne narzędzia skanującego do czasu poprawki upstream `google/osv-scanner#3105`).
* **Uzasadnienie / cytat:** ci/osv-scanner-image.toml:3-8 (`TODO: usunąć override po poprawce zużycia pamięci w google/osv-scanner#3105`, analiza i pomiar w `#3`).

## Konsekwencje

* **Pozytywne:** przywrócony i stabilny skan `osv-scanner` dla pozostałych pakietów systemowych obrazu w etapie 5 bez OOM na runnerze CI (`#2`).
* **Negatywne / dług techniczny:** luki CVE dotyczące samego jądra (`linux-image-*`, `linux-headers-*`, `linux-libc-dev`) nie są raportowane przez `osv-scanner` w etapie 5. Konieczne jest okresowe sprawdzanie statusu `google/osv-scanner#3105` oraz usunięcie override'u po naprawie (`#3`).
* **Świadomie pominięte:** nie wdrażamy alternatywnego skanera wyłącznie dla CVE jądra w ramach tego wpisu (`[Do potwierdzenia]`).
* **Nie mylić z `ci/osv-scanner-source.toml` (#501):** tamten plik to osobny mechanizm etapu 3 (skan locków zależności, `ci/security.sh`) — czasowe wyjątki `[[IgnoredVulns]]` dla konkretnych identyfikatorów GHSA, z `ignoreUntil` najwyżej 90 dni i obowiązkowym zgłoszeniem w `reason`, pilnowane testem `tests/unit/test_osv_source_ignores.py`. Ten ADR dotyczy wyłącznie trwałego `[[PackageOverrides]]` dla źródłowego pakietu `linux` w skanie obrazu (etap 5).
