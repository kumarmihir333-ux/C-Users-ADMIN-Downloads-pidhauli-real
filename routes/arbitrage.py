from __future__ import annotations

import asyncio
import hmac
import logging
import os
from datetime import datetime, timezone

from flask import Blueprint, current_app, jsonify, render_template, request
from pydantic import ValidationError

from app import app, limiter
from arbitrage_os import config
from arbitrage_os.database import SessionLocal, init_db
from arbitrage_os.dispatcher.deal_connector import format_deal_card, send_telegram_alert
from arbitrage_os.engine.cross_domain_matcher import (
    QUOTE_SIGNAL_TYPES, build_opportunities, cached_opportunities, opportunity_output,
    signal_is_fresh, signal_snapshot,
)
from arbitrage_os.engine.gap_analysis import analyze_signal_gaps
from arbitrage_os.engine.friction_auditor import audit_opportunities
from arbitrage_os.engine.self_learner import calibration_stats, record_outcome
from arbitrage_os.ingestion.public_harvesters import harvest_public_signals
from arbitrage_os.ingestion.universal_ingestor import (
    ALLOWED_MIME_TYPES, GeminiQuotaError, UnsafeInputError, ingest_anything,
)
from arbitrage_os.models import (
    ArbitrageOpportunity, DealOperationLog, DealOperationsCase, MarketSignal,
)
from arbitrage_os.schemas import DealOperationsInput, OutcomeInput
from arbitrage_os.seed import network_data, seed_demo_signals
from security_controls import admin_auth_required, gemini_quota_response, require_admin

logger = logging.getLogger(__name__)
arbitrage = Blueprint("arbitrage", __name__)


def _store_signal(session, payload, *, raw_excerpt: str | None = None, is_demo: bool = False, commit: bool = True) -> MarketSignal:
    signal = MarketSignal(
        title=payload.title, signal_type=payload.signal_type, domain=payload.domain,
        commodity=payload.commodity, location=payload.location, region=payload.region,
        price_inr_per_tonne=payload.price_inr_per_tonne,
        quantity_tonnes=payload.quantity_tonnes, source_name=payload.source_name,
        source_url=payload.source_url, source_trust_score=0.5, verified=False,
        is_demo=is_demo, observed_at=payload.observed_at or datetime.now(timezone.utc),
        raw_excerpt=raw_excerpt or str((payload.extra_data or {}).get("original_excerpt", ""))[:5000],
        extra_data=payload.extra_data or {},
    )
    session.add(signal)
    if commit:
        session.commit()
        session.refresh(signal)
    else:
        session.flush()
    return signal


def _operations_case_output(operations_case: DealOperationsCase | None) -> dict | None:
    if operations_case is None:
        return None
    fields = (
        "id", "opportunity_id", "stage", "assigned_operator", "verified_stock_tonnes",
        "moisture_pct", "quality_grade", "agreed_buy_price_inr_per_tonne",
        "agreed_sale_price_inr_per_tonne", "confirmed_freight_inr_per_tonne",
        "broker_fee_fraction", "broker_fee_payer", "terms_reference",
        "payment_status", "payment_received_inr",
    )
    result = {field: getattr(operations_case, field) for field in fields}
    result["updated_at"] = operations_case.updated_at.isoformat() if operations_case.updated_at else None
    return result


def _operation_log_output(log: DealOperationLog) -> dict:
    return {
        "id": log.id, "event_type": log.event_type, "party": log.party,
        "operator_name": log.operator_name, "result": log.result, "note": log.note,
        "snapshot": log.snapshot,
        "created_at": log.created_at.isoformat() if log.created_at else None,
    }


def _is_operable_opportunity(session, opportunity: ArbitrageOpportunity) -> bool:
    if opportunity.status != "open" or opportunity.verification_status == "demo":
        return False
    return any(
        row["id"] == opportunity.id
        for row in cached_opportunities(session, 1000)
    )


@arbitrage.get("/dashboard")
def dashboard():
    return render_template(
        "arbitrage/dashboard.html",
        bihar_districts=network_data().get("districts", []),
    )


@arbitrage.get("/health")
@limiter.limit("30 per minute")
def health():
    try:
        with SessionLocal() as session:
            signal_count = session.query(MarketSignal).count()
            cached_count = len(cached_opportunities(session, 1000))
            stats = calibration_stats(session)
        return jsonify({"status": "ok", "database": "connected", "signals": signal_count,
                        "cached_opportunities": cached_count,
                        "admin_auth_required": admin_auth_required(),
                        "gemini_configured": bool(config.GEMINI_API_KEY),
                        "telegram_configured": bool(config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID),
                        "calibration": stats})
    except Exception:
        logger.exception("Arbitrage health check failed")
        return jsonify({"status": "degraded", "database": "unavailable"}), 503


