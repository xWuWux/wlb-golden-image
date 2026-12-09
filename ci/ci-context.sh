#!/usr/bin/env bash
# Neutralny kontekst CI dla adapterów Pythona (#25, WP5).
# Wypisuje klucz=wartość; źródłem prawdy są funkcje z ci/common.sh, a nie surowe GITHUB_*/CI_*.
# Użycie: eval "$(ci/ci-context.sh)" albo odczyt konkretnego klucza.
set -euo pipefail
# shellcheck source=ci/common.sh
. "$(dirname "$0")/common.sh"
printf 'platform=%s\nrun_id=%s\nsha=%s\nref=%s\n' \
  "$(ci_platform)" "$(ci_run_id)" "$(ci_sha)" "$(ci_ref_name)"
