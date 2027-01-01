#!/usr/bin/env bash
# Stage 1: lint, format i skan sekretów (najszybszy etap, bez sieci poza narzędziami).
#   FIX=1 ci/lint.sh   # poprawia formatowanie zamiast tylko je sprawdzać
# shellcheck source=ci/common.sh
. "$(dirname "$0")/common.sh"
require shellcheck shfmt gitleaks ruff yamllint ansible-lint packer actionlint

SHFMT_FLAGS=(-i 2 -ci)
if [[ ${FIX:-0} == 1 ]]; then
  shfmt -w "${SHFMT_FLAGS[@]}" "${SHELL_SCRIPTS[@]}" tests/unit/helpers.bash tests/*-remote.sh tests/acceptance.d/*.sh
  ruff format "${PYTHON_FILES[@]}"
  ruff check --fix "${PYTHON_FILES[@]}"
  packer fmt packer/
fi

run_check "shellcheck (skrypty)" shellcheck -x "${SHELL_SCRIPTS[@]}" tests/*-remote.sh
run_check "shellcheck (testy bats)" shellcheck -x "${BATS_FILES[@]}"
# Fragmenty acceptance.d/ odwołują się do funkcji/zmiennych z prefiksu (remote-common.sh + prep),
# więc lintujemy ZŁOŻONY skrypt — dokładnie tak, jak trafia na VM (tests/acceptance.sh).
# $(mktemp)/$f mają się rozwinąć w wewnętrznym bashu — pojedyncze cudzysłowy zamierzone.
# shellcheck disable=SC2016
run_check "shellcheck (acceptance złożone)" bash -c '
  f=$(mktemp)
  cat tests/lib/remote-common.sh tests/lib/e2e-fixture.sh tests/acceptance-remote.sh tests/acceptance.d/*.sh >"$f"
  printf "\nsummary\n" >>"$f"
  shellcheck -x "$f"; rc=$?; rm -f "$f"; exit $rc'
run_check "shfmt (formatowanie powłoki)" shfmt -d "${SHFMT_FLAGS[@]}" "${SHELL_SCRIPTS[@]}" tests/unit/helpers.bash tests/*-remote.sh tests/acceptance.d/*.sh
run_check "ruff (lint Pythona)" ruff check "${PYTHON_FILES[@]}"
run_check "ruff format" ruff format --check "${PYTHON_FILES[@]}"
run_check "yamllint" yamllint --strict .
run_check "ansible-lint" bash -c 'cd ansible && ansible-lint --strict site.yml'
# actionlint uruchamia też shellcheck na blokach run: w workflow
run_check "actionlint (GitHub Actions)" actionlint
run_check "packer fmt" packer fmt -check -diff -recursive packer/
# znaczniki konfliktu trafiaja do repo nawet gdy linter znajomego jezyka ich nie widzi (.md, .txt) — f0b4b5a
run_check "znaczniki konfliktu (merge markers)" python3 ci/conflict_markers.py
# Bramki dokumentacji (#367, #394): domyślnie WŁĄCZONE (decyzja właściciela 2026-12-30).
# docs_gating NAZWA_ZMIENNEJ -> wypisuje 0 (raport) albo 1 (bramka); nieustawiona lub pusta = 1.
# Każda inna wartość to błąd konfiguracji (rc 2, fail-closed): literówka typu "true" nie może po
# cichu wyłączyć bramki.
docs_gating() {
  local value=${!1:-1}
  case $value in
    0 | 1) printf '%s\n' "$value" ;;
    *)
      echo "BŁĄD: $1=$value — dozwolone wyłącznie 0 (raport) lub 1 (bramka)" >&2
      return 2
      ;;
  esac
}
symbol_refs_gating=$(docs_gating WLB_SYMBOL_REFS_GATING)
doc_citations_gating=$(docs_gating WLB_DOC_CITATIONS_GATING)
# odwołania do symboli w dokumentacji (#367)
symbol_refs_args=()
if ((symbol_refs_gating == 1)); then
  symbol_refs_args+=(--gate)
fi
run_check "odwołania do symboli w dokumentacji (symbol_refs; bramka, raport przy WLB_SYMBOL_REFS_GATING=0)" \
  python3 ci/symbol_refs.py --root . --scope docs "${symbol_refs_args[@]}"
# Baza diffu z shimu: WLB_GITLEAKS_BASE (nadpisanie) / GitHub PR (origin/<base>) / GitLab MR (SHA).
diff_base=$(ci_diff_base)
has_diff_base=0
if [[ -n $diff_base ]] && git rev-parse --verify --quiet "${diff_base}^{commit}" >/dev/null; then
  has_diff_base=1
fi
# cytaty plik:linia w dokumentacji (#394)
# --check-content, --check-status i --diff-base działają zawsze jako raport (nie blokują --gate).
doc_citations_args=(--check-content --check-status)
if ((doc_citations_gating == 1)); then
  doc_citations_args+=(--gate)
fi
if ((has_diff_base == 1)); then
  doc_citations_args+=(--diff-base "$diff_base")
fi
run_check "cytaty plik:linia w dokumentacji (doc_citations; bramka, raport przy WLB_DOC_CITATIONS_GATING=0)" \
  python3 ci/doc_citations.py --root . --scope all "${doc_citations_args[@]}"
# centralny indeks dokumentacji docs/README.md (#502 P4): deterministyczny generator,
# od wprowadzenia nie ma długu — bramkuje od razu (bez przełącznika raport/bramka).
run_check "indeks dokumentacji (docs_index --check)" \
  python3 ci/docs_index.py --root . --check
# Drzewo robocze (bieżące pliki) ZAWSZE — to główna obrona: żaden sekret w aktualnym stanie repo.
run_check "gitleaks (drzewo robocze)" gitleaks dir --redact --no-banner .
# Historię skanujemy TYLKO w zakresie commitów WŁASNYCH zmian (base..HEAD), nie całej historii repo.
# Checkout ma fetch-depth:0, więc `gitleaks git .` widział commity INNYCH gałęzi i fałszywie czerwienił
# PR-y na fiksturach testowych z cudzej historii (np. hasła-mocki z gałęzi flavorów), wymuszając
# duplikowanie allowlisty w każdym PR. Zakres base..HEAD obejmuje dokładnie to, co PR dodaje.
if ((has_diff_base == 1)); then
  run_check "gitleaks (commity zmian: ${diff_base}..HEAD)" \
    gitleaks git --redact --no-banner --log-opts="${diff_base}..HEAD" .
else
  # Brak bazy (push/lokalnie bez WLB_GITLEAKS_BASE): pełny skan historii całego repo pominięty świadomie —
  # drzewo robocze pokrywa bieżący stan; skan pełnej historii dawał cross-branch fałszywe trafienia.
  echo "gitleaks: brak bazy (WLB_GITLEAKS_BASE/base ref PR) — skan historii pominięty, skan drzewa wykonany"
fi
finish