@arbitrage.get("/signals")
@limiter.limit("30 per minute")
def signals():
    try:
        with SessionLocal() as session:
            rows = signal_snapshot(session, min(200, max(1, request.args.get("limit", 100, type=int))))
        return jsonify({"signals": rows, "count": len(rows), "cached": True})
    except Exception:
        logger.exception("Could not read cached market signals")
        return jsonify({"error": "Cached market signals are unavailable."}), 503


@arbitrage.get("/gaps")
@limiter.limit("30 per minute")
def cross_source_gaps():
    try:
        with SessionLocal() as session:
            signals = session.query(MarketSignal).order_by(
                MarketSignal.created_at.desc()
            ).limit(500).all()
            gaps = analyze_signal_gaps(signals)
        return jsonify({
            "gaps": gaps,
            "count": len(gaps),
            "cached": True,
            "notice": (
                "Rule-based patterns from fresh cached records only. "
                "A missing counterpart means it was not found in this cache."
            ),
        })
    except Exception:
        logger.exception("Could not analyze cross-source signal gaps")
        return jsonify({"error": "Cross-source gap analysis is unavailable."}), 503


@arbitrage.post("/signals/<signal_id>/verify")
@require_admin
@limiter.limit("5 per minute")
def verify_signal(signal_id: str):
    body = request.get_json(silent=True) or {}
    evidence = body.get("evidence_url")
    if not isinstance(evidence, str) or not evidence.startswith("https://") or len(evidence) > 2000:
        return jsonify({"error": "Provide an HTTPS evidence_url before marking a signal verified."}), 400
    with SessionLocal() as session:
        signal = session.get(MarketSignal, signal_id)
        if signal is None:
            return jsonify({"error": "Signal was not found."}), 404
        if signal.signal_type in QUOTE_SIGNAL_TYPES and not signal_is_fresh(signal):
            return jsonify({"error": "This signal is stale. Ingest a current quote before verifying it."}), 409
        signal.verified = True
        signal.source_trust_score = max(signal.source_trust_score, 0.9)
        signal.source_url = evidence
        metadata = dict(signal.extra_data or {})
        metadata["manually_verified_at"] = datetime.now(timezone.utc).isoformat()
        metadata["verification_note"] = str(body.get("note", ""))[:500]
        signal.extra_data = metadata
        session.commit()
        return jsonify({"id": signal.id, "verified": True, "message": "Evidence URL recorded. Re-run a friction scan to create a new calculation."})


@arbitrage.get("/arbitrage/scan")
@limiter.limit("30 per minute")
def cached_arbitrage_scan():
    # Public reads are served from saved database calculations only.
    try:
        with SessionLocal() as session:
            rows = cached_opportunities(session, min(100, max(1, request.args.get("limit", 30, type=int))))
        return jsonify({"opportunities": rows, "count": len(rows), "cached": True,
                        "notice": "This read uses saved calculations only; POST runs a new analysis."})
    except Exception:
        logger.exception("Could not read cached arbitrage opportunities")
        return jsonify({"error": "Cached opportunities are unavailable."}), 503


@arbitrage.post("/arbitrage/scan")
@require_admin
@limiter.limit("5 per minute")
def run_arbitrage_scan():
    try:
        with SessionLocal() as session:
            new_rows = build_opportunities(session)
            rows = session.query(ArbitrageOpportunity).filter_by(status="open").order_by(ArbitrageOpportunity.created_at.desc()).limit(30).all()
            output_rows = [opportunity_output(item) for item in rows]
        audit = audit_opportunities(rows)
        sent = sum(1 for opportunity in new_rows if send_telegram_alert(opportunity))
        return jsonify({"opportunities": output_rows,
                        "count": len(rows), "new_count": len(new_rows), "audit": audit,
                        "telegram_alerts_sent": sent,
                        "notice": "Demo and unverified inputs are never sent as verified alerts."})
    except Exception:
        logger.exception("Arbitrage calculation failed")
        return jsonify({"error": "The scan could not complete. Check the server logs and configured services."}), 503


