#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build a clean, reproducible release zip for Tela Studio.

Usage:
    python tools/build_release.py
    python tools/build_release.py --output dist/Tela-H3-Studio-v0.3.4.zip
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import re
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]

TOP_LEVEL_FILES = (
    "README.md",
    "README.zh-CN.md",
    "LICENSE",
    "requirements.txt",
    "启动Tela创作中台.bat",
)

DOC_FILES = (
    "docs/I18N.md",
    "docs/recavsr-upscale.md",
    "docs/screenshots/tela-studio-main.png",
)

REQUIRED_IN_ZIP = (
    "README.md",
    "README.zh-CN.md",
    "LICENSE",
    "requirements.txt",
    "启动Tela创作中台.bat",
    "studio/__init__.py",
    "studio/app.py",
    "studio/i18n.py",
    "studio/model_registry.py",
    "studio/recavsr_client.py",
    "studio/upscale.py",
    "studio/upscale_jobs.py",
    "docs/recavsr-upscale.md",
    "studio/bootstrap.ps1",
    "studio/static/index.html",
    "studio/static/i18n.js",
    "studio/static/i18n.css",
    "studio/static/locales/zh-CN.json",
    "studio/static/locales/en.json",
)

EXCLUDED_DIRS = {"__pycache__", ".git", ".pytest_cache", ".mypy_cache", "node_modules"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".pyd", ".tmp", ".log", ".bak"}


def read_studio_version(root: Path) -> str:
    app_py = root / "studio" / "app.py"
    text = app_py.read_text(encoding="utf-8")
    m = re.search(r'^STUDIO_VERSION\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not m:
        raise RuntimeError(f"Could not find STUDIO_VERSION in {app_py}")
    return m.group(1).strip()


def collect_release_files(root: Path) -> list[tuple[Path, str]]:
    entries: list[tuple[Path, str]] = []
    seen: set[str] = set()

    def _add(rel: str, required: bool = False) -> None:
        full = root / rel
        if not full.is_file():
            if required:
                raise FileNotFoundError(f"Missing required release file: {rel}")
            return
        arc = rel.replace("\\", "/")
        if arc not in seen:
            seen.add(arc)
            entries.append((full, arc))

    for rel in TOP_LEVEL_FILES:
        _add(rel, required=True)

    for rel in DOC_FILES:
        _add(rel, required=False)

    studio_dir = root / "studio"
    if not studio_dir.is_dir():
        raise FileNotFoundError("Missing studio/ directory")

    for path in sorted(studio_dir.rglob("*")):
        if not path.is_file():
            continue
        if any(part in EXCLUDED_DIRS for part in path.parts):
            continue
        if path.suffix.lower() in EXCLUDED_SUFFIXES:
            continue
        rel = path.relative_to(root).as_posix()
        _add(rel, required=True)

    return entries


def build_zip(root: Path, output_path: Path | None = None) -> Path:
    version = read_studio_version(root)
    out = output_path or (root / f"Tela-H3-Studio-v{version}.zip")
    out.parent.mkdir(parents=True, exist_ok=True)

    entries = collect_release_files(root)
    arc_names = {arc for _, arc in entries}
    missing = [req for req in REQUIRED_IN_ZIP if req not in arc_names]
    if missing:
        raise RuntimeError("Missing required files for release archive: " + ", ".join(missing))

    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for full, arc in entries:
            zf.write(full, arcname=arc)

    # Verify archive integrity and absence of forbidden user/runtime files
    with zipfile.ZipFile(out, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise RuntimeError(f"Corrupted zip entry: {bad}")
        names = zf.namelist()
        for name in names:
            if (
                name.startswith(("bin/", "outputs/", ".git/"))
                or "__pycache__" in name
                or name.endswith((".zip", ".pyc"))
                or name in ("studio_config.json", "studio_recipes.json")
            ):
                raise RuntimeError(f"Forbidden runtime file leaked into release archive: {name}")

    sha256 = hashlib.sha256(out.read_bytes()).hexdigest()
    size_kb = out.stat().st_size / 1024.0
    print(f"Built {out.name} (v{version}) — {len(entries)} files, {size_kb:.1f} KB")
    print(f"SHA-256: {sha256}")
    for _, arc in entries:
        print(f"  + {arc}")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build a clean Tela Studio release archive.")
    parser.add_argument("--output", "-o", type=Path, default=None, help="Output zip file path")
    args = parser.parse_args(argv)
    build_zip(ROOT, args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
