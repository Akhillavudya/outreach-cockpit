"""Every Gemini call the cockpit makes, in one file.

Two jobs: write the opening message, and read what came back. Both are
isolated here so the rest of the app never imports the SDK and can be run
and tested with no API key at all.

    python -m cockpit.llm --demo

The messages have to sound like the PITCH sheet, not like a language model.
That sheet is the pitch you already worked out - "your website is actually
down right now, I checked before calling" is a line that lands because it's
specific and true. So the openers are fed in as few-shot examples and every
generated message is required to name a fact taken from that one business's
row. A message that would read identically to fifty other businesses is a
message that gets the number reported.

Three things about a message are decided here rather than by the model:
its **language** (one of the three in LANGUAGES), its **shape** - "Hi", what
you noticed about them, the site that is already built and free to look at,
one line asking for a "Yes" - and its **sign-off**, which is appended in code
because a sign-off the model occasionally forgets is a sign-off you eventually
send without.

The numbers in the second block are not the model's to phrase. `_reputation`
builds them out of the row and the prompt demands both digits: "great Google
reviews and ratings" is a line fifty owners got this week, and "4.6 rating and
182 Google reviews" is one only this owner could have been sent.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
import time
from dataclasses import dataclass

from src.excel.layout import DEFAULT_PITCHES, ISSUE_PITCHES

from .config import (CONFIG_YAML, GEMINI_MODEL, PERSONALISING_FIELDS,
                     gemini_api_key, sender, settings)

# The four labels phase 3 acts on. None is a fifth outcome, not a label:
# when the model won't commit, the human decides rather than the pipeline
# guessing and, say, filing a "kitna lagega?" as negative.
REPLY_LABELS = ("positive", "not_now", "negative", "wrong_number")

# Free tier gives 429s in bursts. Four tries with jitter rides out a rate
# limit without turning a stuck key into a five-minute hang.
MAX_ATTEMPTS = 4
BACKOFF_BASE = 1.6

# WhatsApp cold outreach that runs longer than a phone screen gets ignored.
# Bigger than it was, because the message now carries a hello and a sign-off
# as well as the pitch; the body itself is still held to a few short lines.
MAX_CHARS = 700

_client = None


class LLMError(RuntimeError):
    pass


def _get_client():
    global _client
    if _client is None:
        key = gemini_api_key()
        if not key:
            raise LLMError(
                "No Gemini key. Set GEMINI_API_KEY in your environment or in a "
                ".env file at the project root. Get one free at "
                "https://aistudio.google.com/apikey"
            )
        from google import genai  # imported late so no key = no import cost
        _client = genai.Client(api_key=key)
    return _client


def _call(prompt: str, system: str, *, temperature: float = 0.9,
          json_schema: dict | None = None) -> str:
    from google.genai import types

    config: dict = {"system_instruction": system, "temperature": temperature}
    if json_schema:
        config["response_mime_type"] = "application/json"
        config["response_schema"] = json_schema
        config["temperature"] = 0.0  # classification is not a creative task

    client = _get_client()
    last: Exception | None = None
    for attempt in range(MAX_ATTEMPTS):
        try:
            response = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=prompt,
                config=types.GenerateContentConfig(**config),
            )
            text = (response.text or "").strip()
            if text:
                return text
            last = LLMError("Gemini returned an empty response")
        except Exception as exc:  # noqa: BLE001 - retry policy is by status, below
            last = exc
            if not _worth_retrying(exc):
                raise LLMError(f"Gemini call failed: {exc}") from exc
        if attempt < MAX_ATTEMPTS - 1:
            time.sleep(BACKOFF_BASE ** attempt + random.uniform(0, 0.4))
    raise LLMError(f"Gemini call failed after {MAX_ATTEMPTS} attempts: {last}")


def _worth_retrying(exc: Exception) -> bool:
    """429 and 5xx are worth another go. A bad key never will be."""
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if isinstance(code, int):
        return code == 429 or 500 <= code < 600
    text = str(exc).lower()
    if any(s in text for s in ("api key", "permission", "unauthorized", "invalid argument")):
        return False
    return any(s in text for s in ("429", "resource_exhausted", "quota", "rate",
                                   "unavailable", "internal", "deadline", "timeout"))


# --------------------------------------------------------------------------
# Priming from the PITCH sheet
# --------------------------------------------------------------------------

def _pitches() -> dict[str, str]:
    """The repo's openers, with any config.yaml override applied."""
    pitches = dict(DEFAULT_PITCHES)
    try:
        import yaml
        with open(CONFIG_YAML, encoding="utf-8") as fh:
            override = (yaml.safe_load(fh) or {}).get("pitches") or {}
        pitches.update({k: v for k, v in override.items() if v})
    except (OSError, ImportError, AttributeError):
        pass  # the defaults are a complete set on their own
    return pitches


