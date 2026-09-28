#!/usr/bin/env python3
import json, os, sys, subprocess, datetime

data = json.load(sys.stdin)
root = os.environ.get("CLAUDE_PROJECT_DIR", os.getcwd())
name = subprocess.run(["git", "config", "user.name"], capture_output=True,
                      text=True, cwd=root).stdout.strip() or "unknown"
now = datetime.datetime.now()
path = os.path.join(root, "ai-log", "prompts",
                    f"{now:%Y-%m-%d}-{name.split()[0].lower()}.md")
os.makedirs(os.path.dirname(path), exist_ok=True)
with open(path, "a") as f:
    f.write(f"\n### {now:%H:%M} · session {data.get('session_id', '')[:8]}\n\n"
            f"{data.get('prompt', '')}\n")
