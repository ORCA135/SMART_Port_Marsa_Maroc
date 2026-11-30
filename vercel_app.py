"""Vercel entrypoint of the FastAPI backend (service "api" in vercel.json).

The application itself is unchanged: ``backend/app/main.py`` (imported as ``app``) plus the
domain packages ``intelligence`` and ``analytics`` at the repository root. This module only
puts ``backend/`` on the import path, the way ``pip install -e .`` (pyproject.toml) does for
local development and Docker, and exposes the ASGI application. See docs/deployment/vercel.md.
"""

from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
for _path in (_ROOT / "backend", _ROOT):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from app.main import app  # noqa: E402

__all__ = ["app"]