def _facts(lead: dict) -> list[str]:
    """The concrete, checkable things known about this one business.

    This list is the whole defence against a mass-blast tone. If it comes
    back nearly empty the lead is too thin to personalise, and the caller
    should know that before sending.
    """
    facts = []
    if lead.get("area"):
        facts.append(f"located in {lead['area']}")
    reviews = lead.get("review_count") or 0
    if reviews:
        rating = lead.get("rating")
        facts.append(f"{reviews} Google reviews"
                     + (f" at {rating} stars" if rating else ""))
    status = lead.get("web_status") or ""
    facts.append({
        "None": "no website at all on their Google listing",
        "Social Only": "only a social media or directory page, which they don't own",
        "Free Builder": "a site on a free website builder",
        "Dead Site": "a website that does not load right now - checked before messaging",
        "Real Site": "a working website",
    }.get(status, "web presence unknown"))
    # The gap the whole pitch turns on, stated outright rather than left for
    # the model to notice: a business with a real reputation on Google and
    # nothing of its own online is losing the people who go looking for it.
    if reviews >= 10 and status in ("None", "Social Only", "Free Builder", "Dead Site"):
        facts.append(
            f"their reputation is real - {reviews} people took the trouble to "
            f"review them - but someone who searches for them online finds "
            f"nowhere of theirs to land on")
    for issue in lead.get("issues") or []:
        facts.append(f"website problem found: {issue}")
    return facts


def _reputation(lead: dict) -> str:
    """Their standing on Google, in digits, or "" if the row hasn't got it.

    This is the phrase the second block turns on, so it is built here and
    required by the prompt rather than left to the model to summarise: the
    moment it is allowed to write "great reviews", the message becomes one
    anybody could have received.
    """
    parts = []
    rating = lead.get("rating")
    if rating:
        parts.append(f"{rating} rating")
    reviews = lead.get("review_count") or 0
    if reviews:
        parts.append(f"{reviews} Google reviews")
    return " and ".join(parts)


# The other half of that block: what they haven't got. One short clause per
# web status, because the sentence is "you have <this reputation> but <this
# gap>", and the gap has to be as concrete as the numbers are.
GAPS = {
    "None": ("no website of their own to show their work on and be trusted "
             "from"),
    "Social Only": ("only a social or directory page, which isn't theirs and "
                    "which someone searching on Google won't land on"),
    "Free Builder": ("only a free-builder site, which loads slowly and doesn't "
                     "look like a business people pay"),
    "Dead Site": ("a website that isn't loading right now - checked before "
                  "messaging"),
    "Real Site": ("a website that works but isn't secure or isn't usable on a "
                  "phone"),
}


def _gap(lead: dict) -> str:
    return GAPS.get(lead.get("web_status") or "", GAPS["None"])


# --------------------------------------------------------------------------
# Language
#
# Three, and the choice is the operator's per message, not the model's. The
# rules below are hard because the failure is silent: a model asked for
# "Hinglish" will drift into formal English by the fourth message of a batch,
# and a model asked for Hindi will hand back Latin transliteration.
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Language:
    key: str
    label: str      # what the dropdown says
    rule: str       # the paragraph the system prompt carries


