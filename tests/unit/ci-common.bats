#!/usr/bin/env bats
# #25: testy ZACHOWANIA shimu platformy (ci/common.sh) na macierzy github/gitlab/local.
# Grep-test (test_ci_portability.py) pilnuje tylko braku GITHUB_* poza shimem; tu sprawdzamy,
# że funkcje dają właściwy OUTPUT — fundament migracji musi być dowiedziony, nie ręczny.

load helpers

# in_env VAR=val ... -- 'kod' : ładuje common.sh w czystym środowisku platformy i uruchamia kod.
in_env() {
  local envs=()
  while [[ $1 != -- ]]; do
    envs+=("$1")
    shift
  done
  shift
  run env -i PATH="$PATH" HOME="$HOME" "${envs[@]}" bash -c "cd '$REPO_ROOT' && . ci/common.sh && $1"
}

@test "ci_platform: github / gitlab / local" {
  in_env GITHUB_ACTIONS=true -- 'ci_platform'
  [ "$output" = github ]
  in_env GITLAB_CI=true -- 'ci_platform'
  [ "$output" = gitlab ]
  in_env -- 'ci_platform'
  [ "$output" = local ]
}

@test "ci_base_ref: priorytet WLB_BASE_REF > GITHUB_BASE_REF > CI_MR_TARGET" {
  in_env WLB_BASE_REF=w GITHUB_BASE_REF=g CI_MERGE_REQUEST_TARGET_BRANCH_NAME=c -- 'ci_base_ref'
  [ "$output" = w ]
  in_env GITHUB_BASE_REF=g CI_MERGE_REQUEST_TARGET_BRANCH_NAME=c -- 'ci_base_ref'
  [ "$output" = g ]
  in_env CI_MERGE_REQUEST_TARGET_BRANCH_NAME=c -- 'ci_base_ref'
  [ "$output" = c ]
}

@test "ci_ref_name: GitHub i GitLab" {
  in_env GITHUB_REF_NAME=v1 -- 'ci_ref_name'
  [ "$output" = v1 ]
  in_env CI_COMMIT_REF_NAME=feat/x -- 'ci_ref_name'
  [ "$output" = feat/x ]
}

@test "ci_run_id: neutralny WLB_CI_RUN_ID > GitHub > GitLab > local" {
  in_env WLB_CI_RUN_ID=333 GITHUB_RUN_ID=111 CI_PIPELINE_ID=222 -- 'ci_run_id'
  [ "$output" = 333 ]
  in_env GITHUB_RUN_ID=111 -- 'ci_run_id'
  [ "$output" = 111 ]
  in_env CI_PIPELINE_ID=222 -- 'ci_run_id'
  [ "$output" = 222 ]
  in_env -- 'ci_run_id'
  [ "$output" = local ]
}

@test "ci_sha: neutralny WLB_CI_SHA > GitHub > GitLab" {
  in_env WLB_CI_SHA=aaa GITHUB_SHA=bbb CI_COMMIT_SHA=ccc -- 'ci_sha'
  [ "$output" = aaa ]
  in_env GITHUB_SHA=bbb -- 'ci_sha'
  [ "$output" = bbb ]
  in_env CI_COMMIT_SHA=ccc -- 'ci_sha'
  [ "$output" = ccc ]
}

@test "ci_diff_base: GitHub origin/<base>, GitLab MR SHA, nadpisanie" {
  in_env GITHUB_ACTIONS=true GITHUB_BASE_REF=main -- 'ci_diff_base'
  [ "$output" = origin/main ]
  in_env GITLAB_CI=true CI_MERGE_REQUEST_DIFF_BASE_SHA=deadbeef -- 'ci_diff_base'
  [ "$output" = deadbeef ]
  in_env WLB_GITLEAKS_BASE=origin/x GITHUB_BASE_REF=main -- 'ci_diff_base'
  [ "$output" = origin/x ]
}

@test "ci_annotate: GitHub daje ::error title=…::…" {
  in_env GITHUB_ACTIONS=true -- 'ci_annotate error "INFRA" "msg"'
  [ "$output" = '::error title=INFRA::msg' ]
}

@test "ci_annotate: GitLab/local daje zwykły tekst na stderr" {
  in_env GITLAB_CI=true -- 'ci_annotate warning "T" "m" 2>&1'
  [ "$output" = 'WARNING: T — m' ]
  in_env -- 'ci_annotate error "T" "m" 2>&1'
  [ "$output" = 'ERROR: T — m' ]
}

@test "ci_annotate: escaping GitHub (% : , w title; newline w danych)" {
  in_env GITHUB_ACTIONS=true -- $'ci_annotate error "a:b,c%d" "line1\nline2"'
  [ "$output" = '::error title=a%3Ab%2Cc%25d::line1%0Aline2' ]
}

@test "step/endstep: GitHub ::group::/::endgroup::" {
  in_env GITHUB_ACTIONS=true -- 'step "Etap 1"; endstep'
  [ "${lines[0]}" = '::group::Etap 1' ]
  [ "${lines[1]}" = '::endgroup::' ]
}

@test "step: GitLab section_start z nazwą sekcji, local plain" {
  in_env GITLAB_CI=true -- 'step "Etap 1" | tr -d "\r"'
  [[ "$output" == *"section_start:"*":wlb_Etap_1"* ]]
  in_env -- 'step "Etap 1"'
  [[ "$output" == *"== Etap 1"* ]]
}

@test "step/endstep: stos LIFO zamyka właściwą sekcję (zagnieżdżenie, GitLab)" {
  in_env GITLAB_CI=true -- 'step "Zewn"; step "Wewn"; endstep; endstep'
  # endstep #1 zamyka Wewn, endstep #2 zamyka Zewn
  [[ "$output" == *"section_end:"*":wlb_Wewn"* ]]
  [[ "$output" == *"section_end:"*":wlb_Zewn"* ]]
}

@test "ci_clean_env: usuwa GITHUB_OUTPUT i GITHUB_STEP_SUMMARY z podprocesu" {
  in_env GITHUB_ACTIONS=true GITHUB_OUTPUT=/tmp/out GITHUB_STEP_SUMMARY=/tmp/summary -- \
    'ci_clean_env bash -c '\''env | grep -E "^GITHUB_(OUTPUT|STEP_SUMMARY)=" || true'\'''
  [ -z "$output" ]
}

@test "summary: GitHub pisze do pliku, poza GitHubem na stdout" {
  f="$BATS_TEST_TMPDIR/s.md"
  in_env GITHUB_ACTIONS=true GITHUB_STEP_SUMMARY="$f" -- 'printf "tresc\n" | summary'
  [ -f "$f" ]
  grep -q tresc "$f"
  in_env -- 'printf "tresc\n" | summary'
  [ "$output" = tresc ]
}

@test "ci-context.sh: neutralny WLB_CI_RUN_ID i platforma" {
  run env -i PATH="$PATH" HOME="$HOME" WLB_CI_RUN_ID=333 WLB_CI_SHA=aaa WLB_CI_REF=main \
    bash -c "cd '$REPO_ROOT' && ci/ci-context.sh"
  [ "$status" -eq 0 ]
  [[ $output == *"platform=local"* ]]
  [[ $output == *"run_id=333"* ]]
  [[ $output == *"sha=aaa"* ]]
  [[ $output == *"ref=main"* ]]
}
