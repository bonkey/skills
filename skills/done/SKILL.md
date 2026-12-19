---
name: done
description: "Check if a PR already exists; if it does, update the PR. If no PR exists, merge current branch locally into main and push to main remote. If main is protected, create a PR instead."
---

# Done

Ship the current branch — by updating an existing PR, merging locally to main, or creating a PR when main is protected.

The deterministic plumbing (PR check → protected check → fast-forward merge → push) lives in `scripts/ship.sh` so the common local-merge path runs in one shot instead of many model round-trips. **Deciding what to ship is judgment, so the script never stages or commits** — you commit deliberately, it requires a clean committed tree, then it merges and pushes. The script auto-completes only the well-understood happy path; for anything unusual it prints a `HANDOFF` (with full state already gathered) and you take over.

## Workflow

### 0. Pre-flight — verify repo requirements

Find and read whichever convention/instruction files apply to this repo and harness (e.g. `AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md`, `.cursor/rules/*`, `.github/copilot-instructions.md`, `.clinerules`, etc. — follow any `@`-includes). Verify the branch satisfies the rules; fix or surface gaps before continuing. If a repo mandates a check before shipping (e.g. `just ci`), run it now.

### 1. Review and commit

Look at `git status` / the diff and confirm the working tree contains **only the change you intend to ship** — watch for unrelated edits or stray/untracked files. Stage deliberately (`git add -A` only once you've confirmed the tree is clean of anything that shouldn't ship; otherwise stage specific paths), then commit with a crafted message. Leave the working tree clean.

### 2. Run the ship script

From inside the branch's worktree:

```bash
skills/done/scripts/ship.sh
```

The script prints a `=== SHIP: STATE ===` block, then one of:

- **`=== SHIP: DONE ===`** — the local-merge happy path completed (fast-forwarded the default branch to your commit(s), pushed to origin, worktree preserved). On the default branch, the script pushes its unpushed commits to origin and prints the same block. Go to **Step 3**.
- **`=== SHIP: HANDOFF ===`** — the script stopped on purpose; read `suggested_path:` and the `reason:` lines and continue below. The STATE block is complete, so don't re-gather it.
- **`=== SHIP: ERROR ===`** — a step failed; read `step:`/`detail:`, investigate, and resolve manually.

`suggested_path` routing:

| `suggested_path` | What it means | Do this |
|---|---|---|
| `update-pr`   | An open PR already exists | **Step 2a** |
| `create-pr`   | Default branch is protected | **Step 2b** |
| `commit`      | Uncommitted changes in the tree | Review them (Step 1) — exclude anything unrelated — commit, then re-run Step 2 |
| `resolve`     | A merge/rebase/conflict is in progress | Resolve it, then re-run Step 2 |
| `manual`      | Detached HEAD; on the default branch with nothing the script can push, or behind origin; local `<default>` holds commits that origin lacks; or the branch does not contain `origin/<default>` | Local `<default>` holds commits origin lacks: they are not part of this ship, so never rebase onto local `<default>` or push it. Keep them out of the branch, bring in `origin/<default>`, run the checks, push with `git push origin HEAD:<default>`, report that local `<default>` still holds those commits, and go to **Step 3**. Branch lacks `origin/<default>`: rebase onto or merge `origin/<default>`, not local `<default>`, run the checks again, then re-run Step 2. Otherwise reconcile the stated condition, then re-run Step 2 |
| `push-remote` | The default branch's checkout holds uncommitted changes to files this branch changes | Never stash or commit those files. Push the fast-forward to origin with `git push origin HEAD:<default>`. Report that the local default branch is behind origin and that the other checkout's work may conflict with the pushed files. Go to **Step 3** |
| `nothing`     | Nothing to ship | Confirm with the user; likely already shipped |

### 2a. Update existing PR

Push the current branch to its remote so the PR updates:

```bash
wt step push
```

### 2b. Create PR (main is protected)

Push the current branch and open a PR:

```bash
wt step push
gh pr create --fill
```

### 3. Update related ticket

If a related ticket is known (Jira, Linear, GitHub issue, etc. — from branch name, commit messages, PR body, or conversation context), update its status to reflect the ship:

- **PR updated** → move ticket to "In Review" (or equivalent) if not already there
- **Merged to main** (via local merge or PR merge) → move ticket to "Done" / "Closed" / "Shipped"

If no ticket is obviously linked, skip this step — don't guess.

### 4. Confirm

Report what happened, drawing the facts from the script's output (or the PR path you took):

- **Merged locally, or pushed from the default branch** (`SHIP: DONE`): report the `old → new` commit on the default branch and the changes summary
- **PR updated**: report the PR URL
- **PR created**: report the PR URL
- **Ticket updated**: report the ticket ID and new status (if applicable)

## Reference

- `scripts/ship.sh` — the deterministic local-merge path; reads as the source of truth for the decision tree.
- For `wt` command details, see `references/worktrunk.md`.
