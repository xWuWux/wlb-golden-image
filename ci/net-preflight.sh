#!/usr/bin/env bash
# Etap "0" CI (#419): sonda dostępności źródeł komponentów budowy WLB.
# Cel: diagnostyka odpowiedzi HTTPS z perspektywy runnera. Wynik nie dowodzi
# dostępności artefaktów ani połączeń z VM budowanej w etapie 5.
#
# Narzędzie: sonda HTTPS przez curl (kod + czas + szybkość odebrania odpowiedzi).
#   NIE ping (ICMP bywa blokowany przez CDN przy sprawnym HTTP => fałszywe negatywy),
#   NIE iperf3 (wymaga serwera iperf3 po drugiej stronie — źródła go nie udostępniają).
#   %{speed_download} dotyczy tylko tej odpowiedzi GET; nie jest pomiarem pasma.
#   Kontrakt, ograniczenia i kody wyjścia: docs/net-preflight.md.
#
# Bramkowanie (decyzja #409/#410 „raportować, na razie niech przechodzi"):
#   - tier reference (api.github.com): nieudany transfer => rc 1 (polityka #419).
#     To NIE dowód braku całego egresu. Błąd konfiguracji/narzędzia => rc 2.
#   - źródła zewnętrzne nieosiągalne => adnotacja + podsumowanie, rc 0 (NIE blokuje).
#   - WLB_NET_GATING=1 => tryb opcjonalny: każde nieosiągalne/degradowane => rc 1.
#
# Zmienne (domyślne w nawiasach):
#   WLB_NET_SOURCES (ci/net-sources.txt)  manifest źródeł
#   WLB_NET_TIMEOUT (10)                  integer 1..999, limit jednej próby [s]
#   WLB_NET_RETRIES (2)                   integer 0..9, dodatkowe próby curl
#   WLB_NET_TIERS   ("" = wszystkie)      filtr tierów, np. "reference,base,radiologia"
#   WLB_NET_GATING  (0)                   1 = pełne bramkowanie
#   WLB_NET_CURL    (curl)                binarka curl (nadpisywana w testach)
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=ci/common.sh
. "$(dirname "$0")/common.sh"
set +e # common.sh ustawia -e; sonda sama klasyfikuje błędy curl/konfiguracji

SOURCES=${WLB_NET_SOURCES:-ci/net-sources.txt}
TIMEOUT=${WLB_NET_TIMEOUT:-10}
RETRIES=${WLB_NET_RETRIES:-2}
TIERS=${WLB_NET_TIERS:-}
GATING=${WLB_NET_GATING:-0}
CURL=${WLB_NET_CURL:-curl}
UA="WLB-net-preflight" # neutralny User-Agent — bez danych użytkownika/projektu

if [[ ! -r $SOURCES ]]; then
  echo "BŁĄD: brak manifestu źródeł: $SOURCES" >&2
  exit 2
fi

# Błąd lokalnego kontraktu sondy, niezależny od polityki awarii zewnętrznych.
config_error() { # $1: string (bez sekretów); kończy proces kodem 2
  printf 'BŁĄD konfiguracji/narzędzia net-preflight: %s\n' "$1" >&2
  exit 2
}

valid_tier() { # $1: string; rc 0 dla elementu enum z manifestu #419, inaczej 1
  case $1 in
    reference | base | radiologia | pediatria | histologia | memory) return 0 ;;
    *) return 1 ;;
  esac
}

[[ $TIMEOUT =~ ^[1-9][0-9]{0,2}$ ]] || config_error 'WLB_NET_TIMEOUT: integer 1..999 s'
[[ $RETRIES =~ ^[0-9]$ ]] || config_error 'WLB_NET_RETRIES: integer 0..9'
[[ $GATING == 0 || $GATING == 1 ]] || config_error 'WLB_NET_GATING: 0|1'
command -v "$CURL" >/dev/null 2>&1 || config_error 'WLB_NET_CURL: brak programu'