LANGUAGES: dict[str, Language] = {
    "english": Language(
        "english", "English",
        "Language: plain English, and only English. Short everyday words, the "
        "way one Indian professional writes to another on WhatsApp - warm and "
        "direct, no corporate vocabulary, no sales-page phrasing. Not one "
        "Hindi word, not one Devanagari character."),
    "hinglish": Language(
        "hinglish", "English + Hindi mix",
        "Language: Hinglish - a natural spoken English-Hindi mix in Latin "
        "script, the way a young Indian professional actually types on "
        "WhatsApp (\"aapke\", \"customers nikal rahe hain\", \"ek baar dekh "
        "lijiye\"). Latin letters only, never Devanagari, and never a stretch "
        "of pure formal English."),
    "hindi": Language(
        "hindi", "Hindi",
        "Language: Hindi, written in Devanagari. Everyday spoken Hindi the way "
        "a person types on WhatsApp, not textbook or newsreader Hindi. The "
        "English words Hindi speakers use unchanged - Google, website, online, "
        "WhatsApp, reviews - stay in Latin script; everything else is "
        "Devanagari. No full English sentences."),
}

DEFAULT_LANGUAGE = "hinglish"


def default_language() -> str:
    """The language new drafts get when nobody said otherwise."""
    want = str(settings().get("message_language") or "").strip().lower()
    return want if want in LANGUAGES else DEFAULT_LANGUAGE


def language(key: str | None) -> Language:
    """One of the three. An unknown key falls back rather than raising: the
    worst case is a message in the wrong language, which you can see before
    you send it, and refusing to draft at all is worse."""
    return LANGUAGES.get((key or "").strip().lower()) or LANGUAGES[default_language()]


def catalogue() -> list[dict]:
    """The three, for the dropdown. One source, so a label in the UI can't
    drift from the rule that actually governs the prompt."""
    return [{"key": lang.key, "label": lang.label} for lang in LANGUAGES.values()]


# --------------------------------------------------------------------------
# The shape of a message
#
# "Hi", what you noticed, what you have already built, one word back,
# sign-off. Fixed here rather than left to the model because the order is the
# pitch: a stranger reads the second line only if the first gave them a
# reason to, the reason is their own rating and review count, and the ask is
# small enough - one word - that answering costs them nothing.
# --------------------------------------------------------------------------

def _system(lang: Language, who: dict) -> str:
    return f"""\
You write WhatsApp messages for {who['name']}, who runs a small web design \
studio, {who['brand']} ({who['site']}), in Northeast India. The recipient is \
the owner of a small local business who has never heard of you.

{lang.rule}

Shape. Four short blocks in this order, a blank line between each, and \
nothing else:
1. Just "Hi," on its own line. Not your name, not "hope you are doing well".
2. One or two sentences: you looked at their business and saw their rating \
and their Google reviews - the exact numbers are given below and both go in \
as digits - and then the gap, the one thing they haven't got online.
3. One sentence: you have already built a website for their business, and \
they can see it completely free - there is no charge to look at it.
4. One short line: if they are interested, reply "Yes" and you will send it \
over. The word they have to reply stays "Yes", in Latin letters, even in a \
Hindi or Hinglish message - that is what they will actually type back.

Rules, all of them hard:
- Their rating and their review count go into block 2 as digits, unless the \
brief for this particular message says otherwise. Never "great reviews", \
never "a lot of reviews" - those numbers are the whole reason this message \
cannot be sent to any other business unchanged.
- The website already exists. Say so plainly. Do not offer to build one, do \
not ask them for anything before showing it, and do not put a condition on \
seeing it.
- 40 to 80 words. Plain text: no markdown, no bullet points, no quotes around \
the message, at most one emoji and only if it genuinely fits.
- Never a price, never a promise about rankings or traffic, never a deadline, \
never urgency you invented.
- Do not invent anything. No claiming you visited, called, were referred, or \
know a customer of theirs, unless the facts below say so.
- Do not write a sign-off, a signature, a name at the end, or any link. That \
is added afterwards and a second one reads as a form letter.

Return only the message text."""

# --------------------------------------------------------------------------
# The three touches
#
# Same business, same facts, three different jobs. Touch 2 exists because the
# first message was ignored, so repeating it is the one thing guaranteed not
# to work; it leads with the concrete website problem instead. Touch 3 is
# written to be easy to ignore permanently - a message that says "last one"
# and means it is the difference between being forgotten and being reported.
# --------------------------------------------------------------------------

