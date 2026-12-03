#!/usr/bin/env bash
# Etap "0" CI (#419): sonda dostępności źródeł komponentów budowy WLB.
# Cel: szybki, jednoznaczny zwrot przyczyny, gdy źródło jest nieosiągalne — zanim
# ciężki etap 5 (Integracja, KVM) padnie po wielu minutach z kryptycznym logiem.
#
# Narzędzie: sonda HTTPS przez curl (kod + czas + orientacyjna przepustowość).
#   NIE ping (ICMP bywa blokowany przez CDN przy sprawnym HTTP => fałszywe negatywy),
#   NIE iperf3 (wymaga serwera iperf3 po drugiej stronie — źródła go nie udostępniają).
#   Przepustowość to %{speed_download} z sondy GET korzenia — próbka orientacyjna,
#   zamiennik intencji iperf3 bez dedykowanego pliku/serwera.
#
# Bramkowanie (decyzja #409/#410 „raportować, na razie niech przechodzi"):
#   - tier reference (api.github.com) nieosiągalny => runner bez egresu => rc 1.
#   - źródła zewnętrzne nieosiągalne => adnotacja + podsumowanie, rc 0 (NIE blokuje).
#   - WLB_NET_GATING=1 => tryb opcjonalny: każde nieosiągalne/degradowane => rc 1.
#
# Zmienne (domyślne w nawiasach):
#   WLB_NET_SOURCES (ci/net-sources.txt)  manifest źródeł
#   WLB_NET_TIMEOUT (10)                  --max-time dla jednej sondy [s]
#   WLB_NET_RETRIES (2)                   --retry curl
#   WLB_NET_TIERS   ("" = wszystkie)      filtr tierów, np. "reference,base,radiologia"
#   WLB_NET_GATING  (0)                   1 = pełne bramkowanie
#   WLB_NET_CURL    (curl)                binarka curl (nadpisywana w testach)
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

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

in_scope() { # $1=tier -> 0 gdy w zakresie (pusty filtr = wszystko; reference zawsze)
  [[ -z $TIERS || $1 == reference ]] && return 0
  local t
  IFS=',' read -ra want <<<"$TIERS"
  for t in "${want[@]}"; do [[ $t == "$1" ]] && return 0; done
  return 1
}

annotate() { # $1=level(warning|error) $2=komunikat — tylko w GitHub Actions
  [[ ${GITHUB_ACTIONS:-} == true ]] || return 0
  printf '::%s title=net-preflight::%s\n' "$1" "$2"
}

summary() { # dopisuje wiersz do podsumowania runu, jeśli dostępne
  [[ -n ${GITHUB_STEP_SUMMARY:-} ]] || return 0
  printf '%s\n' "$1" >>"$GITHUB_STEP_SUMMARY"
}

# Sonda jednego URL. Ustawia globalne: P_STATUS, P_SPEED, P_DETAIL.
probe() { # $1=url
  local url=$1 out code ttime speed rc
  out=$("$CURL" -sS -L -A "$UA" --max-time "$TIMEOUT" --retry "$RETRIES" \
    -o /dev/null -w '%{http_code} %{time_total} %{speed_download}' "$url" 2>/dev/null)
  rc=$?
  read -r code ttime speed <<<"$out"
  code=${code:-000}
  P_SPEED=${speed:-0}
  if [[ $code == 000 ]]; then
    P_STATUS=unreachable
    P_DETAIL="transport (curl rc=$rc: DNS/TLS/odmowa/timeout)"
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

mbps() { # $1=bajty/s -> MB/s z jednym miejscem po przecinku
  awk -v b="${1:-0}" 'BEGIN { printf "%.1f", b / 1048576 }'
}

echo "== Etap 0: sonda źródeł komponentów (#419)"
summary "### Etap 0 — sonda źródeł komponentów (#419)"
summary ""
summary "| Źródło | tier | wynik | szczegóły | próbka |"
summary "|---|---|---|---|---|"

no_egress=0
problems=0

# Dwa przebiegi: najpierw reference (ustala egres), potem reszta.
for pass in reference other; do
  while IFS=$'\t' read -r tier url desc; do
    [[ -z $tier || $tier == \#* ]] && continue
    [[ $tier == reference && $pass != reference ]] && continue
    [[ $tier != reference && $pass != other ]] && continue
    in_scope "$tier" || continue

    probe "$url"
    local_speed=""
    case $P_STATUS in
      reachable)
        local_speed="$(mbps "$P_SPEED") MB/s"
        printf '  OK     [%s] %s — %s (%s)\n' "$tier" "$desc" "$P_DETAIL" "$local_speed"
        summary "| $url | $tier | ✅ OK | $P_DETAIL | $local_speed |"
        ;;
      degraded)
        problems=$((problems + 1))
        printf '  UWAGA  [%s] %s\n         %s — %s\n' "$tier" "$desc" "$url" "$P_DETAIL"
        annotate warning "$desc ($url): $P_DETAIL"
        summary "| $url | $tier | ⚠️ degradacja | $P_DETAIL | — |"
        ;;
      unreachable)
        problems=$((problems + 1))
        if [[ $tier == reference ]]; then
          no_egress=1
          printf '  BŁĄD   [%s] %s\n         %s — %s\n' "$tier" "$desc" "$url" "$P_DETAIL"
          annotate error "Runner bez egresu: $desc ($url) — $P_DETAIL"
          summary "| $url | $tier | ❌ brak egresu | $P_DETAIL | — |"
        else
          printf '  UWAGA  [%s] %s\n         %s — %s\n' "$tier" "$desc" "$url" "$P_DETAIL"
          annotate warning "Źródło nieosiągalne: $desc ($url) — $P_DETAIL"
          summary "| $url | $tier | ⚠️ nieosiągalne | $P_DETAIL | — |"
        fi
        ;;
    esac
  done <"$SOURCES"
done

echo
if ((no_egress)); then
  echo "BŁĄD: host referencyjny nieosiągalny — runner nie ma egresu sieciowego."
  echo "      Budowa i tak nie pobierze żadnego komponentu; zatrzymuję pipeline."
  summary ""
  summary "**❌ Runner bez egresu sieciowego — pipeline zatrzymany.**"
  exit 1
fi

if ((GATING)) && ((problems)); then
  echo "BŁĄD: WLB_NET_GATING=1 i wykryto $problems niedostępnych/zdegradowanych źródeł."
  summary ""
  summary "**❌ Tryb bramkujący: $problems problemów ze źródłami.**"
  exit 1
fi

if ((problems)); then
  echo "OSTRZEŻENIE (#419): $problems źródeł zewnętrznych niedostępnych/zdegradowanych."
  echo "      To awaria zewnętrzna, NIE błąd kodu. NIE blokuję (zgodnie z #409/#410)."
  summary ""
  summary "**⚠️ $problems źródeł zewnętrznych niedostępnych — awaria zewnętrzna, nie blokuję.**"
else
  echo "Wszystkie źródła w zakresie są osiągalne."
  summary ""
  summary "**✅ Wszystkie źródła w zakresie osiągalne.**"
fi
exit 0
