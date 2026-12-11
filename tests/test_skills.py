from itu_sdk.cli.main import main
from itu_sdk.skillgen import SKILL_DIR, generate


def test_references_are_up_to_date():
    assert generate(write=False) == [], "run: python scripts/gen_skills.py"


def test_skill_frontmatter():
    text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\nname: itu-sdk\ndescription: ")


def test_install_to_folder(tmp_path):
    assert main(["skills", "install", "--target", str(tmp_path)]) == 0
    assert (tmp_path / "itu-sdk" / "SKILL.md").exists()
    assert (tmp_path / "itu-sdk" / "references" / "kepler.md").exists()
