#!/usr/bin/env python3
"""Static-analysis lever for the slop-to-gold skill.

Two jobs, both read-only:

1. Discover the repo's own gates for the paths a PR touches (Makefile targets,
   package.json scripts, CI `run:` steps, tool configs). These are printed as
   candidates; the static lane decides which to run, at baseline and at head.

2. Run whichever generic analyzers are installed (ruff, shellcheck, actionlint,
   hadolint, gitleaks) over the changed files at baseline and at head, and
   report only the diagnostics the PR *adds*. A delta keeps the noise of an
   unlinted codebase out of the verdict: what was already there is not this
   PR's problem.

Usage:
    static_delta.py --base <baseline-worktree> --head <head-worktree> \
                    --changed <changed.txt> [--out <dir>]

Stdlib only. Missing analyzers are skipped and listed, never treated as a pass.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

GATE_TARGETS = ("test", "tests", "lint", "check", "typecheck", "type-check", "format-check", "ci")
SCRIPT_RE = re.compile(r"^(test|tests|lint|typecheck|type-check|check|build)(:.*)?$")
TOOL_CONFIGS = {
    "ruff": ("ruff.toml", ".ruff.toml"),
    "mypy": ("mypy.ini", ".mypy.ini"),
    "pyright": ("pyrightconfig.json",),
    "eslint": (".eslintrc", ".eslintrc.js", ".eslintrc.cjs", ".eslintrc.json", ".eslintrc.yml",
               "eslint.config.js", "eslint.config.mjs", "eslint.config.cjs", "eslint.config.ts"),
    "prettier": (".prettierrc", ".prettierrc.json", ".prettierrc.yml", "prettier.config.js"),
    "biome": ("biome.json", "biome.jsonc"),
    "pre-commit": (".pre-commit-config.yaml",),
    "typescript": ("tsconfig.json",),
    "pytest": ("pytest.ini", "conftest.py"),
}
PYPROJECT_SECTIONS = ("ruff", "mypy", "pyright", "pytest", "black", "pylint")


def run(cmd: list[str], cwd: Path, timeout: int = 300) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired:
        return 124, "", f"timed out after {timeout}s"
    except OSError as error:
        return 127, "", str(error)


def makefile_targets(makefile: Path) -> list[str]:
    try:
        text = makefile.read_text(errors="replace")
    except OSError:
        return []
    found = re.findall(r"^([A-Za-z0-9_.-]+)\s*:(?!=)", text, flags=re.M)
    return [t for t in dict.fromkeys(found) if t in GATE_TARGETS]


def discover_gates(head: Path, changed: list[str]) -> dict:
    gates: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add(command: str, cwd: str, source: str, covers: str) -> None:
        if (command, cwd) not in seen:
            seen.add((command, cwd))
            gates.append({"command": command, "cwd": cwd, "source": source, "covers": covers})

    for rel in changed:
        directory = (head / rel).parent
        while True:
            try:
                rel_dir = directory.relative_to(head)
            except ValueError:
                break
            makefile = directory / "Makefile"
            if makefile.is_file():
                for target in makefile_targets(makefile):
                    add(f"make {target}", str(rel_dir), f"{rel_dir / 'Makefile'}", str(rel_dir))
            if directory == head:
                break
            directory = directory.parent

    node_side = any(f.endswith((".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"))
                    or Path(f).name in ("package.json", "package-lock.json", "tsconfig.json") for f in changed)
    package_json = head / "package.json"
    if node_side and package_json.is_file():
        try:
            scripts = json.loads(package_json.read_text()).get("scripts", {})
        except (OSError, ValueError):
            scripts = {}
        for name in scripts:
            if SCRIPT_RE.match(name):
                add(f"npm run {name}", ".", "package.json", "node/typescript sources")

    configs: dict[str, list[str]] = {}
    for tool, names in TOOL_CONFIGS.items():
        hits = [n for n in names if (head / n).exists()]
        if hits:
            configs[tool] = hits
    pyproject = head / "pyproject.toml"
    if pyproject.is_file():
        text = pyproject.read_text(errors="replace")
        for section in PYPROJECT_SECTIONS:
            if re.search(rf"^\[tool\.{section}[.\]]", text, flags=re.M):
                configs.setdefault(section, []).append("pyproject.toml")

    ci_steps: list[dict] = []
    workflows = head / ".github" / "workflows"
    if workflows.is_dir():
        for wf in sorted(list(workflows.glob("*.yml")) + list(workflows.glob("*.yaml"))):
            text = wf.read_text(errors="replace")
            on_pr = bool(re.search(r"^\s*pull_request(_target)?\s*:", text, flags=re.M)) or \
                bool(re.search(r"^on:\s*\[?[^\n]*pull_request", text, flags=re.M))
            reusable = bool(re.search(r"^\s*workflow_call\s*:", text, flags=re.M))
            runs = re.findall(r"^[ \t]*(?:-[ \t]*)?run:[ \t]*(?![|>])(\S.*)$", text, flags=re.M)
            if (on_pr or reusable) and runs:
                ci_steps.append({
                    "workflow": str(wf.relative_to(head)),
                    "trigger": "pull_request" if on_pr else "workflow_call",
                    "run": runs[:12],
                })

    enforced = sorted(configs)
    return {"gates": gates, "tool_configs": configs, "ci_steps": ci_steps, "configured_tools": enforced}


def existing(root: Path, files: list[str]) -> list[str]:
    return [f for f in files if (root / f).is_file()]


def is_shell(root: Path, rel: str) -> bool:
    if rel.endswith((".sh", ".bash")):
        return True
    try:
        with open(root / rel, "rb") as handle:
            first = handle.readline(120)
    except OSError:
        return False
    return first.startswith(b"#!") and (b"sh" in first)


def ruff_has_config(root: Path) -> bool:
    if any((root / n).exists() for n in TOOL_CONFIGS["ruff"]):
        return True
    pyproject = root / "pyproject.toml"
    return pyproject.is_file() and "[tool.ruff" in pyproject.read_text(errors="replace")


def run_ruff(root: Path, files: list[str]) -> tuple[list[dict] | None, str]:
    targets = [f for f in existing(root, files) if f.endswith(".py")]
    if not targets:
        return None, "no python files"
    if ruff_has_config(root):
        cmd = ["ruff", "check", "--output-format", "json", "--no-cache", "--exit-zero", *targets]
        mode = "repo ruff config"
    else:
        # Security rules are noise in tests, where fake tokens and asserts are normal.
        cmd = ["ruff", "check", "--isolated", "--select", "F,E9,B,S", "--ignore", "S101",
               "--per-file-ignores", "**/tests/**:S", "--per-file-ignores", "**/test_*.py:S",
               "--per-file-ignores", "**/conftest.py:S",
               "--output-format", "json", "--no-cache", "--exit-zero", *targets]
        mode = "no repo config: pyflakes, syntax errors, bugbear, bandit (advisory)"
    code, out, err = run(cmd, root)
    try:
        items = json.loads(out or "[]")
    except ValueError:
        return None, f"ruff failed ({code}): {err.strip()[:200]}"
    diags = []
    for item in items:
        filename = item.get("filename", "")
        try:
            rel = str(Path(filename).resolve().relative_to(root.resolve()))
        except ValueError:
            rel = filename
        diags.append({"tool": "ruff", "path": rel, "rule": item.get("code") or "syntax",
                      "message": item.get("message", ""),
                      "line": (item.get("location") or {}).get("row")})
    return diags, mode


def run_shellcheck(root: Path, files: list[str]) -> tuple[list[dict] | None, str]:
    targets = [f for f in existing(root, files) if is_shell(root, f)]
    if not targets:
        return None, "no shell files"
    code, out, err = run(["shellcheck", "-f", "json", *targets], root)
    try:
        items = json.loads(out or "[]")
    except ValueError:
        return None, f"shellcheck failed ({code}): {err.strip()[:200]}"
    return ([{"tool": "shellcheck", "path": i.get("file", ""), "rule": f"SC{i.get('code')}",
              "message": i.get("message", ""), "line": i.get("line")} for i in items], "default rules")


def run_actionlint(root: Path, files: list[str]) -> tuple[list[dict] | None, str]:
    targets = [f for f in existing(root, files)
               if f.startswith(".github/workflows/") and f.endswith((".yml", ".yaml"))]
    if not targets:
        return None, "no workflow files"
    code, out, err = run(["actionlint", "-format", "{{json .}}", *targets], root)
    try:
        items = json.loads(out or "[]")
    except ValueError:
        return None, f"actionlint failed ({code}): {err.strip()[:200]}"
    return ([{"tool": "actionlint", "path": i.get("filepath", ""), "rule": i.get("kind", ""),
              "message": i.get("message", ""), "line": i.get("line")} for i in items], "default rules")


def run_hadolint(root: Path, files: list[str]) -> tuple[list[dict] | None, str]:
    targets = [f for f in existing(root, files) if Path(f).name.lower().startswith("dockerfile")]
    if not targets:
        return None, "no dockerfiles"
    code, out, err = run(["hadolint", "-f", "json", *targets], root)
    try:
        items = json.loads(out or "[]")
    except ValueError:
        return None, f"hadolint failed ({code}): {err.strip()[:200]}"
    return ([{"tool": "hadolint", "path": i.get("file", ""), "rule": i.get("code", ""),
              "message": i.get("message", ""), "line": i.get("line")} for i in items], "default rules")


def run_gitleaks(root: Path, files: list[str]) -> tuple[list[dict] | None, str]:
    targets = existing(root, files)
    if not targets:
        return None, "no files"
    with tempfile.TemporaryDirectory() as tmp:
        scan = Path(tmp) / "tree"
        for rel in targets:
            dest = scan / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / rel, dest)
        report = Path(tmp) / "report.json"
        code, _, err = run(["gitleaks", "detect", "--no-git", "--no-banner", "--source", str(scan),
                            "--report-format", "json", "--report-path", str(report), "--exit-code", "0"], root)
        try:
            items = json.loads(report.read_text() or "[]")
        except (OSError, ValueError):
            return None, f"gitleaks failed ({code}): {err.strip()[:200]}"
    diags = []
    for item in items:
        path = item.get("File", "")
        try:
            path = str(Path(path).relative_to(scan))
        except ValueError:
            pass
        diags.append({"tool": "gitleaks", "path": path, "rule": item.get("RuleID", ""),
                      "message": item.get("Description", ""), "line": item.get("StartLine")})
    return diags, "default rules, secret values never printed"


ANALYZERS = {
    "ruff": run_ruff,
    "shellcheck": run_shellcheck,
    "actionlint": run_actionlint,
    "hadolint": run_hadolint,
    "gitleaks": run_gitleaks,
}


def key(diag: dict) -> tuple[str, str, str, str]:
    return diag["tool"], diag["path"], diag["rule"], diag["message"]


def delta(base: Path, head: Path, changed: list[str]) -> dict:
    result = {"ran": [], "skipped": [], "new": [], "fixed_count": 0, "unchanged_count": 0}
    for tool, runner in ANALYZERS.items():
        if shutil.which(tool) is None:
            result["skipped"].append({"tool": tool, "reason": "not installed"})
            continue
        head_diags, head_mode = runner(head, changed)
        if head_diags is None:
            result["skipped"].append({"tool": tool, "reason": head_mode})
            continue
        base_diags, base_mode = runner(base, changed)
        if base_diags is None:
            base_diags = []
        result["ran"].append({"tool": tool, "mode": head_mode,
                              "head_total": len(head_diags), "base_total": len(base_diags)})
        base_count = Counter(key(d) for d in base_diags)
        head_count = Counter(key(d) for d in head_diags)
        budget = dict(base_count)
        for diag in head_diags:
            k = key(diag)
            if budget.get(k, 0) > 0:
                budget[k] -= 1
                result["unchanged_count"] += 1
            else:
                result["new"].append(diag)
        result["fixed_count"] += sum((base_count - head_count).values())
    return result


def render(gates: dict, static: dict) -> str:
    lines = ["# Static delta", ""]
    lines.append("## Repo gates that cover the changed paths (candidates, not yet run)")
    if gates["gates"]:
        for gate in gates["gates"]:
            lines.append(f"- `{gate['command']}` in `{gate['cwd']}` (from {gate['source']})")
    else:
        lines.append("- none found: no Makefile gate target or package.json gate script covers these paths")
    lines.append("")
    lines.append("## Analyzer configs in the repo")
    if gates["tool_configs"]:
        for tool, hits in sorted(gates["tool_configs"].items()):
            lines.append(f"- {tool}: {', '.join(hits)}")
    else:
        lines.append("- none")
    lines.append("")
    lines.append("## CI steps on pull requests")
    if gates["ci_steps"]:
        for step in gates["ci_steps"]:
            lines.append(f"- {step['workflow']} ({step['trigger']}): " + "; ".join(f"`{r}`" for r in step["run"]))
    else:
        lines.append("- none found")
    lines.append("")
    lines.append("## Analyzer delta on changed files (baseline -> head)")
    for ran in static["ran"]:
        lines.append(f"- {ran['tool']} ({ran['mode']}): baseline {ran['base_total']}, head {ran['head_total']}")
    for skipped in static["skipped"]:
        lines.append(f"- {skipped['tool']}: skipped, {skipped['reason']}")
    lines.append("")
    lines.append(f"New diagnostics introduced by this PR: {len(static['new'])} "
                 f"(fixed: {static['fixed_count']}, already there: {static['unchanged_count']})")
    for diag in static["new"]:
        lines.append(f"- {diag['tool']} {diag['rule']} {diag['path']}:{diag.get('line') or '?'} {diag['message']}")
    lines.append("")
    lines.append("An analyzer with no repo config is advisory: its findings are evidence for a pyramid gap, "
                 "and block only when they show a real defect.")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--head", required=True, type=Path)
    parser.add_argument("--changed", required=True, type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    for label, path in (("--base", args.base), ("--head", args.head)):
        if not path.is_dir():
            print(f"static_delta: {label} is not a directory: {path}", file=sys.stderr)
            return 2
    changed = [line.strip() for line in args.changed.read_text().splitlines() if line.strip()]

    gates = discover_gates(args.head.resolve(), changed)
    static = delta(args.base.resolve(), args.head.resolve(), changed)
    report = render(gates, static)

    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "static_delta.json").write_text(json.dumps({"gates": gates, "delta": static}, indent=2))
        (args.out / "static_delta.md").write_text(report)
    sys.stdout.write(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
