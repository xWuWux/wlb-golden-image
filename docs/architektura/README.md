# Architektura WLB — indeks

| | |
|---|---|
| **Data aktualizacji** | 2026-12-22 |
| **Wersja bazowa** | `origin/main` @ `bb9aa622a8be6069a89ace20941d5f2832b75c13` |
| **Właściciel aktualizacji** | zespół platformy (`[Do potwierdzenia]` imiennego opiekuna) |

Dokumentacja architektury i cyklu życia Wirtualnego Laboratorium Badawczego (koordynowane z **#226**).
Każdy element diagramowany jest osobno, w typie dobranym do tego, co pokazuje (zachowanie →
`sequenceDiagram`/`flowchart`/`stateDiagram`; struktura → `classDiagram`/komponenty). Spójność daje
ten indeks oraz przekrojowy dokument [`../architektura-wlb.md`](../architektura-wlb.md). Wszystkie diagramy renderują się na GitHub.

## Elementy

| Element | Dokument | Stan |
|---|---|---|
| **Śluza wyjściowa (eksport danych)** | [`sluza-eksportu.md`](sluza-eksportu.md) | gotowe (Etap 1; uzupełnione o `wlb-export`) |
| Śluza wejściowa (import `/sluza-in`) | _planowane_ | brak implementacji w repo (`README.md:45`) |
| **Cykl wydania obrazu** (źródła → baza → 5 wariantów → dual-run GH/GL → pierwszy boot; luki `#71`/`#224`) | [`cykl-wydania-obrazu.md`](cykl-wydania-obrazu.md) | częściowe (luki `#71`/`#224`) |
| Utworzenie Laboratorium (wydanie → VM → montowania → konto uNN → sesja) | przekrojowo: [`../architektura-wlb.md`](../architektura-wlb.md) (szczegółowy diagram _planowane_) | częściowe |
| Model domenowy (`classDiagram`: projekt, osoba, konto, VM, sesja, wniosek, decyzja, wydanie) | przekrojowo: [`../architektura-wlb.md`](../architektura-wlb.md) (rozszerzony opis _planowane_) | częściowe |
| Diagram komponentów platformy + słownik ról + mapa źródeł | przekrojowo: [`../architektura-wlb.md`](../architektura-wlb.md) (pełny inwentarz usług zewn. `#224` _planowane_) | częściowe |

## Zasady

- Każdy krok oznaczony: **DZIAŁA w CI/DEV** / **zaproponowano** / **wymaga decyzji**; dla każdej ścieżki krytycznej — dowód (plik+symbol, test, ADR/decyzja) lub jawna luka.
- Dane syntetyczne. Każdy dokument ma datę, wersję bazową (commit) i właściciela aktualizacji; zmiana kontraktu/etapu/odpowiedzialności uruchamia przegląd odpowiedniego diagramu.
