"""WhatsApp deep links, all three schemes.

Which one pre-fills the message box is a property of the machine, not of
the code - `web` opens web.whatsapp.com in another browser tab and pre-fills
the chat of whichever account (Business included) is already linked there,
`whatsapp://` hands straight to WhatsApp Desktop, and `https://wa.me/` goes
via the browser and bounces to one of the two, sometimes with an empty box.
So `all_schemes` returns each of them and the Send card offers the set,
letting the machine decide rather than guessing here.

Reuses the lead generator's own phone normaliser so a number that dials from
the workbook also links from the cockpit.
"""

from __future__ import annotations

from urllib.parse import quote

from src.util import normalize_phone

from .config import COUNTRY_CODE


def msisdn(phone: str | None) -> str:
    """Full international number, digits only. '' if the number is unusable."""
    n = normalize_phone(phone)
    return f"{COUNTRY_CODE}{n}" if n else ""


def whatsapp_desktop(phone: str | None, message: str) -> str:
    number = msisdn(phone)
    if not number:
        return ""
    return f"whatsapp://send?phone={number}&text={quote(message)}"


def wa_me(phone: str | None, message: str) -> str:
    number = msisdn(phone)
    if not number:
        return ""
    return f"https://wa.me/{number}?text={quote(message)}"


def whatsapp_web(phone: str | None, message: str) -> str:
    """web.whatsapp.com, opened in another tab of the browser you're already in.

    The session that answers is whichever one is linked in that browser - if
    that is WhatsApp Business, this is the Business chat. Nothing here picks
    an account; the browser already did.
    """
    number = msisdn(phone)
    if not number:
        return ""
    return f"https://web.whatsapp.com/send?phone={number}&text={quote(message)}"


def all_schemes(phone: str | None, message: str) -> dict[str, str]:
    return {
        "web": whatsapp_web(phone, message),
        "whatsapp": whatsapp_desktop(phone, message),
        "wa.me": wa_me(phone, message),
    }
