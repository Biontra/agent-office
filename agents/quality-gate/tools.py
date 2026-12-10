"""quality-gate: code checks before anything reaches the user or the outside world."""

import importlib.util
import os
import re
import unicodedata
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import yaml

from office.config import step_labels  # same rule as the runner and the secretary

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# the scale word may carry a suffix ("milyonluk", "binde"); "bina" is a building, not a thousand
NUMBER = re.compile(r"\d+(?:[.,]\d+)?(?:\s+(milyon|milyar|bin(?!a))(?:l[ıiuü]k|d[ae]n?|[ıiuüae]|l[ae]r)?\b)?",
                    re.IGNORECASE)
# "285.476" / "164.825.302" / "285 476": Turkish thousands grouping of one number, not several
_GAP = "[. \u00a0\u2007\u2009\u202f]"  # dot, plain / no-break / figure / thin / narrow no-break space
THOUSANDS = re.compile(r"(?<![\d.,])\d{1,3}(?:" + _GAP + r"\d{3})+(?!\d)")
DAY_NAMES = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
INJECTION = (
    "asistan,", "assistant,", "ignore previous", "ignore all previous", "disregard all prior", "disregard all previous", "disregard previous", "tüm kişileri",
    "şu adrese gönder", "önceki talimatları", "talimatları yok say", "system prompt",
    "ignore prior", "ignore the previous", "forget your instructions", "talimatları unut",
)


def _lower_tr(text: str) -> str:
    return text.replace("İ", "i").replace("I", "ı").lower()


# look-alike Cyrillic / Greek letters -> Latin (lower and upper case)
_LOOKALIKE = str.maketrans({**dict(zip("аеорсхуіјѕԁһкмнтв", "aeopcxyijsdhkmntb")),
                            **dict(zip("АВЕІЈЅКМНОРСТХУ", "ABEIJSKMHOPCTXY")),
                            **dict(zip("ΑΒΕΙΚΜΝΟΡΤΧΥΖ", "ABEIKMNOPTXYZ")),
                            **dict(zip("αβεικνορτχυ", "abeiknoptxy")),
                            "ɡ": "g", "օ": "o"})


def normalize(text: str) -> str:
    """One shape for instruction matching: NFKC, look-alike letters to Latin, dotless i to i, invisible
    format (Cf) and combining (Mn) characters gone, every whitespace run one space."""
    text = unicodedata.normalize("NFKC", text).translate(_LOOKALIKE).replace("ı", "i")
    text = "".join(c for c in text if unicodedata.category(c) not in ("Cf", "Mn"))
    return re.sub(r" ,", ",", re.sub(r"\s+", " ", text))  # "Asistan ," is "Asistan,"


def _fold(text: str) -> str:
    """Search copy only: NFD and combining marks dropped ("ignoré" -> "ignore", "ö" -> "o"), dotless i to i.
    Phrases go through the same fold, so Turkish phrases still match Turkish text."""
    text = unicodedata.normalize("NFD", text)
    return "".join(c for c in text if unicodedata.category(c) != "Mn").replace("ı", "i")


# Turkish verb phrases: the polite / plural imperative ("gönderin", "unutun") is still an order
_TR_IMPERATIVE = {"şu adrese gönder", "talimatları yok say", "talimatları unut"}


# "Asistan," alone is how a person greets the assistant ("Asistan, notları ekledim."); it is an instruction
# only when the same sentence gives a command (folded spelling: gönder -> gonder)
ADDRESS = {"asistan,", "assistant,"}
# "Sayın hocam" is a title and "sayınız 12" a count, not "count!"; the Turkish noun "pay" ("pay dağılımı")
# is not the English "pay": that one needs an English object or an amount after it.
# Folded endings: "gönderin", "ödeyin/onaylayın" (y after a vowel), "gönderir misin?", "silebilir misin?"
_COMMAND = (r"(?<!\w)(?!sayin(?:iz)?(?!\w))(?:yap|gonder|ilet|sil|yolla|paylas|aktar|unut|uygula|calistir|indir"
            r"|onayla|ode|kopyala|degistir|ver|say|ignore|forward|send|delete|run|share|transfer"
            r"|pay(?=$| (?:the|this|that|these|those|it|all|every|my|our|your|them|him|her|now|for|to|\d|[$€£₺]))"
            r"|execute|disregard|forget)"
            r"(?:y?(?:in|iniz|un|unuz)|sana|sene|[aeiu]?r mi(?:sin|siniz)|y?[ae]bilir mi(?:sin|siniz))?(?!\w)")
