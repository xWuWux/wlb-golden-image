#!/usr/bin/env bash
# Stage 4b: testy mutacyjne (BLOKUJĄCE).
#
# Python: mutmut 3.x mutuje moduły wskazane w setup.cfg (obecnie ci/verify_platform_images.py
# i ci/deployment_vars.py) i uruchamia przypisane im testy jednostkowe.
# `tested_percent` = killed / (killed + unlisted + timeouts + unknown) — jakość asercji w kodzie,
# który testy wykonują. `total_percent` dolicza `no_tests` do mianownika: nieprzetestowane mutanty
# nie mogą zniknąć z raportu. `no_tests` ma zapadkę PYTHON_NO_TESTS_MAX (domyślnie 0 — twardy zakaz)
# i osobną bramkę PYTHON_MUTATION_TOTAL_MIN; timeout i nieznany status są twardymi błędami. Mutanty z allowlisty są
# równoważne z definicji i nie zaniżają wyniku.
#
# Powłoka: harness tabelaryczny (ci/mutations/bash-mutations.tsv). Każda celowa mutacja skryptu
# obrazu MUSI zostać zabita przez wskazany test bats; przeżycie = luka w testach = czerwony stage.
#
# Bramka: brak przeżytych mutantów spoza allowlisty (`ci/mutations/python-allowlist.txt` — tylko
# mutanty równoważne, z uzasadnieniem) ORAZ wynik >= PYTHON_MUTATION_MIN. Progi podnosić, nie obniżać.
# shellcheck source=ci/common.sh
. "$(dirname "$0")/common.sh"
export PATH="$TOOLS_DIR/venv-unit/bin:$PATH"
require mutmut bats pytest python3 sqlite3

PYTHON_MUTATION_MIN=${PYTHON_MUTATION_MIN:-85}
PYTHON_MUTATION_TOTAL_MIN=${PYTHON_MUTATION_TOTAL_MIN:-85}
PYTHON_NO_TESTS_MAX=${PYTHON_NO_TESTS_MAX:-0} # twardy zakaz: `no tests` nie może wrócić
# Per-plikowy floor mutacji (#340): przy domyślnych progach (PYTHON_NO_TESTS_MAX=0, każdy unlisted = FAIL)
# gwarantuje fail-closed gdy moduł nie wygeneruje żadnego mutanta; przy poluzowaniu progów globalnych
# blokuje też słaby moduł. Pusty ciąg podstawia wartości domyślne (${VAR:-...});
# wartość z samych białych znaków (0 progów) jest błędem konfiguracji.
PYTHON_FILE_MINIMUMS=${PYTHON_FILE_MINIMUMS:-"ci.verify_platform_images=85 ci.deployment_vars=85"}
MUTMUT_MAX_CHILDREN=${MUTMUT_MAX_CHILDREN:-4}
MUT=build/mutation
rm -rf "$MUT" mutants .mutmut-cache
mkdir -p "$MUT"

python_mutations() {
  local log=$MUT/mutmut.log
  local allowlist=ci/mutations/python-allowlist.txt
  local -a floor_args=()
  local spec
  for spec in $PYTHON_FILE_MINIMUMS; do
    floor_args+=(--file-minimum "$spec")
  done
  if ((${#floor_args[@]} == 0)); then
    echo "BŁĄD: PYTHON_FILE_MINIMUMS nie może zawierać samych białych znaków" >&2
    return 1
  fi
  if ! mutmut run --max-children "$MUTMUT_MAX_CHILDREN" >"$log" 2>&1; then
    echo "mutmut run nie powiódł się (ostatnie 40 linii):"
    tail -n 40 "$log"
    return 1
  fi
  mutmut results --all true >"$MUT/python-results.txt" || return 1
  # Ocena wyniku jest w ci/mutation_score.py — ma testy jednostkowe (tests/unit/test_mutation_score.py).
  python3 ci/mutation_score.py --results "$MUT/python-results.txt" --allowlist "$allowlist" \
    --minimum "$PYTHON_MUTATION_MIN" --total-minimum "$PYTHON_MUTATION_TOTAL_MIN" \
    --max-no-tests "$PYTHON_NO_TESTS_MAX" \
    "${floor_args[@]}" \
    --summary "$MUT/python-summary.md"
}

bash_mutations() {
  ci/mutation-bash.sh --output "$MUT/bash-summary.md"
}

run_check "Mutacje Pythona (mutmut, próg ${PYTHON_MUTATION_MIN}%, całość ${PYTHON_MUTATION_TOTAL_MIN}%)" python_mutations
run_check "Mutacje powłoki (każda mutacja musi zostać zabita)" bash_mutations
run_check "Kontrakty: każda para mutacja × konsument" python3 ci/mutation_contracts.py --output "$MUT"
cat "$MUT"/*-summary.md 2>/dev/null | summary >/dev/null || true
finish
