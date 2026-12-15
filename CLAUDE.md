<!-- claude-arsenal: auto-managed -->
## Automatic session protocol

**Spawned by another session with a task assigned?** Skip to it: implement, run the
gate, and let `claude-arsenal/bin/open_task_pr.sh` push. If it prints `branch:<name>`,
return that line and stop. Never claim or release.

Otherwise, every session, without waiting to be asked, run the session-start protocol
below (`session_start.sh`, then `task_select.py`). Handover: `arsenal/session/handover.md`.
Specs and plans: `status/specification.md`, `status/plan.md` (a workspace's at
`arsenal/project/<ws>/`), also for another plugin's brainstorming or planning skill.

@claude-arsenal/AGENTS.md
<!-- /claude-arsenal: auto-managed -->
