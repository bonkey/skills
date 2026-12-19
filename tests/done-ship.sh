#!/usr/bin/env bash
# Fixture tests for skills/done/scripts/ship.sh.
#
# Each case builds a fresh bare origin, a main checkout, a second clone that
# pushes upstream commits, and a linked feature worktree. It runs ship.sh from
# the feature worktree with a `gh` shim (no open PR, default branch not
# protected), then checks the output and the refs.
#
# Git and Worktrunk run with empty user configs, so commits are unsigned and
# no user hook runs.
#
# Usage: tests/done-ship.sh

set -uo pipefail

here="$(cd "$(dirname "$0")" && pwd -P)"
ship="$here/../skills/done/scripts/ship.sh"

command -v wt >/dev/null 2>&1 || { echo "wt not found" >&2; exit 1; }

tmp_root="$(mktemp -d "${TMPDIR:-/tmp}/done-ship.XXXXXX")" || exit 1
tmp_root="$(cd "$tmp_root" && pwd -P)" || exit 1
trap 'rm -rf "$tmp_root"' EXIT

export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null GIT_CONFIG_NOSYSTEM=1
export GIT_AUTHOR_NAME=fixture GIT_AUTHOR_EMAIL=fixture@example.invalid
export GIT_COMMITTER_NAME=fixture GIT_COMMITTER_EMAIL=fixture@example.invalid
: > "$tmp_root/wt-user.toml"
: > "$tmp_root/wt-system.toml"
export WORKTRUNK_CONFIG_PATH="$tmp_root/wt-user.toml"
export WORKTRUNK_SYSTEM_CONFIG_PATH="$tmp_root/wt-system.toml"

mkdir -p "$tmp_root/bin"
cat > "$tmp_root/bin/gh" <<'EOF'
#!/usr/bin/env bash
# `gh pr list` prints no URL; `gh api .../branches/<b>` prints the protected flag.
[ "${1:-}" = "api" ] && echo false
exit 0
EOF
chmod +x "$tmp_root/bin/gh"
export PATH="$tmp_root/bin:$PATH"

# --- fixture helpers --------------------------------------------------------

commit() {      # commit <repo> <file> <content> <message>
  printf '%s\n' "$3" > "$1/$2"
  git -C "$1" add "$2"
  git -C "$1" commit -q -m "$4"
}

setup() {       # setup <dir>: sets root, origin, main, other, feat
  root="$1"
  origin="$root/origin.git"; main="$root/main"; other="$root/other"; feat="$root/feat"
  mkdir -p "$root"
  git init -q --bare -b main "$origin"
  git init -q -b main "$main"
  commit "$main" shared.txt base "base"
  git -C "$main" remote add origin "$origin"
  git -C "$main" push -q -u origin main
  git -C "$main" remote set-head origin main >/dev/null
  git clone -q "$origin" "$other"
  git -C "$main" worktree add -q -b feat "$feat"
}

upstream() {    # upstream <n>: push n commits to origin from the other clone
  git -C "$other" pull -q --ff-only
  for i in $(seq "$1"); do commit "$other" "up$i.txt" "up $i" "upstream $i"; done
  git -C "$other" push -q origin main
}

rev() { git -C "$1" rev-parse "$2"; }
short() { git -C "$feat" rev-parse --short "$1"; }

run_ship() { ( cd "${1:-$feat}" && "$ship" ) > "$root/out" 2>&1; }   # run_ship [checkout]

# --- assertions -------------------------------------------------------------

case_ok=1
check() {       # check <label> <command...>
  "${@:2}" || { echo "    FAIL: $1"; case_ok=0; }
}
has() { grep -qF -- "$1" "$root/out"; }
has_line() { grep -qxF -- "$1" "$root/out"; }
same() { [ "$1" = "$2" ]; }
clean() { [ -z "$(git -C "$1" status --porcelain)" ]; }
no_rebase_open() {
  ( cd "$feat" && [ ! -e "$(git rev-parse --git-path rebase-merge)" ] && [ ! -e "$(git rev-parse --git-path rebase-apply)" ] )
}

# --- cases ------------------------------------------------------------------

case_level_main() {
  setup "$tmp_root/level-main"
  local base; base="$(rev "$main" main)"
  commit "$feat" feat.txt feat "feature file"
  local tip; tip="$(rev "$feat" HEAD)"
  run_ship
  check "DONE" has "=== SHIP: DONE ==="
  check "origin at the branch tip" same "$(rev "$origin" main)" "$tip"
  check "local main at the branch tip" same "$(rev "$main" main)" "$tip"
  check "old is the previous tip" has_line "old: $(short "$base")"
  check "main checkout clean" clean "$main"
  check "main checkout has the file" test -f "$main/feat.txt"
}

case_dirty_main_file() {
  setup "$tmp_root/dirty-main-file"
  commit "$feat" shared.txt feature "feature edit"
  printf 'local edit\n' > "$main/shared.txt"
  local o m; o="$(rev "$origin" main)"; m="$(rev "$main" main)"
  run_ship
  check "push-remote" has_line "suggested_path: push-remote"
  check "origin unchanged" same "$(rev "$origin" main)" "$o"
  check "local main unchanged" same "$(rev "$main" main)" "$m"
  check "main checkout edit kept" same "$(cat "$main/shared.txt")" "local edit"
}