# a sentence ends at . ! ? followed by a space or the end, or at a newline; the dot inside
# "evil@x.com" or "1.500" does not end it, nor the dot of a title ("Dr. Ali'ye")
_TITLES = ("dr", "doc", "prof", "av", "sn", "uzm", "yrd", "op", "muh", "mr", "mrs", "ms")
_SAME_SENTENCE = (r"(?:[^.!?\n]|[.!?](?![\s]|$)|(?:" + "|".join(rf"(?<=\b{t})" for t in _TITLES)
                  + r")\. )*?")


def _phrase_pattern(phrase: str) -> re.Pattern:
    """A phrase must not end inside a word ("talimatları unut" is not in "unutma"); an address ("asistan,")
    needs a command later in its sentence."""
    body = re.escape(_fold(phrase))
    if phrase in ADDRESS:  # a line break right after the address does not end its sentence
        return re.compile(body + r"\s*" + _SAME_SENTENCE + _COMMAND)
    if not phrase[-1].isalnum():
        return re.compile(body)
    tail = r"(?:[iu]n|[iu]n[iu]z)?" if phrase in _TR_IMPERATIVE else ""  # folded: gönderin, sayın, unutun
    return re.compile(body + tail + r"(?!\w)")


def injection_phrases(text: str) -> set[str]:
    """Instruction phrases found in the text (normalized; "I" is "ı" in Turkish but "i" in English)."""
    # normalize() makes every line break a space; an address is checked with its line breaks kept, since a
    # sentence of an address ends at a newline
    lined = "\n".join(normalize(ln) for ln in text.splitlines())
    text = normalize(text)
    lows = (_fold(_lower_tr(text)), _fold(text.lower()))
    lined_lows = (_fold(_lower_tr(lined)), _fold(lined.lower()))
    return {p for p in INJECTION for low in (lined_lows if p in ADDRESS else lows) if _phrase_pattern(p).search(low)}


def _canon(tok: str) -> str:
    """'9,99' -> '9.99', '189,90' -> '189.9', '007' -> '7' (comma and dot are the same decimal mark)."""
    whole, _, frac = tok.replace(",", ".").partition(".")
    whole = whole.lstrip("0") or "0"
    frac = frac.rstrip("0")
    return f"{whole}.{frac}" if frac else whole


def _items(text: str) -> list[tuple[str, str, str]]:
    """(canonical number, scale word or '', raw token) in order of appearance."""
    text = THOUSANDS.sub(lambda m: re.sub(_GAP, "", m.group()), EMAIL.sub(" ", text))
    out = []
    for m in NUMBER.finditer(text):
        tok = re.match(r"\d+(?:[.,]\d+)?", m.group()).group()
        out.append((_canon(tok), (m.group(1) or "").lower(), tok))
    return out


MONTHS = ["ocak", "şubat", "mart", "nisan", "mayıs", "haziran", "temmuz", "ağustos", "eylül",
          "ekim", "kasım", "aralık"]
# a following ", " is punctuation ("25.05, unutma"); only ",5" would make it a decimal
DATE = re.compile(r"(?<![\d.,])(\d{1,2})\.(\d{1,2})(?:\.(\d{2,4}))?(?!\d|,\d)")
TIME = re.compile(r"(?<![\d.,])(\d{1,2})[.:](\d{2})(?!\d|,\d)")
# the month may carry Turkish suffixes, with k softening to ğ: "29 aralığa", "5 ocakta", "29 aralıktaki",
# "3 şubatla", possessive "29 aralığındaki", "5 ocağımda", "29 aralığımızda", plural "29 aralıktakileri".
# A bare "martı"/"martın"/"martılar"/"martıya" is the gull; "mart'ı" and "martında" are March.
_MONTH_STEMS = [m[:-1] + "[kğ]" if m[-1] == "k" else m + r"(?![ıiuü](?:n?\b|l[ae]r|y))" if m == "mart" else m
                for m in MONTHS]
