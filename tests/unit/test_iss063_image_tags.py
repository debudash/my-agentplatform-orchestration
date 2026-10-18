"""ISS-063: every image compose builds is tagged per test project, so parallel projects can't swap images."""

import re
import shlex
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
_VAR = re.compile(r"\$\{(\w+)(?::-((?:[^{}]|\{[^{}]*\})*))?\}")


def _expand(text: str, env: dict[str, str]) -> str:
    """Shell/compose `${VAR}` and `${VAR:-default}` expansion, nested defaults included."""
    while (m := _VAR.search(text)) is not None:
        value = env.get(m.group(1)) or _expand(m.group(2) or "", env)
        text = text[:m.start()] + value + text[m.end():]
    return text


def _test_compose_env(project: str) -> dict[str, str]:
    """The environment `make test` gives docker compose, from the Makefile's TEST_COMPOSE line."""
    line = next(ln for ln in (ROOT / "Makefile").read_text(encoding="utf-8").splitlines()
                if ln.startswith("TEST_COMPOSE"))
    words = shlex.split(line.split("=", 1)[1].replace("$$", "$"))
    env = {"YUNO_TEST_PROJECT": project}
    for word in words[:words.index("docker")]:
        key, value = word.split("=", 1)
        env[key] = _expand(value, env)
    return env


class _ComposeLoader(yaml.SafeLoader):
    pass


_ComposeLoader.add_constructor("!reset", lambda loader, node: None)  # compose's override tag


def _built_images(env: dict[str, str]) -> dict[str, str]:
    images = {}
    for name in ("compose.yaml", "compose.test.yaml"):
        doc = yaml.load((ROOT / name).read_text(encoding="utf-8"), Loader=_ComposeLoader)  # noqa: S506
        for service, spec in (doc["services"] or {}).items():
            if spec and "image" in spec and ("build" in spec or service in images):
                images[service] = _expand(spec["image"], env)
    return images


# ISS-063 (found by: S10 make test, whose OpenCode container ran another checkout's image without ripgrep;
# the follow-up by S10 /code-review: a checkout that doesn't export YUNO_IMAGE_TAG still shared `-local`).
def test_iss063_two_test_projects_never_share_a_built_image() -> None:
    a = _built_images(_test_compose_env("yuno-test-a"))
    b = _built_images(_test_compose_env("yuno-test-b"))
    assert {"opencode", "api", "worker", "web"} <= set(a), a
    shared = {service: a[service] for service in a if a[service] == b.get(service)}
    assert shared == {}, shared


def test_iss063_clean_clone_uses_its_own_project_and_tag() -> None:
    script = (ROOT / "scripts" / "clean_clone.sh").read_text(encoding="utf-8")
    assert re.search(r"^export YUNO_TEST_PROJECT=", script, re.M)
    assert re.search(r"^export YUNO_IMAGE_TAG=", script, re.M)
