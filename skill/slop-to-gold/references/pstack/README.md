# Reused sources

These files are unmodified copies from the public `cursor/plugins` repository at commit `8b41f6814e682e6c9614ab8537724a0dc72bdc3a` (10 Dec 2026). Each was a `SKILL.md` or playbook there and is renamed here so the folder holds one file per source.

| File here | Source | License |
|---|---|---|
| `interrogate.md` | `pstack/skills/interrogate/SKILL.md` | MIT, Lauren Tan (`LICENSE-pstack`) |
| `blast-radius.md` | `pstack/skills/blast-radius/SKILL.md` | MIT, Lauren Tan |
| `correct.md` | `pstack/skills/correct/SKILL.md` | MIT, Lauren Tan |
| `create-verification-skill.md` | `pstack/skills/create-verification-skill/SKILL.md` | MIT, Lauren Tan |
| `shipping-playbook.md` | `pstack/skills/poteto-mode/playbooks/shipping.md` | MIT, Lauren Tan |
| `verify-this.md` | `cursor-team-kit/skills/verify-this/SKILL.md` | MIT, Cursor (`LICENSE-cursor-team-kit`) |

They are written for Cursor. When one names a Cursor tool, map it as pstack's own Claude Code adapter does:

| In these files | In a Claude session |
|---|---|
| `Task` tool, `subagent_type: generalPurpose` | the session's subagent tool, general-purpose agent |
| `environment: "cloud"`, `run_in_background: true` | a separate worktree or scratch folder; background is the default |
| `.cursor/skills/` | `.claude/skills/` |
| Bugbot, Cursor Automations, cloud agents | not available: skip the step and say so |
| `/arena`, `/swarm`, `/unslop`, `/in-your-own-words` | not bundled here: do the step directly |

Upstream: https://github.com/cursor/plugins/tree/main/pstack