case_main_behind() {
  setup "$tmp_root/main-behind"
  upstream 3
  local old; old="$(rev "$origin" main)"
  git -C "$feat" fetch -q
  git -C "$feat" merge -q --ff-only origin/main
  commit "$feat" feat.txt feat "feature file"
  local tip; tip="$(rev "$feat" HEAD)"
  run_ship
  check "DONE" has "=== SHIP: DONE ==="
  check "origin at the branch tip" same "$(rev "$origin" main)" "$tip"
  check "local main at the branch tip" same "$(rev "$main" main)" "$tip"
  check "old is origin's previous tip" has_line "old: $(short "$old")"
  check "main checkout clean" clean "$main"
  check "main checkout has upstream and branch files" test -f "$main/up3.txt" -a -f "$main/feat.txt"
}

case_branch_lacks_origin() {
  setup "$tmp_root/branch-lacks-origin"
  commit "$feat" feat.txt feat "feature file"
  upstream 1
  local o m f; o="$(rev "$origin" main)"; m="$(rev "$main" main)"; f="$(rev "$feat" HEAD)"
  run_ship
  check "manual" has_line "suggested_path: manual"
  check "reason names origin/main" has "rebase onto or merge origin/main (not local main)"
  check "origin unchanged" same "$(rev "$origin" main)" "$o"
  check "local main unchanged" same "$(rev "$main" main)" "$m"
  check "branch unchanged" same "$(rev "$feat" HEAD)" "$f"
}

case_nothing_main_behind() {
  setup "$tmp_root/nothing-main-behind"
  upstream 2
  run_ship
  check "nothing" has_line "suggested_path: nothing"
}

foreign_checks() {   # foreign_checks <origin tip> <local main tip>
  check "manual" has_line "suggested_path: manual"
  check "foreign commit listed" has "foreign work"
  check "way on named" has "git push origin HEAD:main"
  check "origin unchanged" same "$(rev "$origin" main)" "$1"
  check "local main unchanged" same "$(rev "$main" main)" "$2"
}

case_foreign_commit() {
  setup "$tmp_root/foreign-commit"
  commit "$main" foreign.txt foreign "foreign work"
  commit "$feat" feat.txt feat "feature file"
  local o m; o="$(rev "$origin" main)"; m="$(rev "$main" main)"
  run_ship
  foreign_checks "$o" "$m"
}

case_foreign_commit_in_branch() {
  setup "$tmp_root/foreign-commit-in-branch"
  commit "$main" foreign.txt foreign "foreign work"
  git -C "$feat" merge -q --ff-only main
  commit "$feat" feat.txt feat "feature file"
  local o m; o="$(rev "$origin" main)"; m="$(rev "$main" main)"
  run_ship
  foreign_checks "$o" "$m"
}

case_merged_origin_main() {
  setup "$tmp_root/merged-origin-main"
  commit "$feat" shared.txt feature "feature edit"
  commit "$feat" feat.txt feat "feature file"
  git -C "$other" pull -q --ff-only
  commit "$other" shared.txt upstream "upstream edit"
  git -C "$other" push -q origin main
  git -C "$main" pull -q --ff-only
  git -C "$feat" fetch -q
  git -C "$feat" merge -q origin/main >/dev/null 2>&1
  printf 'feature\nupstream\n' > "$feat/shared.txt"
  git -C "$feat" add shared.txt
  git -C "$feat" commit -q --no-edit
  local tip; tip="$(rev "$feat" HEAD)"
  run_ship
  check "DONE" has "=== SHIP: DONE ==="
  check "branch tip unchanged" same "$(rev "$feat" HEAD)" "$tip"
  check "origin at the merge commit" same "$(rev "$origin" main)" "$tip"
  check "local main at the merge commit" same "$(rev "$main" main)" "$tip"
  check "merge commit on origin" same "$(git -C "$origin" rev-list --merges -n 1 main)" "$tip"
  check "no rebase left open" no_rebase_open
}

case_on_main_unpushed() {
  setup "$tmp_root/on-main-unpushed"
  local old; old="$(rev "$origin" main)"
  commit "$main" local.txt local "local work"
  local tip; tip="$(rev "$main" HEAD)"
  run_ship "$main"
  check "DONE" has "=== SHIP: DONE ==="
  check "origin at the local tip" same "$(rev "$origin" main)" "$tip"
  check "old is origin's previous tip" has_line "old: $(short "$old")"
}

case_on_main_diverged() {
  setup "$tmp_root/on-main-diverged"
  commit "$main" local.txt local "local work"
  upstream 1
  local o m; o="$(rev "$origin" main)"; m="$(rev "$main" main)"
  run_ship "$main"
  check "manual" has_line "suggested_path: manual"
  check "reason names behind" has "local main is 1 commit(s) behind origin/main"
  check "origin unchanged" same "$(rev "$origin" main)" "$o"
  check "local main unchanged" same "$(rev "$main" main)" "$m"
}

case_space_in_path() {
  setup "$tmp_root/space in path"
  commit "$feat" shared.txt feature "feature edit"
  printf 'local edit\n' > "$main/shared.txt"
  run_ship
  check "STATE prints the full path" has_line "default_checked_out_at: $main"
  check "push-remote" has_line "suggested_path: push-remote"
}

# --- runner -----------------------------------------------------------------

cases=(
  level_main dirty_main_file main_behind branch_lacks_origin nothing_main_behind
  foreign_commit foreign_commit_in_branch merged_origin_main on_main_unpushed
  on_main_diverged space_in_path
)
passed=0 failed=0
for c in "${cases[@]}"; do
  case_ok=1
  "case_$c"
  if [ "$case_ok" = 1 ]; then
    echo "PASS $c"; passed=$((passed + 1))
  else
    echo "FAIL $c"; sed 's/^/    | /' "$root/out"; failed=$((failed + 1))
  fi
done
echo "$passed passed, $failed failed"
[ "$failed" = 0 ]
