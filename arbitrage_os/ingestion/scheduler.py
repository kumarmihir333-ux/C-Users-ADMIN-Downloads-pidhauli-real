from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from logging.handlers import RotatingFileHandler

from apscheduler.schedulers.blocking import BlockingScheduler

from .. import config
from ..database import SessionLocal, init_db
from ..dispatcher.deal_connector import send_telegram_alert
from ..engine.cross_domain_matcher import build_opportunities
from ..engine.friction_auditor import audit_opportunities
from ..ingestion.public_harvesters import harvest_public_signals
from ..ingestion.storage import store_harvested_signals
from ..seed import seed_demo_signals

logger = logging.getLogger("pidhauli.arbitrage.scheduler")


def harvest_and_dispatch() -> dict:
    fetched = asyncio.run(harvest_public_signals())
    with SessionLocal.begin() as session:
        counts = store_harvested_signals(session, fetched)
    with SessionLocal() as session:
        opportunities = build_opportunities(session)
        audit = audit_opportunities(opportunities)
        sent = sum(1 for item in opportunities if send_telegram_alert(item))
    summary = {"harvested": len(fetched), **counts,
               "new_opportunities": len(opportunities), "alerts_sent": sent,
               "audit_mode": audit.get("mode")}
    logger.info("Scheduled market refresh: %s", summary)
    return summary


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Harvest configured public market sources.")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Harvest once and exit; intended for the local Task Scheduler.",
    )
    arguments = parser.parse_args(argv)
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=config.LOG_LEVEL,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            RotatingFileHandler(
                config.DATA_DIR / "harvester.log",
                maxBytes=2_000_000,
                backupCount=3,
                encoding="utf-8",
            ),
        ],
        force=True,
    )
    init_db()
    seed_demo_signals()
    if arguments.once:
        harvest_and_dispatch()
        return
    scheduler = BlockingScheduler(timezone="Asia/Kolkata")
    scheduler.add_job(harvest_and_dispatch, "interval", hours=config.HARVEST_INTERVAL_HOURS,
                      id="public-market-harvest", max_instances=1, coalesce=True)
    logger.info("Market harvest scheduler running every %s hours", config.HARVEST_INTERVAL_HOURS)
    scheduler.start()


if __name__ == "__main__":
    main()