TOUCH_BRIEF: dict[int, str] = {
    1: ("This is the first message this business has ever had from you. Write "
        "the four blocks exactly as they stand above."),
    2: ("You messaged this business once already and got no reply, and the "
        "site you built for them is still sitting there unseen. Keep the four "
        "blocks, but block 1 becomes about four words acknowledging you wrote "
        "before rather than a bare hello, and block 2 leads with the specific "
        "website problem below and then their numbers. Do NOT repeat the "
        "earlier message or its opening line."),
    3: ("This is the last message you will send, so it is three blocks and "
        "not four: the short hello, one line saying the site you built is "
        "still there to look at, and one line saying plainly that you won't "
        "message again. Their rating and review count are not needed here - "
        "they have already read them twice. No new pitch, and nothing that "
        "demands an answer: drop the \"reply Yes\" line rather than soften "
        "it."),
}


def generate_message(lead: dict, *, touch: int = 1,
                     previous: list[str] | None = None,
                     lang: str | None = None,
                     temperature: float = 0.9) -> str:
    """One personalised message for one lead, at one touch, in one language.

    `previous` is what has already been sent to this business, verbatim. It
    goes into the prompt as a do-not-repeat list, because the failure mode of
    a follow-up is that it reads like the first message with "just following
    up" bolted on the front.

    `lang` is one of LANGUAGES; anything else falls back to the configured
    default. The sign-off is appended here, not asked for in the prompt.
    """
    touch = max(1, min(int(touch), max(TOUCH_BRIEF)))
    chosen = language(lang)
    who = sender()
    pitches = _pitches()
    status = lead.get("web_status") or "None"
    angle = pitches.get(status, pitches.get("None", ""))
    issues = lead.get("issues") or []
    issue_angle = next((ISSUE_PITCHES[i] for i in issues if i in ISSUE_PITCHES), "")

    known = {k: lead.get(k) for k in PERSONALISING_FIELDS if lead.get(k) not in (None, "")}

    already = "\n".join(f'- "{p.strip()}"' for p in (previous or []) if p and p.strip())

    reputation = _reputation(lead)
    # A row with neither a rating nor a review count still gets a message, it
    # just can't get this one. The prompt is told to drop the claim outright
    # rather than left to fill the hole with an adjective.
    standing = (
        f'Their standing on Google. Block 2 states these exact numbers, in '
        f'digits, and invents nothing around them:\n"{reputation}"'
        if reputation else
        "This row has no rating and no review count. Block 2 cannot claim "
        "either one - say only that you came across them on Google, and let "
        "the gap carry the sentence."
    )

    prompt = f"""Business:
{json.dumps(known, indent=2, ensure_ascii=False)}

Facts you may use (only these):
{chr(10).join('- ' + f for f in _facts(lead))}

{standing}

The gap for block 2, in one short clause and in your own words:
"{_gap(lead)}"

Background on that gap, written by the agency owner. Match its logic - do \
NOT copy its wording, and do not translate it literally:
"{angle}"
{f'''
A specific problem worth leading with:
"{issue_angle}"
''' if issue_angle else ''}{f'''
Already sent to this business. Say something different:
{already}
''' if already else ''}
This is message {touch} of at most {max(TOUCH_BRIEF)}. {TOUCH_BRIEF[touch]}

Write the WhatsApp message."""

    raw = _call(prompt, _system(chosen, who), temperature=temperature)
    body = _strip_signoff(_clean(raw), who)
    block = who["signoff"]          # name / studio / domain, on three lines
    return f"{_trim(body, MAX_CHARS - len(block) - 2)}\n\n{block}"


# Typographer's punctuation is the loudest tell that a machine wrote a WhatsApp
# message. Nobody reaches for an em dash or a curly apostrophe on a phone
# keyboard, and no amount of asking the model nicely stops it, so it is
# rewritten here into what a person would actually have typed.
TYPESET = {
    "—": " - ", "–": "-",        # em dash, en dash
    "“": '"', "”": '"',          # curly double quotes
    "‘": "'", "’": "'",          # curly single quotes
    "…": "...",                       # ellipsis
    " ": " ",                         # non-breaking space
}


