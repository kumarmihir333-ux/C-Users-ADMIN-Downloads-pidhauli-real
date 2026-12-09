from collections.abc import Generator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.models import Base, HistoricalEvent


settings = get_settings()
engine = create_engine(
    settings.sqlalchemy_database_url,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10,
    pool_recycle=1800,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def init_db() -> None:
    """Enable pgvector and create missing tables on application startup."""
    with engine.begin() as connection:
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(bind=engine)


def search_by_embedding(
    session: Session, embedding: list[float], limit: int
) -> list[tuple[HistoricalEvent, float]]:
    distance = HistoricalEvent.embedding.cosine_distance(embedding)
    rows = (
        session.query(HistoricalEvent, (1.0 - distance).label("similarity"))
        .order_by(distance)
        .limit(limit)
        .all()
    )
    return [(event, max(-1.0, min(1.0, float(similarity)))) for event, similarity in rows]
