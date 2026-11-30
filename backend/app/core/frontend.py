"""Optional: serve the built React interface from the API process (single local address).

Enabled only when ``FRONTEND_DIST`` points to a Vite build (a folder containing
``index.html``), as the Tkinter launcher does. The API routes are registered first and always
win. Unknown ``/api/...`` paths keep their JSON 404, every other path that is not a file of the
build returns ``index.html`` (React Router), and paths can never leave the build folder.
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("app")


def mount_frontend(app: FastAPI, dist: str, api_prefix: str) -> bool:
    root = Path(dist).resolve()
    index = root / "index.html"
    if not index.is_file():
        logger.warning("frontend_dist_missing path=%s (run: npm run build in frontend/)", root)
        return False
    api_root = api_prefix.strip("/").split("/")[0]  # "api"

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        if path == api_root or path.startswith(f"{api_root}/"):
            raise StarletteHTTPException(status_code=404, detail="Not Found")
        if path:
            candidate = (root / path).resolve()
            if candidate.is_file() and candidate.is_relative_to(root):
                return FileResponse(candidate)
        return FileResponse(index)

    logger.info("serving the web interface from %s", root)
    return True
