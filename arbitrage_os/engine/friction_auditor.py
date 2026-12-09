from __future__ import annotations

import json

from .. import config
from ..database import SessionLocal
from ..models import ArbitrageOpportunity
from ..security import reserve_gemini_call
from .self_learner import top_lessons


def audit_opportunities(opportunities: list[ArbitrageOpportunity]) -> dict:
    if not opportunities:
        return {"mode": "local", "summary": "No positive spread candidate was produced.", "checks": [], "model": None}
    with SessionLocal() as session:
        lessons = top_lessons(session, 5)
    candidates = [{"id": o.id, "commodity": o.commodity, "origin": o.origin,
                   "destination": o.destination, "net_margin_pct": o.net_margin_pct,
                   "verification_status": o.verification_status, "calculation": o.calculation}
                  for o in opportunities[:10]]
    if not config.GEMINI_API_KEY:
        return {
            "mode": "local_rules", "model": None,
            "summary": "AI auditor is not configured; deterministic cost arithmetic is shown with manual-verification warnings.",
            "checks": ["Verify source prices and stock", "Obtain written freight and toll quote",
                       "Confirm GST, mandi cess, grading, shrinkage and payment terms",
                       "No sample/demo scenario is a verified opportunity"],
            "lessons_used": len(lessons),
        }
    allowed, retry_after = reserve_gemini_call()
    if not allowed:
        return {"mode": "local_rules", "model": None,
                "summary": "Daily Gemini quota reached; local cost checks are shown instead.",
                "checks": ["Verify source prices, stock, carrier quote, taxes and payment terms."],
                "retry_after_seconds": retry_after, "lessons_used": len(lessons)}
    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=config.GEMINI_API_KEY)
        prompt = """You are a skeptical cross-market friction and risk auditor. Analyze only the provided calculated candidates and observed lessons. Never invent current quotes, contacts, permits, or live status. Identify omitted costs, route/grade/payment risks, freshness concerns, and whether each candidate is too weak to act on. Treat demo and unverified data as not actionable. Keep the arithmetic in the supplied costs authoritative; do not increase margins. Return JSON with summary (string), checks (array of strings), candidate_warnings (array of {id, warning}). Lessons are historical outcomes, not proof of current conditions.\nCANDIDATES:\n""" + json.dumps(candidates, ensure_ascii=False) + "\nLESSONS:\n" + json.dumps(lessons, ensure_ascii=False)
        response = client.models.generate_content(
            model=config.GEMINI_AUDIT_MODEL, contents=prompt,
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        )
        result = json.loads(response.text or "{}")
        if not isinstance(result, dict):
            raise ValueError("invalid audit JSON")
        result["mode"] = "gemini"
        result["model"] = config.GEMINI_AUDIT_MODEL
        result["lessons_used"] = len(lessons)
        return result
    except Exception:
        return {"mode": "local_rules", "model": None,
                "summary": "The AI auditor could not respond; deterministic calculations remain available for review.",
                "checks": ["Manually validate each price, volume, route, freight quote, tax and counterparty."],
                "lessons_used": len(lessons)}
