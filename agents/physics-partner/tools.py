"""physics-partner: Socratic thinking partner. Models write the turn; code checks its form and
keeps the user's claim as the user's own sentence. The checks cover format, not the physics."""

import json
import os
import re
from datetime import datetime
from pathlib import Path

from office.agent_runner import SKILLS_DIR, UNTRUSTED_NOTE
from office.guard import wrap_untrusted
from office.handoff import direct_answer_requested, question_only_requested
from office.mcp_client import McpUnavailable, call_tool
from office.models import NoModelAvailable, complete, only_empty_nothing_skipped
from office.pdf_index import PdfIndex
from office.skills import load_skills
from office.secretary import soru_sayisi  # TEK sayım: ortak ISARETLER kümesi, link içi "?" ve "??" tek soru
from office.sorular import ETIKET

REPO_ROOT = SKILLS_DIR.parent
FIXED_QUESTION = "Bu fikrini neye dayanarak söylüyorsun?"
DEFAULT_CHAIN = ["gemini/gemini-3.5-flash", "groq/openai/gpt-oss-120b", "ollama/qwen3:8b"]
TURN_KEYS = ("hamle", "mesaj", "iddia_mi", "degerlendirme", "basamak", "acik_itiraz", "tarih_notlari")
MOVES = ("soru", "ipucu", "kavram", "kaynak", "kapanis", "konu_disi")
STATUSES = ("henüz sınanmadı", "gözlemle destekleniyor", "kanıtla çelişiyor",
            "eldeki araçlarla ayrılamıyor")
LABELS = ("belgelenmiş", "makul varsayım", "bilinmiyor")
MAX_RECENT = 4
URL = re.compile(r"https?://[^\s<>\"')]+")
MAX_SOURCE_CHARS = 4000
_SATIR_ETIKETI = re.compile(rf"(?m)^([ \t]*){re.escape(ETIKET)}[ \t]*")  # yalnız satır başındaki "SORU:"


def _etiketsiz(text: str) -> str:
    """Satır başındaki "SORU:" etiketi kullanıcıya gitmez, soru metni kalır; satır ortasındaki SORU: kelimesi aynen."""
    return _SATIR_ETIKETI.sub(r"\1", text)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def physics_dir(env=None) -> Path:
    env = os.environ if env is None else env
    path = Path(env.get("PHYSICS_DIR") or "examples/physics")
    return path if path.is_absolute() else REPO_ROOT / path


def new_state(sentence: str) -> dict:
    return {"konu": sentence, "iddia": [], "degerlendirme": {"durum": "henüz sınanmadı", "gerekce": ""},
            "basamak": 1, "ipucu_sayisi": 0, "acik_itiraz": "", "tarih_notlari": [], "son_turlar": []}


def _squash(text: str) -> str:
    return " ".join(str(text).split())


def check_turn(turn: dict, sources: dict[str, str]) -> list[str]:
    """Format rules only: one question, allowed enums, documented notes quote a source verbatim."""
    if not isinstance(turn, dict):
        return ["cevap bir JSON nesnesi değil"]
    issues: list[str] = []
    if turn.get("hamle") not in MOVES:
        issues.append(f"hamle izinli değil: {turn.get('hamle')!r}")
    mesaj = turn.get("mesaj")
    if not isinstance(mesaj, str):
        issues.append("mesaj metin değil")
    else:
        if soru_sayisi(mesaj) > 1:  # tek soru: clean_proactive ile aynı sayım
            issues.append("mesajda birden çok soru var")
        if not mesaj.strip() and turn.get("hamle") != "konu_disi":
            issues.append("mesaj boş")
    ev = turn.get("degerlendirme")
    if ev is not None:
        if not isinstance(ev, dict) or ev.get("durum") not in STATUSES:
            issues.append("değerlendirme durumu izinli değil")
    basamak = turn.get("basamak")
    if basamak is not None and not (isinstance(basamak, int) and not isinstance(basamak, bool)
                                    and 1 <= basamak <= 5):
        issues.append("basamak 1-5 olmalı")
    haystacks = [_squash(t) for t in sources.values()]
    notes = turn.get("tarih_notlari") or []
    if not isinstance(notes, list):
        return issues + ["tarih_notlari liste değil"]
    for i, note in enumerate(notes, start=1):
        if not isinstance(note, dict) or note.get("etiket") not in LABELS:
            issues.append(f"not {i}: etiket izinli değil")
            continue
        if note["etiket"] != "belgelenmiş":
            continue
        passage = _squash(note.get("pasaj") or "")
        if not passage:
            issues.append(f"not {i}: belgelenmiş notun pasajı boş")
        elif not any(passage in h for h in haystacks):
            issues.append(f"not {i}: pasaj hiçbir kaynakta birebir geçmiyor")
        for key in ("destekler", "desteklemez"):
            if not _squash(note.get(key) or ""):
                issues.append(f"not {i}: '{key}' boş")
    return issues


