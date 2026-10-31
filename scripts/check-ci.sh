#!/usr/bin/env bash
set -uo pipefail

# --- Repository setup ---
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(git -C "$script_dir" rev-parse --show-toplevel 2>/dev/null)" || {
  printf 'ERROR: cannot locate the Git repository for %s\n' "$script_dir" >&2
  exit 2
}
cd "$repo_root" || exit 2

failures=0
active_dir="$repo_root/.agents/plans/active"

# --- Active-plan gate ---
report_path() {
  local path="$1"
  printf 'ERROR: unfinished plan entry: %q\n' "${path#"$repo_root"/}" >&2
}

check_entries() {
  local directory="$1"
  local entry name
  local entries=()

  if [[ ! -r "$directory" || ! -x "$directory" ]]; then
    printf 'ERROR: cannot inspect active plan directory: %q\n' "${directory#"$repo_root"/}" >&2
    return 1
  fi

  entries=("$directory"/*)
  for entry in "${entries[@]}"; do
    name="${entry##*/}"
    if [[ "$directory" == "$active_dir" && "$name" == .gitkeep ]]; then
      if [[ -L "$entry" || ! -f "$entry" || -s "$entry" ]]; then
        report_path "$entry"
        failures=$((failures + 1))
      fi
      continue
    fi

    report_path "$entry"
    failures=$((failures + 1))
    if [[ -d "$entry" && ! -L "$entry" ]]; then
      check_entries "$entry" || true
    fi
  done
}

check_active_plans() {
  local parent
  for parent in "$repo_root/.agents" "$repo_root/.agents/plans"; do
    if [[ -L "$parent" || ( -e "$parent" && ! -d "$parent" ) ]]; then
      report_path "$parent"
      failures=$((failures + 1))
      return
    fi
    if [[ ! -e "$parent" ]]; then
      printf 'PASS: no active plan directory\n'
      return
    fi
  done

  if [[ -L "$active_dir" ]]; then
    report_path "$active_dir"
    failures=$((failures + 1))
    return
  fi
  if [[ ! -e "$active_dir" ]]; then
    printf 'PASS: no active plan directory\n'
    return
  fi
  if [[ ! -d "$active_dir" ]]; then
    report_path "$active_dir"
    failures=$((failures + 1))
    return
  fi

  local before=$failures
  shopt -s nullglob dotglob
  check_entries "$active_dir" || failures=$((failures + 1))
  if (( failures == before )); then
    printf 'PASS: no unfinished active plans\n'
  fi
}

# --- PR diff whitespace gate ---
check_diff_whitespace() {
  local base="${CI_DIFF_BASE:-}"
  local head="${CI_DIFF_HEAD:-HEAD}"
  if [[ -z "$base" ]]; then
    printf 'ERROR: set CI_DIFF_BASE to the target commit or branch before checking PR whitespace\n' >&2
    failures=$((failures + 1))
    return
  fi
  if ! git rev-parse --verify --quiet "${base}^{commit}" >/dev/null; then
    printf 'ERROR: CI_DIFF_BASE does not resolve to a commit: %q\n' "$base" >&2
    failures=$((failures + 1))
    return
  fi
  if ! git rev-parse --verify --quiet "${head}^{commit}" >/dev/null; then
    printf 'ERROR: CI_DIFF_HEAD does not resolve to a commit: %q\n' "$head" >&2
    failures=$((failures + 1))
    return
  fi
  if ! git merge-base "$base" "$head" >/dev/null 2>&1; then
    printf 'ERROR: CI_DIFF_BASE and CI_DIFF_HEAD have no common ancestor\n' >&2
    failures=$((failures + 1))
    return
  fi
  if git diff --check "${base}...${head}" >/dev/null 2>&1; then
    printf 'PASS: no whitespace errors in changes from %q to %q\n' "$base" "$head"
  else
    printf 'ERROR: git diff --check failed for PR changes from %q to %q; run git diff --check locally for details\n' "$base" "$head" >&2
    failures=$((failures + 1))
  fi
}

# --- Repository state gate ---
check_repo_state() {
  local failed=0 tracked unexpected changed bad machine
  tracked=$(git ls-files -- config)
  if [[ -n "$tracked" ]]; then
    unexpected=$(printf '%s\n' "$tracked" | grep -vE '\.example\.json$' || true)
    if [[ -n "$unexpected" ]]; then
      printf 'ERROR: only *.example.json may be tracked under config/:\n%s\n' "$unexpected" >&2
      failed=1
    fi
  fi
  local base="${CI_DIFF_BASE:-}" head="${CI_DIFF_HEAD:-HEAD}"
  if [[ -n "$base" ]] && git rev-parse --verify --quiet "${base}^{commit}" >/dev/null; then
    changed=$(git diff --name-only "${base}...${head}" 2>/dev/null || true)
    bad=$(printf '%s\n' "$changed" | grep -vE '^\.env\.example$' \
      | grep -E '^(config/.*\.local\.json|config/\.ra2yr-prepare\.json|\.env(\..*)?|build/|tmp/|local/|\.agents/plans/local/)' || true)
    if [[ -n "$bad" ]]; then
      printf 'ERROR: PR changes must not include local configuration, build output or scratch state:\n%s\n' "$bad" >&2
      failed=1
    fi
  fi
  machine=$(grep -nE '/mnt/|/home/|[A-Za-z]:\\\\' config/*.example.json 2>/dev/null || true)
  if [[ -n "$machine" ]]; then
    printf 'ERROR: example configuration must not contain machine-specific paths:\n%s\n' "$machine" >&2
    failed=1
  fi
  if (( failed )); then
    failures=$((failures + 1))
  else
    printf 'PASS: tracked configuration and PR paths are default-state\n'
  fi
}

check_local_build() {
  if [[ -f build/game-runtime/artifacts/manifest.json ]]; then
    if python3 scripts/check_build_current.py; then
      printf 'PASS: canonical build matches current vendor sources\n'
    else
      failures=$((failures + 1))
    fi
  else
    printf 'SKIP: no canonical build in this environment\n'
  fi
}

# --- Vendor integrity and standard-library tests ---
check_vendor_sources() {
  local args=()
  if [[ -n "${CI_DIFF_BASE:-}" ]]; then
    args+=(--diff-base "$CI_DIFF_BASE" --diff-head "${CI_DIFF_HEAD:-HEAD}")
  fi
  if python3 scripts/vendor_sources.py "${args[@]}"; then
    printf 'PASS: vendor sources and declared maintenance whitespace verified\n'
  else
    printf 'ERROR: vendor source verification failed\n' >&2
    failures=$((failures + 1))
  fi
}

check_action_docs() {
  if python3 scripts/gen_action_docs.py --check; then
    printf 'PASS: generated Action catalog is current\n'
  else
    printf 'ERROR: docs/actions/catalog.md is stale; run python3 scripts/gen_action_docs.py\n' >&2
    failures=$((failures + 1))
  fi
}

check_python_tests() {
  if python3 -m unittest discover -s tests -v; then
    printf 'PASS: standard-library offline tests\n'
  else
    printf 'ERROR: standard-library offline tests failed\n' >&2
    failures=$((failures + 1))
  fi
}

# --- Run all gates and report the result ---
check_active_plans
check_diff_whitespace
check_repo_state
check_local_build
check_vendor_sources
check_action_docs
check_python_tests

if (( failures > 0 )); then
  printf 'FAIL: %d CI check(s) failed\n' "$failures" >&2
  exit 1
fi
printf 'PASS: all CI checks passed\n'
