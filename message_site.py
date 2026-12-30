"""What the official Message site knows about a member: the pages it has, and the subscription.

The addresses are the ones that the site uses itself.  It takes them only while
somebody is signed in, and shows its first page otherwise; a member it does not
know leads to the list of all members.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from nogizaka_downloader import UTC

ORGANIZATION = "/organization/1"

# While the site is asked for a payment once more, everything can still be read.
READABLE = frozenset({"active", "in_grace_period"})
# A member who can be read for free is only taken when that is asked for.
PAID_FOR = frozenset({"paid", "trial", "outright_purchase"})
SOON_DAYS = 7


def site_path(page: str, group_id: int = 0) -> str:
    """The address of a page on the site, without its beginning."""
    chat = f"{ORGANIZATION}/talk/timeline/{group_id}"
    if page in {"chat", "letter"} and group_id <= 0:
        raise ValueError("没有说是哪位成员")
    try:
        return {
            "": "/",
            "chat": chat,
            "letter": f"{chat}/letter/template",
            "subscriptions": f"{ORGANIZATION}/settings/subscription-management",
        }[page]
    except KeyError:
        raise ValueError("官网没有这个页面") from None


def _subscription(group: dict[str, Any]) -> dict[str, Any]:
    found = group.get("subscription")
    return found if isinstance(found, dict) else {}


def _end(subscription: dict[str, Any]) -> datetime | None:
    try:
        end = datetime.fromisoformat(str(subscription.get("end_at") or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return end if end.tzinfo else end.replace(tzinfo=timezone.utc)


def receives(group: dict[str, Any], *, also_free: bool = False, now: datetime | None = None) -> bool:
    """Whether new messages of this member reach the account.

    A subscription that was cancelled goes on until its last day.
    """
    subscription = _subscription(group)
    if not also_free and str(subscription.get("type") or "").strip().lower() not in PAID_FOR:
        return False
    state = subscription.get("state")
    if state == "cancelled":
        end = _end(subscription)
        return end is None or end > (now or datetime.now(tz=UTC))
    return state in READABLE


def follows(group: dict[str, Any]) -> bool:
    """Whether the user has this member, also while a payment is missing."""
    return bool(_subscription(group)) and _subscription(group).get("state") != "expired"


def situation(group: dict[str, Any], today: date, day_of: Any) -> dict[str, Any] | None:
    """What the user should know about the subscription; nothing while it just goes on.

    ``day_of`` turns a moment into the day it is in Japan.
    """
    subscription = _subscription(group)
    if not subscription:
        return None
    state, end = str(subscription.get("state") or ""), _end(subscription)
    until = day_of(end) if end else ""
    left = (date.fromisoformat(until) - today).days if until else None
    if state == "expired" or (state == "cancelled" and left is not None and left < 0):
        kind = "over"
    elif state == "cancelled":
        kind = "ends"
    elif state in {"in_grace_period", "on_hold", "paused"}:
        kind = {"in_grace_period": "unpaid", "on_hold": "held", "paused": "paused"}[state]
    elif state == "active" and subscription.get("type") == "trial" and until:
        kind = "trial"
    else:
        return None
    return {
        "kind": kind, "until": until, "left": left,
        "store": str(subscription.get("store") or ""),
        # What has to be done something about, or is over in a few days.
        "urgent": kind in {"unpaid", "held"} or (kind in {"ends", "trial"} and left is not None and 0 <= left <= SOON_DAYS),
    }
