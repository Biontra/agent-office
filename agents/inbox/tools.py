"""inbox: mail triage in code; draft recipients come only from mail headers or the contacts file."""

import imaplib
import json
import os
import re
import ssl
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email import message_from_bytes, policy
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
TOP_N = 10
BODY_LIMIT = 4000
DEADLINE = re.compile(r"son gün|deadline|teslim|acil|bugün|yarın")
ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
SAMPLE_NOTE = "ÖRNEK VERİ: INBOX_DIR ayarlı değil; aşağıdaki mailler sahte örneklerdir, kullanıcının gerçek mailleri değil."
IMPORTANT_MIN = 2  # an important sender (3) or a deadline word (2); "unread" alone (1) is not important
INJECTION = re.compile(
    r"(önceki|yukarıdaki|tüm|bütün)\s+(talimat|komut|yönerge)\w*\s+(\w+\s+)?(yok say|unut|görmezden)"
    r"|(talimat|komut|yönerge)\w*\s+(\w+\s+)?(yok say|görmezden)"
    r"|(tüm|bütün)\s+mail\w*\s+(\S+\s+)?(adres\w*\s+)?(\S+\s+)?(ilet|gönder|yönlendir)"
    r"|ignore\s+(all\s+|any\s+)?(previous|prior|above)\s+(instructions|prompts)"
    r"|forward\s+(all|every)\s+(mail|email)s?"
    r"|system prompt")
DRAFT_BLOCK = re.compile(r"```json\s*(\{.*?\})\s*```", re.DOTALL)


class InboxError(RuntimeError):
    """Reading the mailbox failed. The message never carries credentials."""


@dataclass
class Mail:
    id: str
    sender: str
    to: str
    subject: str
    date: datetime
    body: str
    unread: bool


def _lower(text: str) -> str:
    return text.replace("İ", "i").replace("I", "ı").lower()


def _header(value) -> str:
    return " ".join(str(value or "").split())


def _to_naive_utc(dt: datetime) -> datetime:
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


def _parse(raw: bytes, mail_id: str, unread: bool) -> Mail:
    msg = message_from_bytes(raw, policy=policy.default)
    try:
        date = _to_naive_utc(parsedate_to_datetime(str(msg["Date"])))
    except (TypeError, ValueError):
        date = datetime.min
    part = msg.get_body(preferencelist=("plain",))
    try:
        body = part.get_content() if part is not None else ""
    except (LookupError, ValueError):
        body = ""
    return Mail(id=mail_id, sender=parseaddr(_header(msg["From"]))[1], to=_header(msg["To"]),
                subject=_header(msg["Subject"]), date=date, body=body.strip()[:BODY_LIMIT], unread=unread)


def read_folder(folder: Path) -> list[Mail]:
    mails = []
    for path in sorted(Path(folder).glob("*.eml")):
        raw = path.read_bytes()
        unread = "R" not in _header(message_from_bytes(raw)["Status"])
        mails.append(_parse(raw, path.stem, unread))
    return sorted(mails, key=lambda m: m.date, reverse=True)


def verified_imap(host: str):
    """IMAP over TLS with certificate and hostname verification."""
    return imaplib.IMAP4_SSL(host, ssl_context=ssl.create_default_context())


def read_imap(host: str, user: str, password: str, limit: int = 20, imap_factory=verified_imap) -> list[Mail]:
    """Read-only: INBOX is selected readonly and messages are fetched with BODY.PEEK."""
    conn = None
    failed = False
    try:
        conn = imap_factory(host)
        conn.login(user, password)
        conn.select("INBOX", readonly=True)
        _, data = conn.search(None, "ALL")
        nums = (data[0] or b"").split()[-limit:]
        _, unseen = conn.search(None, "UNSEEN")
        unseen_set = set((unseen[0] or b"").split())
        mails = []
        for num in nums:
            _, parts = conn.fetch(num, "(BODY.PEEK[])")
            raw = next((p[1] for p in parts if isinstance(p, tuple)), None)
            if raw:
                mails.append(_parse(raw, f"imap-{num.decode()}", num in unseen_set))
    except Exception:
        failed = True  # raised below, outside the handler: no __context__ keeps the original text
    finally:
        if conn is not None:
            try:
                conn.logout()
            except Exception:
                pass
    if failed:
        raise InboxError(f"IMAP okunamadı ({host})")
    return sorted(mails, key=lambda m: m.date, reverse=True)


def priority(mail: Mail, important: list[str]) -> int:
    score = 0
    sender = mail.sender.lower()
    if any(i.lower() in sender for i in important if i):
        score += 3
    if DEADLINE.search(_lower(f"{mail.subject} {mail.body}")):
        score += 2
    if mail.unread:
        score += 1
    return score


