# ai-log

Records of AI tool usage across the team, per the class requirement to document prompts and show the output was reviewed rather than pasted in as-is. Populated by `scripts/ai_log.py` - see the root `README.md` and `AGENTS.md` for how to log a session with any given tool.

## Layout

- `prompts/<date>-<name>.md` - one file per person per day. Every prompt sent to an AI tool that day gets appended here (timestamp, tool name, session id if available, prompt text), whether logged automatically by a hook or added manually.
- `sessions/<date>-<name>-<topic>.<ext>` - exported chat transcripts, for tools where a prompt log alone doesn't capture the full exchange. Each import gets a matching `<file>.review.md` sidecar.

## Review notes

Every AI session that produces a transcript import is expected to end with a filled-out review note (in the `.review.md` sidecar next to it): what was **Accepted**, what was **Changed**, what was **Rejected**, and who **Verified** it. This is what shows the work was reviewed, not just generated - don't leave the template blank.

Don't edit or delete another teammate's entries.