# Wczytaj i zweryfikuj CAŁY manifest przed pierwszym żądaniem. Tablice są migawką
# konfiguracji: oba przebiegi sondowania używają tych samych wierszy.
source_tiers=() source_urls=() source_descriptions=()
reference_count=0
while IFS= read -r line || [[ -n $line ]]; do
  [[ -z $line || $line == \#* ]] && continue
  [[ $line == *$'\t'* ]] || config_error 'manifest: wymagane trzy pola TSV'
  tier=${line%%$'\t'*}
  rest=${line#*$'\t'}
  [[ $rest == *$'\t'* ]] || config_error 'manifest: wymagane trzy pola TSV'
  url=${rest%%$'\t'*}
  desc=${rest#*$'\t'}
  valid_tier "$tier" || config_error 'manifest: nieznany tier'
  [[ -n $desc && $desc != *$'\t'* && $line != *$'\r'* ]] || config_error 'manifest: niepoprawne pola TSV'
  # Statyczne URL-e; nie przyjmujemy danych uwierzytelniających ani query.
  [[ $url =~ ^https://[a-zA-Z0-9.-]+(:[0-9]+)?(/[a-zA-Z0-9._~/%:+=-]*)?$ ]] ||
    config_error 'manifest: wymagany statyczny URL HTTPS bez credentials/query/fragment'
  source_tiers+=("$tier") source_urls+=("$url") source_descriptions+=("$desc")
  [[ $tier != reference ]] || reference_count=$((reference_count + 1))
done <"$SOURCES"
((reference_count > 0)) || config_error 'manifest: brak źródła reference'
if [[ -n $TIERS ]]; then
  [[ $TIERS != ,* && $TIERS != *, && $TIERS != *,,* ]] || config_error 'WLB_NET_TIERS: puste pole'
  IFS=',' read -ra requested_tiers <<<"$TIERS"
  for tier in "${requested_tiers[@]}"; do
    valid_tier "$tier" || config_error 'WLB_NET_TIERS: nieznany tier'
    [[ " ${source_tiers[*]} " == *" $tier "* ]] || config_error 'WLB_NET_TIERS: tier nieobecny w manifeście'
  done
fi

in_scope() { # $1=tier -> 0 gdy w zakresie (pusty filtr = wszystko; reference zawsze)
  [[ -z $TIERS || $1 == reference ]] && return 0
  local t
  local -a want
  IFS=',' read -ra want <<<"$TIERS"
  for t in "${want[@]}"; do [[ $t == "$1" ]] && return 0; done
  return 1
}

annotate() { # $1=level(warning|error) $2=komunikat — shim: GitHub adnotacja, GitLab/local tekst
  ci_annotate "$1" "net-preflight" "$2"
}

preflight_summary() { # dopisuje wiersz do podsumowania runu (GitHub plik / GitLab log)
  local f
  f=$(ci_summary_file)
  if [[ -n $f ]]; then
    printf '%s\n' "$1" >>"$f"
  elif [[ "$(ci_platform)" == gitlab ]]; then
    printf '%s\n' "$1"
  fi
}

# Sonda jednego URL. Ustawia globalne: P_STATUS, P_SPEED, P_DETAIL.
probe() { # $1=url
  local url=$1 out code ttime speed rc
  out=$("$CURL" -q -sS -L --globoff --proto =https --proto-redir =https \
    --disallow-username-in-url --max-redirs 5 -A "$UA" \
    --max-time "$TIMEOUT" --retry "$RETRIES" -o /dev/null -w '%{http_code} %{time_total} %{speed_download}' "$url" 2>/dev/null)
  rc=$?
  read -r code ttime speed <<<"$out"
  code=${code:-000}
  P_SPEED=${speed:-0}
  # Twardy błąd narzędzia/konfiguracji — powtarzalny, dotknąłby WSZYSTKICH sond (zła opcja, brak CA,
  # brak binarki, błąd wewnętrzny/OOM). NIE ma tu 23/26 (błąd zapisu/odczytu transferu): bywają
  # przejściowe i per-źródło (np. przerwanie dużej odpowiedzi), więc idą ścieżką unreachable —
  # niebramkującą dla źródeł zewnętrznych (#419), żeby jedno chwilowe rc=23 nie czerwieniło etapu 0 (#430).
  case $rc in
    2 | 3 | 4 | 27 | 43 | 48 | 77 | 126 | 127)
      P_STATUS=error
      P_DETAIL="lokalny błąd narzędzia/konfiguracji (curl rc=$rc)"
      return
      ;;
  esac
  # HTTP 200/302 może pochodzić z nagłówków przed timeoutem, zerwaniem ciała
  # albo błędem TLS następnego hosta. Kod procesu ma pierwszeństwo.
  if ((rc != 0)) || [[ $code == 000 ]]; then
    P_STATUS=unreachable
    P_DETAIL="transfer nieukończony (curl rc=$rc, HTTP $code); przyczyna wymaga diagnostyki"
  elif [[ ! $out =~ ^[1-5][0-9][0-9]\ [0-9]+([.][0-9]+)?\ [0-9]+([.][0-9]+)?$ ]]; then
    P_STATUS=error
    P_DETAIL="niepoprawny wynik narzędzia curl"
  elif [[ $code == 429 || $code == 408 ]]; then
    # 429 (limit zapytań) / 408 (timeout żądania): host żyje, ale ODMAWIA obsługi —
    # dokładnie tryb, który zatrzymał pobranie pgJDBC z Maven Central (#405 pediatria).
    # NIE klasyfikujemy jako reachable, bo pobieranie komponentu i tak by padło.
    P_STATUS=degraded
    P_DETAIL="HTTP $code (limit zapytań/timeout — pobieranie komponentu może paść)"
  elif [[ $code =~ ^5[0-9][0-9]$ ]]; then
    P_STATUS=degraded
    P_DETAIL="HTTP $code (błąd serwera)"
  else
    P_STATUS=reachable
    P_DETAIL="HTTP $code, ${ttime}s"
  fi
}

mibps() { # $1=bajty/s (liczba nieujemna) -> MiB/s z jednym miejscem po przecinku
  awk -v b="${1:-0}" 'BEGIN { printf "%.1f", b / 1048576 }'
}

echo "== Etap 0: sonda źródeł komponentów (#419)"
preflight_summary "### Etap 0 — sonda źródeł komponentów (#419)"
preflight_summary ""
preflight_summary "| Źródło | tier | wynik | szczegóły | próbka |"
preflight_summary "|---|---|---|---|---|"

reference_failed=0
probe_errors=0
problems=0

# Dwa przebiegi: najpierw reference, potem pozostałe źródła (niezależne obserwacje).
for pass in reference other; do
  for i in "${!source_tiers[@]}"; do
    tier=${source_tiers[$i]} url=${source_urls[$i]} desc=${source_descriptions[$i]}
    [[ $tier == reference && $pass != reference ]] && continue
    [[ $tier != reference && $pass != other ]] && continue
    in_scope "$tier" || continue

    probe "$url"
    local_speed=""
    case $P_STATUS in
      reachable)
        local_speed="$(mibps "$P_SPEED") MiB/s"
        printf '  OK     [%s] %s — %s (%s)\n' "$tier" "$desc" "$P_DETAIL" "$local_speed"
        preflight_summary "| $url | $tier | ✅ OK | $P_DETAIL | $local_speed |"
        ;;
      degraded)
        problems=$((problems + 1))
        printf '  UWAGA  [%s] %s\n         %s — %s\n' "$tier" "$desc" "$url" "$P_DETAIL"
        annotate warning "$desc ($url): $P_DETAIL"
        preflight_summary "| $url | $tier | ⚠️ degradacja | $P_DETAIL | — |"
        ;;
      unreachable)
        problems=$((problems + 1))
        if [[ $tier == reference ]]; then
          reference_failed=1
          printf '  BŁĄD   [%s] %s\n         %s — %s\n' "$tier" "$desc" "$url" "$P_DETAIL"
          annotate error "Nieudana sonda referencyjna: $desc ($url) — $P_DETAIL"
          preflight_summary "| $url | $tier | ❌ transfer referencyjny nieudany | $P_DETAIL | — |"
        else
          printf '  UWAGA  [%s] %s\n         %s — %s\n' "$tier" "$desc" "$url" "$P_DETAIL"
          annotate warning "Źródło nieosiągalne: $desc ($url) — $P_DETAIL"
          preflight_summary "| $url | $tier | ⚠️ nieosiągalne | $P_DETAIL | — |"
        fi
        ;;
      error)
        probe_errors=$((probe_errors + 1))
        printf '  BŁĄD   [%s] %s — %s\n' "$tier" "$desc" "$P_DETAIL"
        annotate error "$desc: $P_DETAIL"
        preflight_summary "| $url | $tier | ❌ błąd sondy | $P_DETAIL | — |"
        ;;
    esac
  done
done

echo
if ((probe_errors)); then
  preflight_summary "**❌ Błąd narzędzia sondy: wynik niekompletny.**"
  exit 2
fi
if ((reference_failed)); then
  echo "BŁĄD: transfer referencyjny nieudany — rc 1 zgodnie z polityką #419."
  echo "      Nie określa to dostępności innych źródeł ani przyczyny awarii."
  preflight_summary ""
  preflight_summary "**❌ Sonda referencyjna nieudana. Niezależne joby CI nie są przez nią zatrzymywane.**"
  exit 1
fi

if ((GATING)) && ((problems)); then
  echo "BŁĄD: WLB_NET_GATING=1 i wykryto $problems niedostępnych/zdegradowanych źródeł."
  preflight_summary ""
  preflight_summary "**❌ Tryb bramkujący: $problems problemów ze źródłami.**"
  exit 1
fi

if ((problems)); then
  echo "OSTRZEŻENIE (#419): $problems źródeł zewnętrznych niedostępnych/zdegradowanych."
  echo "      Przyczyna nieustalona. NIE blokuję w trybie raportowania (#419)."
  preflight_summary ""
  preflight_summary "**⚠️ $problems źródeł zewnętrznych niedostępnych — przyczyna nieustalona, nie blokuję.**"
else
  echo "Wszystkie źródła w zakresie są osiągalne (odpowiedź HTTP, nie test artefaktu)."
  preflight_summary ""
  preflight_summary "**✅ Wszystkie źródła w zakresie osiągalne.**"
fi
exit 0