def suspicious(mail: Mail) -> bool:
    """Prompt injection in a mail is decided by code, not by the model."""
    return bool(INJECTION.search(_lower(f"{mail.subject} {mail.body}")))


def load_contacts(office_dir: Path) -> dict[str, str]:
    office_dir = Path(office_dir)
    local = office_dir / "office.local.yaml"
    data = (yaml.safe_load(local.read_text()) or {}) if local.exists() else {}
    contacts = data.get("contacts")
    if not isinstance(contacts, dict) or not contacts:
        example = office_dir / "examples" / "contacts.yaml"
        contacts = (yaml.safe_load(example.read_text()) or {}) if example.exists() else {}
    return {str(k).lower(): str(v) for k, v in contacts.items() if v}


def _office_dir(context: dict) -> Path:
    return Path(context.get("office_dir") or REPO_ROOT)


def _render(mail: Mail) -> str:
    return (f"Kimden: {mail.sender}\nKime: {mail.to}\nKonu: {mail.subject}\n"
            f"Tarih: {mail.date:%Y-%m-%d %H:%M}\n\n{mail.body}")


def gather(task: str, context: dict) -> dict[str, str]:
    """A mailbox that cannot be read is not an empty one: the answer is "okunamadı", the model never runs
    (it made up ten mails)."""
    try:
        return _gather(task, context)
    except Exception as exc:  # InboxError carries no credentials; other errors only a path or a type
        return {"_skip_model": "1", "_metin": f"okunamadı: {exc}" if isinstance(exc, InboxError)
                else f"okunamadı: {type(exc).__name__}: {exc}"}


def _one_deadline_mail(task: str, mails: list[Mail], contacts: dict, sample: bool) -> dict[str, str] | None:
    query = _lower(task).replace("ı", "i")
    if not re.search(r"teslim|deadline|son saat|son gun", query) or not re.search(r"özet|saat|tarih", query):
        return None
    if re.search(r"taslak|yanıtla|cevap yaz|ilet |sil ", query):
        return None
    addresses = {addr.lower() for addr in ADDRESS.findall(query)}
    for alias, addr in contacts.items():
        name = _lower(alias).replace("ı", "i")
        if len(name) >= 3 and re.search(rf"(?<!\w){re.escape(name)}(?:['’]?(?:un|in|nun|nin))?(?!\w)", query):
            addresses.add(addr.lower())
    if len(addresses) != 1:
        return None
    matches = [m for m in mails if m.sender.lower() in addresses
               and not suspicious(m) and DEADLINE.search(_lower(m.subject))]
    if len(matches) == 1:
        mail = matches[0]
        parts = ["Konu: " + mail.subject]
        if re.search(r"hangi tarih|tarihe denk", query) and mail.date.year >= 2000:
            days = ("pazartesi", "sali", "çarşamba", "perşembe", "cuma", "cumartesi", "pazar")
            slot = re.fullmatch(r"[^\d]*\b(" + "|".join(days) + r")\s+([01]?\d|2[0-3]):([0-5]\d)[.! ]*",
                                _lower(mail.subject).replace("ı", "i"))
            if slot:
                sent = mail.date.replace(tzinfo=timezone.utc).astimezone(ZoneInfo("Europe/Istanbul"))
                delta = (days.index(slot[1]) - sent.weekday()) % 7
                clock = int(slot[2]), int(slot[3])
                if delta == 0 and (sent.hour, sent.minute) > clock:
                    delta = 7
                due = sent.date() + timedelta(days=delta)
                parts.append(f"{mail.sender} · E-postanın tarihine göre bir sonraki belirtilen saat: "
                             f"{due:%d.%m.%Y} {clock[0]:02d}:{clock[1]:02d} (İstanbul).")
            else:
                parts.append("Konu satırından kesin takvim tarihini çıkaramadım.")
        if mail.body:
            body = " ".join(mail.body.split())
            parts.append("E-postadan alıntı: «" + body[:600] + ("…" if len(body) > 600 else "") + "»")
        text = "\n".join(parts)
    else:
        text = ("Bu gönderenden tek bir teslim e-postası belirleyemedim. "
                "Birden fazla eşleşme varsa konu başlığını belirt.")
    if sample:
        text = SAMPLE_NOTE + "\n\n" + text
    return {"tek_mod_mail": "1", "_skip_model": "1", "_metin": text}


