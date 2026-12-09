#!/usr/bin/env bash
# Mostek statusów dual-run uruchamiany w GitLab CI (#25, WP5).
# Id pipeline'u pochodzi z shimu ci/common.sh (`ci_run_id`), a nie z identyfikatora GitHub Actions.
# Domyślnie bridge działa dry-run; `--post` wymaga tokenu GitHuba i jest osobną aktywacją.
set -euo pipefail
# shellcheck source=ci/common.sh
. "$(dirname "$0")/common.sh"
[[ $(ci_platform) == gitlab ]] || die "mostek statusów GitLab→GitHub działa tylko na GitLabie"
python3 ci/gitlab_status_bridge.py --pipeline-id "$(ci_run_id)" "$@"
