#!/usr/bin/env python3
"""Record and report where a slop-to-gold run spends time and tokens.

All state lives in <ctx>/metrics/: one JSON file for the run, one TSV of step
events per lane. Stdlib only, append-only, safe to call from parallel lanes
because each lane writes its own file.

Orchestrator:
  metrics.py start  <ctx> --pr owner/repo#N [--config "A=opus/medium,B=opus/high,..."]
  metrics.py phase  <ctx> <name> start|end
  metrics.py lane   <ctx> <lane> --tokens N --duration-ms N --tool-uses N [--model M] [--effort E]
  metrics.py report <ctx> [--verdict V] [--log <runs.tsv>]

Lanes (one call before and after each step of their brief):
  metrics.py step   <ctx> <lane> <step-name> start|end

Tokens are only known per lane (from the completion notice), so step rows
carry time and an optional tool-call count, never invented token figures.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


def now() -> float:
    return round(time.time(), 3)


def mdir(ctx: Path) -> Path:
    path = ctx / "metrics"
    path.mkdir(parents=True, exist_ok=True)
    return path


def load(ctx: Path) -> dict:
    path = mdir(ctx) / "run.json"
    if path.is_file():
        return json.loads(path.read_text())
    return {"pr": None, "config": {}, "started": now(), "phases": {}, "lanes": {}}


def save(ctx: Path, run: dict) -> None:
    path = mdir(ctx) / "run.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(run, indent=2))
    tmp.replace(path)


def parse_config(text: str | None) -> dict:
    config = {}
    for part in (text or "").split(","):
        if "=" in part:
            lane, value = part.split("=", 1)
            model, _, effort = value.strip().partition("/")
            config[lane.strip()] = {"model": model or None, "effort": effort or None}
    return config


def fmt_s(seconds: float | None) -> str:
    if seconds is None:
        return "?"
    return f"{seconds / 60:.1f} min" if seconds >= 90 else f"{seconds:.0f} s"


def fmt_k(tokens: int | None) -> str:
    return "?" if tokens is None else f"{tokens / 1000:.0f}k"


def steps_for(ctx: Path, lane: str) -> list[dict]:
    path = mdir(ctx) / f"steps-{lane}.tsv"
    if not path.is_file():
        return []
    opened: dict[str, float] = {}
    order: list[str] = []
    rows: dict[str, dict] = {}
    for line in path.read_text().splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        ts, step, event = float(parts[0]), parts[1], parts[2]
        if step not in rows:
            rows[step] = {"step": step, "seconds": 0.0, "open": False}
            order.append(step)
        if event == "start":
            opened[step] = ts
            rows[step]["open"] = True
        elif event == "end" and step in opened:
            rows[step]["seconds"] += ts - opened.pop(step)
            rows[step]["open"] = False
    return [rows[s] for s in order]


def cmd_start(args: argparse.Namespace) -> None:
    run = load(args.ctx)
    run.update(pr=args.pr, started=now(), config=parse_config(args.config))
    save(args.ctx, run)


def cmd_phase(args: argparse.Namespace) -> None:
    run = load(args.ctx)
    phase = run["phases"].setdefault(args.name, {})
    phase[args.event] = now()
    save(args.ctx, run)


def cmd_lane(args: argparse.Namespace) -> None:
    run = load(args.ctx)
    configured = run.get("config", {}).get(args.lane, {})
    run["lanes"][args.lane] = {
        "tokens": args.tokens,
        "duration_ms": args.duration_ms,
        "tool_uses": args.tool_uses,
        "model": args.model or configured.get("model") or "inherited",
        "effort": args.effort or configured.get("effort") or "default",
        "recorded": now(),
    }
    save(args.ctx, run)


def cmd_step(args: argparse.Namespace) -> None:
    path = mdir(args.ctx) / f"steps-{args.lane}.tsv"
    with path.open("a") as handle:
        handle.write(f"{now()}\t{args.step}\t{args.event}\n")


def cmd_report(args: argparse.Namespace) -> None:
    run = load(args.ctx)
    finished = now()
    total_s = finished - run["started"]
    lanes = run["lanes"]
    lane_tokens = sum(l["tokens"] or 0 for l in lanes.values())

    lines = [f"# Metrics: {run.get('pr') or args.ctx.name}", ""]
    lines.append(f"Wall clock {fmt_s(total_s)}. Lane tokens {fmt_k(lane_tokens)} "
                 f"(the orchestrator's own tokens are not reported to it, so they are not included).")
    lines += ["", "## Phases (orchestrator)", "", "| Phase | Time | Share |", "|---|---|---|"]
    for name, phase in run["phases"].items():
        if "start" in phase and "end" in phase:
            seconds = phase["end"] - phase["start"]
            lines.append(f"| {name} | {fmt_s(seconds)} | {seconds / total_s:.0%} |")
        else:
            lines.append(f"| {name} | not closed | |")

    lines += ["", "## Lanes", "", "| Lane | Model | Effort | Tokens | Share | Time | Tool calls |",
              "|---|---|---|---|---|---|---|"]
    for name in sorted(lanes):
        lane = lanes[name]
        share = (lane["tokens"] or 0) / lane_tokens if lane_tokens else 0
        lines.append(f"| {name} | {lane['model']} | {lane['effort']} | {fmt_k(lane['tokens'])} | {share:.0%} "
                     f"| {fmt_s((lane['duration_ms'] or 0) / 1000)} | {lane['tool_uses']} |")

    step_sections = []
    for name in sorted(lanes) or sorted(p.stem[6:] for p in mdir(args.ctx).glob("steps-*.tsv")):
        steps = steps_for(args.ctx, name)
        if not steps:
            continue
        lane_s = (lanes.get(name, {}).get("duration_ms") or 0) / 1000
        logged = sum(s["seconds"] for s in steps)
        step_sections += ["", f"### Lane {name}", "", "| Step | Time | Share of lane |", "|---|---|---|"]
        for step in steps:
            share = f"{step['seconds'] / lane_s:.0%}" if lane_s else "?"
            tail = " (not closed)" if step["open"] else ""
            step_sections.append(f"| {step['step']}{tail} | {fmt_s(step['seconds'])} | {share} |")
        if lane_s:
            step_sections.append(f"| (unlogged: reading, planning, reporting) | {fmt_s(max(lane_s - logged, 0))} "
                                 f"| {max(lane_s - logged, 0) / lane_s:.0%} |")
    if step_sections:
        lines += ["", "## Steps inside each lane (time only)"] + step_sections
    else:
        lines += ["", "No lane logged its steps."]

    report = "\n".join(lines) + "\n"
    (mdir(args.ctx) / "report.md").write_text(report)
    run["finished"] = finished
    run["verdict"] = args.verdict
    save(args.ctx, run)

    log = args.log or (args.ctx.parent / "slop-to-gold-runs.tsv")
    header = "date\tpr\tverdict\twall_s\tlane_tokens\t" + "\t".join(
        f"{l}_model\t{l}_effort\t{l}_tokens\t{l}_s" for l in "ABCD") + "\n"
    new = not log.is_file()
    with log.open("a") as handle:
        if new:
            handle.write(header)
        cells = [datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), run.get("pr") or "",
                 args.verdict or "", f"{total_s:.0f}", str(lane_tokens)]
        for name in "ABCD":
            lane = lanes.get(name, {})
            cells += [str(lane.get("model", "")), str(lane.get("effort", "")), str(lane.get("tokens", "")),
                      f"{(lane.get('duration_ms') or 0) / 1000:.0f}" if lane else ""]
        handle.write("\t".join(cells) + "\n")
    sys.stdout.write(report)
    sys.stdout.write(f"\nRun appended to {log}\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("start"); p.add_argument("ctx", type=Path); p.add_argument("--pr", required=True)
    p.add_argument("--config"); p.set_defaults(fn=cmd_start)

    p = sub.add_parser("phase"); p.add_argument("ctx", type=Path); p.add_argument("name")
    p.add_argument("event", choices=("start", "end")); p.set_defaults(fn=cmd_phase)

    p = sub.add_parser("lane"); p.add_argument("ctx", type=Path); p.add_argument("lane")
    p.add_argument("--tokens", type=int, required=True); p.add_argument("--duration-ms", type=int, required=True)
    p.add_argument("--tool-uses", type=int, required=True); p.add_argument("--model"); p.add_argument("--effort")
    p.set_defaults(fn=cmd_lane)

    p = sub.add_parser("step"); p.add_argument("ctx", type=Path); p.add_argument("lane"); p.add_argument("step")
    p.add_argument("event", choices=("start", "end")); p.set_defaults(fn=cmd_step)

    p = sub.add_parser("report"); p.add_argument("ctx", type=Path); p.add_argument("--verdict")
    p.add_argument("--log", type=Path); p.set_defaults(fn=cmd_report)

    args = parser.parse_args()
    args.ctx = args.ctx.resolve()
    args.fn(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