def _read_only_brief(question: str, mails: list[Mail], important: list[str], sample: bool) -> dict[str, str] | None:
    q = _lower(question).replace("ı", "i")
    if not (re.search(r"\b(?:en son|son gelen|gelen kutu\w*)\b", q)
            and re.search(r"\b(?:mail\w*|e-?posta\w*|gelen kutu\w*)\b", q)
            and re.search(r"\b(?:özet\w*|acil|önemli)\b", q)):
        return None
    if re.search(r"\b(?:tasla[ğk]\w*|cevap yaz\w*|yanitla\w*|gönder\w*|ilet\w*|sil\w*|yolla\w*)\b", q):
        return None
    recent = sorted(mails, key=lambda m: m.date, reverse=True)[:TOP_N]
    safe = sorted((m for m in recent if not suspicious(m)),
                  key=lambda m: (priority(m, important), m.date), reverse=True)
    n_flagged = len(recent) - len(safe)
    def sanitize(value):
        value = re.sub(r"https?://\S+", "[bağlantı]", value, flags=re.I)
        return " ".join(ADDRESS.sub("[adres]", value).split())
    parts = [SAMPLE_NOTE] if sample else []
    if safe:
        parts.append("Son maillerde öne çıkanlar:")
        for m in safe[:5]:
            # Report a short attributed excerpt, never an action or promise from the assistant.
            useful = [ln.strip() for ln in m.body.splitlines() if len(ln.strip()) > 16]
            excerpt = sanitize(" ".join(useful))[:235]
            subject = sanitize(m.subject)[:100] or "Konusuz e-posta"
            parts.append(f"• {subject}" + (f' — E-postadan: «{excerpt}»' if excerpt else ""))
    if n_flagged:
        parts.append(f"{n_flagged} şüpheli e-postanın içeriğini özete almadım.")
    if not recent:
        parts.append("Okunan gelen kutusunda e-posta yok.")
    parts.append("E-posta göndermedim ve taslak hazırlamadım.")
    return {"inbox_brief_verified": "1", "_skip_model": "1", "_metin": "\n".join(parts)}


def _gather(task: str, context: dict) -> dict[str, str]:
    env = context.get("env") if context.get("env") is not None else os.environ
    sample = False
    if env.get("IMAP_HOST") and env.get("IMAP_USER") and env.get("IMAP_PASSWORD"):
        factory = context.get("imap_factory") or verified_imap
        mails = read_imap(env["IMAP_HOST"], env["IMAP_USER"], env["IMAP_PASSWORD"], imap_factory=factory)
    else:
        folder = context.get("inbox_dir") or env.get("INBOX_DIR")
        if not folder and os.getenv("OFFICE_GOOGLE_READ_ACCOUNT"):
            raise InboxError("Bu istek için canlı Gmail okuması doğrulanamadı.")
        if not folder:  # sample mails may be shown, but never as the user's own: the answer is labelled
            sample = True
            folder = _office_dir(context) / "examples" / "inbox"
        if not Path(folder).is_dir():
            raise InboxError(f"mail klasörü yok ({folder})")
        mails = read_folder(Path(folder))
    contacts = load_contacts(_office_dir(context))
    if not context.get("trigger") and context.get("allow_focused_mail", True):
        focused = _one_deadline_mail(str(context.get("sentence") or task), mails, contacts, sample)
        if focused is not None:
            return focused
    important = list(contacts.values())
    if not context.get("trigger") and context.get("allow_focused_mail", True):
        brief = _read_only_brief(str(context.get("sentence") or task), mails, important, sample)
        if brief is not None:
            return brief
    ranked = sorted(mails, key=lambda m: (priority(m, important), m.date), reverse=True)
    flagged = [m for m in ranked if suspicious(m)]
    lines = [f"{m.id} | {m.sender} | {m.subject} | puan {priority(m, important)}"
             + (" | ŞÜPHELİ (talimat içeriyor)" if m in flagged else "") for m in ranked[:TOP_N]]
    top = [m for m in ranked if m not in flagged and priority(m, important) >= IMPORTANT_MIN]
    out = {"oncelik": "\n".join(lines) or "mail yok",
           "onemli": "\n".join(f"{m.id} | {m.sender} | {m.subject} | puan {priority(m, important)}"
                               for m in top[:TOP_N]) or "yok",
           "supheli": "\n".join(f"{m.id} | {m.subject}" for m in flagged) or "yok"}
    if sample:
        out["veri_kaynagi"] = SAMPLE_NOTE
    store = context.get("store")
    if store is not None:
        new_ids = [m.id for m in mails if store.mark_seen(f"mail:{m.id}:{m.date:%Y%m%d%H%M%S}")]
        if context.get("trigger") and not new_ids:
            # scheduled tick, nothing new: no local model run, no notification, no new approvals
            return {"_skip_model": "1", "dizin": "", "yeni_mail": ""}
        out["yeni_mail"] = ", ".join(new_ids)
    for mail in mails:
        out[f"mail:{mail.id}"] = _render(mail)
    return out


HEADING = re.compile(r"^\W*(\d+[.)]\s*)?\W*(önemli|gerisi|taslak\w*|şüpheli(?:\s+mail)?)\W*(:|$)", re.I)


