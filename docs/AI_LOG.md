# AI log

An append-only record of every AI agent action in this repository. Hooks append the **auto** entries (when a sub-agent finishes and after each commit). The **summary** entries are written at the end of each slice. The narrative for reviewers is in [AI_USAGE.md](AI_USAGE.md).

| Time (UTC) | Kind | Agent | Slice | What | Ref |
|---|---|---|---|---|---|
| 2026-10-17 | summary | Claude Code (Opus 5.5), main session | design | Design interview: about 50 decisions recorded in DECISIONS.md; GLOSSARY, ADR 0001, PRD, USERS, AGENTS, AI_USAGE written | — |
| 2026-10-17 | auto | research sub-agent | design | Compared OpenCode, Goose and OpenClaw against primary docs, recommended OpenCode | — |
| 2026-10-17 | auto | research sub-agent | design | Confirmed OpenCode supports SKILL.md skills with per-agent permissions | — |
| 2026-10-17 | auto | research sub-agent | design | Checked Railway networking, egress and sandbox limits; found no network isolation | — |
