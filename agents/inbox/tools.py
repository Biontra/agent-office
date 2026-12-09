"""inbox: mail triage in code; draft recipients come only from mail headers or the contacts file."""

import imaplib
import json
import os
import re
import ssl
from dataclasses import dataclass
from datetime import datetime, timezone
from email import message_from_bytes, policy
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
TOP_N = 10
BODY_LIMIT = 4000
DEADLINE = re.compile(r"son gün|deadline|teslim|acil|bugün|yarın")
ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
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


def _gather(task: str, context: dict) -> dict[str, str]:
    env = context.get("env") if context.get("env") is not None else os.environ
    if env.get("IMAP_HOST") and env.get("IMAP_USER") and env.get("IMAP_PASSWORD"):
        factory = context.get("imap_factory") or verified_imap
        mails = read_imap(env["IMAP_HOST"], env["IMAP_USER"], env["IMAP_PASSWORD"], imap_factory=factory)
    else:
        folder = context.get("inbox_dir") or env.get("INBOX_DIR") or _office_dir(context) / "examples" / "inbox"
        if not Path(folder).is_dir():
            raise InboxError(f"mail klasörü yok ({folder})")
        mails = read_folder(Path(folder))
    important = list(load_contacts(_office_dir(context)).values())
    ranked = sorted(mails, key=lambda m: (priority(m, important), m.date), reverse=True)
    lines = [f"{m.id} | {m.sender} | {m.subject} | puan {priority(m, important)}" for m in ranked[:TOP_N]]
    out = {"oncelik": "\n".join(lines) or "mail yok"}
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