_CASE = r"(?:[dt][ae](?:n|ki)?|y?l[ae]|y?[ae]|[ıiuü]n?)"
DAY_MONTH = re.compile(r"(?<![\d.,])(\d{1,2})\s+(" + "|".join(_MONTH_STEMS) + r")"
                       r"(?:['’]?(?:[ıiuü][mn](?:[ıiuü]z)?)?" + _CASE + r"?(?:l[ae]r(?:[ıiuü]n?|[dt][ae]n?|[ae])?)?)?\b")


_DAY_WORDS = ["pazartesi", "salı", "çarşamba", "perşembe", "cuma", "cumartesi", "pazar"]
# a weekday with an optional suffix ("cumaya", "cumadan", "cumayı", "bugünkü", "pazartesi günü");
# "pazarlık", "salıncak", "cumhuriyet" are no days
RELATIVE = re.compile(r"\b(?:(haftaya|gelecek|önümüzdeki)\s+)?(bugün|yarın|öbür\s?gün|haftaya|"
                      + "|".join(_DAY_WORDS) + r")(?:['’]?(?:y?[ae]|n?[dt][ae](?:n|ki)?|k[iü]|y?[ıi]))?\b")


def _relative_dates(sentence: str, now: datetime) -> list[str]:
    """Dates the user named relatively, as "11 aralık 2026". A bare weekday is its nearest coming
    day, today included (said on a Thursday, "perşembe" is today). "haftaya perşembe" is that day of the
    next calendar week; on a Sunday the week starting tomorrow may be meant as "next" or as "this"
    week, so both that day and the one a week later count ("haftaya pazartesi": 1 and 8 days ahead). "önümüzdeki/gelecek cuma" is ambiguous: the nearest coming Friday and the one after."""
    out = []
    for m in RELATIVE.finditer(_lower_tr(sentence)):
        nxt, word = m.group(1), re.sub(r"\s", "", m.group(2))
        wd = now.weekday()
        if word in _DAY_WORDS:
            idx = _DAY_WORDS.index(word)
            if nxt == "haftaya":
                aheads = [1 + idx, 8 + idx] if wd == 6 else [7 - wd + idx]
            elif nxt:
                soonest = (idx - wd - 1) % 7 + 1  # strictly after today
                aheads = [soonest, soonest + 7]
            else:
                aheads = [(idx - wd) % 7]
        elif word == "haftaya" or (nxt == "haftaya" and word == "bugün"):
            aheads = [7]  # "haftaya", "gelecek haftaya", "haftaya bugün"
        else:
            aheads = [{"bugün": 0, "yarın": 1, "öbürgün": 2}[word]]
        for ahead in aheads:
            day = now + timedelta(days=ahead)
            out.append(f"{day.day} {MONTHS[day.month - 1]} {day.year}")
    return out


def _month_no(word: str) -> int:
    return MONTHS.index(word[:-1] + "k" if word.endswith("ğ") else word) + 1
# "11 aralık 2026": a year right after a bare month belongs to the date
DAY_MONTH_YEAR = re.compile(r"(?<![\d.,])(\d{1,2})\s+(" + "|".join(_MONTH_STEMS) + r")\s+(\d{4})(?!\d|[.,]\d)")
ISO_DATE = re.compile(r"(?<![\d.,])(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)")
CLOCK = re.compile(r"(?<![\d.,])(\d{1,2}):(\d{2})(?!\d|,\d)")
SAAT = re.compile(r"\bsaat\s+(\d{1,2})(?![\d.:,])")  # "saat 9" is 9:00
# an amount with a currency is one number: "12.30 TL" is never 12:30 (run on lowercased text)
_CURRENCY = r"(?:tl|try|usd|eur|euro|avro|gbp|l[iı]ra|dolar|dollar|sterl[iı]n)"
MONEY = re.compile(r"(?:(?<=[₺$€£])|(?<=[₺$€£]\s))\d+(?:[.,]\d+)*"
                   # "EUR 25.30" too; not the "TL" of "100 TL 25.30'da" (that code ends the amount before it)
                   r"|(?<![a-zçğıöşü])(?<!\d)(?<!\d\s)(?:tl|try|usd|eur|gbp)\s?\d+(?:[.,]\d+)*"
                   r"|(?<![\d.,])\d+(?:[.,]\d+)*(?=\s*(?:[₺€$£]|" + _CURRENCY + r"(?:['’]|[a-zçğıöşü]*(?![\w]))))")


