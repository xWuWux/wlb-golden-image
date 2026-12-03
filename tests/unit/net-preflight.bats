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

@test "net-preflight: wszystkie osiągalne => rc 0, próbka MB/s w raporcie" {
  run bash "$SCRIPT"
  [ "$status" -eq 0 ]
  [[ $output == *"Wszystkie źródła w zakresie są osiągalne"* ]]
  [[ $output == *"MB/s"* ]]
}

@test "net-preflight: host referencyjny nieosiągalny => rc 1 (brak egresu)" {
  printf 'ref.test\t000\t7\n' >"$STUB_MAP"
  run bash "$SCRIPT"
  [ "$status" -eq 1 ]
  [[ $output == *"runner nie ma egresu"* ]]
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
