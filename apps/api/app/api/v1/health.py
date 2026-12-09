import logging

from fastapi import APIRouter, Request, Response, status
from sqlalchemy import text

from app.schemas.health import ApplicationHealth, DependencyHealth

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("", response_model=ApplicationHealth, summary="Check API process health")
def application_health(request: Request) -> ApplicationHealth:
    settings = request.app.state.settings
    return ApplicationHealth(status="ok", service=settings.app_name, version=settings.app_version)


@router.get(
    "/database",
    response_model=DependencyHealth,
    responses={503: {"model": DependencyHealth, "description": "Database unavailable"}},
    summary="Check PostgreSQL connectivity",
)
def database_health(request: Request, response: Response) -> DependencyHealth:
    try:
        with request.app.state.db_engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception as error:
        logger.warning(
            "Database health check failed",
            extra={"dependency": "database", "error_type": type(error).__name__},
        )
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return DependencyHealth(status="unavailable", dependency="database")
    return DependencyHealth(status="ok", dependency="database")


@router.get(
    "/redis",
    response_model=DependencyHealth,
    responses={503: {"model": DependencyHealth, "description": "Redis unavailable"}},
    summary="Check Redis connectivity",
)
def redis_health(request: Request, response: Response) -> DependencyHealth:
    try:
        if not request.app.state.redis_client.ping():
            raise RuntimeError("Redis ping did not return a success response")
    except Exception as error:
        logger.warning(
            "Redis health check failed",
            extra={"dependency": "redis", "error_type": type(error).__name__},
        )
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return DependencyHealth(status="unavailable", dependency="redis")
    return DependencyHealth(status="ok", dependency="redis")