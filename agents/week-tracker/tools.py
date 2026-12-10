"""week-tracker: task sheets (pdf/txt), deadlines and commit-rule counting."""

import os
import re
import subprocess
from datetime import date, timedelta
from pathlib import Path

import yaml

DAY = r"(PAZARTESİ|PAZAR|PZT|SALI|SAL|ÇARŞAMBA|ÇAR|PERŞEMBE|PER|CUMARTESİ|CUMA|CUM|CMT|PAZ)"
DEADLINE = re.compile(DAY + r"\s+(\d{2})\.(\d{2})(?:\s*·\s*(\d{2})\.(\d{2}))?")
TASK_FILE = re.compile(r"week.*tasks", re.IGNORECASE)
REPO_ROOT = Path(__file__).resolve().parent.parent.parent
MAX_CHARS = 12000


def _is_task_file(p: Path) -> bool:
    return p.is_file() and p.suffix.lower() in (".pdf", ".txt") and bool(TASK_FILE.search(p.stem))


WEEK_NO = re.compile(r"(?<![a-z])(?:hafta|week)\s*[_-]?\s*(\d{1,2})(?!\d|[.-]\d)", re.I)


def _week_number(p: Path) -> int:
    nums = []
    for name in (p.parent.name, p.stem):  # folder and file name; the bigger real week wins
        m = WEEK_NO.search(name)  # only "hafta/week" + number; years and dates do not count
        if m:
            nums.append(int(m.group(1)))
    return max(nums, default=-1)


def find_task_files(folder: Path) -> list[Path]:
    folder = Path(folder)
    files = [p for p in folder.iterdir() if _is_task_file(p)]
    # one level down too (e.g. NEXA/Hafta-1..N); root and subfolders compete on one key
    for sub in folder.iterdir():
        if sub.is_dir():
            files += [p for p in sub.iterdir() if _is_task_file(p)]
    return sorted(files, key=lambda p: (_week_number(p), p.stat().st_mtime), reverse=True)


def read_task_file(path: Path) -> str:
    if path.suffix.lower() == ".txt":
        return path.read_text(errors="replace")
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def extract_deadlines(text: str, year: int | None = None) -> list[dict]:
    year = year or date.today().year
    found: list[dict] = []
    seen = set()
    for line in text.splitlines():
        label, pos = "", 0
        for m in DEADLINE.finditer(line):
            before = line[pos:m.start()].strip(" ·-|:\t")
            if before:
                label = re.sub(r"\s+", " ", before)
            pos = m.end()
            day, month = int(m.group(2)), int(m.group(3))
            try:
                when = date(year, month, day).isoformat()
            except ValueError:
                continue
            time = f"{m.group(4)}:{m.group(5)}" if m.group(4) else None
            item = {"label": label or "tarih", "date": when, "time": time}
            key = tuple(item.values())
            if key not in seen:
                seen.add(key)
                found.append(item)
    return found


RULE_WORDS = re.compile(r"en az|farklı gün|gece|at least|minimum", re.I)
SAMPLE_NOTE = ("ÖRNEK VERİ: WEEK_PDF_DIR ayarlı değil; aşağıdaki görev belgesi sahte örnektir, "
               "kullanıcının gerçek haftası değil.")


def commit_rule_lines(text: str, limit: int = 6) -> list[str]:
    """Lines of the whole sheet that state the commit rule ("En az 6 commit, 3 farklı gün ...")."""
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    found = [ln for ln in lines if re.search(r"commit", ln, re.I) and re.search(r"\d", ln)]
    # the rule itself ("en az", "farklı gün", "gece") goes first, so the limit only cuts other commit lines
    return sorted(found, key=lambda ln: not RULE_WORDS.search(ln))[:limit]


def _upper_tr(text: str) -> str:
    return text.replace("i", "İ").replace("ı", "I").upper()


def _today(context: dict) -> date:
    today = context.get("today")
    return date.fromisoformat(today) if isinstance(today, str) else today or date.today()


def remaining(when: str, today: date) -> str:
    days = (date.fromisoformat(when) - today).days
    return "bugün" if days == 0 else f"kalan {days} gün" if days > 0 else f"{-days} gün önce geçti"


def deadline_line(d: dict, today: date) -> str:
    stamp = d["date"] + (f" {d['time']}" if d["time"] else "")
    return f"{d['label']}: {stamp} ({remaining(d['date'], today)})"


