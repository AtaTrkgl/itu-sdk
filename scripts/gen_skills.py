"""Regenerate the agent-skill method references from the itu_sdk registry.

    python scripts/gen_skills.py           # write src/itu_sdk/skills/itu-sdk/references/*.md
    python scripts/gen_skills.py --check   # exit 1 if they are out of date
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from itu_sdk.skillgen import generate  # noqa: E402

check = "--check" in sys.argv
changed = generate(write=not check)
for path in changed:
    print(("out of date: " if check else "wrote ") + str(path))
if check and changed:
    sys.exit(1)
if not changed:
    print("Skill references are up to date.")
