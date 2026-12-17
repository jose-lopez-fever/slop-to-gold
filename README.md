# slop-to-gold

![Slop to Gold: a machine turns AI slop into gold bars by running the code, with the verdicts PASS, PASS+NOTES, FAIL and BLOCKED](assets/header.jpg)

A Claude skill that verifies a GitHub pull request by **running it**, not by reading the diff, and returns a verdict you can trust without reading the code: **PASS**, **PASS+NOTES**, **FAIL** or **BLOCKED**, each backed by command output.

It follows Lauren Tan's (poteto) talk "All Code Is Slop (Except Mine)" and her inverse pyramid of trust: effort goes first where it is deterministic and cheap (the codebase, static analysis, running the change) and human review comes last. The verdict words, the block rule and the lane briefs come from her [pstack](https://github.com/poteto) skills; copies are in `skill/slop-to-gold/references/pstack/` under their MIT licenses.

## How it works

1. Builds the PR's context: head and merge-base worktrees, the changed files, the analyzer diagnostics the PR adds.
2. Turns the PR's intent (ticket, description, commits) into 3-7 claims that can fail.
3. Runs four independent lanes, in parallel when subagents are available:
   - **A. Gates:** the repo's own checks at baseline and head, plus mutants to prove the tests can fail.
   - **B. Claims:** each claim proven by a run designed to be able to fail.
   - **C. Break it:** adversarial repros, and the one fact the change is safe because of.
   - **D. Pyramid audit:** which layer should have caught each problem, with a concrete fix.
4. Reruns every finding itself and keeps only what a command proves. It blocks only for a problem it can show.
5. Reports the verdict, the evidence, the pyramid gaps and the cost, ending with a machine-readable line: `VERDICT: <verdict> <owner/repo>#<n> head=<sha> patch=<patch-id>`.

It never writes to GitHub on its own (no comments, reviews or pushes), never deploys and uses synthetic data.

## Repository layout

```
skill/slop-to-gold/      the skill (SKILL.md, lane briefs, scripts, pstack references)
scheduled-tasks/         desktop-app scheduled tasks, one folder each (prompt, title and schedule, README)
scripts/package.sh       builds dist/slop-to-gold.skill for uploading
scripts/sync.py          keeps a local setup in sync with this repo, and private values out of it
.githooks/               block commits and pushes that contain private terms
assets/                  the README header image
AGENTS.md                rules for agents (and people) changing this repo
```

## Install the skill

**Claude.ai or the Claude desktop app:** run `scripts/package.sh`, then upload `dist/slop-to-gold.skill` in Settings > Capabilities > Skills (or wherever your app lets you add a skill).

**Claude Code:** link the folder into your skills, so a `git pull` updates it:

```bash
git clone https://github.com/jose-lopez-fever/slop-to-gold.git ~/projects/slop-to-gold
ln -s ~/projects/slop-to-gold/skill/slop-to-gold ~/.claude/skills/slop-to-gold
```

Then ask Claude to verify a PR (`/slop-to-gold owner/repo#123`, a pull URL, or "is this PR safe to merge?").

### Requirements

- `gh` logged in with read access to the repo, `git`, `python3`, `jq`.
- Optional analyzers, skipped and listed when missing: `ruff`, `shellcheck`, `actionlint`, `hadolint`, `gitleaks`.
- An ordinary PR takes about ten minutes and a few hundred thousand tokens across the lanes. Ask for a quick check to run only lanes A and D.

## Run it automatically on your PRs

See [`slop-to-gold-pr-verification`](scheduled-tasks/slop-to-gold-pr-verification/README.md): a scheduled task for the Claude desktop app that verifies your new or changed PRs in any repo, skips heads already verified, checks your usage before spending, and records each verdict in a local file, without writing anything to GitHub.

## Keeping a local setup in sync

This repo is the source of truth. The skill is a symlink into it, so there is only one copy. A scheduled task can't be a symlink, because its prompt needs private values (your login, your repos), so `scripts/sync.py` builds it from the public prompt and a private file outside the repo.

Set it up once:

1. Create `~/.config/slop-to-gold/tasks/slop-to-gold-pr-verification.conf` with the Config values you want to replace, one per line, e.g. `LOGIN: octocat`.
2. Create `~/.config/slop-to-gold/denylist.txt` with one regex per line for terms that must never be published (your name, employer, private repos, ticket prefixes). Literals that are fine, such as your public login, go in `allowlist.txt`.
3. Turn on the hooks: `git config core.hooksPath .githooks`. Also set a `user.name` and `user.email` for this clone that you are happy to publish.

Then:

| Command | What it does |
|---|---|
| `scripts/sync.py status` | says what differs, including local tasks and hooks that use slop-to-gold but aren't here |
| `scripts/sync.py apply` | repo to local, after a `git pull` or an edit here |
| `scripts/sync.py capture` | local to repo, after editing a task in the app; restores the placeholders |
| `scripts/sync.py leaks` | scans staged changes for private terms (the hooks run this) |

## Contributing

Changes to models, effort or lane briefs should be checked against a PR with known findings before relying on them; see `skill/slop-to-gold/references/benchmarks.md`. Open a PR with what you changed and the benchmark run that backs it.

## License

MIT, see [LICENSE](LICENSE). The pstack and cursor-team-kit files keep their own MIT licenses.
