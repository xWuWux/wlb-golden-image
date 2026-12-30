# Przewodnik administratora: konta badaczy i administracja obrazem

Jak założyć i prowadzić konto badacza oraz jak administrować samym obrazem VM
Laboratorium. Opisuje **stan obecny** (MVP, Native Authenticator, konta stanowiskowe
`uNN` z [IMG-002](adr/IMG-002-model-kont-badaczy.md), Faza 1 z #102). Rejestr przypisań
osoba↔konto i procedura przekazania stanowiska nie są jeszcze wdrożone.

Powiązane: [pierwsze uruchomienie obrazu](pierwsze-uruchomienie.md) ·
[RB-05 aktualizacja i rollback](runbooks/RB-05-aktualizacja-i-rollback.md) ·
[kopia bazy huba](runbook-kopia-bazy-huba.md) ·
[eksport/kolejka śluzy](runbooks/RB-eksport-kolejka.md).

## Dwie role administracyjne

| | Administrator Platformy (IP_CMC) | Administrator Klienta Środowiska WLB |
|---|---|---|
| Kto | zespół platformy / opiekun obrazu | wyznaczona osoba po stronie jednostki badawczej |
| Gdzie działa | buduje i wdraża obraz, SSH do VM, `lab.env` | panel huba w przeglądarce |
| Zakres | pełny nad obrazem i wdrożeniem | **ograniczony** (patrz [IMG-003](adr/IMG-003-zakres-admina-klienta.md)) |
| Konta badaczy | konta tworzy `wlb-firstboot`; wydaje hasła, resetuje je z CLI (`wlb-hub-user`) | zarządza kontami i serwerami w panelu huba |
| Dane badacza | brak wglądu w ramach procedury (poufność §26) | **nie wchodzi** do serwera badacza (`access:servers`, `tokens` odebrane) |

Administrator Klienta ma w hubie rolę ograniczoną: zatwierdzanie kont
(`admin:users`) i zarządzanie serwerami (`admin:servers`), **bez** `access:servers`
i `tokens`. Nie otworzy sesji badacza ani nie zadziała jego tokenem; pozostałe
ryzyka (zmiana hasła, eskalacja) są **wykrywane** i trafiają do SIEM przez kontrakt
obserwowalności. Uzasadnienie i macierz zagrożeń: [IMG-003](adr/IMG-003-zakres-admina-klienta.md).

---

# Część I — Konta badaczy

## Model kont (stan obecny)

- **Uwierzytelnianie:** Native Authenticator (MVP, `AUTH_MODE=native`) albo Microsoft Entra ID
  (`AUTH_MODE=entra`, SSO + MFA po stronie Entra): Entra loguje na **te same** konta przez rejestr
  przypisań `(tid, oid) -> konto` i wymaga roli aplikacji Laboratorium. Migracja, powrót do haseł
  i odbieranie dostępu: [RB-entra](runbooks/RB-entra.md) (#18).
- **Konta stanowiskowe:** Administrator Klienta `a01` (`HUB_ADMIN_USER`) i badacze
  `u01`…`uNN`, gdzie N = `RESEARCHER_ACCOUNTS` (0–64, domyślnie `RESEARCHERS_PER_VM`).
  Nazwy nie zawierają danych osobowych, ale to nazwy techniczne, które **są** powiązane
  z osobą przez rejestr przypisań — nie konta anonimowe.
- **Rezerwacja nazw:** loginy `u01`–`u99` należą do stanowisk badaczy; `HUB_ADMIN_USER`
  z tego zakresu jest odrzucany przy starcie.
- **Brak samodzielnej rejestracji** (`enable_signup=False`, `open_signup=False`).
- **Login:** `^[a-z0-9][a-z0-9._-]{0,31}$`, hasło min. 12 znaków, blokada po seriach
  nieudanych prób.
- **Katalog domowy:** `/workspace/jupyter-<login>`, prawa `0700`; badacz widzi tylko swoje pliki.
- **Jeszcze niewdrożone:** rejestr osoba↔konto↔daty i procedura przekazania stanowiska
  ([IMG-002](adr/IMG-002-model-kont-badaczy.md), #102 Faza 2). Do tego czasu rejestr
  prowadzi operator platformy poza VM.

## Skąd bierze się Administrator Klienta (bootstrap)

Przy pierwszym starcie VM `wlb-firstboot` czyta `/etc/wlb/lab.env`, dodaje
`HUB_ADMIN_USER` do `users.admin` huba, zakłada to konto (idempotentnie,
`wlb-hub-user --if-missing`) i zapisuje **hasło początkowe** do
`/root/wlb-hub-admin-initial-password`.

- Na VM testowej hasło odczytasz: `make test-password`.
- Na wdrożeniu: Administrator Platformy pobiera je z pliku (SSH) i przekazuje
  Administratorowi Klienta kanałem bezpiecznym; przy pierwszym logowaniu należy je zmienić.

## Konta badaczy — przygotowanie i wydanie

### Przygotowanie przy pierwszym starcie

`wlb-firstboot` tworzy konta `u01`…`uNN` (wg `RESEARCHER_ACCOUNTS`) i zapisuje hasła
początkowe do `/root/wlb-hub-uNN-initial-password` (`0600`). Konta są **aktywne od
utworzenia** (`is_authorized=True`) — wydanie hasła jest więc momentem przyznania dostępu.

Hasło trafia najpierw do pliku `…-initial-password.pending`, a pod docelową nazwę dopiero
po potwierdzeniu w bazie huba. Przerwany start (awaria, restart) można więc bezpiecznie
powtórzyć — konto nie zostanie z hasłem, którego nikt nie zna. Jeśli plik hasła istnieje,
a konta w bazie nie ma, `wlb-firstboot` **nie odtwarza** go (mogło zostać odebrane) i zapisuje
ostrzeżenie w logu; decyzja należy do operatora platformy.

1. Operator platformy (SSH, root) odbiera hasło z pliku. Administrator Klienta (`a01`)
   nie ma dostępu do `/root` i go nie odbierze.
2. Operator wpisuje przypisanie osoba↔konto↔data do rejestru i przekazuje hasło
   zatwierdzonej osobie bezpiecznym kanałem; przy pierwszym logowaniu hasło należy zmienić.
3. Po przekazaniu operator usuwa plik hasła z VM.

**Liczba kont nie jest mechanizmem odebrania dostępu.** Zmniejszenie
`RESEARCHER_ACCOUNTS` sprawia tylko, że nowe konta nie powstają; istniejące ponad limit
zostają aktywne. Odebranie dostępu wymaga osobnej operacji (#81/#102).

### Administrator Platformy z CLI na VM (zasiew, reset)

Narzędzie `wlb-hub-user` tworzy **od razu zatwierdzone** konto w bazie Native Authenticatora:

```bash
sudo wlb-hub-user u01                 # generuje hasło i wypisuje je na stdout
sudo wlb-hub-user u01 --password-stdin # hasło z pierwszej linii stdin (polityka panelu huba)
sudo wlb-hub-user u01 --if-missing     # tylko gdy konta nie ma (istniejące: bez zmian)
sudo wlb-hub-user u01 --if-exists      # tylko reset istniejącego konta; kod 3: brak (nie zakłada)
sudo wlb-hub-user u01 --check          # kod 0: konto istnieje, 3: brak (tylko odczyt)
sudo wlb-hub-user u01 --verify         # hasło ze stdin; kod 0: zgodne, 4: inne, 3: brak konta
```

- Login jest walidowany; hasło wygenerowane losowo przekaż badaczowi bezpiecznym kanałem.
- Hasło ze stdin przechodzi tę samą politykę co panel huba: co najmniej 12 znaków i brak na
  liście popularnych haseł Native Authenticatora (`check_common_password`). Gdy listy nie da się
  odczytać, hasło jest odrzucane (fail-closed); hasło generowane losowo nie wymaga listy.
- Każde ustawienie hasła oraz odmowa (hasło spoza polityki, `--if-exists` bez konta) trafia do
  syslog → SIEM jako zdarzenie `hub.password_set` (tag `wlb-hub-user`: login, tryb, wynik, UID
  wywołującego z `SUDO_UID`) — nigdy z hasłem ani jego skrótem.
- Konto dostaje `is_authorized=True` — nie wymaga już zatwierdzenia w panelu.
- Uprawnień administratora **to narzędzie nie nadaje** — admina daje wyłącznie lista
  `users.admin` w konfiguracji huba (ustawiana z `HUB_ADMIN_USER`).
- Hub musi być uruchomiony co najmniej raz (baza musi istnieć). Baza huba leży na dysku
  roboczym: `sqlite:////workspace/.wlb-hub/jupyterhub.sqlite`.

## Reset hasła i przejęcie konta

Gdy badacz zapomni hasła, użyj `sudo wlb-hub-user <login> --if-exists` — **resetuje hasło**
i zatwierdza konto, a przy pomyłce w loginie kończy się kodem 3 („konto nie istnieje”) zamiast
zakładać nowe, zatwierdzone konto. Wywołanie bez `--if-exists` też resetuje istniejące konto, ale
brakujące zakłada — zostaw je do zasiewu kont.

**Reset hasła nie jest przekazaniem stanowiska innej osobie.** Nie kończy aktywnych sesji,
nie unieważnia ciasteczek i tokenów ani nie rozlicza danych w `/workspace/jupyter-uNN`.
Unieważnianie sesji przy resecie i zatwierdzanie resetu przez platformę czekają na decyzje
w #510.
Procedura przekazania (blokada konta, zakończenie sesji i odebranie tokenów, rozliczenie
danych, zamknięcie starego przypisania, aktywacja nowego) jest otwarta w #102 Faza 2 —
do tego czasu stanowiska nie należy przekazywać między osobami.

Wymiana obrazu VM (ten sam dysk roboczy) zachowuje konta i hasła — to ciągłość tego
samego przypisania, nie przekazanie.

## Co dostaje badacz i jakie są granice

- Python + R (IRkernel/HADES) + Julia (IJulia) w jednej sesji JupyterLab; `/data-mart` tylko do odczytu.
- **Sesja max 12 h** (domyślnie; do 48 h per-Lab na wniosek, `MAX_SESSION_HOURS`, #78) niezależnie
  od aktywności (culler + ciasteczko/tokeny o tym samym TTL); długie obliczenia — patrz pomoc w Launcherze.
- **Śluza:** zapis do `/sluza-in` odrzucany; plik w `/sluza-out` znika z widoku i trafia do kolejki eksportu.
  Badacz dostaje sygnał zwrotny: `*.potwierdzenie.*` w `/sluza-potwierdzenia` (przyjęcie, #208)
  albo `*.powod.*` w `/sluza-odrzucone` (odrzucenie); oba katalogi 0750 z listowaniem dla grupy
  badaczy, treść plików (0640) tylko dla właściciela.
- **Instalacja pakietów:** zależnie od `RESEARCHER_PACKAGE_INSTALL` — `deny` (domyślnie)
  albo `mirror` (tylko kuratorowany mirror Laboratorium). Decyzja: [IMG-004](adr/IMG-004-instalacja-pakietow-badacz.md).
- **Brak sudo** w sesji badacza (NoNewPrivileges); VM jest air-gapped (wyjście tylko przez proxy z allowlistą).

---

# Część II — Administracja obrazem

## Cykl życia: budowanie → test → wydanie

Wszystko przez `make` (pełna lista: `make help`). Szczegółowy pierwszy przebieg:
[pierwsze-uruchomienie.md](pierwsze-uruchomienie.md).

| Cel | Co robi |
|---|---|
| `make doctor` | sprawdza środowisko (repo, CRLF, KVM, narzędzia, miejsce, pamięć) |
| `make ci` | etapy 1–4b lokalnie (lint, build-check, bezpieczeństwo, obserwowalność, testy jednostkowe, mutacje) — przed każdym pushem |
| `make build` | buduje **bazę** `wlb-general` → `output/<nazwa>-<wersja>-<data>/` |
| `make test-up` / `make test` / `make test-down` | uruchamia najnowszy obraz jako VM testową, odpala akceptację MVP, zatrzymuje |
| `make test-password` | hasło początkowe Administratora Klienta z działającej VM testowej |
| `make integration` | etap 5: build + akceptacja + migracja + dryf locków (KVM, ~1–2 h) |

**Flavory** budują się warstwowo na gotowej bazie (nie przez `make build`, który celowo
robi tylko bazę). Wzorzec i polecenia: radiologia —
[RB-build-wlb-radiologia.md](runbooks/RB-build-wlb-radiologia.md), histologia (Calc + RStudio +
jamovi/Flatpak) — [RB-build-wlb-histologia.md](runbooks/RB-build-wlb-histologia.md). W skrócie —
flavor nakłada `base_image=<baza.qcow2>` szablonem `packer/` z `-only` właściwego źródła; bramki CI
flavorów są opt-in (`WLB_BUILD_RADIOLOGIA=1` #167, `WLB_BUILD_HISTOLOGIA=1` #108). ⚠️ Histologia
wymaga w buildzie dostępu do **Flathub** (`flathub.org`/`dl.flathub.org`) — na zamkniętej sieci dopisz
do allowlisty (patrz runbook).

## Konfiguracja wdrożenia (`/etc/wlb/lab.env`)

Parametry Laboratorium dostarcza cloud-init (`write_files`); czyta je `wlb-firstboot`.
Wzorzec z opisem każdej zmiennej: [`cloud-init/lab.env.example`](../cloud-init/lab.env.example),
gotowy do skopiowania przykład wdrożenia: [`cloud-init/lab-user-data.example.yaml`](../cloud-init/lab-user-data.example.yaml).
Najważniejsze:

| Zmienna | Rola |
|---|---|
| `LAB_NAME` | identyfikator Laboratorium (zgodny z hostname) |
| `HUB_ADMIN_USER` | **jedyny** administrator huba (Administrator Klienta) |
| `PROXY_URL` / `NO_PROXY` | proxy z allowlistą — jedyne wyjście z VM |
| `EGRESS_ALLOW` | adresy, z którymi procesy badaczy łączą się wprost (nftables, obrona w głębi) |
| `ADMIN_SSH_CIDR` | pojedyncza kanoniczna sieć źródłowa SSH administratora (#18) |
| `HUB_ALLOWED_CIDR` | skąd wolno łączyć się z hubem (portal/VDI) |
| `MONITORING_CIDR` | jeden adres `/32`, z którego wolno scrape'ować metryki VM (`:9100`); puste = brak ekspozycji (#22) |
| `HUB_TLS` (+`_CERT`/`_KEY`) | TLS huba; `1` domyślnie (HTTPS/443). `0` tylko dev/izolowana sieć — dane RODO nie mogą iść jawnym tekstem |
| `NTP_SERVERS` | wewnętrzne serwery czasu |
| `AUTH_MODE` | `native` (MVP), `entra` (Entra ID: `ENTRA_*` + rejestr przypisań, [RB-entra](runbooks/RB-entra.md)) albo `oidc` (inny IdP, wymaga `OIDC_ALLOWED_GROUPS`) |
| `RESEARCHER_PACKAGE_INSTALL` | `deny` / `mirror` (IMG-004) |

Przy `HUB_TLS=1` firstboot **waliduje** certyfikat i klucz (para, ważność, prawa `0600`,
brak hasła) **przed** otwarciem portu — błędna konfiguracja nie wystawi huba po HTTP.

Obraz stawia się wiele razy, dlatego zgodność tych trzech miejsc (kod `wlb-firstboot`, wzorzec
`lab.env.example`, przykład wdrożenia) jest bramką CI w etapie 3.5 (`ci/deployment_vars.py`).
Nowy parametr bez pary dokumentacja + przykład, parametr opisany a nigdy nieczytany oraz rozjazd
wartości domyślnej zatrzymują PR — zamiast ujawnić się dopiero na postawionej VM. Zmienne `WLB_*`
z `/etc/wlb/image.conf` są własnością obrazu (nie parametrem Laboratorium) i kontrakt ich nie obejmuje.
Rotacja certyfikatu / zmiana `lab.env`: podmień pliki i uruchom `sudo wlb-firstboot --force`
(przed blokadą audytu).

`MONITORING_CIDR` włącza scrape metryk z sieci monitoringu dla jednego kanonicznego adresu `/32`
(reguła zapory na port 9100 i nasłuch eksportera poza pętlą). **Na działającej VM nie używaj do tego
`wlb-firstboot --force`** (zamyka port huba na czas przebiegu) — tylko `sudo wlb-monitoring apply
ADRES/32` / `sudo wlb-monitoring disable`. Adres musi należeć wyłącznie do monitoringu (NAT może go
podmienić lub współdzielić) — procedura, weryfikacja i rollback: [RB-monitoring](runbooks/RB-monitoring.md).
Model zbierania i odstępstwo od OPZ CH.8 (Zabbix): [IMG-010](adr/IMG-010-monitoring.md).

## Aktualizacja i wycofanie

Obraz jest niezmienny — aktualizacja to **podmiana qcow2**, dysk roboczy (dane badaczy,
baza huba) zostaje. Procedura w przód i rollback: [RB-05](runbooks/RB-05-aktualizacja-i-rollback.md).
Kopia bazy huba przed operacją: [runbook-kopia-bazy-huba.md](runbook-kopia-bazy-huba.md).

## Weryfikacja i codzienne operacje

- **Akceptacja:** `make test` po `make test-up`; testy to fragmenty w
  [`tests/acceptance.d/`](../tests/acceptance.d/) (adaptują się do flavora — np. `70-radiologia.sh`
  sprawdza stos neuro tylko na obrazie radiologicznym).
- **Logi/audyt:** auditd + journald → rsyslog → SIEM (`SIEM_HOST`). Kontrakt zdarzeń:
  [`observability/contract.yml`](../observability/contract.yml). Dekodery, reguły, testy i ograniczenia
  integracji Wazuh: [instrukcja SIEM](../observability/siem/wazuh/README.md); retencja wymaga decyzji właściciela polityki.
- **Panel huba:** lista i zarządzanie serwerami/kontami w zakresie roli Administratora Klienta.
- **Mapa testów ↔ zgłoszeń:** [docs/mapa-testy-zgloszenia.md](mapa-testy-zgloszenia.md).

---

## Checklista uruchomienia nowego Laboratorium

1. Przygotuj `lab.env` (z `cloud-init/lab.env.example`): `LAB_NAME`, `HUB_ADMIN_USER`, proxy,
   `EGRESS_ALLOW`, `ADMIN_SSH_CIDR`, `HUB_ALLOWED_CIDR`, TLS huba, NTP, `AUTH_MODE`, polityka pakietów.
2. Dostarcz certyfikat/klucz TLS huba przez cloud-init `write_files` (prawa `0600`).
3. Wdróż obraz; po pierwszym starcie sprawdź, że `wlb-firstboot` zakończył się bez błędu.
4. Pobierz hasło początkowe Administratora Klienta (`/root/wlb-hub-admin-initial-password`),
   przekaż bezpiecznym kanałem; wymuś zmianę przy pierwszym logowaniu.
5. Ustaw `RESEARCHER_ACCOUNTS` na liczbę zatwierdzonych badaczy. Po starcie wydaj hasła
   `u01`…`uNN` z `/root/wlb-hub-uNN-initial-password` zgodnie z rejestrem przypisań,
   a potem usuń pliki haseł.
6. Zweryfikuj akceptację i widoczność zdarzeń w SIEM.
