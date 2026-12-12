from unittest.mock import MagicMock, Mock

from fastapi import HTTPException
from fastapi.testclient import TestClient
from redis.exceptions import RedisError
from sqlalchemy.exc import OperationalError

from app.db.session import get_db_session
from app.main import create_app
from app.schemas.health import APIInfo


def test_application_import_and_startup(settings) -> None:
    with TestClient(create_app(settings)) as client:
        assert client.app.state.db_engine is not None
        assert client.app.state.redis_client is not None


def test_root_endpoint(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert response.json() == {
        "name": "LeadX Clinical Intelligence API",
        "version": "0.1.0",
        "status": "ok",
    }


def test_root_response_model() -> None:
    assert APIInfo(name="API", version="0", status="ok").status == "ok"


def test_api_version_endpoint(client: TestClient) -> None:
    response = client.get("/api/v1/")
    assert response.status_code == 200
    assert response.json()["version"] == "v1"


def test_application_health_does_not_depend_on_services(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_database_health_executes_query(client: TestClient) -> None:
    engine = Mock()
    connection_context = MagicMock()
    engine.connect.return_value = connection_context
    connection = connection_context.__enter__.return_value
    client.app.state.db_engine = engine

    response = client.get("/api/v1/health/database")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "dependency": "database"}
    connection.execute.assert_called_once()


def test_database_unavailable_returns_safe_503(client: TestClient) -> None:
    engine = Mock()
    engine.connect.side_effect = OperationalError("SELECT 1", {}, Exception("private-db-detail"))
    client.app.state.db_engine = engine

    response = client.get("/api/v1/health/database")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "dependency": "database"}
    assert "private-db-detail" not in response.text


def test_practice_database_unavailable_returns_safe_503(
    client: TestClient, settings
) -> None:
    import uuid

    from app.core.security import create_access_token

    token, _ = create_access_token(
        user_id=uuid.uuid4(),
        email="healthcheck@leadx.test",
        token_id=str(uuid.uuid4()),
        roles=["admin"],
        permissions=["entities:read"],
        settings=settings,
    )
    session = Mock()
    session.scalar.side_effect = OperationalError(
        "SELECT practices", {}, Exception("private-practice-db-detail")
    )

    def override_session():
        yield session

    client.app.dependency_overrides[get_db_session] = override_session
    response = client.get(
        "/api/v1/entities/practices",
        headers={"Authorization": f"Bearer {token}"},
    )
    client.app.dependency_overrides.clear()

    assert response.status_code == 503
    assert response.json() == {
        "error": {
            "code": "database_unavailable",
            "message": "Database service is unavailable.",
        }
    }
    assert "private-practice-db-detail" not in response.text


def test_redis_health_executes_ping(client: TestClient) -> None:
    redis_client = Mock()
    redis_client.ping.return_value = True
    client.app.state.redis_client = redis_client

    response = client.get("/api/v1/health/redis")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "dependency": "redis"}
    redis_client.ping.assert_called_once_with()


def test_redis_unavailable_returns_safe_503(client: TestClient) -> None:
    redis_client = Mock()
    redis_client.ping.side_effect = RedisError("private-redis-detail")
    client.app.state.redis_client = redis_client

    response = client.get("/api/v1/health/redis")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "dependency": "redis"}
    assert "private-redis-detail" not in response.text


def test_redis_non_success_ping_returns_503(client: TestClient) -> None:
    redis_client = Mock()
    redis_client.ping.return_value = False
    client.app.state.redis_client = redis_client

    response = client.get("/api/v1/health/redis")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "dependency": "redis"}


def test_unexpected_exception_response_does_not_expose_details(settings) -> None:
    app = create_app(settings)

    @app.get("/__test_internal_error")
    def raise_internal_error() -> None:
        raise RuntimeError("private-internal-detail")

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/__test_internal_error")

    assert response.status_code == 500
    assert response.json() == {
        "error": {
            "code": "internal_server_error",
            "message": "An unexpected error occurred.",
        }
    }
    assert "private-internal-detail" not in response.text


def test_server_http_exception_response_does_not_expose_details(settings) -> None:
    app = create_app(settings)

    @app.get("/__test_server_http_error")
    def raise_server_http_error() -> None:
        raise HTTPException(status_code=503, detail="private-server-detail")

    with TestClient(app) as client:
        response = client.get("/__test_server_http_error")

    assert response.status_code == 503
    assert response.json()["error"]["message"] == "An unexpected error occurred."
    assert "private-server-detail" not in response.text


def test_request_validation_response_is_structured_and_safe(settings) -> None:
    app = create_app(settings)

    @app.get("/__test_validation")
    def validate_query(value: int) -> int:
        return value

    with TestClient(app) as client:
        response = client.get("/__test_validation?value=private-input")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "request_validation_error"
    assert response.json()["error"]["details"][0]["location"] == ["query", "value"]
    assert "private-input" not in response.text