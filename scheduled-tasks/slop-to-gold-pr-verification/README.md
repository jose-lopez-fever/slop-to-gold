# Scheduled task: verify my PRs with slop-to-gold

A wrapper that runs the [slop-to-gold](../../skill/slop-to-gold/SKILL.md) skill on your own open pull requests and records each verdict in a local file. It writes nothing to GitHub, so reviewers don't see an extra check on your PRs. It runs on your laptop as a local scheduled task in the Claude desktop app, with your own `gh` login.

## What it does on each run

1. Finds your open PRs (drafts included) in every repo, or in the repos you list.
2. Skips heads that already have a `slop-to-gold` verdict, and copies the verdict to a new head whose patch is unchanged (a rebase, an amended message), without running anything.
3. Checks your plan's usage before spending: if verifying would take the 5-hour window over 50% or the weekly one over today's limit, it holds the PRs, sends you a push notification and asks which ones to run.
4. Verifies at most 2 PRs per run in throwaway git worktrees, never in your working copies, and records PASS / PASS+NOTES (success), FAIL (failure) or BLOCKED (error) for the head SHA.

The only writes are the verdicts file, a usage ledger file and temporary worktrees (plus a clone, if a repo isn't cloned yet under `~/projects`).

## Set it up

1. Install the skill first (see the [main README](../../README.md)).
2. In the Claude desktop app, create a scheduled task with the title, description and schedule in [`task.json`](task.json) and the contents of [`prompt.md`](prompt.md) as its prompt. The schedule there is hourly at :45, 07:45 to 20:45, Monday to Friday. The app adds a fixed delay to each recurring task (up to about 15 minutes), so check the next run time it shows and adjust the minute if you want runs to start at a given time.
3. Set your own values in the **Config** block at the top of the prompt: your `LOGIN`, the repos in scope, PRs to skip, and where your clones live. Either edit the task by hand, or keep them in a private file and let `scripts/sync.py` fill them in (see [Keeping a local setup in sync](../../README.md#keeping-a-local-setup-in-sync)).

The task needs `gh` logged in on the laptop with read access to the repos in scope.

## Weekly limit

The weekly limit grows through the week, so the task can't use up the quota early and doesn't hold PRs when there is plenty left. Set it in `WEEKLY_LIMITS`; the default adds 16 points a day:

| Monday | Tuesday | Wednesday | Thursday | Friday |
|---|---|---|---|---|
| 16% | 32% | 48% | 64% | 80% |

- It is compared with your total weekly usage, your own work included, not only what this task spent. The last 20% is never used without asking you.
- The default assumes a quota that resets around Monday. On the reset day, Friday's limit applies until the reset, because that usage still belongs to last week. If yours resets on another day, reorder the values.

## Reading the results

The full report is in the task's run in the desktop app. `VERDICTS` (default `~/.claude/scheduled-tasks/slop-to-gold-pr-verification/verdicts.tsv`) keeps one tab-separated row per verdict: time, PR, head SHA, state and description. The description carries the verdict, the number of blocking findings and notes, and the patch id (`patch <12 chars>`) that the verdict covers. The task reads this file to skip heads it already verified, so don't delete it unless you want every open PR verified again.

| State | Meaning |
|---|---|
| success | PASS or PASS+NOTES |
| failure | FAIL: at least one blocking finding proven by a run |
| error `BLOCKED: …` | the change could not be run |
| error `run failed: …` | the run itself broke; retried at most twice per head |
| pending `running` | a run is on it |
| pending `awaiting approval` | held by the usage gate; answer in the task's session |

## Usage ledger

`LEDGER` (default `~/.claude/scheduled-tasks/slop-to-gold-pr-verification/usage.tsv`) gets one row per verified PR, with usage before and after. The gate uses the last rows to estimate what the next PR will cost. If you rename the task, the default path still points at the old folder, which is fine; change it only if you want a fresh history.
