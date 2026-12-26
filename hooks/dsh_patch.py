"""Print an opt-in DSH overlay. No profile edits."""
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
if any(c in str(root) for c in '"$\\\n`'):
    raise SystemExit("Choose a checkout path without shell expansion characters.")
print(json.dumps([{"insert": [{
    "id": "silent-deviation",
    "name": "@deepseek-ai/dsh-hooks-claude-code",
    "config": {"pluginRoot": str(root), "configPath": str(root / "hooks/dsh.json")}
}]}], indent=2))
