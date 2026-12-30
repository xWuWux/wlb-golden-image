# RB-09: Obsługa incydentów (awarie operacyjne, bezpieczeństwo, dane)

**Rola:** Administrator Platformy / Operator DevOps; eskalacja: Lider Laboratorium, IOD (dane osobowe)
**Odniesienia:** Regulamin §17.1, §22; IMG-007 (ciągłość audytu); `SECURITY.md` (zgłoszenia podatności); DoD Tier 4
**Zależności:** audyt/logowanie (`auditd`, SIEM/omfwd — IMG-007), storage/snapshoty (#19), kopia bazy huba (#8)

> Ten runbook jest **wspólnym punktem eskalacji** dla innych procedur. Odwołują się do niego:
> `docs/runbooks/RB-05-aktualizacja-i-rollback.md` (nieudana aktualizacja),
> `docs/runbooks/RB-07-odtworzenie-po-awarii.md` (nieudane odtworzenie),
> `docs/runbooks/RB-08-zamkniecie-laboratorium.md` (niepotwierdzony purge / zniszczenie klucza).
> RB-09 nie zastępuje tamtych procedur technicznych — przejmuje, gdy procedura zawodzi, gdy
> pojawia się podejrzenie naruszenia bezpieczeństwa, lub gdy zdarzenie dotyka danych osobowych.

## 1. Kiedy uruchomić RB-09

Uruchom ten runbook, gdy zachodzi którekolwiek:

| Klasa incydentu | Wyzwalacz | Procedura źródłowa |
|---|---|---|
| Nieudana aktualizacja obrazu | rollback nie przywraca działania / niespójny stan po aktualizacji | `RB-05` |
| Nieudane odtworzenie po awarii | wolumen `/workspace`, baza huba lub kolejka nie wstają wg procedury | `RB-07` |
| Niepotwierdzone trwałe usunięcie | przy zamknięciu labu purge lub zniszczenie klucza nie da się potwierdzić w terminie | `RB-08` |
| Awaria ścieżki audytu | SIEM niedostępny, kolejka logów zablokowana, `auditd` w stanie SUSPEND / pełny dysk | IMG-007 |
| Podatność / naruszenie bezpieczeństwa | potwierdzone zgłoszenie z `SECURITY.md`, podejrzenie dostępu nieuprawnionego, ominięcie izolacji lub śluzy eksportu | `SECURITY.md` |
| Incydent danych osobowych | podejrzenie wycieku lub nieuprawnionego dostępu do danych badacza/pacjenta | — (obowiązkowa eskalacja do IOD) |

Jeśli masz wątpliwość, czy zdarzenie jest incydentem — traktuj je jak incydent do czasu
klasyfikacji (krok 3). Niedoszacowanie jest tańsze niż utrata okna reakcji.

## 2. Zasada nadrzędna: najpierw zabezpiecz dowody

Zanim zaczniesz naprawiać, **zabezpiecz dowody** — inaczej naprawa zatrze ślad przyczyny:

1. Nie restartuj ani nie reinstaluj VM, dopóki nie zrobisz snapshotu stanu (storage, #19).
2. Zabezpiecz logi audytu. Audyt jest projektowany jako niezmienny (`auditd -e 2` przy
   `wlb_audit_immutable=true`); wywóz logów realizuje SIEM/omfwd (IMG-007). Skopiuj lokalne
   logi sesji i audytu poza VM **przed** jakąkolwiek zmianą.
3. Zanotuj czas (UTC), wyzwalacz, kto wykrył, stan huba i kolejki eksportu.
4. Zrzut śledczy procesu (tylko root, na żądanie — nigdy cyklicznie):
   `sudo wlb-incident-triage --pid PID [--with-files]`. Pełny zrzut (`ps`, `pstree`,
   `readlink /proc/PID/exe`, `ss`, a z `--with-files` także `lsof`) zapisuje się lokalnie
   w `/var/lib/wlb-incident/<UTC>-<PID>/snapshot.json` (katalog `0700`, plik `0600`, bez podążania
   za symlinkami). Do SIEM trafia wyłącznie zdarzenie `forensics.snapshot` (kto, kiedy, PID i UID
   procesu, wynik, flaga `files`, SHA-256 zrzutu) — bez nazw plików, argv i ścieżek.
   - `--with-files` stosuj tylko przy uzasadnionej potrzebie (np. podejrzenie otwartego pliku
     z danymi); nazwy plików to dane badacza — decyzja IOD o zakresie ich przetwarzania
     i udostępniania: **[Do potwierdzenia]**.
   - Retencja zrzutów w `/var/lib/wlb-incident` (czas przechowywania i usuwanie): **[Do potwierdzenia]**.
   - Kody wyjścia: `0` pełny zrzut, `1` częściowy (np. proces zniknął w trakcie), `2` błąd
     (argumenty, brak roota, brak procesu na starcie, błąd zapisu — bez zdarzenia).

> Kolejność jest odwrotna niż przy zwykłej awarii: w DR priorytetem jest przywrócenie usługi
> (RB-07), w incydencie bezpieczeństwa priorytetem jest **zabezpieczenie dowodu i powstrzymanie**
> przed przywróceniem. Jeśli obie potrzeby są naraz — zrób snapshot, potem przywracaj.

## 3. Klasyfikacja wagi

| Waga | Kryterium | Reakcja |
|---|---|---|
| Krytyczny | aktywny dostęp nieuprawniony, wyciek danych, ominięcie śluzy eksportu | natychmiastowe powstrzymanie (krok 4), eskalacja do Lidera i IOD bez zwłoki |
| Wysoki | utrata integralności audytu/DR, nieodwracalny stan przy zamknięciu labu (RB-08) | powstrzymanie, eskalacja tego samego dnia roboczego |
| Średni | pojedyncza nieudana aktualizacja/odtworzenie bez wpływu na dane | obsługa wg procedury źródłowej, zgłoszenie do rejestru |

Incydent dotykający danych osobowych jest **zawsze co najmniej Wysoki** i wymaga eskalacji do
IOD, niezależnie od oceny technicznej.

## 4. Powstrzymanie (containment)

Dobierz do klasy; wykonuj tylko kroki adekwatne i odwracalne tam, gdzie to możliwe:

- **Odciąć ekspozycję:** zawęź/wycofaj dostęp do huba (`HUB_ALLOWED_CIDR`), zatrzymaj sesje
  badaczy, jeśli trwa aktywne nadużycie.
- **Odciąć eksport:** wstrzymaj przetwarzanie kolejki eksportu (`WLB_EXPORT_QUEUE`), jeśli
  incydent dotyczy śluzy; nie usuwaj zawartości kolejki (dowód).
- **Nie niszcz danych:** przy incydencie związanym z zamknięciem labu (RB-08) **nie** kontynuuj
  purge ani zniszczenia klucza — eskaluj; stan ma pozostać wstrzymany, nie zamykaj sprawy jako
  zakończonej.
- **Audyt:** jeśli przyczyną jest zapełnienie/awaria ścieżki logów (IMG-007), zwolnij miejsce i
  wznów audyt wg decyzji IMG-007 dopiero po zabezpieczeniu dotychczasowych logów.

## 5. Eskalacja i powiadomienie

| Adresat | Kiedy |
|---|---|
| Lider Laboratorium | każdy incydent Wysoki/Krytyczny |
| IOD (Inspektor Ochrony Danych) | każdy incydent dotykający danych osobowych — **obowiązkowo**, bez zwłoki |
| Zespół bezpieczeństwa IP_CMC | podatność/naruszenie z `SECURITY.md` |
| Zgłaszający (jeśli zewnętrzny) | potwierdzenie przyjęcia wg `SECURITY.md` |

Eskalacja do IOD ma umocowanie w decyzjach dotyczących danych (m.in. IMG-006 — zamknięcie labu,
IMG-011 — tożsamość). Nie podejmuj samodzielnie decyzji o charakterze prawnym (zgłoszenie
naruszenia do organu nadzorczego) — to rola IOD.

## 6. Naprawa i przywrócenie

1. Usuń przyczynę źródłową (po zabezpieczeniu dowodów).
2. Przywróć usługę wg właściwej procedury: `RB-05` (aktualizacja/rollback) lub `RB-07`
   (odtworzenie po awarii).
3. Zweryfikuj integralność: baza huba spójna, kolejka eksportu nienaruszona, audyt wznowiony,
   egress wrócił do `deny + allowlista`.
4. Dla incydentu bezpieczeństwa — potwierdź, że wektor jest zamknięty (nie tylko objaw).

## 7. Po incydencie

- Wpisz incydent do rejestru (czas, klasa, waga, wyzwalacz, działania, przyczyna źródłowa,
  wnioski). Rejestr ryzyk/incydentów jest elementem governance platformy.
- Jeśli incydent ujawnił lukę w procedurze — zgłoś poprawkę do odpowiedniego runbooka lub ADR.
- Dla podatności z `SECURITY.md` — po wydaniu poprawki opublikuj advisory wg zasad ujawniania.

---

### Zgodność z SATRE

Ten runbook realizuje zdolność **2.6 Cyber Resilience** specyfikacji SATRE, w szczególności
pozycję **2.6.04 (Mandatory)** — istnienie procedury szybkiej reakcji na incydenty. Testowanie
procedury przez symulację (SATRE 2.6.05, Recommended) oraz pełny rejestr ryzyk (SATRE 1.3)
pozostają do uzupełnienia jako osobne pozycje governance.
