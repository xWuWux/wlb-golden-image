#!/usr/bin/env bats
# #419: sonda etapu 0 (ci/net-preflight.sh). Testy offline — curl zastąpiony stubem.
# Weryfikują: klasyfikację (reachable/degraded/unreachable), kolejność i politykę
# bramkowania (reference => rc1; zewnętrzne => rc0; WLB_NET_GATING => rc1).

load helpers

setup() {
  SCRIPT="$REPO_ROOT/ci/net-preflight.sh"
  MANIFEST="$BATS_TEST_TMPDIR/sources.txt"
  STUB_MAP="$BATS_TEST_TMPDIR/stub-map.txt"
  STUB="$BATS_TEST_TMPDIR/curl-stub"
  export STUB_MAP

  # Manifest testowy: po jednym źródle na tier.
  printf 'reference\thttps://ref.test/\treferencja\n'   >"$MANIFEST"
  printf 'base\thttps://base.test/\tbaza\n'            >>"$MANIFEST"
  printf 'radiologia\thttps://rad.test/\tradiologia\n' >>"$MANIFEST"

  # Stub curl: URL = ostatni argument; mapa STUB_MAP (pat<TAB>code<TAB>exit).
  # Domyślnie 200/exit0. Dla code 000 zwraca speed 0 (jak prawdziwy curl przy awarii).
  cat >"$STUB" <<'STUBEOF'
#!/usr/bin/env bash
url="${*: -1}"
code=200 ex=0 speed=400000
if [[ -r ${STUB_MAP:-} ]]; then
  while IFS=$'\t' read -r pat c e; do
    [[ -z $pat || $pat == \#* ]] && continue
    if [[ $url == *"$pat"* ]]; then
      code=$c ex=$e
      [[ $c == 000 ]] && speed=0
      break
    fi
  done <"$STUB_MAP"
fi
printf '%s 0.123 %s' "$code" "$speed"
exit "$ex"
STUBEOF
  chmod +x "$STUB"

  : >"$STUB_MAP" # domyślnie wszystko 200
  export WLB_NET_SOURCES="$MANIFEST"
  export WLB_NET_CURL="$STUB"
  export WLB_NET_RETRIES=0
  export WLB_NET_TIMEOUT=2
  unset GITHUB_ACTIONS GITHUB_STEP_SUMMARY WLB_NET_GATING WLB_NET_TIERS
}

@test "net-preflight: wszystkie osiągalne => rc 0, próbka MiB/s w raporcie" {
  run bash "$SCRIPT"
  [ "$status" -eq 0 ]
  [[ $output == *"Wszystkie źródła w zakresie są osiągalne"* ]]
  [[ $output == *"MiB/s"* ]]
}

@test "net-preflight: host referencyjny nieosiągalny => rc 1 (polityka reference)" {
  printf 'ref.test\t000\t7\n' >"$STUB_MAP"
  run bash "$SCRIPT"
  [ "$status" -eq 1 ]
  [[ $output == *"transfer referencyjny nieudany"* ]]
}

@test "net-preflight: źródło ZEWNĘTRZNE nieosiągalne => rc 0 (nie blokuje)" {
  printf 'rad.test\t000\t28\n' >"$STUB_MAP"
  run bash "$SCRIPT"
  [ "$status" -eq 0 ]
  [[ $output == *"nieosiągalne"* || $output == *"niedostępnych"* ]]
  [[ $output == *"NIE blokuję"* ]]
}

@test "net-preflight: źródło zewnętrzne 5xx => degradacja, rc 0" {
  printf 'base.test\t503\t0\n' >"$STUB_MAP"
  run bash "$SCRIPT"
  [ "$status" -eq 0 ]
  [[ $output == *"błąd serwera"* ]]
}

@test "net-preflight: HTTP 429 (limit zapytań) => degradacja, NIE reachable (#405 Maven)" {
  printf 'rad.test\t429\t0\n' >"$STUB_MAP"
  run bash "$SCRIPT"
  [ "$status" -eq 0 ]
  [[ $output == *"limit zapytań"* ]]
  # 429 nie może być zaraportowane jako w pełni osiągalne
  [[ $output != *"Wszystkie źródła w zakresie są osiągalne"* ]]
}

@test "net-preflight: HTTP 408 (timeout żądania) => degradacja" {
  printf 'base.test\t408\t0\n' >"$STUB_MAP"
  run bash "$SCRIPT"
  [ "$status" -eq 0 ]
  [[ $output == *"limit zapytań/timeout"* ]]
}

@test "net-preflight: 404 liczy się jako osiągalne (host odpowiedział)" {
  printf 'base.test\t404\t0\n' >"$STUB_MAP"
  run bash "$SCRIPT"
  [ "$status" -eq 0 ]
  [[ $output == *"Wszystkie źródła w zakresie są osiągalne"* ]]
}

@test "net-preflight: WLB_NET_GATING=1 => zewnętrzna awaria blokuje (rc 1)" {
  printf 'rad.test\t000\t7\n' >"$STUB_MAP"
  WLB_NET_GATING=1 run bash "$SCRIPT"
  [ "$status" -eq 1 ]
  [[ $output == *"tryb bramkujący"* || $output == *"WLB_NET_GATING=1"* ]]
}

@test "net-preflight: WLB_NET_TIERS filtruje (reference zawsze, base/radiologia pomijane)" {
  printf 'rad.test\t000\t7\n' >"$STUB_MAP" # rad padłoby, ale jest poza filtrem
  WLB_NET_TIERS=reference run bash "$SCRIPT"
  [ "$status" -eq 0 ]
  [[ $output == *"referencja"* ]]
  [[ $output != *"radiologia"* ]]
}

@test "net-preflight: podsumowanie runu zapisane do GITHUB_STEP_SUMMARY" {
  export GITHUB_STEP_SUMMARY="$BATS_TEST_TMPDIR/summary.md"
  run bash "$SCRIPT"
  [ "$status" -eq 0 ]
  grep -q "Etap 0 — sonda źródeł komponentów" "$GITHUB_STEP_SUMMARY"
  grep -q "https://ref.test/" "$GITHUB_STEP_SUMMARY"
}

@test "net-preflight: brak manifestu => rc 2 z czytelnym błędem" {
  export WLB_NET_SOURCES="$BATS_TEST_TMPDIR/nie-ma.txt"
  run bash "$SCRIPT"
  [ "$status" -eq 2 ]
  [[ $output == *"brak manifestu"* ]]
}

@test "net-preflight: HTTP 200 z przerwanym transferem nie jest sukcesem" {
  for curl_rc in 18 28 56; do
    printf 'base.test\t200\t%s\n' "$curl_rc" >"$STUB_MAP"
    WLB_NET_GATING=1 run bash "$SCRIPT"
    [ "$status" -eq 1 ]
    [[ $output == *"curl rc=$curl_rc"* ]]
    [[ $output != *"Wszystkie źródła w zakresie są osiągalne"* ]]
  done
}

@test "net-preflight: błąd TLS po przekierowaniu nie jest sukcesem HTTP 302" {
  printf 'ref.test\t302\t60\n' >"$STUB_MAP"
  run bash "$SCRIPT"
  [ "$status" -eq 1 ]
  [[ $output == *"curl rc=60"* ]]
}

@test "net-preflight: pusta lista i brak reference to błędy konfiguracji" {
  for contents in '' '# tylko komentarz' $'base\thttps://base.test/\tbaza'; do
    printf '%s\n' "$contents" >"$MANIFEST"
    run bash "$SCRIPT"
    [ "$status" -eq 2 ]
  done
}

@test "net-preflight: niepoprawne opcje nie mogą dawać zielonej sondy" {
  WLB_NET_TIMEOUT=0 run bash "$SCRIPT"
  [ "$status" -eq 2 ]
  WLB_NET_RETRIES=-1 run bash "$SCRIPT"
  [ "$status" -eq 2 ]
  WLB_NET_GATING=oops run bash "$SCRIPT"
  [ "$status" -eq 2 ]
  WLB_NET_TIERS=bas run bash "$SCRIPT"
  [ "$status" -eq 2 ]
  WLB_NET_TIERS=base, run bash "$SCRIPT"
  [ "$status" -eq 2 ]
}

@test "net-preflight: brak curl to błąd narzędzia, nie awaria hosta" {
  WLB_NET_CURL="$BATS_TEST_TMPDIR/absent" run bash "$SCRIPT"
  [ "$status" -eq 2 ]
}

@test "net-preflight: niepoprawny wiersz manifestu odrzucany przed sondowaniem" {
  printf 'base\thttp://base.test/\tbaza\n' >>"$MANIFEST"
  run bash "$SCRIPT"
  [ "$status" -eq 2 ]
  [[ $output != *"  OK "* ]]
}

@test "net-preflight: ostatni wiersz bez LF jest sprawdzany" {
  printf 'reference\thttps://ref.test/\treferencja\nbase\thttps://base.test/\tbaza' >"$MANIFEST"
  printf 'base.test\t200\t18\n' >"$STUB_MAP"
  WLB_NET_GATING=1 run bash "$SCRIPT"
  [ "$status" -eq 1 ]
  [[ $output == *"curl rc=18"* ]]
}

@test "net-preflight: niepoprawny wynik narzędzia to rc 2" {
  printf 'base.test\tnonsense\t0\n' >"$STUB_MAP"
  run bash "$SCRIPT"
  [ "$status" -eq 2 ]
}

@test "net-preflight: curl rc=23 (write error) na źródle zewn. NIE czerwieni etapu 0 (#430)" {
  printf 'base.test\t200\t23\n' >"$STUB_MAP"
  run bash "$SCRIPT"
  [ "$status" -eq 0 ] # niebramkujące dla zewnętrznych, nie błąd sondy (rc 2)
  [[ $output == *"curl rc=23"* ]]
  [[ $output != *"błąd narzędzia"* ]]
}

@test "net-preflight: curl rc=23 z GATING=1 to problem zewn. (rc 1), nie błąd sondy (rc 2)" {
  printf 'base.test\t200\t23\n' >"$STUB_MAP"
  WLB_NET_GATING=1 run bash "$SCRIPT"
  [ "$status" -eq 1 ]
}

@test "net-preflight: awaria reference nie dowodzi braku całej sieci" {
  printf 'ref.test\t000\t6\n' >"$STUB_MAP"
  run bash "$SCRIPT"
  [ "$status" -eq 1 ]
  [[ $output == *"[base] baza — HTTP 200"* ]]
  [[ $output != *"runner nie ma egresu"* ]]
  [[ $output != *"pipeline zatrzymany"* ]]
}