def commit_rule_check(repo: Path, since: str, min_commits: int = 6, min_days: int = 3) -> dict:
    since = since.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", since):
        since += " 00:00:00"  # git tarih-only girişte günün şimdiki saatini kullanır
    res = subprocess.run(
        ["git", "-C", str(repo), "log", f"--since={since}", "--date=format-local:%Y-%m-%d %H",
         "--format=%cd"], capture_output=True, text=True, timeout=20)
    if res.returncode != 0:
        raise RuntimeError(f"{repo} git deposu değil")
    stamps = [ln.split() for ln in res.stdout.splitlines() if ln.strip()]
    commits = len(stamps)
    days = len({d for d, _ in stamps})
    night = sum(1 for _, h in stamps if int(h) < 6)
    return {"commits": commits, "days": days, "night_commits": night,
            "ok": commits >= min_commits and days >= min_days and night == 0}


def _local_config() -> dict:
    local = Path("office.local.yaml")
    data = yaml.safe_load(local.read_text()) if local.exists() else {}
    return (data or {}).get("week_tracker") or {}


def _setting(context: dict, key: str, env_key: str):
    return context.get(key) or os.environ.get(env_key) or _local_config().get(key)


def gather(task: str, context: dict) -> dict[str, str]:
    out: dict[str, str] = {}
    today = _today(context)
    year = context.get("year") or today.year
    setting = _setting(context, "week_dir", "WEEK_PDF_DIR")
    week_dir = Path(os.path.expanduser(str(setting or REPO_ROOT / "examples" / "week")))
    out["bugun"] = today.isoformat()
    if not setting:  # the sample sheet may be shown, but never as the user's own week
        out["veri_kaynagi"] = SAMPLE_NOTE
    if not week_dir.is_dir():
        out["gorev"] = f"okunamadı: {week_dir} yok"
        out["_skip_model"] = "1"  # no sheet: the model only guessed dates; the answer is this sentence
    else:
        files = find_task_files(week_dir)
        if not files:
            out["gorev"] = f"okunamadı: {week_dir} içinde görev belgesi yok"
        deadlines: list[dict] = []
        for path in files[:1]:  # newest sheet only
            try:
                text = read_task_file(path)
            except Exception as exc:
                out[f"gorev:{path.name}"] = f"okunamadı: {path.name}: {exc}"
                continue
            out[f"gorev:{path.name}"] = text[:MAX_CHARS] + (
                f"\n[kesildi: {len(text) - MAX_CHARS} karakter; commit kuralı satırları ayrıca `commit_kurali_kaynakta` kaynağında]"
                if len(text) > MAX_CHARS else "")
            rules = commit_rule_lines(text)
            if rules:  # found by code over the whole sheet, so the cut above cannot hide it
                out["commit_kurali_kaynakta"] = "\n".join(rules)
            deadlines = extract_deadlines(text, year=year)
        out["tarihler"] = "\n".join(deadline_line(d, today) for d in deadlines) or "tarih bulunamadı"
        final = [d for d in deadlines if _upper_tr(d["label"]) == "TESLİM"]  # exact name: "ARA TESLİM" is another one
        if final:
            out["asil_teslim"] = "\n".join(deadline_line(d, today) for d in final)
    repo = _setting(context, "repo", "WEEK_REPO")
    if repo:
        since = context.get("since") or (today - timedelta(days=7)).isoformat()
        try:
            r = commit_rule_check(Path(os.path.expanduser(str(repo))), since)
            out["commit_kurali"] = (f"{since} sonrası: {r['commits']} commit, {r['days']} farklı gün, "
                                    f"{r['night_commits']} gece commiti; kural {'tamam' if r['ok'] else 'TAMAM DEĞİL'}")
        except Exception as exc:
            out["commit_kurali"] = f"okunamadı: {exc}"
    else:
        out["commit_kurali"] = "atlandı: WEEK_REPO tanımlı değil, commit sayımı yapılmadı (sayı bilinmiyor)"
    if out.get("_skip_model"):
        lines = [f"{out['gorev']}; görevler ve teslim tarihleri bilinmiyor."]
        if "commit_kurali" in out:
            lines.append(f"Commit kuralı: {out['commit_kurali']}")
        out["_metin"] = "\n".join(lines)
    return out


