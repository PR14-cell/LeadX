import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import Engine, inspect
from sqlalchemy.orm import Session

from app.api.router import api_router
from app.core.config import Settings, get_settings
from app.core.exceptions import install_exception_handlers
from app.core.logging import configure_logging
from app.db.base import Base
from app.db.session import create_database_engine, create_session_factory
from app.schemas.health import APIInfo
from app.services import ai_reasoning, job_runner
from app.services.redis_client import RedisClient


def create_app(settings: Settings | None = None) -> FastAPI:
    application_settings = settings or get_settings()
    configure_logging(application_settings.log_level)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        engine: Engine = create_database_engine(application_settings)
        session_factory = create_session_factory(engine)
        if (
            application_settings.standalone_mode
            and engine.dialect.name == "sqlite"
        ):
            import app.models  # noqa: F401
            from app.services import auth as auth_service

            Base.metadata.create_all(engine)
            with Session(engine, autoflush=False, expire_on_commit=False) as init_session:
                auth_service.ensure_system_roles(init_session)
                init_session.commit()

        redis_client = RedisClient(application_settings.redis_url.get_secret_value())
        try:
            if inspect(engine).has_table("discovery_runs"):
                with session_factory() as recovery_session:
                    job_runner.recover_orphaned_discovery_runs(recovery_session)
                    recovery_session.commit()
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "Could not recover orphaned discovery runs on startup (%s).",
                type(exc).__name__,
            )
        application.state.settings = application_settings
        application.state.db_engine = engine
        application.state.session_factory = session_factory
        application.state.redis_client = redis_client
        try:
            yield
        finally:
            await job_runner.shutdown_background_tasks_async()
            ai_reasoning.close_shared_client()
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
    if settings is not None:
        app.dependency_overrides[get_settings] = lambda: application_settings

    allow_creds = "*" not in application_settings.cors_origins
    app.add_middleware(
        CORSMiddleware,
        allow_origins=application_settings.cors_origins,
        allow_credentials=allow_creds,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.middleware("http")
    async def _security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
            response.headers.setdefault(
                "Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"
            )
        forwarded_proto = (
            (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
        )
        if request.url.scheme == "https" or forwarded_proto == "https":
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response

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
