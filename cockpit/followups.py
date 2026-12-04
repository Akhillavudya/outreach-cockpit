"""When the next touch is due, and what an outcome means.

Two small tables and nothing else. They live here rather than inside
`outreach.py` because they are the *policy* - how patient to be, what a
"wrong number" costs a lead - and `outreach.py` is the mechanism that applies
it. Policy you want to read in one screen and change without reading a state
machine; mechanism you want to leave alone.

The cadence numbers come from `config.yaml`'s `cockpit.followup_days`, so
changing 3/5 to 4/7 is an edit to a config file, not to this module.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from .config import settings

# Statuses a lead can be in. Kept here because both the queue builder and the
# state machine need to agree on which of them mean "finished with".
FINISHED = ("won", "dnc", "cold")

# Sending to these is refused outright. `cold` is not among them: cold means
# the sequence gave up, not that the business told you to stop, so a manual
# message months later is your call to make.
NEVER_SEND = ("won", "dnc")


# --------------------------------------------------------------------------
# The no-reply cadence
#
#   touch 1 (opener) -> +3 days -> touch 2 (the issue angle) -> +5 days ->
#   touch 3 (last) -> nothing further; the sweep turns it cold.
#
# Three touches is the whole sequence. A fourth message to someone who has
# ignored three is how a number gets reported, and a reported number ends the
# whole operation rather than one conversation.
# --------------------------------------------------------------------------

def cadence() -> list[int]:
    """Days between touches. Two gaps means three touches."""
    raw = settings().get("followup_days") or [3, 5]
    return [int(d) for d in raw if int(d) > 0]


def max_touches() -> int:
    return len(cadence()) + 1


def next_followup(touch: int, on: dt.date | None = None) -> str | None:
    """The date touch `touch + 1` falls due, or None if `touch` was the last.

    None is the signal the cold sweep looks for: an outreach row that is
    `sent` with nothing scheduled has run out of sequence.
    """
    gaps = cadence()
    if touch < 1 or touch > len(gaps):
        return None
    return ((on or dt.date.today()) + dt.timedelta(days=gaps[touch - 1])).isoformat()


def cold_after_days() -> int:
    """How long after the last touch a silent lead is written off."""
    gaps = cadence()
    return gaps[-1] if gaps else 5


# --------------------------------------------------------------------------
# Outcomes
#
# What you press after reading a reply - or after WhatsApp tells you the
# number is blocked. Each one lands the lead somewhere final or reschedules
# it, and two of them write to a CSV that outlives this database.
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Outcome:
    key: str
    label: str          # what the button says
    status: str         # the outreach status this leads to
    days: int | None    # None = nothing further scheduled
    csv: str | None     # 'donotcall' | 'clients'
    block: bool = False
    note: str = ""      # written into the CSV's note column


OUTCOMES: dict[str, Outcome] = {
    # Interested, but not yet a client. The sequence stops; you follow up
    # because there is a conversation, not because a timer went off.
    "positive": Outcome("positive", "interested", "replied", 4, None,
                        note="replied positive"),
    # Signed. Goes in clients.csv so no future scrape ever pitches them again.
    "won": Outcome("won", "won", "won", None, "clients",
                   note="became a client"),
    "not_now": Outcome("not_now", "later", "replied", 90, None,
                       note="asked to be contacted later"),
    # The three that end it. All three write do-not-call, because in a
    # one-person agency your name is the brand and a second unwanted message
    # is not something you get to take back.
    "negative": Outcome("negative", "not interested", "dnc", None, "donotcall",
                        note="said no to outreach"),
    "wrong_number": Outcome("wrong_number", "wrong number", "dnc", None,
                            "donotcall", note="wrong number"),
    "blocked": Outcome("blocked", "blocked me", "dnc", None, "donotcall",
                       block=True, note="blocked the number"),
}

# The order the Send card offers them: the two you press most often first.
OUTCOME_ORDER = ("positive", "not_now", "negative", "wrong_number", "won",
                 "blocked")

# The labels that mean the conversation went your way. `not_now` is not one of
# them - "next month" is a deferral, and a dashboard that counts it as a win is
# a dashboard that tells you the week went well when it didn't.
POSITIVE = ("positive", "won")

# What the health rate counts against you. Read by `queue.health` through the
# same names the outcomes above are keyed on.
BAD = ("negative", "wrong_number")


def outcome(key: str) -> Outcome | None:
    return OUTCOMES.get((key or "").strip().lower())


def catalogue() -> list[dict]:
    """The outcome buttons, for the UI. One source, so a label can't drift
    from the transition it triggers."""
    return [
        {"key": o.key, "label": o.label, "status": o.status,
         "days": o.days, "csv": o.csv, "final": o.status in FINISHED}
        for o in (OUTCOMES[k] for k in OUTCOME_ORDER)
    ]
