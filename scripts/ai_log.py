#!/usr/bin/env python3
"""Waypoint AI-usage logging helper.

Three subcommands, all stdlib-only and designed to never break the caller:

    ai_log.py hook --tool <name>
        Reads a Claude Code hook payload (JSON) from stdin and appends the
        prompt to ai-log/prompts/<date>-<name>.md.

    ai_log.py prompt "<text>" --tool <name>
        Same append, but the prompt text is given as an argument (for tools
        that don't have a JSON hook, e.g. Copilot/Cursor/Codex/Gemini).

    ai_log.py import <file> --topic <slug> --tool <name>
        Copies an exported transcript into ai-log/sessions/ and appends a
        review-note template (Accepted / Changed / Rejected / Verified by)
        to a sidecar .review.md file next to the copy.

This always exits 0, even on error, so it never fails whatever invoked it
(a hook, a CI step, a manual call). Errors are reported on stderr only.
"""

import argparse
import datetime
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def get_repo_root() -> Path:
    import os

    env = os.environ.get("CLAUDE_PROJECT_DIR")
    if env:
        return Path(env)
    # Fall back to the repo this script lives in (scripts/.. == repo root).
    return Path(__file__).resolve().parent.parent


def get_first_name(root: Path) -> str:
    name = ""
    try:
        result = subprocess.run(
            ["git", "config", "user.name"],
            capture_output=True,
            text=True,
            cwd=str(root),
            timeout=5,
        )
        name = (result.stdout or "").strip()
    except Exception:
        name = ""

    if not name:
        return "unknown"

    first = name.split()[0].lower()
    first = re.sub(r"[^a-z0-9]", "", first)
    return first or "unknown"


def slugify(text: str) -> str:
    slug = text.strip().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", slug).strip("-")
    return slug or "session"


# Context the IDE extension attaches to a prompt (open file, selection, diagnostics), not the user's words.
INJECTED_CONTEXT = re.compile(
    r"<(ide_opened_file|ide_selection|ide_diagnostics|system-reminder)\b[^>]*>.*?</\1>\s*",
    re.DOTALL,
)


def strip_injected_context(text: str) -> str:
    return INJECTED_CONTEXT.sub("", text).strip()


def append_prompt_entry(prompt_text: str, tool: str, session_id: str) -> Path:
    root = get_repo_root()
    name = get_first_name(root)
    now = datetime.datetime.now()

    log_dir = root / "ai-log" / "prompts"
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / f"{now:%Y-%m-%d}-{name}.md"

    prompt_text = strip_injected_context(prompt_text)
    if not prompt_text:
        prompt_text = "*(no prompt text captured)*"

    session_part = f" · session {session_id[:8]}" if session_id else ""
    entry = f"\n### {now:%H:%M} · {tool}{session_part}\n\n{prompt_text}\n"

    with open(path, "a") as f:
        f.write(entry)

    return path


