from __future__ import annotations

import asyncio
import logging

from apscheduler.schedulers.blocking import BlockingScheduler

from .. import config
from ..database import SessionLocal, init_db
from ..dispatcher.deal_connector import send_telegram_alert
from ..engine.cross_domain_matcher import build_opportunities
from ..engine.friction_auditor import audit_opportunities
from ..ingestion.public_harvesters import harvest_public_signals
from ..models import MarketSignal
from ..seed import seed_demo_signals

logger = logging.getLogger("pidhauli.arbitrage.scheduler")


def harvest_and_dispatch() -> dict:
    fetched = asyncio.run(harvest_public_signals())
    added = 0
    with SessionLocal.begin() as session:
        for item in fetched:
            existing = session.query(MarketSignal).filter_by(
                title=item["title"], source_name=item["source_name"], source_url=item.get("source_url")
            ).first()
            if not existing:
                session.add(MarketSignal(**item))
                added += 1
    with SessionLocal() as session:
        opportunities = build_opportunities(session)
        audit = audit_opportunities(opportunities)
        sent = sum(1 for item in opportunities if send_telegram_alert(item))
    summary = {"harvested": len(fetched), "new_signals": added,
               "new_opportunities": len(opportunities), "alerts_sent": sent,
               "audit_mode": audit.get("mode")}
    logger.info("Scheduled market refresh: %s", summary)
    return summary


def main() -> None:
    logging.basicConfig(level=config.LOG_LEVEL)
    init_db()
    seed_demo_signals()
    scheduler = BlockingScheduler(timezone="Asia/Kolkata")
    scheduler.add_job(harvest_and_dispatch, "interval", hours=config.HARVEST_INTERVAL_HOURS,
                      id="public-market-harvest", max_instances=1, coalesce=True)
    logger.info("Market harvest scheduler running every %s hours", config.HARVEST_INTERVAL_HOURS)
    scheduler.start()


if __name__ == "__main__":
    main()
