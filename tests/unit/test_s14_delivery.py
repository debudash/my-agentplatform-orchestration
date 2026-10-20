"""S14: documentation and delivery facts that can be checked mechanically."""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).parents[2]
SECRET_NAME = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|CHAT_IDS)$")
CREDENTIAL = re.compile(r"sk-ant-[A-Za-z0-9_-]{8,}|\b\d{5,}:[A-Za-z0-9_-]{30,}")
FAKE = ("test", "planted", "fake", "dummy", "0000", "abcdefghijklmnop")
BINARY = {".png", ".jpg", ".jpeg", ".ico", ".woff", ".woff2", ".gif"}


def _tracked() -> list[Path]:
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [ROOT / f for f in out.splitlines() if Path(f).suffix.lower() not in BINARY]


def test_s14_ac1_readme_covers_setup_configuration_demo_and_extension() -> None:
    headings = [h.strip().lower() for h in re.findall(r"^## (.+)$", (ROOT / "README.md").read_text(encoding="utf-8"), re.M)]
    for needed in ("setup", "configuration", "demo", "adding a workflow template", "adding a messaging channel"):
        assert any(h.startswith(needed) for h in headings), needed


def test_s14_ac2_delivery_documents_exist() -> None:
    docs = ROOT / "docs"
    for name in ("ARCHITECTURE.md", "DEPLOY.md", "RUNBOOK.md", "TEST_PLAN.md", "AI_USAGE.md", "DECISIONS.md"):
        assert (docs / name).is_file(), name
    assert "threat model" in (docs / "ARCHITECTURE.md").read_text(encoding="utf-8").lower()
    assert list((docs / "adr").glob("*.md"))


def test_s14_ac3_env_example_holds_names_only() -> None:
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            name, _, value = line.partition("=")
            if SECRET_NAME.search(name.strip()):
                assert value.strip() == "", f"{name} has a value in .env.example"


def test_s14_ac3_repository_holds_no_real_credentials() -> None:
    files = _tracked()
    assert not [f for f in files if f.name == ".env"], ".env is committed"
    found = []
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        found += [f"{path.relative_to(ROOT)}: {m[:12]}..." for m in CREDENTIAL.findall(text)
                  if not any(marker in m.lower() for marker in FAKE)]
    assert found == []
