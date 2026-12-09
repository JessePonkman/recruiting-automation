import importlib
import pkgutil
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import routers
from app.config import Settings
from app.storage import BlobStorage


@asynccontextmanager
async def lifespan(_app):
    # fresh instance: get_storage() is lru_cached and may hold stale settings
    BlobStorage(Settings()).ensure_bucket()
    yield


def create_app() -> FastAPI:
    settings = Settings()
    app = FastAPI(lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=True,
    )
    for info in pkgutil.iter_modules(routers.__path__):
        module = importlib.import_module(f"{routers.__name__}.{info.name}")
        if not hasattr(module, "router"):
            raise AttributeError(f"{module.__name__} must expose `router`")
        app.include_router(module.router)

    if settings.FRONTEND_DIST:
        dist = Path(settings.FRONTEND_DIST)
        app.mount(
            "/assets", StaticFiles(directory=str(dist / "assets")), name="spa_assets"
        )
        index = str(dist / "index.html")

        def spa_fallback(path: str = "") -> FileResponse:
            if path == "api" or path.startswith("api/"):
                raise HTTPException(status_code=404, detail="Not Found")
            return FileResponse(index, media_type="text/html")

        app.add_api_route("/{path:path}", spa_fallback, methods=["GET"])

    return app


app = create_app()
