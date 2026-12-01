# Materiał wejściowy do przeglądu #33: porównanie TRE

[Niezweryfikowane — poniższe cytaty są materiałem poddanym krytyce, nie ustaleniami raportu.]

Źródło: wiadomość użytkownika rozpoczynająca analizę śluzy w rozmowie, w której powstał
PR #392. Nie ma publicznego odnośnika do tej wiadomości. Utrwalono wybrane fragmenty
z zachowaniem ich brzmienia; zmieniono tylko układ Markdown i podział wierszy.
Nagłówki U1–U7 są identyfikatorami redakcyjnymi. To **nie jest** dokument
„Analiza wymagań platformy” z BP-VL-3.3 ani tekst zgłoszeń #20/#33.
Archiwum pozwala sprawdzić, co krytykuje [raport](33-airlock-przeglad-i-kontrprzyklady.md),
ale samo nie potwierdza twierdzeń o dostawcach lub wdrożeniu WLB.

## U1 — tabela Azure/WLB

> **Kluczowe różnice względem Waszej śluzy:**
>
> | Aspekt | Azure TRE Airlock | Wasza śluza (obecna) |
> |---|---|---|
> | Inicjacja | Jawny wniosek (Draft → Submit) | Umieszczenie pliku = automatyczny wniosek |
> | Kompletność pliku | Seal przy Submit (strukturalnie uniemożliwia dalszy zapis) | Heurystyka `fuser` + (dla katalogów) stabilność mtime |
> | Review | Dedykowana rola Airlock Manager + Review VM | Kontroler loguje się na VM jako admin |
> | Storage | Dwa konta storage + metadane stage (minimalne kopiowanie) | Kolejka lokalna na dysku VM |
> | Skan | Automatyczny malware | Brak (tylko SHA-256) |

## U2 — sześć priorytetów dla WLB

> 1. **Jawne inicjowanie eksportu** (wariant C z #33 / #20)
>    Badacz deklaruje „to jest gotowe” (`wlb-eksport` lub przycisk). Usługa roota dopiero wtedy kopiuje.
>    → Eliminuje problem Thunara / niedokończonych zapisów.
> 2. **Seal / immutable snapshot przy złożeniu wniosku**
>    Wzorowane na Azure TRE: po Submit plik nie może być już zmieniony.
>    U Was: po wykryciu gotowego pliku → natychmiast `mv` + zmiana uprawnień + obliczenie sumy → dopiero potem kolejka.
> 3. **Stabilność rozmiaru/mtime dla pojedynczych plików** (krótki fix)
>    Obecnie jest to realizowane dla katalogów. Minimalna zmiana w `wlb-sluza-out-mover`.
> 4. **Manifest wniosku** (login, UID, czas, SHA każdego pliku, opcjonalny opis celu/odbiorcy)
>    Już proponowane w #20 – narzędzie Kontrolera nie musi parsować logów.
> 5. **Rola Kontrolera bez full root**
>    Azure i Aridhia mają dedykowaną rolę Airlock Manager. obecnie Kontroler = admin platformy.
> 6. **Opcjonalnie: SDC / ACRO**
>    Na później – podczas implementacji metody automatycznego flagowania wyników, które mogą ujawniać jednostki.

## U3 — model jawnego wniosku

> | Model | Zalety | Wady | Gdzie używany |
> |---|---|---|---|
> | Skrzynka (umieszczenie = wniosek) | Proste dla badacza | Heurystyki kompletności, race conditions | Wasza obecna śluza |
> | Jawny wniosek + seal | Deterministyczna kompletność, audyt, miejsce na opis | Wymaga narzędzia/UI | Azure TRE, Aridhia, AWS DRTC, Our Future Health |

## U4 — Aridhia, osoby zatwierdzające

> - 4-eyes principle (dwie osoby muszą zatwierdzić).
> - Pełny audit trail (kto, kiedy, co, decyzja).

## U5 — Azure, audyt

> - Pełny audit + powiadomienia na każdym kroku.

## U6 — Google, porównanie dojrzałości

> | Środowisko | Mechanizm | Co warto podpatrzyć |
> |---|---|---|
> | **Google Cloud Secure Research Enclave** | Mniej gotowego „airlocku” – raczej NIST 800-171 + manual workflows | Głównie compliance + VPC isolation; mniej dojrzałego egress workflow niż Azure/AWS |

## U7 — pytanie o praktyki

> Czy wykorzystuje wszystkie powszechnie stosowane praktyki programistyczne?

Uwaga redakcyjna: „wariant C” w cytacie U2 oznacza jawny eksport w porównaniu użytkownika.
Osobna decyzja o zakresie **tego PR-a**, także oznaczona literą C, oznacza analizę i testy.
Te dwa oznaczenia pochodzą z różnych list i nie są tym samym wariantem.
