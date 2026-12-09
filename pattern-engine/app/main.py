from __future__ import annotations

import logging
import hmac
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import engine, get_db, init_db
from app.models import HistoricalEvent
from app.schemas import (
    AnalyzePatternRequest,
    AnalogReport,
    HistoricalEventCreate,
    HistoricalEventIngested,
)
from app.services.abstraction import abstract_event, embed_fingerprint
from app.services.gemini import GeminiServiceError
from app.services.orchestrator import analyze_pattern
from app.services.timeseries import TimeSeriesInputError, build_signature


settings = get_settings()
logging.basicConfig(level=settings.log_level.upper())
logger = logging.getLogger(__name__)
bearer_scheme = HTTPBearer(auto_error=False)


def require_api_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> None:
    token_value = settings.api_bearer_token.get_secret_value() if settings.api_bearer_token else ""
    if not token_value:
        return
    if not settings.api_token_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="API_BEARER_TOKEN must contain at least 32 characters",
        )
    supplied = credentials.credentials if credentials is not None else ""
    if not hmac.compare_digest(supplied, token_value):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A valid bearer token is required",
            headers={"WWW-Authenticate": "Bearer"},
        )


@asynccontextmanager
async def lifespan(_: FastAPI):
    if settings.app_env.lower() == "production":
        missing = []
        if not settings.api_token_configured:
            missing.append("API_BEARER_TOKEN")
        if not settings.gemini_configured:
            missing.append("GEMINI_API_KEY")
        if settings.sqlalchemy_database_url.endswith("@localhost:5432/pattern_engine"):
            missing.append("DATABASE_URL")
        if missing:
            raise RuntimeError("Missing required production settings: " + ", ".join(missing))
    # Fail startup if the required database/extension is unavailable; this prevents
    # an apparently healthy process from accepting requests it cannot serve.
    init_db()
    yield
    engine.dispose()


app = FastAPI(
    title="Universal Global Pattern & Analog Engine",
    version="1.0.0",
    description="Cross-domain structural and time-series analog retrieval.",
    lifespan=lifespan,
)


@app.get("/health", tags=["system"])
def health() -> dict[str, Any]:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            extension = connection.execute(
                text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
            ).scalar_one_or_none()
    except SQLAlchemyError as exc:
        logger.warning("Health check database failure: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is unavailable",
        ) from exc
    if extension is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="PostgreSQL pgvector extension is not installed",
        )
    return {
        "status": "ok",
        "database": "connected",
        "pgvector": extension,
        "gemini_configured": settings.gemini_configured,
    }


@app.post(
    "/ingest-history",
    response_model=HistoricalEventIngested,
    status_code=status.HTTP_201_CREATED,
    tags=["knowledge base"],
)
def ingest_history(
    request: HistoricalEventCreate,
    session: Session = Depends(get_db),
    _: None = Depends(require_api_token),
) -> HistoricalEventIngested:
    try:
        fingerprint = abstract_event(
            description=request.description,
            domain=request.domain,
            supplied_fingerprint=request.structural_fingerprint,
        )
        embedding = embed_fingerprint(fingerprint, query=False)
        signature = (
            build_signature(request.time_series_values)
            if request.time_series_values is not None
            else None
        )
        event = HistoricalEvent(
            title=request.title,
            region=request.region,
            year=request.year,
            domain=request.domain,
            description=request.description,
            structural_summary=fingerprint.structural_narrative,
            structural_fingerprint=fingerprint.model_dump(mode="json"),
            time_series_signature=signature,
            outcome_timeline=request.outcome_timeline.model_dump(mode="json"),
            embedding=embedding,
            source_url=str(request.source_url) if request.source_url else None,
        )
        session.add(event)
        session.commit()
        session.refresh(event)
    except GeminiServiceError as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
    except TimeSeriesInputError as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        session.rollback()
        logger.exception("Historical event ingestion failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Historical event could not be stored",
        ) from exc

    return HistoricalEventIngested(
        id=event.id,
        title=event.title,
        embedding_model=settings.gemini_embedding_model,
        numerical_signature_created=signature is not None,
    )


@app.post(
    "/analyze-pattern",
    response_model=AnalogReport,
    tags=["analysis"],
)
def analyze(
    request: AnalyzePatternRequest,
    session: Session = Depends(get_db),
    _: None = Depends(require_api_token),
) -> AnalogReport:
    try:
        return analyze_pattern(session, request)
    except TimeSeriesInputError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except GeminiServiceError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
    except SQLAlchemyError as exc:
        session.rollback()
        logger.exception("Pattern analysis database failure")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Historical analog search is unavailable",
        ) from exc
