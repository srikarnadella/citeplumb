#!/usr/bin/env python3
"""Test double: records argv/stdin and replies according to FAKE_CLAUDE_* variables."""
import json
import os
import sys

prompt = sys.stdin.read()
if log := os.environ.get("FAKE_CLAUDE_LOG"):
    with open(log, "a") as f:
        f.write(json.dumps({"argv": sys.argv[1:], "stdin": prompt, "cwd": os.getcwd()}) + "\n")
mode = os.environ.get("FAKE_CLAUDE_MODE", "ok")
if mode == "crash":
    sys.exit("boom")
if mode == "error":
    print(json.dumps({"is_error": True, "result": "not logged in"}))
    sys.exit(1)
print(json.dumps({"is_error": False, "total_cost_usd": 0.001,
                  "result": os.environ.get("FAKE_CLAUDE_REPLY", "no json here")}))
