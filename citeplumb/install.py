"""`install` and `uninstall`: register the MCP server with Claude Code and copy the skill.

Every change is listed first and nothing happens without a yes.
"""
import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

NAME = __package__
PACKAGE = Path(__file__).resolve().parent
MARKER = f"<!-- installed by `{NAME} install` -->"


class Problem(Exception):
    pass


def bundled_skill():
    return (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")


def config_paths():
    """(Claude Code's user config file, personal skill file). Honours CLAUDE_CONFIG_DIR."""
    custom = os.environ.get("CLAUDE_CONFIG_DIR")
    folder = Path(custom) if custom else Path.home() / ".claude"
    config = folder / ".claude.json" if custom else Path.home() / ".claude.json"
    return config, folder / "skills" / NAME / "SKILL.md"


def server_command():
    """An absolute command that starts the server from any folder."""
    # the console script, unlike `python -m`, does not import from the folder it is started in
    script = Path(sys.executable).parent / (NAME + (".exe" if os.name == "nt" else ""))
    if script.is_file():
        return [str(script), "mcp"]
    probe = subprocess.run([sys.executable, "-I", "-c", f"import {NAME}"], capture_output=True)
    if probe.returncode == 0:
        return [sys.executable, "-I", "-m", NAME, "mcp"]
    raise Problem(f"{NAME} is not installed for this Python. Run `pipx install .` (or `uv run {NAME} install`) "
                  "from the project folder, then try again.")


def registered(config):
    """The command registered at user scope, [] if none, None if the config cannot be read."""
    try:
        data = json.loads(config.read_text(encoding="utf-8"))
        entry = data.get("mcpServers", {}).get(NAME)
        return [] if entry is None else [entry.get("command", entry.get("url", "?")), *entry.get("args", [])]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, AttributeError, TypeError):
        return None


def _show(command):
    return " ".join(shlex.quote(str(part)) for part in command)


def _run(command):
    print(f"$ {_show(command)}", flush=True)
    return subprocess.run([str(c) for c in command]).returncode


def _confirm(yes):
    if yes:
        return True
    try:
        return input("\nProceed? [y/N] ").strip().lower() in ("y", "yes")
    except (EOFError, KeyboardInterrupt):
        return False


def _skill_is_ours(path):
    return MARKER in path.read_text(encoding="utf-8", errors="replace")


def install(claude, yes):
    command, text = server_command(), bundled_skill()
    config, skill = config_paths()
    current = registered(config)
    steps, commands, notes = [], [], []

    add = [claude or "claude", "mcp", "add", "--scope", "user", NAME, "--", *command]
    if current == command:
        notes.append(f"The MCP server is already registered in {config}.")
    elif not claude:
        notes.append("Claude Code (`claude`) was not found, so the MCP server will not be registered.\n"
                     f"After installing it, run:\n  {_show(add)}")
    else:
        if current:
            steps.append(f"Replace the user-scope MCP server '{NAME}' in {config}\n     now: {_show(current)}")
            commands.append([claude, "mcp", "remove", "--scope", "user", NAME])
        elif current is None:
            notes.append(f"Could not read {config}; `claude mcp add` will report any clash.")
        steps.append(f"Register the MCP server '{NAME}' for all your projects (written to {config}):\n"
                     f"     {_show(add)}")
        commands.append(add)

    write_skill = True
    if skill.is_file():
        if skill.read_text(encoding="utf-8", errors="replace") == text:
            write_skill = False
            notes.append(f"The skill is already up to date: {skill}")
        elif not _skill_is_ours(skill):
            raise Problem(f"{skill} exists and was not written by {NAME}; move it away first. Nothing was changed.")
    if write_skill:
        steps.append(f"{'Update' if skill.is_file() else 'Create'} the skill file {skill}")

    for note in notes:
        print(note)
    if not steps:
        print("Nothing to change.")
        return 0 if claude or current == command else 1
    print(f"\n{NAME} install will:")
    for number, step in enumerate(steps, 1):
        print(f"  {number}. {step}")
    if not _confirm(yes):
        print("Nothing was changed.")
        return 1
    for step in commands:
        if _run(step):
            raise Problem("`claude` reported an error (above); the skill was not copied.")
    if write_skill:
        skill.parent.mkdir(parents=True, exist_ok=True)
        skill.write_text(text, encoding="utf-8")
        print(f"wrote {skill}")
    if current != command and not claude:
        return 1
    print(f"\nDone. Restart Claude Code, then `/mcp` lists '{NAME}'. Undo with `{NAME} uninstall`.")
    return 0


def uninstall(claude, yes):
    config, skill = config_paths()
    current = registered(config)
    steps, remove, delete = [], None, False
    if current or current is None:
        if claude:
            remove = [claude, "mcp", "remove", "--scope", "user", NAME]
            was = f"\n     now: {_show(current)}" if current else ""
            steps.append(f"Run `claude mcp remove --scope user {NAME}` (edits {config}){was}")
        else:
            print(f"Claude Code was not found. Remove '{NAME}' from mcpServers in {config} yourself.")
    if skill.is_file():
        if _skill_is_ours(skill):
            delete = True
            steps.append(f"Delete the skill file {skill}")
        else:
            print(f"Keeping {skill}: it was not written by {NAME}.")
    if not steps:
        print("Nothing to remove.")
        return 0
    print(f"{NAME} uninstall will:")
    for number, step in enumerate(steps, 1):
        print(f"  {number}. {step}")
    if not _confirm(yes):
        print("Nothing was changed.")
        return 1
    failed = bool(remove and _run(remove))
    if delete:
        skill.unlink()
        try:
            skill.parent.rmdir()        # only if nothing else is in it
        except OSError:
            pass
        print(f"deleted {skill}")
    if failed:
        raise Problem("`claude mcp remove` reported an error (above).")
    return 0


def main(action, argv):
    p = argparse.ArgumentParser(prog=f"{NAME} {action}",
                                description=f"{action.capitalize()} the {NAME} MCP server and Claude Code skill.")
    p.add_argument("--yes", action="store_true", help="do not ask before changing anything")
    p.add_argument("--claude-bin", default="claude", help="claude executable")
    args = p.parse_args(argv)
    try:
        run = install if action == "install" else uninstall
        return run(shutil.which(args.claude_bin), args.yes)
    except (Problem, OSError) as e:
        print(f"{NAME}: {e}", file=sys.stderr)
        return 3
