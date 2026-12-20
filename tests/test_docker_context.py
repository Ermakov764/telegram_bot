"""Docker build context must include the CRM modules and the Telegram service.

The CRM modules under ``services/crm`` are a runtime dependency of ``bot`` (the
``bot/*`` shims delegate there), so a regression that drops them from the image
breaks startup with ``ModuleNotFoundError: No module named 'services.crm'``.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _dockerfile_lines() -> list[str]:
    return (ROOT / "Dockerfile").read_text(encoding="utf-8").splitlines()


def _dockerignore_lines() -> list[str]:
    return (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()


def test_dockerfile_copies_crm_modules():
    copied = {line.split()[1] for line in _dockerfile_lines() if line.startswith("COPY ")}
    assert "services/crm" in copied
    assert "bot" in copied
    assert "services/telegram_service" in copied


def test_dockerignore_reincludes_crm_and_telegram():
    lines = _dockerignore_lines()
    assert "services/*" in lines
    assert "!services/crm" in lines
    assert "!services/telegram_service" in lines
    # Negation must follow the blanket exclusion, otherwise it has no effect.
    assert lines.index("!services/crm") > lines.index("services/*")
    assert lines.index("!services/telegram_service") > lines.index("services/*")


def test_compose_builds_main_app_from_repo_root():
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "build: ." in compose
    assert "build: ./services/telegram_service" in compose
    assert "/app/data:uid=10001,gid=10001,mode=0700" in compose


def test_image_includes_http_client_and_cyrillic_pdf_font():
    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert any(line.startswith("httpx") for line in requirements.splitlines())
    assert any("fonts-dejavu-core" in line for line in _dockerfile_lines())
