"""Проверка запуска интерфейса с файлами из Docker-образа."""

from pathlib import Path
import os
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parent.parent


def test_docker_payload_runs_ui(tmp_path):
    # Собираем файловую систему по COPY, не читая data/raw и не требуя Docker.
    for line in (ROOT / "Dockerfile").read_text(encoding="utf-8").splitlines():
        if not line.startswith("COPY "):
            continue
        _, source, destination = line.split()
        source = ROOT / source
        destination = tmp_path / destination
        if source.is_dir():
            shutil.copytree(source, destination, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
    script = """
from streamlit.testing.v1 import AppTest
app = AppTest.from_file('app/ui.py', default_timeout=20).run()
assert not app.exception, list(app.exception)
assert not app.error, [error.value for error in app.error]
assert len(app.subheader) == 5
"""
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(tmp_path), "DATA_DIR": "data/sample",
             "RANKING_CONFIG": "config/ranking.json"},
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_compose_and_env_example_default_to_sample():
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    assert "DATA_DIR: ${DATA_DIR:-data/sample}" in compose
    assert "./data/raw:/app/data/raw" in compose
    settings = [line for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
                if line and not line.startswith("#")]
    assert settings == ["DATA_DIR=data/sample", "RANKING_CONFIG=config/ranking.json"]
