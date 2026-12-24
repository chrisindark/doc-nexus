import logging
import uuid

from starlette.testclient import TestClient

from app.core.logger import correlation_id_ctx_var
from app.main import create_app


def test_correlation_id_generated_and_returned():
    app = create_app()
    client = TestClient(app)

    # Contextvar should be default before request
    assert correlation_id_ctx_var.get() == "-"

    response = client.get("/health")
    assert response.status_code == 200

    # Header x-correlation-id should be present and valid UUIDv4
    corr_id = response.headers.get("x-correlation-id")
    assert corr_id is not None
    parsed_uuid = uuid.UUID(corr_id, version=4)
    assert str(parsed_uuid) == corr_id

    # Contextvar should be reset after request
    assert correlation_id_ctx_var.get() == "-"


def test_correlation_id_preserved_from_header():
    app = create_app()
    client = TestClient(app)

    custom_id = "test-custom-correlation-id-999"
    response = client.get("/health", headers={"x-correlation-id": custom_id})
    assert response.status_code == 200
    assert response.headers.get("x-correlation-id") == custom_id


def test_correlation_id_logged(caplog):
    app = create_app()
    client = TestClient(app)

    with caplog.at_level(logging.INFO, logger="app.core.middleware"):
        response = client.get("/health")
        assert response.status_code == 200

    corr_id = response.headers.get("x-correlation-id")
    assert corr_id is not None

    # Verify log output format
    middleware_logs = [
        record for record in caplog.records if record.name == "app.core.middleware"
    ]
    assert len(middleware_logs) >= 1
    log_message = middleware_logs[0].message
    # Check format: {client_ip} - "{method} {path} HTTP/{http_version}" {status_code} ({process_time:.3f}s)
    assert ' "GET /health HTTP/1.1" 200 (' in log_message
    assert log_message.endswith("s)")


def test_context_var_accessible_in_endpoint():
    app = create_app()
    observed_id = None

    @app.get("/test-ctx")
    def sample_endpoint():
        nonlocal observed_id
        observed_id = correlation_id_ctx_var.get()
        return {"ok": True}

    client = TestClient(app)
    response = client.get("/test-ctx")
    assert response.status_code == 200
    corr_id = response.headers.get("x-correlation-id")
    assert observed_id == corr_id
    assert correlation_id_ctx_var.get() == "-"
