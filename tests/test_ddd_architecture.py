from __future__ import annotations

import ast
from pathlib import Path

from kindle_helper.interfaces.container import AppContainer

PKG_ROOT = Path(__file__).resolve().parent.parent / "kindle_helper"

_FORBIDDEN_IN_DOMAIN = {
    "application",
    "infrastructure",
    "interfaces",
    "fastapi",
    "starlette",
    "uvicorn",
    "PIL",
    "pymupdf",
    "fitz",
    "py7zr",
    "numpy",
    "smtplib",
    "ssl",
    "socket",
    "ctypes",
    "subprocess",
    "webbrowser",
    "webview",
}

_FORBIDDEN_IN_APPLICATION = {
    "infrastructure",
    "interfaces",
    "fastapi",
    "starlette",
    "uvicorn",
    "PIL",
    "pymupdf",
    "fitz",
    "py7zr",
    "numpy",
    "smtplib",
    "ssl",
    "socket",
    "ctypes",
    "subprocess",
    "webbrowser",
    "webview",
}


def _collect_imported_modules(py_file: Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
                imported.update(alias.name.split("."))
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                parts = node.module.split(".")
                imported.add(parts[0])
                imported.update(parts)
    return imported


def test_domain_layer_has_zero_outer_or_io_dependencies():
    domain_dir = PKG_ROOT / "domain"
    py_files = list(domain_dir.rglob("*.py"))
    assert py_files, "Domain layer must exist"
    for f in py_files:
        mods = _collect_imported_modules(f)
        leaked = mods & _FORBIDDEN_IN_DOMAIN
        assert not leaked, f"DDD boundary violation in {f.relative_to(PKG_ROOT)}: imports {sorted(leaked)}"


def test_application_layer_depends_only_on_domain():
    app_dir = PKG_ROOT / "application"
    py_files = list(app_dir.rglob("*.py"))
    assert py_files, "Application layer must exist"
    for f in py_files:
        mods = _collect_imported_modules(f)
        leaked = mods & _FORBIDDEN_IN_APPLICATION
        assert not leaked, f"DDD boundary violation in {f.relative_to(PKG_ROOT)}: imports {sorted(leaked)}"


def test_composition_root_wires_all_ddd_layers(tmp_path: Path):
    container = AppContainer.build(
        config_path=tmp_path / "config.json",
        jobs_dir=tmp_path / "jobs",
        output_dir=tmp_path / "output",
    )
    try:
        assert container.config_repo is not None
        assert container.job_repo is not None
        assert container.ingestor is not None
        assert container.optimizer is not None
        assert container.packager is not None
        assert container.mail_gateway is not None
        assert container.preflight_checker is not None
        assert container.job_service is not None
        assert container.delivery_service is not None
        assert container.system_service is not None
    finally:
        container.job_service.shutdown()