DATE_LINE = re.compile(r"^(?P<label>[^:\n]+):\s*(?P<date>\d{4}-\d{2}-\d{2})(?P<time>\s+\d{2}:\d{2})?\s*(?P<rest>.*)$")
_DASH = "\u2010\u2011\u2012\u2013\u2212"
# A day count the code may rewrite. Only these forms, all counted from today: "kalan 4 gün", "2 gün kaldı",
# "3 gün var", "(4 gün)", "2 gün önce geçti", "(bugün)" / "bugün (0 gün)". "N gün sonra/önce" is a span
# between events ("bir gün sonra da tören var", "3 gün önce başladım"): never rewritten. A bare "bugün" in a
# sentence ("Bugün 18.12 teslimine ...") is NOT a count.
_UNITS = ("bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz")
_TENS = ("on", "yirmi", "otuz", "kırk", "elli", "altmış", "yetmiş", "seksen", "doksan")
_UNIT = "|".join(_UNITS)
# a day count written in words: "üç", "on iki", "yirmi" (no "sıfır": 0 is "bugün")
_WORD_NUM = rf"(?:(?:{'|'.join(_TENS)})(?:\s+(?:{_UNIT}))?|(?:{_UNIT}))"
# left edge: "son gün" is not "on gün"
_NUM = rf"(?<!\w)(?:\d+|{_WORD_NUM})(?!\w)"
_COUNT = re.compile(
    rf"(?<!\w)kalan\s+(?P<a>{_NUM})\s*gün(?!\w)"
    rf"|(?P<b>{_NUM})\s*gün\s*(?P<dir>kaldı|var|önce\s+geçti|geçti)(?!\w)"
    rf"|\(\s*(?P<pn>{_NUM})\s*gün\s*\)"
    r"|(?P<par>\(\s*bugün(?:\s*\(\s*0\s*gün\s*\))?\s*\))"
    r"|(?<!\w)bugün\s*\(\s*0\s*gün\s*\)", re.I)
# anything that talks about days/time distance; each one must be a _COUNT above, else the line is a guess
_DAYISH = re.compile(rf"(?<!\w)gün|(?<!\w)yarın|(?<!\w)dün(?!ya)|\(\s*bugün\s*[()]"
                     rf"|{_NUM}\s*(?:hafta\w*|ay(?!\w))", re.I)
# "18.12 tesliminden 2 gün ...": a span after another event (ablative before it), not a count from today
_RELATION_BEFORE = re.compile(r"(?:[dt][ae]n)\s+$", re.I)
# a relation word before the count in its sentence: "tesliminden sonra 2 gün", "ondan önce", "arasında 2 gün"
_RELATION_WORD = re.compile(r"(?<!\w)(?:sonra|önce|aras[ıi](?:nda)?)(?!\w)", re.I)
# the word right before the count: dative ("teslime", "sunuma", "projeye") or ablative ("tesliminden")
_PREV_WORD = re.compile(r"([^\s(]+)[\s,;:]*$")
_DIRECTED = re.compile(r"(?:[ae]|[dt][ae]n)[^\w]*$", re.I)
_SENTENCE_END = re.compile(r"[.!?]+(?=\s)")


def _number(word: str) -> int:
    word = word.strip().replace("İ", "i").replace("I", "ı").lower()
    if word.isdigit():
        return int(word)
    total = 0
    for w in word.split():
        total += (_TENS.index(w) + 1) * 10 if w in _TENS else _UNITS.index(w) + 1
    return total


_MONTHS = ("ocak", "şubat", "mart", "nisan", "mayıs", "haziran", "temmuz", "ağustos", "eylül", "ekim",
           "kasım", "aralık")
# any date-looking token: "2026-12-18", "18.12", "18.12.2026", "18 Aralık" (also a time like "11.10")
_ANY_DATE = re.compile(r"(?<![\d.])(?:\d{4}[-‐-–−]\d{2}[-‐-–−]\d{2}"
                       r"|\d{1,2}\.(?:0?[1-9]|1[0-2])(?:\.\d{2,4})?"
                       rf"|\d{{1,2}}\s+(?:{'|'.join(_MONTHS)})(?:\s+\d{{4}})?)(?![\d]|\.\d)", re.I)