@arbitrage.get("/opportunities/<opportunity_id>/operations")
@require_admin
@limiter.limit("30 per minute")
def get_deal_operations(opportunity_id: str):
    try:
        with SessionLocal() as session:
            opportunity = session.get(ArbitrageOpportunity, opportunity_id)
            if opportunity is None:
                return jsonify({"error": "Opportunity was not found."}), 404
            if not _is_operable_opportunity(session, opportunity):
                return jsonify({"error": "Operations are available only for current, non-demo opportunities."}), 409
            operations_case = session.query(DealOperationsCase).filter_by(
                opportunity_id=opportunity_id,
            ).first()
            events = []
            if operations_case is not None:
                events = session.query(DealOperationLog).filter_by(
                    operations_case_id=operations_case.id,
                ).order_by(DealOperationLog.created_at.desc()).limit(50).all()
            return jsonify({
                "opportunity": {
                    "id": opportunity.id, "title": opportunity.title,
                    "commodity": opportunity.commodity, "origin": opportunity.origin,
                    "destination": opportunity.destination,
                    "quantity_tonnes": opportunity.quantity_tonnes,
                    "verification_status": opportunity.verification_status,
                },
                "case": _operations_case_output(operations_case),
                "events": [_operation_log_output(event) for event in events],
            })
    except Exception:
        logger.exception("Could not read deal operations case")
        return jsonify({"error": "Deal operations are unavailable."}), 503


@arbitrage.post("/opportunities/<opportunity_id>/operations")
@require_admin
@limiter.limit("30 per minute")
def record_deal_operation(opportunity_id: str):
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "JSON request body must be an object."}), 400
    try:
        payload = DealOperationsInput.model_validate(body)
    except ValidationError as exc:
        return jsonify({
            "error": "Invalid deal operation.",
            "details": exc.errors(include_input=False, include_context=False),
        }), 422
    try:
        with SessionLocal() as session:
            opportunity = session.get(ArbitrageOpportunity, opportunity_id)
            if opportunity is None:
                return jsonify({"error": "Opportunity was not found."}), 404
            if not _is_operable_opportunity(session, opportunity):
                return jsonify({"error": "Operations are available only for current, non-demo opportunities."}), 409
            operations_case = session.query(DealOperationsCase).filter_by(
                opportunity_id=opportunity_id,
            ).first()
            is_new = operations_case is None
            if operations_case is None:
                operations_case = DealOperationsCase(opportunity_id=opportunity_id)
                session.add(operations_case)
                session.flush()

            update_fields = (
                "stage", "verified_stock_tonnes", "moisture_pct", "quality_grade",
                "agreed_buy_price_inr_per_tonne", "agreed_sale_price_inr_per_tonne",
                "confirmed_freight_inr_per_tonne", "broker_fee_fraction",
                "broker_fee_payer", "terms_reference", "payment_status",
                "payment_received_inr",
            )
            for field in update_fields:
                value = getattr(payload, field)
                if value is not None:
                    setattr(operations_case, field, value)
            operations_case.assigned_operator = payload.operator_name
            session.flush()

            snapshot = _operations_case_output(operations_case)
            session.add(DealOperationLog(
                operations_case_id=operations_case.id,
                event_type=payload.event_type, party=payload.party,
                operator_name=payload.operator_name, result=payload.result,
                note=payload.note, snapshot=snapshot or {},
            ))
            session.commit()
            return jsonify({
                "case": _operations_case_output(operations_case),
                "message": "Deal operation recorded in the audit history.",
            }), 201 if is_new else 200
    except Exception:
        logger.exception("Could not record deal operation")
        return jsonify({"error": "Deal operation could not be saved."}), 503


