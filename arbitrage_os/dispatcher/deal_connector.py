from __future__ import annotations

from urllib.parse import quote

import httpx

from .. import config
from ..engine.cross_domain_matcher import opportunity_output


def format_deal_card(opportunity) -> dict:
    item = opportunity_output(opportunity) if not isinstance(opportunity, dict) else opportunity
    sample = item["verification_status"] == "demo"
    heading = "DEMO SCENARIO · VERIFY BEFORE USE" if sample else "CROSS-MARKET OPPORTUNITY · VERIFY BEFORE USE"
    broker_fee = item.get("broker_fee_estimate_inr", 0)
    english = (
        f"{heading}\n{item['commodity'].title()}: {item['origin']} → {item['destination']}\n"
        f"Quantity: {item['quantity_tonnes']:,.1f} t | Estimated net margin: {item['net_margin_pct']:.1f}%\n"
        f"Estimated trade surplus after fee: ₹{item.get('trade_surplus_after_fee_inr', item['net_profit_inr']):,.0f}\n"
        f"Estimated broker fee: ₹{broker_fee:,.0f}\n"
        "Planning estimate only. Confirm live stock, buyer, route, tolls, taxes and freight before committing."
    )
    hindi = (
        f"{heading}\n{item['commodity'].title()}: {item['origin']} से {item['destination']}\n"
        f"मात्रा: {item['quantity_tonnes']:,.1f} टन | अनुमानित शुद्ध मार्जिन: {item['net_margin_pct']:.1f}%\n"
        f"शुल्क के बाद अनुमानित व्यापार अधिशेष: ₹{item.get('trade_surplus_after_fee_inr', item['net_profit_inr']):,.0f}\n"
        f"अनुमानित ब्रोकर शुल्क: ₹{broker_fee:,.0f}\n"
        "यह केवल अनुमान है। सौदा करने से पहले माल, खरीदार, भाड़ा, टोल और कर की पुष्टि करें।"
    )
    return {"english": english, "hindi": hindi,
            "whatsapp_url": "https://wa.me/?text=" + quote(hindi + "\n\n" + english, safe="")}


def telegram_keyboard(opportunity_id: str) -> dict:
    labels = [("✅ Closed", "closed"), ("⚠️ Fake Price", "fake_price"),
              ("🚚 High Freight", "high_freight"), ("❌ Rejected", "rejected")]
    buttons = [{"text": label, "callback_data": f"{outcome}|{opportunity_id}"} for label, outcome in labels]
    return {"inline_keyboard": [[buttons[0], buttons[1]], [buttons[2], buttons[3]]]}


def send_telegram_alert(opportunity) -> bool:
    if not config.TELEGRAM_BOT_TOKEN or not config.TELEGRAM_CHAT_ID:
        return False
    if opportunity.verification_status != "verified" or opportunity.net_margin_pct < config.ALERT_MIN_NET_MARGIN_PCT:
        return False
    card = format_deal_card(opportunity)
    message = card["english"] + "\n\n" + card["hindi"]
    url = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage"
    try:
        response = httpx.post(url, json={"chat_id": config.TELEGRAM_CHAT_ID,
            "text": message[:3900], "reply_markup": telegram_keyboard(opportunity.id)}, timeout=12)
        response.raise_for_status()
        return bool(response.json().get("ok"))
    except (httpx.HTTPError, ValueError):
        return False