EMPTY_UNREAD = "Görev belgesi/klasör okunamadı ({reason}); görevler ve teslim tarihleri bilinmiyor."
EMPTY_ANSWER = "Model boş cevap verdi; görev belgesi ve tarihler aşağıda kodla çıkarıldı.\n{dates}"
EMPTY_SKIPPED = "Model cevabı alınamadı ({reason})."


def with_remaining(tarihler: str, today: date) -> str:
    """Every "LABEL: YYYY-MM-DD[ HH:MM]" line gets its day count from code; lines that already carry one stay."""
    lines = []
    for line in (tarihler or "").splitlines():
        m = DATE_LINE.match(line.strip())
        if m and "(" not in m.group("rest"):
            try:
                line = f"{line.rstrip()} ({remaining(m.group('date'), today)})"
            except ValueError:
                pass
        lines.append(line)
    return "\n".join(lines)


def _date_forms(when: str) -> re.Pattern:
    y, mo, d = when.split("-")
    dash = f"[-{_DASH}]"
    short = f"0?{int(d)}\\.0?{int(mo)}"  # "5.12", "05.12", "5.1"
    named = f"0?{int(d)}\\s+{_MONTHS[int(mo) - 1]}(?:\\s+{y})?"  # "18 Aralık", "18 ARALIK 2026"
    # "(?!\.?\d)": 14.12.2025 is not 14.12 of this year
    return re.compile(rf"(?<!\d)(?:{y}{dash}{mo}{dash}{d}|{short}(?:\.{y})?|{named})(?!\.?\d)", re.I)


def _count_days(m: re.Match) -> int:
    if m.group("a"):
        return _number(m.group("a"))
    if m.group("pn"):
        return _number(m.group("pn"))
    if m.group("b"):
        n = _number(m.group("b"))
        return -n if m.group("dir").lower().startswith(("önce", "geçti")) else n
    return 0


def _in_parens(text: str) -> bool:
    return text.count("(") > text.count(")")


def _replacement(m: re.Match, days: int, right: str, before: str) -> str:
    """A wrong count inside parentheses becomes the code's note; in a sentence it keeps its own predicate
    ("3 gün kaldı." -> "4 gün kaldı.", "3 gün var" -> "4 gün var") so the sentence still reads."""
    if m.group("par") or m.group("pn"):
        return f"({right})"
    if days <= 0 or _in_parens(before):
        return right
    if m.group("a"):
        return f"kalan {days} gün"
    word = m.group("dir").replace("İ", "i").replace("I", "ı").lower()
    return f"{days} gün {word}" if word in ("kaldı", "var") else right


def _sentence_no(line: str, pos: int) -> int:
    return sum(1 for m in _SENTENCE_END.finditer(line) if m.end() <= pos)


def _lower_tr(text: str) -> str:
    return text.replace("İ", "i").replace("I", "ı").lower()


def _label_pattern(label: str) -> re.Pattern | None:
    """"TESLİM" -> teslim/teslime/tesliminden; "ARA TESLİM" -> "ara teslim..."; last word may lose a letter
    to a suffix ("kitap" -> "kitaba" is not caught: then the line is simply not seen as another event)."""
    words = _lower_tr(label).split()
    if not words:
        return None
    last = words[-1][:-1] if len(words[-1]) >= 4 else words[-1]
    body = r"\s+".join([re.escape(w) for w in words[:-1]] + [re.escape(last)])
    return re.compile(rf"(?<!\w){body}")


def _points_elsewhere(line: str, m: re.Match, hit: re.Match, labels: dict, when: str) -> bool:
    """The count may belong to another event/name: then whose count it is, is a guess and the line stays."""
    sentence_start = max((e.end() for e in _SENTENCE_END.finditer(line) if e.end() <= m.start()), default=0)
    if _RELATION_BEFORE.search(line[:m.start()]) or _RELATION_WORD.search(line[sentence_start:m.start()]):
        return True
    low = _lower_tr(line)
    own = [p for p in (_label_pattern(x) for x in labels.get(when, ())) if p]
    others = [p for d, ls in labels.items() if d != when for x in ls
              if x not in labels.get(when, ()) and (p := _label_pattern(x))]
    own_spans = [(x.start(), x.end()) for p in own for x in p.finditer(low)]
    for p in others:  # "ARA TESLİM 14.12": its own "teslim" is not the other event "TESLİM"
        if any(not any(a <= x.start() and x.end() <= b for a, b in own_spans) for x in p.finditer(low)):
            return True
    prev = _PREV_WORD.search(line[:m.start()])
    if prev and _DIRECTED.search(prev.group(1)):
        if prev.start(1) < hit.end() and prev.end(1) > hit.start():
            return False  # "18.12'ye 3 gün": the date itself
        if any(p.match(low, prev.start(1)) for p in own):
            return False  # "18.12 teslimine 3 gün", "Teslime 3 gün kaldı: 18.12": the same event
        return True  # "projeye 3 gün", "tatile 3 gün": something else
    return False