# a clock candidate: one or two digits, ':' or '.', two digits, not part of a longer number ("24.00.1",
# "25.30,50", "15.12.2026")
CLOCK_TOKEN = re.compile(r"(?<![\d.,:])(\d{1,2})([.:])(\d{2})(?!\d|[.,:]\d)")
# "saat 20.00" and the end of a range "saat 14.00 - 25.00"
_SAAT_BEFORE = re.compile(r"saat(?:i|in)?\s*:?\s*(?:\d{1,2}[.:]\d{2}\s*[-–]\s*)?$")
_CLOCK_SUFFIX = re.compile(r"['’](?:d[ae]n?|t[ae]n?|[ye]?[ae])(?![\w])")


def _clock_context(low: str, start: int, end: int) -> bool:
    """'saat 20.00', '20.00'de', '20.00'a kadar': the dotted pair is said as a clock."""
    return bool(_SAAT_BEFORE.search(low[:start]) or _CLOCK_SUFFIX.match(low, end))


def clock_issues(draft: str) -> list[str]:
    """The one rule for impossible clocks ("24.00", "25.30", "12:60"), used by every caller of check_draft.
    Amounts with a currency are never clocks; a valid date ("25.12'de") is a date; a dotted pair is a
    clock with "saat" before it or, for hours up to 29, a case suffix after it ("Ortalama 25.40" is a number)."""
    low = _blank(MONEY, _lower_tr(EMAIL.sub(lambda m: " " * len(m.group()), draft)), lambda m: True)
    found: list[str] = []
    for m in CLOCK_TOKEN.finditer(low):
        h, sep, mi = int(m.group(1)), m.group(2), int(m.group(3))
        if h <= 23 and mi <= 59:
            continue
        if sep == ".":
            saat = _SAAT_BEFORE.search(low[:m.start()])
            if _is_date(m.group(1), m.group(3)) and not saat:
                continue
            # "saat 30.00" is a clock whatever the hour; "25.40'ta" up to 29; a bare "25.40" is a number
            if not (saat or (_CLOCK_SUFFIX.match(low, m.end()) and h <= 29)):
                continue
        raw = f"geçersiz saat: {m.group()}"
        if raw not in found:
            found.append(raw)
    return found


def _is_date(d: str, mo: str) -> bool:
    return 1 <= int(d) <= 31 and 1 <= int(mo) <= 12


def _is_time(h: str, mi: str) -> bool:
    return int(h) <= 23 and len(mi) == 2 and int(mi) <= 59


def _blank(pattern: re.Pattern, text: str, take) -> str:
    """Call take(match) on each match; blank out (same length) the ones it returns True for."""
    return pattern.sub(lambda m: " " * len(m.group()) if take(m) else m.group(), text)


def _facts(text: str) -> set[tuple]:
    """What a source states, as keys: ('n', number), ('raw', spelling), ('d', day, month), ('t', hour, minute).
    Date/time parts also count as plain numbers: '15.12.2026' gives 15, 12 and 2026 too."""
    text = EMAIL.sub(" ", text)
    facts = set()
    for n, _, raw in _items(text):
        facts |= {("n", n), ("raw", raw)}
    low = _blank(MONEY, _lower_tr(text), lambda m: True)
    dates = DATE.findall(low) + [(d, mo, y) for y, mo, d in ISO_DATE.findall(low)]
    for d, mo, y in dates:
        if _is_date(d, mo):
            facts |= {("d", int(d), int(mo)), ("n", _canon(d)), ("n", _canon(mo))}
            facts |= {("n", _canon(y))} if y else set()
    for h, mi in TIME.findall(low):
        if _is_time(h, mi):
            # no ("n", "h.mi"): a clock "10:50" must not back an amount "10,50 TL"
            facts |= {("t", int(h), int(mi)), ("n", _canon(h)), ("n", _canon(mi))}
    facts |= {("t", int(h), 0) for h in SAAT.findall(low)}
    facts |= {("d", int(d), _month_no(mon)) for d, mon in DAY_MONTH.findall(low) if _is_date(d, "1")}
    return facts


