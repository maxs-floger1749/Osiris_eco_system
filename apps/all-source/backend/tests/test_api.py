import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app


@pytest.fixture()
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(engine)

    def override_get_db():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
    engine.dispose()


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_readiness(client):
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json()["database"] == "ok"


def test_create_and_list_source(client):
    payload = {
        "title": "Открытый набор статистических данных",
        "uri": "https://example.org/dataset",
        "kind": "public_dataset",
        "description": "Демонстрационная запись для теста",
    }
    created = client.post("/api/v1/sources", json=payload)
    assert created.status_code == 201
    assert created.json()["status"] == "unreviewed"
    listed = client.get("/api/v1/sources?q=статистических")
    assert listed.status_code == 200
    assert len(listed.json()) == 1


def test_claim_requires_existing_source_and_is_audited(client):
    missing = client.post("/api/v1/claims", json={
        "source_id": "00000000-0000-0000-0000-000000000001",
        "text": "Проверяемое утверждение из источника",
    })
    assert missing.status_code == 404

    source = client.post("/api/v1/sources", json={
        "title": "Публичный источник", "kind": "open_web",
        "uri": "https://example.org/source",
    })
    claim = client.post("/api/v1/claims", json={
        "source_id": source.json()["id"],
        "text": "Проверяемое утверждение из источника",
        "confidence_note": "Требуется независимая проверка",
    })
    assert claim.status_code == 201
    assert claim.json()["status"] == "proposed"

    claims = client.get("/api/v1/claims")
    assert claims.status_code == 200
    assert len(claims.json()) == 1
    reviewed = client.patch(f"/api/v1/claims/{claim.json()['id']}", json={
        "status": "supported",
        "confidence_note": "Подтверждено независимым источником",
    })
    assert reviewed.status_code == 200
    assert reviewed.json()["status"] == "supported"

    stats = client.get("/api/v1/stats")
    assert stats.json() == {"sources": 1, "claims": 1, "claims_pending_review": 0}

    audit = client.get("/api/v1/audit")
    assert audit.status_code == 200
    assert {event["action"] for event in audit.json()} == {"source.created", "claim.created", "claim.reviewed"}


def test_missing_source_returns_404(client):
    import uuid
    response = client.get(f"/api/v1/sources/{uuid.uuid4()}")
    assert response.status_code == 404
