import os
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import AuditEvent, Claim, ReviewStatus, Source, SourceKind, SourceStatus


class SourceCreate(BaseModel):
    title: str = Field(min_length=2, max_length=240)
    uri: str | None = Field(default=None, max_length=2000)
    kind: SourceKind
    description: str | None = Field(default=None, max_length=4000)


class SourceRecord(SourceCreate):
    id: UUID
    status: SourceStatus
    created_at: datetime
    model_config = {"from_attributes": True}


class ClaimCreate(BaseModel):
    source_id: UUID
    text: str = Field(min_length=5, max_length=10000)
    confidence_note: str | None = Field(default=None, max_length=1000)


class ClaimRecord(ClaimCreate):
    id: UUID
    status: ReviewStatus
    created_at: datetime
    model_config = {"from_attributes": True}


class ClaimReviewUpdate(BaseModel):
    status: ReviewStatus
    confidence_note: str | None = Field(default=None, max_length=1000)


class AuditRecord(BaseModel):
    id: UUID
    actor: str
    action: str
    object_type: str
    object_id: str
    details: str | None
    created_at: datetime
    model_config = {"from_attributes": True}


app = FastAPI(
    title="All-Source / ЕИП API",
    version="0.3.0",
    description="API для документальной аналитики, управления источниками, утверждениями и происхождением данных.",
)


@app.get("/health", tags=["Система"])
def health() -> dict[str, str]:
    return {"status": "ok", "service": "all-source-eip-api"}


@app.get("/health/ready", tags=["Система"])
def readiness(db: Annotated[Session, Depends(get_db)]) -> dict[str, str]:
    db.execute(text("SELECT 1"))
    return {"status": "ready", "database": "ok"}


@app.get("/api/v1/sources", response_model=list[SourceRecord], tags=["Источники"])
def list_sources(
    db: Annotated[Session, Depends(get_db)],
    q: Annotated[str | None, Query(max_length=240)] = None,
) -> list[Source]:
    statement = select(Source)
    if q:
        pattern = f"%{q}%"
        statement = statement.where(or_(Source.title.ilike(pattern), Source.description.ilike(pattern)))
    return list(db.scalars(statement.order_by(Source.created_at.desc())).all())


@app.post("/api/v1/sources", response_model=SourceRecord, status_code=201, tags=["Источники"])
def create_source(payload: SourceCreate, db: Annotated[Session, Depends(get_db)]) -> Source:
    record = Source(**payload.model_dump(), status=SourceStatus.unreviewed)
    db.add(record)
    db.flush()
    db.add(AuditEvent(action="source.created", object_type="source", object_id=str(record.id), details=record.title))
    db.commit()
    db.refresh(record)
    return record


@app.get("/api/v1/sources/{source_id}", response_model=SourceRecord, tags=["Источники"])
def get_source(source_id: UUID, db: Annotated[Session, Depends(get_db)]) -> Source:
    record = db.get(Source, source_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Источник не найден")
    return record


@app.get("/api/v1/claims", response_model=list[ClaimRecord], tags=["Утверждения"])
def list_claims(
    db: Annotated[Session, Depends(get_db)],
    source_id: UUID | None = None,
    status: ReviewStatus | None = None,
) -> list[Claim]:
    statement = select(Claim)
    if source_id:
        statement = statement.where(Claim.source_id == source_id)
    if status:
        statement = statement.where(Claim.status == status)
    return list(db.scalars(statement.order_by(Claim.created_at.desc())).all())


@app.post("/api/v1/claims", response_model=ClaimRecord, status_code=201, tags=["Утверждения"])
def create_claim(payload: ClaimCreate, db: Annotated[Session, Depends(get_db)]) -> Claim:
    if db.get(Source, payload.source_id) is None:
        raise HTTPException(status_code=404, detail="Источник для утверждения не найден")
    record = Claim(**payload.model_dump(), status=ReviewStatus.proposed)
    db.add(record)
    db.flush()
    db.add(AuditEvent(action="claim.created", object_type="claim", object_id=str(record.id), details=record.text[:500]))
    db.commit()
    db.refresh(record)
    return record


@app.patch("/api/v1/claims/{claim_id}", response_model=ClaimRecord, tags=["Утверждения"])
def review_claim(
    claim_id: UUID,
    payload: ClaimReviewUpdate,
    db: Annotated[Session, Depends(get_db)],
) -> Claim:
    record = db.get(Claim, claim_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Утверждение не найдено")
    previous_status = record.status.value
    record.status = payload.status
    if payload.confidence_note is not None:
        record.confidence_note = payload.confidence_note
    db.add(AuditEvent(
        action="claim.reviewed",
        object_type="claim",
        object_id=str(record.id),
        details=f"{previous_status} -> {record.status.value}",
    ))
    db.commit()
    db.refresh(record)
    return record


@app.get("/api/v1/stats", tags=["Аналитика"])
def get_stats(db: Annotated[Session, Depends(get_db)]) -> dict[str, int]:
    from sqlalchemy import func
    source_count = db.scalar(select(func.count()).select_from(Source)) or 0
    claim_count = db.scalar(select(func.count()).select_from(Claim)) or 0
    pending_count = db.scalar(select(func.count()).select_from(Claim).where(Claim.status == ReviewStatus.proposed)) or 0
    return {"sources": source_count, "claims": claim_count, "claims_pending_review": pending_count}


@app.get("/api/v1/audit", response_model=list[AuditRecord], tags=["Аудит"])
def list_audit_events(
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[AuditEvent]:
    return list(db.scalars(select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(limit)).all())