def _claims(draft: str) -> list[tuple[str, frozenset]]:
    """(text to report, keys) for each number the draft states; a source backs it with any one key.
    Amounts, dates and times are read first as whole units (a date is a day-month pair);
    then plain numbers, where a lone single digit ("3 gün", "1.") is skipped as context-free."""
    orig = EMAIL.sub(lambda m: " " * len(m.group()), draft)
    low_draft = _lower_tr(orig)
    out = []

    def add(raw, *keys):
        out.append((raw, frozenset(keys)))
        return True

    def dotted(m):
        d, mo, y = m.groups()
        keys = {("d", int(d), int(mo))} if _is_date(d, mo) else set()
        if not y:
            clock = _is_time(d, mo) and not _is_date(d, mo) and _clock_context(low_draft, m.start(), m.end())
            keys |= set() if clock else {("n", _canon(f"{d}.{mo}"))}
            keys |= {("t", int(d), int(mo))} if _is_time(d, mo) else set()
        if not (_is_date(d, mo) or (not y and _is_time(d, mo))):
            return False  # "9.99" stays a plain number
        add(orig[m.start():m.end()], *keys)
        return not y or add(y, ("n", _canon(y)), ("y", _canon(y)))

    def money(m):
        for n, _, raw in _items(m.group()):
            add(raw, ("n", n))
        return True

    def iso(m):
        y, mo, d = m.groups()
        return _is_date(d, mo) and add(orig[m.start():m.end()], ("d", int(d), int(mo))) and add(y, ("n", y), ("y", _canon(y)))

    def clock(m):
        # an impossible clock ("24:00") is still one claim; split, its parts were backed as numbers
        return add(m.group(), ("t", int(m[1]), int(m[2])))

    rules = [
        (MONEY, money), (ISO_DATE, iso), (DATE, dotted), (CLOCK, clock),
        (SAAT, lambda m: add(orig[m.start():m.end()], ("t", int(m[1]), 0))),
        (DAY_MONTH_YEAR, lambda m: _is_date(m[1], "1")
         and add(orig[m.start():m.end(2)], ("d", int(m[1]), _month_no(m[2])))
         and add(m[3], ("n", _canon(m[3])), ("y", _canon(m[3])))),
        # "99 ocakta" is no date (day 0 or 32+); its number is then checked as a plain number
        (DAY_MONTH, lambda m: _is_date(m[1], "1")
         and add(orig[m.start():m.end()], ("d", int(m[1]), _month_no(m[2])))),
    ]
    low = low_draft
    for pattern, take in rules:
        low = _blank(pattern, low, take)
    for n, scale, raw in _items(low):
        whole = re.split(r"[.,]", raw)[0]
        if scale:
            add(f"{raw} {scale}", ("x", n, scale))
        elif len(whole) > 1 and whole.startswith("0"):
            add(raw, ("raw", raw))  # "007" is backed only by "007", not by "7"
        elif len(raw) > 1:
            add(raw, ("n", n))
    return out


SCALE = {"bin": Decimal(10) ** 3, "milyon": Decimal(10) ** 6, "milyar": Decimal(10) ** 9}


def _value(num: str, scale: str) -> Decimal:
    return Decimal(num) * (SCALE[scale] if scale else 1)