def _clean(text: str) -> str:
    """Strip the wrappers models add no matter how firmly you ask them not to."""
    text = text.strip()
    text = re.sub(r"^```[a-z]*\n?|```$", "", text, flags=re.I | re.M).strip()
    if len(text) > 1 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    for typeset, typed in TYPESET.items():
        text = text.replace(typeset, typed)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# A sign-off the model wrote itself: a bare "Thanks", a name, a URL, anything
# naming the studio. The prompt asks for none of these and mostly gets its
# way, but "mostly" means every twentieth message goes out signed twice.
_MODEL_SIGNOFF = re.compile(
    r"^\s*[-~*]*\s*(team|thanks|thank you|regards|best|cheers|shukriya|"
    r"dhanyavaad|धन्यवाद|टीम)\b[\s,.!:-]*$", re.I)


def _strip_signoff(text: str, who: dict) -> str:
    """Whatever the model signed off with, removed. Ours goes on afterwards
    and is the only one, so a link is never half-typed or half-branded."""
    site = who["site"].lower()
    name = who["name"].lower()
    brand = who["brand"].lower()
    lines = [line.rstrip() for line in text.split("\n")]
    while lines:
        last = lines[-1].strip()
        stripped = last.strip(" -~*")
        if (not last
                or site in last.lower()
                or _MODEL_SIGNOFF.match(last)
                or re.match(r"^\s*[-~*]*\s*https?://", last, re.I)
                or stripped.lower() in (name, brand)):
            lines.pop()
            continue
        break
    return "\n".join(lines).rstrip()


def _trim(text: str, limit: int) -> str:
    """Cut to `limit`, at a sentence if there is one within reach.

    Never at an arbitrary character: half a sentence about someone's business
    reads worse than a shorter message, and the sign-off still has to follow.
    `।` is in the list because a Hindi draft ends its sentences with it.
    """
    if len(text) <= limit:
        return text
    cut = text[:limit]
    stop = max(cut.rfind("."), cut.rfind("?"), cut.rfind("!"), cut.rfind("।"))
    if stop > limit // 2:
        return cut[:stop + 1].rstrip()
    return cut.rsplit(" ", 1)[0].rstrip(",;- ") + "..."


# --------------------------------------------------------------------------
# Seeding a new city's localities
#
# A city-wide search alone stops feeding results at a couple of dozen per
# category - the whole reason the locality editor exists. A city added from
# the browser starts with none, so this gives it a first list the same way a
# person filling it in by hand would, and the editor is there afterwards to
# fix whatever Gemini got wrong. Best-effort only: the caller treats a
# failure here as an empty list, never as a reason the city wasn't added.
# --------------------------------------------------------------------------

SYSTEM_LOCALITIES = """\
You list real, well-known neighbourhoods and localities inside an Indian \
city, for someone about to run one Google Maps search per locality.

Only name places that actually exist and that a local would recognise by \
that name - commercial areas, market names, and residential neighbourhoods \
people actually use to say where a shop is. Do not invent a name, and do not \
pad the list to hit a target size. Do not include the city's own name, its \
district, or its state as an entry. Return between 6 and 20 names - fewer if \
the city genuinely doesn't have that many distinct, well-known localities."""

LOCALITY_SCHEMA = {
    "type": "object",
    "properties": {
        "localities": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["localities"],
}


def suggest_localities(city: str, state: str) -> list[str]:
    """A starting locality list for a city just added, from Gemini. Raises
    LLMError on any failure - no key, a bad response, a quota - which the
    caller is expected to treat as "nothing to suggest", not as a reason to
    fail the request that added the city."""
    raw = _call(f"Localities inside {city}, {state}, India.",
               SYSTEM_LOCALITIES, temperature=0.3, json_schema=LOCALITY_SCHEMA)
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise LLMError(f"could not parse Gemini's locality list: {raw[:120]}") from exc

    names = parsed.get("localities")
    if not isinstance(names, list):
        return []
    seen: list[str] = []
    seen_fold: set[str] = set()
    for name in names:
        text = " ".join(str(name).split())
        if text and text.casefold() not in seen_fold:
            seen.append(text)
            seen_fold.add(text.casefold())
    return seen[:20]


# --------------------------------------------------------------------------
# Reading replies
# --------------------------------------------------------------------------

SYSTEM_CLASSIFY = """\
You label replies to a cold WhatsApp message sent by a web design agency to \
small business owners in India. Replies are Hinglish, often one or two words, \
often blunt.

Labels:
- positive: any interest at all. Asking price, asking what you do, "batao", \
"send details", "call me", "kitna lagega".
- not_now: interested in principle but deferring. "baad me", "abhi busy", \
"next month", "will see".
- negative: refusal, annoyance, or a demand to stop. "not interested", "no", \
"stop", "don't message", abuse.
- wrong_number: this is not that business. Wrong person, number changed, \
"galat number", shop closed down.

If the reply is genuinely ambiguous, or is only a greeting like "hi", return \
null rather than guessing."""

CLASSIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "label": {"type": "string", "nullable": True,
                  "enum": list(REPLY_LABELS)},
        "reason": {"type": "string"},
    },
    "required": ["label", "reason"],
}


