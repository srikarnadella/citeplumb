import json
import sys
from pathlib import Path

import pytest

from citeplumb import install
from citeplumb.cli import main

ROOT = Path(__file__).parent.parent
FAKE = """#!{python}
import json, os, sys
from pathlib import Path
args, config = sys.argv[1:], Path(os.environ["HOME"]) / ".claude.json"
data = json.loads(config.read_text()) if config.exists() else {{}}
servers = data.setdefault("mcpServers", {{}})
if args[:2] == ["mcp", "add"]:
    name, command = args[4], args[6:]
    assert name not in servers
    servers[name] = {{"command": command[0], "args": command[1:]}}
elif args[:2] == ["mcp", "remove"]:
    del servers[args[4]]
config.write_text(json.dumps(data))
"""


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A throwaway HOME with a stand-in `claude`; the real configuration is never touched."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    fake = tmp_path / "claude"
    fake.write_text(FAKE.format(python=sys.executable))
    fake.chmod(0o755)
    monkeypatch.setattr(install, "server_command", lambda: ["/opt/x/citeplumb", "mcp"])
    (tmp_path / ".claude.json").write_text(json.dumps({"other": 1, "mcpServers": {"keep": {"command": "k"}}}))
    return tmp_path


def run(home, action, *extra):
    return main([action, "--claude-bin", str(home / "claude"), *extra])


def config(home):
    return json.loads((home / ".claude.json").read_text())


def skill(home):
    return home / ".claude" / "skills" / "citeplumb" / "SKILL.md"


def test_asks_first_and_no_means_no(home, monkeypatch, capsys):
    before = config(home)
    monkeypatch.setattr("builtins.input", lambda _: "n")
    assert run(home, "install") == 1
    out = capsys.readouterr().out
    assert "mcp add --scope user citeplumb -- /opt/x/citeplumb mcp" in out and str(skill(home)) in out
    assert config(home) == before and not (home / ".claude").exists()


def test_install_twice_then_uninstall(home, capsys):
    before = config(home)
    assert run(home, "install", "--yes") == 0
    assert config(home)["mcpServers"]["citeplumb"] == {"command": "/opt/x/citeplumb", "args": ["mcp"]}
    assert skill(home).read_text().startswith("---\nname: citeplumb\n")
    capsys.readouterr()
    assert run(home, "install", "--yes") == 0 and "Nothing to change" in capsys.readouterr().out
    assert run(home, "uninstall", "--yes") == 0
    assert config(home) == before and not skill(home).parent.exists()


def test_replacing_an_entry_is_shown(home, capsys):
    data = config(home)
    data["mcpServers"]["citeplumb"] = {"command": "/old/citeplumb", "args": ["mcp"]}
    (home / ".claude.json").write_text(json.dumps(data))
    assert run(home, "install", "--yes") == 0
    assert "now: /old/citeplumb mcp" in capsys.readouterr().out
    assert config(home)["mcpServers"]["citeplumb"]["command"] == "/opt/x/citeplumb"


def test_someone_elses_skill_is_left_alone(home):
    skill(home).parent.mkdir(parents=True)
    skill(home).write_text("mine")
    assert run(home, "install", "--yes") == 3
    assert "citeplumb" not in config(home)["mcpServers"]
    assert run(home, "uninstall", "--yes") == 0 and skill(home).read_text() == "mine"


def test_without_claude_the_skill_is_copied_and_the_command_printed(home, capsys):
    assert main(["install", "--yes", "--claude-bin", str(home / "nope")]) == 1
    assert "claude mcp add" in capsys.readouterr().out and skill(home).is_file()


def test_config_dir_override(home, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / "alt"))
    assert install.config_paths() == (home / "alt" / ".claude.json", home / "alt" / "skills" / "citeplumb" / "SKILL.md")
