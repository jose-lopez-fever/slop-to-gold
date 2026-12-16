# Working in this repo

This repo is **public**, and it is the source of truth for the slop-to-gold skill and everything that runs it on a laptop: scheduled tasks now, hooks when there are any.

- Never write a private value here: names, emails, employers, private repositories, PRs, tickets, internal systems. That covers files, branch names, commit messages and pull request text. Use placeholders such as `your-org/your-repo`. Private values go in `~/.config/slop-to-gold/`.
- Change things here first, then run `scripts/sync.py apply`. If something was changed locally instead, such as a task edited in the desktop app, run `scripts/sync.py capture`.
- `sync.py` can't see a task's title or schedule. When they change, update `task.json` and the task in the app together.
- A change is done when `scripts/sync.py status` prints `in sync`, the README that describes it is current, and it is committed. Never skip the git hooks.
- Some setups stamp every commit or pull request an agent makes with company metadata. The push hook blocks such a commit, but nothing checks pull request text. Don't strip the stamp or work around the tool that adds it: leave the change staged and ask the owner to commit, push and open the pull request from their own terminal.
- The denylist only catches terms it knows. Read the whole diff for private details before you push, and add new terms to it.

## Adding things

- **Scheduled task:** `scheduled-tasks/<task-id>/` with `prompt.md` (private values as `- KEY: placeholder` lines in a Config block), `task.json` (title, description, schedule) and `README.md`. Add `~/.config/slop-to-gold/tasks/<task-id>.conf`, and list it in the main README.
- **Hook:** `hooks/<name>/` with the script and a `README.md` that shows the `settings.json` entry. Point the entry at the script in this repo, so there is no second copy. Read private values from `~/.config/slop-to-gold/`.