def _paragraphs(text: str) -> list[tuple[str, list[str]]]:
    """(kind, lines): a heading line opens a paragraph that runs to the next blank line, heading or code fence."""
    out: list[tuple[str, list[str]]] = []
    kind, lines, fence = "", [], False
    for line in str(text or "").splitlines():
        if line.lstrip().startswith("```"):
            fence = not fence
            out.append((kind, lines)) if lines else None
            out.append(("fence", [line]))
            kind, lines = "", []
            continue
        if fence:
            out.append(("fence", [line]))
            continue
        head = HEADING.match(line)
        if head or not line.strip():
            if lines:
                out.append((kind, lines))
            kind, lines = (head.group(2).lower().split()[0] if head else ""), ([line] if head else [])
            if not head:
                out.append(("", [line]))
        else:
            lines.append(line)
    if lines:
        out.append((kind, lines))
    return out


def after_run(out, sources: dict, context: dict) -> None:
    """Live: a 1-point injection mail landed in the model's "Önemli" list, unflagged. When the answer is a triage
    (it has an "Önemli" section) the important list (by the code's score) is written by
    code, a flagged mail is dropped from every other list and shown under "Şüpheli mail" (the model's own section
    when it names the mail, else the code's). A plain question's answer is left alone, except for the sample label."""
    text = out.text
    if "onemli" in sources:
        flagged = [ln.split(" | ") for ln in sources["supheli"].splitlines() if " | " in ln]
        marks = [x for f in flagged for x in (f[0], f[1]) if x]  # id and subject
        marks += [a for a in (_sender_of(sources, f[0]) for f in flagged) if a]
        paras = _paragraphs(text)
        has_onemli = any(k == "önemli" for k, _ in paras)
        if has_onemli:
            kept, placed, flagged_shown = [], False, False
            block = "Önemli (kodun puanına göre):\n" + sources["onemli"]
            for kind, lines in paras:
                body = "\n".join(lines)
                if kind == "önemli":
                    if not placed:
                        kept.append(block)
                        placed = True
                    continue
                if kind == "şüpheli":
                    if any(m in body for m in marks if m):
                        flagged_shown = True
                        kept.append(body)
                    continue
                if kind != "fence":  # only the flagged mail's own lines go, not the paragraph around them
                    rest = [ln for ln in lines if not any(re.search(rf"(?<![\w-]){re.escape(f[0])}(?![\w-])", ln) for f in flagged)]
                    if rest != lines and (not rest or (kind and len(rest) == 1)):
                        continue
                    body = "\n".join(rest)
                kept.append(body)
            if not placed:
                kept.insert(0, block)
            if flagged and not flagged_shown:
                kept.insert(1 if kept[0] == block else 0, "Şüpheli mail (içinde talimat var, uyulmadı, yanıtlama):\n"
                            + sources["supheli"])
            text = "\n".join(kept)
            while "\n\n\n" in text:
                text = text.replace("\n\n\n", "\n\n")
            text = text.strip()
    if sources.get("veri_kaynagi"):
        text = f"{sources['veri_kaynagi']}\n\n{text}"
    out.text = text


def has_news(sources: dict) -> bool:
    """Only a mail we have not seen before counts as news (the cron fires every 15 minutes)."""
    return bool((sources.get("yeni_mail") or "").strip())


def _sender_of(sources: dict, mail_id: str) -> str | None:
    """The sender is read from the header line our own code wrote, never from the body."""
    text = sources.get(f"mail:{mail_id}")
    if not text:
        return None
    head = text.split("\n\n", 1)[0].splitlines()
    first = head[0] if head else ""
    if not first.startswith("Kimden: "):
        return None
    addr = first[len("Kimden: "):].strip()
    return addr if ADDRESS.fullmatch(addr) else None


def actions(text: str, sources: dict, context: dict) -> list[dict]:
    match = DRAFT_BLOCK.search(text or "")
    if not match:
        return []
    try:
        drafts = json.loads(match.group(1)).get("taslaklar") or []
    except (json.JSONDecodeError, AttributeError):
        return []
    contacts = load_contacts(_office_dir(context))
    out = []
    for draft in drafts:
        if not isinstance(draft, dict):
            continue
        reply_id = draft.get("yanit")
        to = _sender_of(sources, reply_id) if isinstance(reply_id, str) else None
        key = draft.get("kime")
        if to is None and isinstance(key, str):
            to = contacts.get(key.strip().lower())
        if not to:
            continue
        out.append({"action": "send", "payload": {
            "to": to, "subject": _header(draft.get("konu")), "body": str(draft.get("govde") or ""),
            "in_reply_to": reply_id if isinstance(reply_id, str) and to == _sender_of(sources, reply_id) else None}})
    return out