def apply_turn(state: dict, turn: dict, sentence: str) -> dict:
    new = json.loads(json.dumps(state))
    if turn.get("iddia_mi") is True and "?" not in sentence:
        new["iddia"].append({"metin": sentence, "ts": _now()})  # The user's words, never the model's
    ev = turn.get("degerlendirme")
    if isinstance(ev, dict) and ev.get("durum") in STATUSES:
        new["degerlendirme"] = {"durum": ev["durum"], "gerekce": str(ev.get("gerekce") or "")}
    if isinstance(turn.get("basamak"), int):
        new["basamak"] = turn["basamak"]
    if isinstance(turn.get("acik_itiraz"), str):
        new["acik_itiraz"] = turn["acik_itiraz"]
    new["tarih_notlari"].extend(n for n in turn.get("tarih_notlari") or [] if isinstance(n, dict))
    if turn.get("hamle") == "ipucu":
        new["ipucu_sayisi"] = int(new.get("ipucu_sayisi", 0)) + 1
    new["son_turlar"] = (new["son_turlar"] + [{"kullanici": sentence, "ajan": turn.get("mesaj", "")}])[-MAX_RECENT:]
    return new


def closing_card(state: dict) -> str:
    claims = state.get("iddia") or []
    claim = claims[-1]["metin"] if claims else "(henüz yazmadın)"
    objection = state.get("acik_itiraz") or "(henüz yok)"
    return (f"Kendi cümlenle iddian: {claim}\n"
            f"En güçlü itiraz: {objection}\n"
            "Hocana götüreceğin soru: bunu sen yaz.")


def _extract_json(text: str):
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no json object")
    return json.loads(text[start:end + 1])


def _system_prompt() -> str:
    prompt = (Path(__file__).resolve().parent / "prompt.md").read_text().strip()
    skill = load_skills(SKILLS_DIR).get("sokratik-sorgu")
    text = f"{prompt}\n\n{UNTRUSTED_NOTE}"
    return text + (f"\n\n## Skill: {skill.name}\n{skill.body}" if skill else "")


def _gather_sources(sentence: str, store, env) -> dict[str, str]:
    """Course pages that match the sentence; fetch only when the user's sentence has a URL."""
    sources: dict[str, str] = {}
    try:
        index = PdfIndex(Path(store.db_path).parent / "physics.db")
        index.index_folder(physics_dir(env))
        for hit in index.search(sentence, 3):
            sources[f"{hit.file} s.{hit.page}"] = hit.snippet
    except Exception:  # no course pages is not a reason to stop the session
        pass
    for url in URL.findall(sentence)[:1]:
        try:
            sources[url] = call_tool("fetch", "fetch", {"url": url})[:MAX_SOURCE_CHARS]
        except McpUnavailable as exc:
            sources[url] = f"açılamadı: {exc.reason}"
    return sources