@arbitrage.post("/ingest/anything")
@require_admin
@limiter.limit("5 per minute")
def ingest_route():
    file = request.files.get("file")
    text_value = request.form.get("text", "")
    url = request.form.get("url")
    filename = file.filename if file else None
    mime = file.mimetype.lower() if file and file.mimetype else None
    data = file.read(config.MAX_UPLOAD_BYTES + 1) if file else None
    if data and len(data) > config.MAX_UPLOAD_BYTES:
        return jsonify({"error": "Uploads are limited to 5 MB."}), 413
    if file and (not mime or mime not in ALLOWED_MIME_TYPES):
        return jsonify({"error": "Allowed file types are PDF, JPEG, PNG, WebP, OGG audio, MPEG audio, and CSV."}), 415
    if request.is_json:
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify({"error": "JSON request body must be an object."}), 400
        text_value, url = body.get("text", ""), body.get("url")
        if not isinstance(text_value, str) or (url is not None and not isinstance(url, str)):
            return jsonify({"error": "text and url must be strings."}), 400
    try:
        extracted = ingest_anything(text=text_value, url=url, filename=filename, mime=mime, data=data)
        signal_data = extracted if isinstance(extracted, list) else [extracted]
        with SessionLocal() as session:
            signals = [_store_signal(session, payload, raw_excerpt=text_value or None, commit=False) for payload in signal_data]
            session.commit()
            response = [{
                "id": signal.id, "title": signal.title, "signal_type": signal.signal_type,
                "domain": signal.domain, "commodity": signal.commodity,
                "location": signal.location, "price_inr_per_tonne": signal.price_inr_per_tonne,
                "quantity_tonnes": signal.quantity_tonnes, "verified": False,
                "needs_review": True, "source_name": signal.source_name,
            } for signal in signals]
        return jsonify({"signals": response, "count": len(response), "message": "Signals stored for review; they are unverified and cannot trigger a deal alert."}), 201
    except GeminiQuotaError as exc:
        return gemini_quota_response(exc.retry_after)
    except UnsafeInputError as exc:
        return jsonify({"error": str(exc)}), 400
    except RuntimeError as exc:
        return jsonify({"error": str(exc), "code": "ai_configuration_required"}), 503
    except (ValidationError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 422
    except Exception:
        logger.exception("Universal signal ingestion failed")
        return jsonify({"error": "Could not safely ingest this content."}), 502


@arbitrage.post("/harvest/all")
@require_admin
@limiter.limit("5 per minute")
def harvest_all():
    try:
        fetched = asyncio.run(harvest_public_signals())
        added = 0
        with SessionLocal.begin() as session:
            for item in fetched:
                duplicate = session.query(MarketSignal).filter_by(
                    title=item["title"], source_name=item["source_name"], source_url=item.get("source_url")
                ).first()
                if duplicate:
                    continue
                session.add(MarketSignal(**item))
                added += 1
        page_source_count = len(config.configured_public_pages())
        return jsonify({"harvested": len(fetched), "new_signals": added,
                        "public_html_pages_configured": page_source_count,
                        "sources": ["PIB RSS", "configured RSS/JSON feeds", "configured robots-checked HTML tables",
                                    "data.gov.in Agmarknet (when configured)", "Open-Meteo"],
                        "not_configured": ["The Bihar-first rollout still needs authorized Bihar-scoped sources for auctions and industrial overstock; configure permitted RSS/JSON feeds or exact public HTML pages."],
                        "notice": "Harvested page/table rows remain unverified; configure only public, authorized pages that allow this user agent."})
    except Exception:
        logger.exception("Public signal harvest failed")
        return jsonify({"error": "Harvest could not complete."}), 502


@arbitrage.post("/log-outcome")
@require_admin
@limiter.limit("5 per minute")
def log_outcome():
    try:
        payload = OutcomeInput.model_validate(request.get_json(silent=True) or {})
    except ValidationError as exc:
        return jsonify({"error": "Invalid outcome.", "details": exc.errors(include_input=False)}), 400
    if not payload.opportunity_id and not payload.signal_id:
        return jsonify({"error": "Provide opportunity_id or signal_id."}), 400
    with SessionLocal() as session:
        if payload.opportunity_id and session.get(ArbitrageOpportunity, payload.opportunity_id) is None:
            return jsonify({"error": "Opportunity was not found."}), 404
        if payload.signal_id and session.get(MarketSignal, payload.signal_id) is None:
            return jsonify({"error": "Signal was not found."}), 404
        stats = record_outcome(session, payload.model_dump(exclude_none=True))
    return jsonify({"message": "Outcome logged and calibration updated.", "calibration": stats})


@arbitrage.get("/calibration-stats")
@limiter.limit("30 per minute")
def stats():
    with SessionLocal() as session:
        return jsonify(calibration_stats(session))


@arbitrage.post("/webhook/telegram")
@limiter.limit("5 per minute")
def telegram_webhook():
    expected = config.TELEGRAM_WEBHOOK_SECRET
    supplied = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not expected or not hmac.compare_digest(supplied, expected):
        return jsonify({"error": "Telegram webhook is not authenticated."}), 401
    update = request.get_json(silent=True) or {}
    callback = update.get("callback_query") or {}
    if callback:
        data = str(callback.get("data", ""))
        outcome, sep, opportunity_id = data.partition("|")
        allowed_outcomes = {"closed", "fake_price", "high_freight", "rejected"}
        if not sep or outcome not in allowed_outcomes or len(opportunity_id) != 36:
            return jsonify({"ok": True, "ignored": True})
        with SessionLocal() as session:
            opportunity = session.get(ArbitrageOpportunity, opportunity_id)
            if opportunity is None:
                _answer_telegram_callback(callback.get("id"), "Opportunity expired or not found.")
                return jsonify({"ok": True})
            source = None
            if opportunity.signal_ids:
                signal = session.get(MarketSignal, opportunity.signal_ids[0])
                source = signal.source_name if signal else None
            stats_data = record_outcome(session, {"opportunity_id": opportunity_id,
                "outcome": outcome, "source_name": source, "note": "Telegram inline feedback"})
        _answer_telegram_callback(callback.get("id"), "Feedback saved. Calibration updated.")
        return jsonify({"ok": True, "calibration": stats_data})

    message = update.get("message") or {}
    text_value = str(message.get("text") or message.get("caption") or "")
    try:
        media = _telegram_media(message)
        if not text_value and not media:
            return jsonify({"ok": True, "ignored": True})
        extracted = ingest_anything(text=text_value[:8000], **media)
        signal_data = extracted if isinstance(extracted, list) else [extracted]
        with SessionLocal() as session:
            signals = [_store_signal(session, payload, raw_excerpt=text_value[:5000], commit=False) for payload in signal_data]
            session.commit()
        return jsonify({"ok": True, "signal_ids": [signal.id for signal in signals], "verified": False})
    except GeminiQuotaError as exc:
        return gemini_quota_response(exc.retry_after)
    except UnsafeInputError as exc:
        return jsonify({"error": str(exc)}), 400
    except RuntimeError as exc:
        return jsonify({"error": str(exc), "code": "ai_configuration_required"}), 503
    except Exception:
        logger.exception("Telegram text ingestion failed")
        return jsonify({"error": "Could not ingest forwarded Telegram text."}), 502


def _telegram_media(message: dict) -> dict:
    if not config.TELEGRAM_BOT_TOKEN:
        return {}
    descriptor = message.get("document") or message.get("voice") or message.get("audio")
    if descriptor is None and message.get("photo"):
        descriptor = message["photo"][-1]
    if not descriptor:
        return {}
    file_id = descriptor.get("file_id")
    mime = descriptor.get("mime_type") or ("audio/ogg" if message.get("voice") else "image/jpeg" if message.get("photo") else None)
    if mime not in ALLOWED_MIME_TYPES or not file_id:
        raise UnsafeInputError("Telegram media type is not supported; use PDF, JPEG, PNG, WebP, OGG, MPEG, or CSV.")
    import httpx
    api_root = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}"
    with httpx.Client(timeout=12, follow_redirects=False, trust_env=False) as client:
        info = client.get(f"{api_root}/getFile", params={"file_id": file_id})
        info.raise_for_status()
        file_path = info.json().get("result", {}).get("file_path")
        if not file_path:
            raise UnsafeInputError("Telegram file could not be located.")
        with client.stream("GET", f"https://api.telegram.org/file/bot{config.TELEGRAM_BOT_TOKEN}/{file_path}") as response:
            response.raise_for_status()
            length = response.headers.get("content-length")
            if length and int(length) > config.MAX_UPLOAD_BYTES:
                raise UnsafeInputError("Telegram upload exceeds the 5 MB limit.")
            chunks, total = [], 0
            for chunk in response.iter_bytes():
                total += len(chunk)
                if total > config.MAX_UPLOAD_BYTES:
                    raise UnsafeInputError("Telegram upload exceeds the 5 MB limit.")
                chunks.append(chunk)
            return {"filename": file_path.rsplit("/", 1)[-1], "mime": mime, "data": b"".join(chunks)}


def _answer_telegram_callback(callback_id: str | None, text: str) -> None:
    if not callback_id or not config.TELEGRAM_BOT_TOKEN:
        return
    import httpx
    try:
        httpx.post(f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/answerCallbackQuery",
                   json={"callback_query_id": callback_id, "text": text[:180]}, timeout=5)
    except httpx.HTTPError:
        logger.warning("Could not acknowledge Telegram callback")


def register(app_instance):
    init_db()
    seed_demo_signals()
    with SessionLocal() as session:
        if not cached_opportunities(session, 1):
            # Seed a displayable sample scenario without any live network call.
            build_opportunities(session, use_osrm=False)
    app_instance.register_blueprint(arbitrage)


register(app)