def cmd_hook(args: argparse.Namespace) -> int:
    raw = sys.stdin.read()
    try:
        data = json.loads(raw) if raw.strip() else {}
    except Exception:
        data = {}

    if not isinstance(data, dict):
        data = {}

    prompt = data.get("prompt", "") or ""
    session_id = data.get("session_id", "") or data.get("conversationId", "") or ""
    is_antigravity = "transcriptPath" in data

    if not prompt and is_antigravity:
        # For Antigravity PreInvocation hooks, only log on the first model invocation of a turn
        if data.get("invocationNum", 1) > 1:
            sys.stdout.write(json.dumps({"injectSteps": []}) + "\n")
            return 0

        transcript_file = Path(data["transcriptPath"])
        if transcript_file.is_file():
            last_step_idx = None
            last_prompt = ""
            try:
                with open(transcript_file, "r", encoding="utf-8") as tf:
                    for line in tf:
                        line = line.strip()
                        if not line:
                            continue
                        step = json.loads(line)
                        if step.get("type") == "USER_INPUT":
                            last_step_idx = step.get("step_index")
                            content = step.get("content", "")
                            m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", content, re.DOTALL)
                            last_prompt = m.group(1).strip() if m else content.strip()
            except Exception as exc:
                print(f"ai_log.py: failed to parse transcript: {exc}", file=sys.stderr)

            # Prevent logging the exact same prompt step index multiple times in a session
            if last_step_idx is not None and session_id:
                marker = Path(tempfile.gettempdir()) / f"waypoint_ai_log_{session_id}.last"
                try:
                    if marker.exists() and marker.read_text().strip() == str(last_step_idx):
                        sys.stdout.write(json.dumps({"injectSteps": []}) + "\n")
                        return 0
                    marker.write_text(str(last_step_idx))
                except Exception:
                    pass

            prompt = last_prompt

    if prompt:
        path = append_prompt_entry(prompt, tool=args.tool, session_id=session_id)
        print(f"ai_log.py: appended prompt to {path}", file=sys.stderr)

    if is_antigravity:
        sys.stdout.write(json.dumps({"injectSteps": []}) + "\n")

    return 0


def cmd_prompt(args: argparse.Namespace) -> int:
    path = append_prompt_entry(args.text, tool=args.tool, session_id="")
    print(f"ai_log.py: appended prompt to {path}", file=sys.stderr)
    return 0


def cmd_import(args: argparse.Namespace) -> int:
    root = get_repo_root()
    name = get_first_name(root)
    now = datetime.datetime.now()

    src = Path(args.file).expanduser()
    if not src.is_file():
        print(f"ai_log.py: file not found, skipping import: {src}", file=sys.stderr)
        return 0

    sessions_dir = root / "ai-log" / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)

    topic = slugify(args.topic)
    ext = src.suffix
    dest_name = f"{now:%Y-%m-%d}-{name}-{topic}{ext}"
    dest = sessions_dir / dest_name

    try:
        shutil.copy2(src, dest)
    except Exception as exc:
        print(f"ai_log.py: failed to copy transcript: {exc}", file=sys.stderr)
        return 0

    review_path = dest.with_suffix(dest.suffix + ".review.md")
    template = (
        f"\n## Review notes for {dest.name}\n"
        f"Imported: {now:%Y-%m-%d %H:%M} by {name} via {args.tool}\n"
        f"Topic: {args.topic}\n\n"
        f"- Accepted:\n"
        f"- Changed:\n"
        f"- Rejected:\n"
        f"- Verified by:\n"
    )
    with open(review_path, "a") as f:
        f.write(template)

    print(f"ai_log.py: imported transcript to {dest}", file=sys.stderr)
    print(f"ai_log.py: review-note template at {review_path}", file=sys.stderr)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ai_log.py")
    sub = parser.add_subparsers(dest="command", required=True)

    p_hook = sub.add_parser("hook", help="log a prompt read from stdin (hook JSON)")
    p_hook.add_argument("--tool", required=True)
    p_hook.set_defaults(func=cmd_hook)

    p_prompt = sub.add_parser("prompt", help="log a prompt given as an argument")
    p_prompt.add_argument("text")
    p_prompt.add_argument("--tool", required=True)
    p_prompt.set_defaults(func=cmd_prompt)

    p_import = sub.add_parser("import", help="import an exported transcript")
    p_import.add_argument("file")
    p_import.add_argument("--topic", required=True)
    p_import.add_argument("--tool", required=True)
    p_import.set_defaults(func=cmd_import)

    return parser


def main() -> int:
    try:
        parser = build_parser()
        args = parser.parse_args()
        return args.func(args)
    except KeyboardInterrupt:
        raise
    except BaseException as exc:
        # Covers argparse's SystemExit on bad/missing args too: logging must
        # never be the reason a hook or CI step fails, so always exit 0.
        print(f"ai_log.py: {exc}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    sys.exit(main())
