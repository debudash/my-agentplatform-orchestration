"""ISS-063: every image compose builds is tagged per checkout, so parallel test projects can't swap images."""

from pathlib import Path

import yaml

COMPOSE = Path(__file__).resolve().parents[2] / "compose.yaml"


# ISS-063 (found by: S10 make test, whose OpenCode container ran another checkout's image without ripgrep).
def test_iss063_every_built_image_is_tagged_per_checkout() -> None:
    services = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]
    shared = {name: s["image"] for name, s in services.items()
              if "build" in s and "image" in s and "${YUNO_IMAGE_TAG" not in s["image"]}
    assert shared == {}, shared