def take_turn(sentence: str, state: dict, *, store, task_id: str, call=None, env=None,
              chain: list[str] | None = None) -> tuple[str, dict, str]:
    env = os.environ if env is None else env
    sources = _gather_sources(sentence, store, env)
    blocks = "\n\n".join(wrap_untrusted(name, text) for name, text in sources.items())
    user = (f"Oturum durumu:\n{json.dumps(state, ensure_ascii=False)}\n\n"
            f"Kullanıcının cümlesi (aynen):\n{sentence}")
    if blocks:
        user += f"\n\nKaynaklar:\n{blocks}"
    only_question = question_only_requested(sentence) or (
        state.get("only_question") is True and not direct_answer_requested(sentence))
    if only_question or "only_question" in state:
        state = {**state, "only_question": only_question}
    instruction = _system_prompt()
    if only_question:
        instruction += ("\nKullanıcı yalnız bir soru istiyor. Hamle soru olsun. Mesaj sadece tek soru olsun: "
                        "açıklama, önsöz, ipucu veya cevabı ima eden bir önerme yazma.")
    messages = [{"role": "system", "content": instruction}, {"role": "user", "content": user}]
    for attempt in range(2):
        try:
            text = complete(chain or DEFAULT_CHAIN, messages, store=store, task_id=task_id,
                            agent="physics-partner", call=call, env=env).text
        except NoModelAvailable as exc:
            if not only_empty_nothing_skipped(exc):  # a key/quota skip is the real error: shown
                raise
            text = ""  # all models empty: the old path (bad JSON, retry, then FIXED_QUESTION)
        try:
            turn = _extract_json(text)
            issues = check_turn(turn, sources)
        except (ValueError, json.JSONDecodeError):
            turn, issues = None, ["cevap çözülebilir JSON değil"]
        if not issues and only_question:
            message = _etiketsiz(turn["mesaj"]).strip()
            if (turn["hamle"] != "soru" or soru_sayisi(message) != 1 or not message.endswith("?")
                    or re.search(r"[.!?…]\s+\S|[\r\n]", message)
                    or re.match(r"^(?:çünkü|cevap[: ]|yanıt[: ]|evet[, ]|hayır[, ])", message, re.I)):
                issues.append("yalnız tek soru yaz; yanıt ya da açıklama ekleme")
        if not issues:
            if turn["hamle"] == "konu_disi":
                return "", state, "konu_disi"
            return _etiketsiz(turn["mesaj"]).strip(), apply_turn(state, turn, sentence), turn["hamle"]
        messages = messages + [{"role": "user", "content":
                                "Önceki cevabın kabul edilmedi: " + "; ".join(issues)
                                + ". Aynı JSON biçiminde, düzelterek yeniden yaz."}]
    # Keep a fallback useful for an explicit comparison without inventing a claim or answering it.
    claim = re.match(r"^Bence [^.!?<>\n]{10,160}(?:[.!](?=\s|$)|$)", sentence, re.I)
    if claim and re.search(r"\bdaha (?:az|çok|hızlı|yavaş|büyük|küçük)\b", claim[0], re.I):
        own = claim[0]
        msg = f"«{own[6:].rstrip('.!')}» iddianı hangi gözlem yanlış çıkarırdı?"
        turn = {"hamle": "soru", "mesaj": msg, "iddia_mi": True}
        return msg, apply_turn(state, turn, own), "soru"
    return FIXED_QUESTION, state, "soru"


SENTENCE_TASK = ("kullanici_cumlesi kaynağındaki cümleye tek bir 'nasıl biliyoruz?' türü soruyla karşılık ver: "
                 "onun kendi ifadesine değin. "
                 "Cevabı, formülü ya da ayırıcı testi söyleme; isterse topu ona geri at (ne gözlerse ayırt "
                 "edebileceğini sor). İddiayı onun yerine yazma; isterse kendi cümlesiyle yazmasını iste. "
                 "Düz metin, tek soru işareti, JSON yok.")


def gather(task: str, context: dict) -> dict[str, str]:
    """Proactive path (outside a session): the newest Warm-Up paper and one task. A user's sentence (no
    trigger) gets a task about that sentence; a scheduled run keeps the fixed "how do we know" task."""
    folder = physics_dir()
    papers = [p for p in folder.glob("*") if p.is_file() and "warmup" in p.name.lower().replace("-", "").replace("_", "")]
    papers.sort(key=lambda p: (p.stat().st_mtime, p.name))
    if task.strip() and not context.get("trigger"):  # a user's own sentence (not a scheduled run)
        out = {"gorev": SENTENCE_TASK, "kullanici_cumlesi": task.strip()}
    else:
        out = {"gorev": "tek bir 'nasıl biliyoruz?' sorusu hazırla (düz metin, tek soru işareti, JSON yok)"}
    if papers:
        out["warmup"] = papers[-1].read_text(errors="replace")[:MAX_SOURCE_CHARS]
    return out


def clean_proactive(text: str) -> str:
    """Proactive output is one plain question. Accepts a plain line or a JSON turn (the prompt asks
    for JSON); anything that fails the form checks becomes FIXED_QUESTION."""
    text = (text or "").strip()
    try:
        turn = _extract_json(text)
    except (ValueError, json.JSONDecodeError):
        turn = None
    if turn is not None:
        if check_turn(turn, {}):
            return FIXED_QUESTION
        text = turn["mesaj"].strip()
    text = _etiketsiz(text).strip()
    if not text or soru_sayisi(text) != 1 or "\n" in text or "{" in text:
        return FIXED_QUESTION
    return text


def after_run(out, sources: dict, context: dict) -> None:
    out.text = clean_proactive(out.text)
