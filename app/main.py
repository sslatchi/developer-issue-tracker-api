from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from .config import settings
from .database import Base, engine
from .deps import DB
from .routers import auth, issues, teams, users


def create_app(create_tables: bool | None = None) -> FastAPI:
    should_create = settings.auto_create_tables if create_tables is None else create_tables

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if should_create:
            Base.metadata.create_all(bind=engine)
        yield

    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        description="Track issues across teams with JWT auth, role-based access and a full activity history.",
        lifespan=lifespan,
    )

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    for module in (auth, users, teams, issues):
        app.include_router(module.router)

    @app.get("/health", tags=["ops"])
    def health(db: DB) -> dict:
        db.execute(text("SELECT 1"))
        return {"status": "ok"}

    return app


app = create_app()