def _fix_line(line: str, forms: dict, today: date, labels: dict | None = None) -> str:
    """Narrow and conservative: one known date on the line and at most one count from today in its sentence.
    Anything else (several dates, a time, an unknown date, "sonra/önce", a bare "3 gün") stays as written:
    a broken sentence is worse than an unfixed one."""
    hits = list(_ANY_DATE.finditer(line))
    if len(hits) != 1:
        return line
    hit = hits[0]
    when = next((d for d, f in forms.items() if f.fullmatch(hit.group(0))), None)
    if when is None:
        return line
    found = list(_COUNT.finditer(line))
    if any(not any(c.start() <= d.start() < c.end() for c in found) for d in _DAYISH.finditer(line)):
        return line  # a day word that is not a readable count from today: whose/what it is, is a guess
    right = remaining(when, today)
    if not found and right == "bugün" and re.search(r"(?<!\w)bugün(?!\w)", _lower_tr(line)):
        return line  # "Bugün 2026-12-14.": the line already says it
    if not found:  # no count at all: the code's note goes at the end
        return f"{line.rstrip()} ({right})" + line[len(line.rstrip()):]
    if len(found) != 1:
        return line
    m = found[0]
    if _sentence_no(line, m.start()) != _sentence_no(line, hit.start()):
        return line
    if _points_elsewhere(line, m, hit, labels or {}, when):
        return line
    days = (date.fromisoformat(when) - today).days
    if _count_days(m) == days:
        return line
    return line[:m.start()] + _replacement(m, days, right, line[:m.start()]) + line[m.end():]


def fix_day_counts(text: str, sources: dict) -> str:
    """The model must not count days. Per line, only the narrow case is touched: a single known date with a
    count from today beside it (wrong one rewritten in place) or with no count (the code's note added)."""
    try:
        today = date.fromisoformat(str(sources.get("bugun") or "").strip())
    except ValueError:
        return text
    labels: dict[str, set] = {}
    for ln in str(sources.get("tarihler") or "").splitlines():
        if m := DATE_LINE.match(ln.strip()):
            labels.setdefault(m.group("date"), set()).add(m.group("label").strip().lstrip("-* ").strip())
    forms = {d: _date_forms(d) for d in labels}
    return "\n".join(_fix_line(line, forms, today, labels) for line in text.split("\n"))


def _unread_reason(sources: dict) -> str | None:
    for key, val in sources.items():
        if (key == "gorev" or key.startswith("gorev:")) and str(val).startswith("okunamadı"):
            return str(val)
    return None


def after_run(out, sources: dict, context: dict) -> None:
    if not (out.text or "").strip():  # live week-tracker-08: the last model in the chain returned ""
        reason = _unread_reason(sources)
        if reason:
            out.text = EMPTY_UNREAD.format(reason=reason)
        else:
            out.text = EMPTY_ANSWER.format(dates=str(sources.get("tarihler") or "tarih bulunamadı"))
        # a model skipped for a missing key / spent quota is the real cause: the text says so, not only errors
        skipped = [e.split(": ", 1)[1] for e in out.errors if "atlandı (" in e and ": " in e]
        if skipped:
            out.text = EMPTY_SKIPPED.format(reason=skipped[0]) + "\n" + out.text
        out.errors.append("model boş cevap verdi; sabit cevap döndü")
    if sources.get("tarihler") and sources.get("bugun"):
        try:
            today = date.fromisoformat(str(sources["bugun"]).strip())
            if isinstance(getattr(out, "sources", None), dict):
                out.sources["tarihler"] = with_remaining(str(sources["tarihler"]), today)
        except ValueError:
            pass
        out.text = fix_day_counts(out.text, sources)
    sample = str(sources.get("veri_kaynagi") or "").strip()
    if sample and not out.text.startswith(sample):
        out.text = f"{sample}\n\n{out.text}"