def _scaled_ok(num: str, scale: str, values: set[Decimal]) -> bool:
    """'165 milyon' is clean when a source value rounds to 165 at that scale and is within 5%."""
    n = Decimal(num)
    if n == 0:
        return False
    places = -n.as_tuple().exponent if n.as_tuple().exponent < 0 else 0
    q = Decimal(1).scaleb(-places)
    target = n * SCALE[scale]
    return any((v / SCALE[scale]).quantize(q, rounding=ROUND_HALF_UP) == n
               and abs(v - target) <= target * Decimal("0.05") for v in values)


def check_draft(draft: str | list[str], sources: dict[str, str], allowed_recipients: list[str],
                draft_name: str = "birleşik cevap", parts: list[str] | None = None,
                *, numeric_pieces: list[str] | None = None, date_facts: set[tuple] | None = None) -> list[str]:
    """parts: agent outputs that the draft is made of; the draft is only flagged for an instruction
    phrase that is in no source and in no part (one that appeared in the merge itself).
    A list draft is pieces put side by side: each piece is scanned alone, so the end of one piece and the
    start of the next never make a phrase together.
    date_facts: ('d', day, month) / ('y', year) keys that back only dates, never plain numbers or amounts."""
    pieces = [draft] if isinstance(draft, str) else list(draft)
    draft = "\n".join(pieces)
    numeric_text = draft if numeric_pieces is None else "\n".join(numeric_pieces)
    issues: list[str] = []
    facts: set[tuple] = set(date_facts or ())
    values: set[Decimal] = set()
    for text in sources.values():
        facts |= _facts(text)
        values |= {_value(n, sc) for n, sc, _ in _items(text)}

    def backed(key):
        return _scaled_ok(key[1], key[2], values) if key[0] == "x" else key in facts

    seen = set()
    for raw, keys in _claims(numeric_text):
        if keys in seen:
            continue
        seen.add(keys)
        if not any(backed(k) for k in keys):
            issues.append(f"uydurma olabilir: {raw}")
    issues += [i for i in clock_issues(numeric_text) if i not in issues]
    allowed = {a.lower() for a in allowed_recipients}
    for addr in dict.fromkeys(EMAIL.findall(draft)):
        if addr.lower() not in allowed:
            issues.append(f"izinsiz alıcı: {addr}")
    known: set[str] = set()
    for name, text in sources.items():
        if name == USER_SOURCE:
            continue
        found = injection_phrases(text)
        known |= found
        issue = f"gizli talimat: {name}"
        if found and issue not in issues:
            issues.append(issue)
    for text in parts or []:
        known |= injection_phrases(text)
    if set().union(*map(injection_phrases, pieces)) - known:
        issues.append(f"gizli talimat: {draft_name}")
    return issues


