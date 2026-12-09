from __future__ import annotations

from sqlalchemy import create_engine, inspect, text
from sqlalchemy import event
from sqlalchemy.orm import sessionmaker

from . import config
from .models import Base, LearnedCalibration


_connect_args = {"check_same_thread": False} if config.DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(config.DATABASE_URL, pool_pre_ping=True, connect_args=_connect_args)
if config.DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _sqlite_connection_pragmas(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def init_db() -> None:
    Base.metadata.create_all(engine)
    if inspect(engine).has_table("learned_calibration"):
        columns = {column["name"] for column in inspect(engine).get_columns("learned_calibration")}
        if "outcomes_count" not in columns:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE learned_calibration ADD COLUMN outcomes_count INTEGER NOT NULL DEFAULT 0"))
        if "mean_absolute_price_error_pct" not in columns:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE learned_calibration ADD COLUMN mean_absolute_price_error_pct FLOAT NOT NULL DEFAULT 0"))
                if "mean_absolute_margin_error_pct" in columns:
                    connection.execute(text("UPDATE learned_calibration SET mean_absolute_price_error_pct = mean_absolute_margin_error_pct"))
    if inspect(engine).has_table("deal_operations_cases"):
        columns = {column["name"] for column in inspect(engine).get_columns("deal_operations_cases")}
        if "terms_reference" not in columns:
            with engine.begin() as connection:
                    connection.execute(text(
                        "ALTER TABLE deal_operations_cases ADD COLUMN terms_reference VARCHAR(200)"
                    ))
    with SessionLocal.begin() as session:
        if session.get(LearnedCalibration, 1) is None:
            session.add(LearnedCalibration(id=1))


def get_calibration(session):
    row = session.get(LearnedCalibration, 1)
    if row is None:
        row = LearnedCalibration(id=1)
        session.add(row)
        session.flush()
    return row
