from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import Engine

from app.api.router import api_router
from app.core.config import Settings, get_settings
from app.core.exceptions import install_exception_handlers
from app.core.logging import configure_logging
from app.db.session import create_database_engine, create_session_factory
from app.schemas.health import APIInfo
from app.services.redis_client import RedisClient


def create_app(settings: Settings | None = None) -> FastAPI:
    application_settings = settings or get_settings()
    configure_logging(application_settings.log_level)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        engine: Engine = create_database_engine(application_settings)
        redis_client = RedisClient(application_settings.redis_url.get_secret_value())
        application.state.settings = application_settings
        application.state.db_engine = engine
        application.state.session_factory = create_session_factory(engine)
        application.state.redis_client = redis_client
        try:
            yield
        finally:
            try:
                redis_client.close()
            finally:
                engine.dispose()

    is_prod = application_settings.app_environment == "production"
    app = FastAPI(
        title=application_settings.app_name,
        version=application_settings.app_version,
        description=(
            "Versioned REST API foundation. Application health is separate from "
            "PostgreSQL and Redis dependency health."
        ),
        openapi_url=None if is_prod else "/openapi.json",
        docs_url=None if is_prod else "/docs",
        redoc_url=None if is_prod else "/redoc",
        lifespan=lifespan,
    )
    app.state.settings = application_settings
    app.add_middleware(
        CORSMiddleware,
        allow_origins=application_settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )
    install_exception_handlers(app)
    app.include_router(api_router, prefix="/api")

    @app.get("/", response_model=APIInfo, tags=["API"])
    def root() -> APIInfo:
        return APIInfo(
            name=application_settings.app_name,
            version=application_settings.app_version,
            status="ok",
        )

    return app


app = create_app()