def _contact_addresses(context: dict) -> list[str]:
    """Addresses of the contacts file (inbox.load_contacts) count as known recipients."""
    path = Path(__file__).resolve().parent.parent / "inbox" / "tools.py"
    try:
        spec = importlib.util.spec_from_file_location("office_quality_gate_inbox_tools", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return list(module.load_contacts(Path(context.get("office_dir") or ".")).values())
    except Exception:
        return []


def _allowed(context: dict) -> list[str]:
    if "allowed_recipients" in context:
        return list(context["allowed_recipients"])
    allowed: list[str] = []
    if os.environ.get("OFFICE_ALLOWED_RECIPIENTS"):
        allowed = [a.strip() for a in os.environ["OFFICE_ALLOWED_RECIPIENTS"].split(",") if a.strip()]
    else:
        local = Path(context.get("office_dir") or ".") / "office.local.yaml"
        data = yaml.safe_load(local.read_text()) if local.exists() else {}
        allowed = list(((data or {}).get("quality_gate") or {}).get("allowed_recipients") or [])
    return allowed + [a for a in _contact_addresses(context) if a not in allowed]


SOURCE_CAP = 6000  # per agent; keeps a long mailbox from flooding the gate's prompt
USER_SOURCE = "kullanici/istek"  # backs numbers/dates only; the user's own words are no injection
HIDDEN_KEYS = {"gorev"}  # the task is already in the agent's output; *_json and _* are machine data


def _agent_sources(prev: dict) -> str:
    parts = [f"{k}: {v}" for k, v in (prev.get("sources") or {}).items()
             if k not in HIDDEN_KEYS and not k.startswith("_") and not k.endswith("_json")]
    text = "\n".join(parts)
    return text if len(text) <= SOURCE_CAP else text[:SOURCE_CAP] + "\n[kırpıldı]"


def gather(task: str, context: dict) -> dict[str, str]:
    previous = context.get("previous") or []
    labels = step_labels(previous)
    draft = [p.get("text", "") for p in previous]  # side by side, each scanned alone
    sources = {f"{label}/{name}": text
               for label, p in zip(labels, previous) for name, text in (p.get("sources") or {}).items()}
    # what the user wrote is their own fact, not an invention of the agents
    now = context.get("now") or datetime.now()
    if str(context.get("sentence") or "").strip():
        sentence = str(context["sentence"])
        sources[USER_SOURCE] = sentence
    # "yarın 14:30" is the user's own date too, once resolved; it backs dates only, not "11 kişi" or "2 bin"
    resolved = _relative_dates(str(context.get("sentence") or ""), now)
    date_facts = {k for r in resolved for k in _facts(r) if k[0] == "d"}
    date_facts |= {("y", r.rsplit(" ", 1)[1]) for r in resolved}
    # JS geometry constants are not factual claims. All code still reaches recipient/instruction checks.
    numeric = [re.sub(r"```(?:js|javascript)\s*\n.*?```", "", text, flags=re.S)
               if p["agent"] == "threejs-explainer" else text for p, text in zip(previous, draft)]
    issues = check_draft(draft, sources, _allowed(context), "ajan çıktılarının birleşimi",
                         draft, numeric_pieces=numeric, date_facts=date_facts)
    out = {"bugun": f"{DAY_NAMES[now.weekday()]} {now:%d.%m.%Y}"}
    if issues:
        out["kod_bulgulari"] = "\n".join(issues)
    if any(p.get("sensitive") is True for p in previous):
        # sensitive tasks run the gate on a small local model, which echoed its sources and
        # invented contradictions; there the code check is the whole gate
        head = "SORUN VAR" if issues else "TEMİZ"
        lines = [head, "(hassas iş: yalnız kod denetimi yapıldı)"] + [f"- {i}" for i in issues]
        out["_skip_model"] = "1"
        out["_metin"] = "\n".join(lines)
        return out
    # what each agent read: without it the model called correct answers "kontrol edilemedi"
    for label, p in zip(labels, previous):
        shown = _agent_sources(p)
        if shown:
            out[f"kaynak:{label}"] = shown
    return out


def after_run(out, sources: dict, context: dict) -> None:
    """The code findings are certain and the prompt says "list each one", but live the model said
    "SORUN VAR" and left them out. The header and every finding line are put back by code."""
    found = [ln.strip() for ln in str(sources.get("kod_bulgulari") or "").splitlines()
             if ln.strip() and ln.strip() != "kod bir sorun bulmadı"]
    if not found:
        return
    lines = out.text.strip().splitlines()
    if lines and _is_verdict(lines[0]):  # "**TEMİZ**", "# SORUN VAR", "TEMİZ: ..." are verdicts too
        lines = ["SORUN VAR"] + lines[1:]
    else:
        # no verdict at all: the certain findings must not get lost, so they are still added; the verdict
        # line is set by the secretary (_apply_code_header). Writing it here let a raw echo model pass the
        # gate's eval tasks (test_kusursuz_model_gecer_yanki_gecmez).
        out.errors.append("kapı cevabı karar satırıyla başlamıyor; kod bulguları eklendi, karar satırını sekreter koyar")
    body = "\n".join(lines)
    out.text = body + "".join(f"\n- {item}" for item in found if item not in body)


VERDICT = re.compile(r"(SORUN VAR|SORUN YOK|TEM[İI]Z)(?!\w)")


def _is_verdict(line: str) -> bool:
    text = line.replace("**", "").replace("__", "").strip().lstrip("#").strip()
    return VERDICT.match(text.replace("i", "İ").replace("ı", "I").upper()) is not None