def classify_reply(text: str) -> tuple[str | None, str]:
    """(label, why). label is None when the model won't commit - you decide."""
    body = (text or "").strip()
    if not body:
        return None, "empty reply"

    raw = _call(f"Reply to classify:\n\n{body}", SYSTEM_CLASSIFY,
                json_schema=CLASSIFY_SCHEMA)
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return None, f"could not parse the model's answer: {raw[:120]}"

    label = parsed.get("label")
    reason = (parsed.get("reason") or "").strip()
    if label not in REPLY_LABELS:
        return None, reason or "model would not commit to a label"
    return label, reason


# --------------------------------------------------------------------------
# Demo - the phase 1 acceptance test for this module
# --------------------------------------------------------------------------

SAMPLE_REPLIES = [
    "kitna lagega?",
    "abhi nahi, next month baat karte hain",
    "not interested, please don't message again",
    "galat number hai bhai",
    "hi",
]


def _demo() -> int:
    from .config import DB_PATH
    from .db import connect, messageable

    parser = argparse.ArgumentParser(description="Try Gemini against real leads.")
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--n", type=int, default=3, help="how many messages")
    parser.add_argument("--city")
    parser.add_argument("--language", choices=sorted(LANGUAGES),
                        default=default_language(),
                        help="english | hinglish | hindi")
    args = parser.parse_args()

    print(f"\nmodel: {GEMINI_MODEL}   language: {args.language}")
    if not gemini_api_key():
        print("\nNo API key. Set GEMINI_API_KEY (or GOOGLE_API_KEY), or put it in "
              ".env at the project root:\n\n    GEMINI_API_KEY=...\n\n"
              "Free key: https://aistudio.google.com/apikey\n")
        return 1

    db = connect(DB_PATH)
    try:
        leads = messageable(db, city=args.city)
    finally:
        db.close()
    if not leads:
        print("No messageable leads in the database.")
        return 1

    # Spread the sample across web statuses - a generator that only ever
    # sees "None" leads proves very little about the other four angles.
    by_status: dict[str, dict] = {}
    for lead in leads:
        by_status.setdefault(lead.get("web_status") or "?", lead)
    picks = list(by_status.values())[:args.n] or leads[:args.n]

    print(f"\n{'=' * 70}\nMESSAGES\n{'=' * 70}")
    for lead in picks:
        print(f"\n{lead['business_name']}  ({lead.get('area')}, {lead.get('city')})")
        print(f"  {lead.get('web_status')} | {lead.get('rating')}* "
              f"{lead.get('review_count')} reviews | {lead.get('web_issues') or 'no issues logged'}")
        try:
            drafted = generate_message(lead, lang=args.language)
            print("\n" + "\n".join(f"  {line}" for line in drafted.split("\n")) + "\n")
        except LLMError as exc:
            print(f"\n  FAILED: {exc}\n")
            return 1

    print(f"{'=' * 70}\nREPLY CLASSIFICATION\n{'=' * 70}")
    for reply in SAMPLE_REPLIES:
        try:
            label, reason = classify_reply(reply)
        except LLMError as exc:
            print(f"  FAILED: {exc}")
            return 1
        print(f"  {reply!r:<52} -> {str(label):<13} {reason[:60]}")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(_demo())
