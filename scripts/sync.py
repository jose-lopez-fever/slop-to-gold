#!/usr/bin/env python3
"""Keep a local Claude setup in sync with this repo without publishing private values.

  sync.py status         report drift between this repo and the local setup (exit 1 if any)
  sync.py apply          repo -> local: link the skill, write each task with its private values
  sync.py capture        local -> repo: copy edits made to a local task, with placeholders restored
  sync.py leaks          scan the staged files, and the commit identity, for private terms
  sync.py leaks A..B     scan the commits in a range: added lines, file names, messages, authors

Private files live in ~/.config/slop-to-gold (override with SLOP_TO_GOLD_PRIVATE), never here:
  tasks/<task-id>.conf   `KEY: value` lines that replace the Config values of that task's prompt
  denylist.txt           one case-insensitive regex per line that must never be published
  allowlist.txt          optional literals removed before matching, such as this repo's owner
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLAUDE = Path.home() / ".claude"
PRIVATE = Path(os.environ.get("SLOP_TO_GOLD_PRIVATE", Path.home() / ".config/slop-to-gold"))
SKILL = ROOT / "skill/slop-to-gold"
SKILL_LINK = CLAUDE / "skills/slop-to-gold"
KEY_LINE = re.compile(r"^- ([A-Z][A-Z_]*): (.*)$", re.M)


def tasks():
    return sorted(p.parent for p in (ROOT / "scheduled-tasks").glob("*/task.json"))


def local_file(task):
    return CLAUDE / "scheduled-tasks" / task.name / "SKILL.md"


def set_values(prompt, values, source):
    unknown = set(values) - {m[1] for m in KEY_LINE.finditer(prompt)}
    if unknown:
        sys.exit(f"{source}: keys not in the prompt's Config block: {', '.join(sorted(unknown))}")
    return KEY_LINE.sub(lambda m: f"- {m[1]}: {values.get(m[1], m[2])}", prompt)


def private_values(task):
    path = PRIVATE / "tasks" / f"{task.name}.conf"
    if not path.exists():
        sys.exit(f"missing {path}: create it with the Config values to use locally")
    lines = [l for l in path.read_text().splitlines() if l.strip() and not l.startswith("#")]
    return {k.strip(): v.strip() for k, v in (l.split(":", 1) for l in lines)}


def render(task):
    meta = json.loads((task / "task.json").read_text())
    prompt = set_values((task / "prompt.md").read_text(), private_values(task), task.name)
    return f"---\nname: {task.name}\ndescription: {meta['description']}\n---\n\n{prompt.strip()}\n"


def unpublished():
    """Local tasks and hooks that mention slop-to-gold but are not in this repo."""
    known = {t.name for t in tasks()}
    for path in sorted((CLAUDE / "scheduled-tasks").glob("*/SKILL.md")):
        if path.parent.name not in known and "slop-to-gold" in path.read_text():
            yield f"scheduled task {path.parent.name} is not in the repo"
    for path in (CLAUDE / "settings.json", CLAUDE / "settings.local.json"):
        hooks = json.loads(path.read_text()).get("hooks", {}) if path.exists() else {}
        for command in re.findall(r'"command": "((?:[^"\\]|\\.)*)"', json.dumps(hooks)):
            if "slop-to-gold" in command and str(ROOT / "hooks") not in command:
                yield f"a hook in {path.name} does not run from the repo's hooks/: {command}"


def status():
    drift = list(unpublished())
    if not SKILL_LINK.exists() or SKILL_LINK.resolve() != SKILL:
        drift.append(f"skill: {SKILL_LINK} does not link to {SKILL}")
    for task in tasks():
        path = local_file(task)
        if not path.exists():
            drift.append(f"task {task.name}: not installed")
        elif path.read_text().strip() != render(task).strip():
            drift.append(f"task {task.name}: local and repo differ (apply or capture)")
    print("\n".join(drift) or "in sync")
    return bool(drift)


def apply():
    if SKILL_LINK.is_symlink():
        SKILL_LINK.unlink()
    elif SKILL_LINK.exists():
        sys.exit(f"{SKILL_LINK} is a real folder: move it away first")
    SKILL_LINK.parent.mkdir(parents=True, exist_ok=True)
    SKILL_LINK.symlink_to(SKILL)
    for task in tasks():
        path = local_file(task)
        if path.exists():
            path.write_text(render(task))
        else:
            print(f"{task.name}: create it in the Claude desktop app first, then apply again")
    return status()


def capture():
    for task in tasks():
        path = local_file(task)
        if not path.exists():
            continue
        _, front, body = path.read_text().split("---\n", 2)
        public = task / "prompt.md"
        placeholders = dict(KEY_LINE.findall(public.read_text()))
        local = dict(KEY_LINE.findall(body))
        added = sorted(set(local) - set(placeholders))
        changed = sorted(k for k, v in private_values(task).items() if local.get(k) != v)
        for key in added:
            placeholders[key] = "TODO write a placeholder"
        public.write_text(set_values(body, {k: v for k, v in placeholders.items() if k in local}, path).strip() + "\n")
        meta = json.loads((task / "task.json").read_text())
        meta["description"] = re.search(r"^description: (.*)$", front, re.M)[1]
        (task / "task.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
        if added or changed:
            print(f"{task.name}: update the private conf for: {', '.join(sorted({*added, *changed}))}")
    print("captured; review `git diff`, then commit (the hook scans it for private terms)")


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True, text=True, errors="replace").stdout


def added_lines(patch):
    where = "?"
    for line in patch.splitlines():
        if line.startswith("+++ "):
            where = line[4:].removeprefix("b/")
            yield "file name", where
        elif line.startswith("+"):
            yield where, line[1:]


def leaks(revs=()):
    deny = PRIVATE / "denylist.txt"
    if not deny.exists():
        sys.exit(f"missing {deny}: refusing to continue without a list of private terms")
    patterns = [re.compile(l, re.I) for l in deny.read_text().splitlines() if l.strip() and not l.startswith("#")]
    allow = PRIVATE / "allowlist.txt"
    allowed = [l for l in allow.read_text().splitlines() if l.strip()] if allow.exists() else []
    if revs:
        texts = [("commit", l) for l in git("log", "--format=%an <%ae>%n%cn <%ce>%n%B", *revs).splitlines()]
        texts += added_lines(git("log", "-p", "-m", "--no-renames", "--format=", *revs))
    else:
        texts = [("commit identity", git("var", "GIT_AUTHOR_IDENT")), ("commit identity", git("var", "GIT_COMMITTER_IDENT"))]
        texts += added_lines(git("diff", "--cached", "--no-renames"))
    found = False
    for where, text in texts:
        clean = text
        for literal in allowed:
            clean = clean.replace(literal, "")
        for pattern in patterns:
            if pattern.search(clean):
                found = True
                print(f"private term /{pattern.pattern}/ in {where}: {text.strip()[:160]}")
    return found


if __name__ == "__main__":
    commands = {"status": status, "apply": apply, "capture": capture}
    if len(sys.argv) == 2 and sys.argv[1] in commands:
        sys.exit(commands[sys.argv[1]]())
    if len(sys.argv) >= 2 and sys.argv[1] == "leaks":
        sys.exit(leaks(sys.argv[2:]))
    sys.exit(__doc__)
