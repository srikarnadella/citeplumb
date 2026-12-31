import json
from pathlib import Path

from citeplumb import __version__

ROOT = Path(__file__).resolve().parent.parent


def test_the_plugin_manifest_matches_the_package():
    plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
    assert plugin["version"] == __version__
    assert [p["name"] for p in market["plugins"]] == [plugin["name"]]
    assert (ROOT / plugin["skills"] / "SKILL.md").is_file()
