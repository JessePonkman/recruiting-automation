import importlib
import pkgutil
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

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
    return app


app = create_app()
