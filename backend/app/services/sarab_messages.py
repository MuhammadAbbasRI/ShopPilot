"""Use Sarab's bot/messages.py (the ONE place for every message's words), so the backend never has its own
wording. If the bot folder cannot be imported (e.g. a test with only backend/), a copy of the same words is used.
"""
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]          # backend/app/services -> repo root

# Copies, used only when bot/messages.py is not importable. Keep them the same as Sarab's file.
_REMINDER_FALLBACK = ("Assalam o Alaikum {name}, {shop} ki taraf se yaad dehani: aap ke khate mein Rs {balance} baqi hain "
                      "(pehla baqi bill #{bill_no}, {date}). Payment ho jaye to bata dein. Shukriya!")


def _bot_messages():
    try:
        from bot import messages
        return messages
    except ImportError:
        if str(_REPO_ROOT) not in sys.path and (_REPO_ROOT / "bot" / "messages.py").exists():
            sys.path.append(str(_REPO_ROOT))               # running from inside backend/ (python -m app.jobs)
            try:
                from bot import messages
                return messages
            except ImportError:
                return None
        return None


def rs(amount) -> str:
    """Rupees for messages, exactly like Sarab's rs(): 22560 -> '22,560', 14644.07 -> '14,644.07'."""
    m = _bot_messages()
    if m is not None and hasattr(m, "rs"):
        return m.rs(float(amount))
    amount = float(amount)
    return f"{amount:,.0f}" if amount.is_integer() else f"{amount:,.2f}"


def reminder_text(**values) -> str:
    m = _bot_messages()
    template = getattr(m, "REMINDER_LINK_TEXT", None) if m is not None else None
    return (template or _REMINDER_FALLBACK).format(**values)


def weekly_summary_params_order() -> list[str]:
    """The order of the {{1}}..{{6}} blanks in Sarab's weekly_summary template."""
    m = _bot_messages()
    tpl = getattr(m, "TEMPLATES", {}).get("weekly_summary") if m is not None else None
    return list(tpl["params"]) if tpl else ["shop name", "week dates", "bills confirmed", "sales total",
                                            "money received", "unpaid total"]
