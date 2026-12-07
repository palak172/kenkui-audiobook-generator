"""Book parsing: EPUB/PDF -> chapters -> paragraphs -> speaker-attributed segments.

Everything here is pure Python and offline. No API keys are needed.
"""

from __future__ import annotations

import re
import warnings
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

NARRATOR = "Narrator"
OTHER = "Other dialogue"  # quotes we could not attribute to a named character

WORDS_PER_MINUTE = 155  # typical audiobook pace, used for duration estimates


@dataclass
class Chapter:
    title: str
    paragraphs: list[str]

    @property
    def words(self) -> int:
        return sum(len(p.split()) for p in self.paragraphs)


@dataclass
class Book:
    title: str
    author: str
    chapters: list[Chapter]
    cover: bytes | None = None
    cover_ext: str = "jpg"
    characters: list[dict] = field(default_factory=list)  # [{name, lines, gender, sample}]


# --------------------------------------------------------------------------- text cleanup

_WS = re.compile(r"[ \t    ]+")
_FOOTNOTE = re.compile(r"\[\d{1,3}\]")


def clean_text(text: str) -> str:
    text = _FOOTNOTE.sub("", text)
    text = text.replace("­", "")  # soft hyphen
    text = text.replace("…", "...")
    text = re.sub(r"\s*[—―]\s*", ", ", text)  # em dashes read better as a pause
    text = text.replace("–", "-")
    text = text.replace("‘", "'").replace("’", "'")
    text = _WS.sub(" ", text)
    return text.strip()


def _has_words(text: str) -> bool:
    return any(c.isalnum() for c in text)


# --------------------------------------------------------------------------- EPUB

_BLOCK_TAGS = ["p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "blockquote", "pre"]


def _html_paragraphs(html: bytes) -> tuple[str | None, list[str]]:
    from bs4 import BeautifulSoup

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "sup"]):
        tag.decompose()

    heading = soup.find(["h1", "h2", "h3"])
    title = clean_text(heading.get_text(" ", strip=True)) if heading else None

    paras = []
    for el in soup.find_all(_BLOCK_TAGS):
        if el.find_parent(_BLOCK_TAGS):  # avoid double-counting nested blocks
            continue
        t = clean_text(el.get_text(" ", strip=True))
        if t:
            paras.append(t)

    # Some EPUBs put text directly in <div>s. Fall back to line splitting.
    full = soup.get_text("\n", strip=True)
    if sum(len(p) for p in paras) < 0.5 * len(full):
        paras = [clean_text(line) for line in full.split("\n") if clean_text(line)]
    return title, paras


def _epub_toc_titles(book) -> dict[str, str]:
    titles: dict[str, str] = {}

    def walk(entries):
        for e in entries:
            if isinstance(e, tuple):
                section, children = e
                href = getattr(section, "href", "") or ""
                if href and section.title:
                    titles.setdefault(href.split("#")[0], section.title)
                walk(children)
            else:
                href = getattr(e, "href", "") or ""
                if href and getattr(e, "title", None):
                    titles.setdefault(href.split("#")[0], e.title)

    walk(book.toc or [])
    return titles


def parse_epub(path: Path) -> Book:
    import ebooklib
    from ebooklib import epub

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        book = epub.read_epub(str(path), {"ignore_ncx": False})

    def meta(name):
        vals = book.get_metadata("DC", name)
        return clean_text(vals[0][0]) if vals and vals[0] and vals[0][0] else ""

    title = meta("title") or path.stem
    author = meta("creator")
    toc_titles = _epub_toc_titles(book)

    chapters: list[Chapter] = []
    for idref, _linear in book.spine:
        item = book.get_item_with_id(idref)
        if item is None or item.get_type() != ebooklib.ITEM_DOCUMENT:
            continue
        heading, paras = _html_paragraphs(item.get_content())
        if sum(len(p) for p in paras) < 200:  # covers, blank pages, title pages
            continue
        # The heading is spoken once as the chapter title, so drop it from the body.
        if heading and paras and paras[0] == heading:
            paras = paras[1:]
        toc = toc_titles.get(item.get_name())
        if heading and len(heading) > 3:
            ch_title = heading
        else:
            ch_title = toc or heading or f"Chapter {len(chapters) + 1}"
        chapters.append(Chapter(clean_text(ch_title)[:120], paras))

    cover, cover_ext = None, "jpg"
    try:
        covers = list(book.get_items_of_type(ebooklib.ITEM_COVER))
        if not covers:
            covers = [
                i for i in book.get_items_of_type(ebooklib.ITEM_IMAGE) if "cover" in i.get_name().lower()
            ]
        if covers:
            cover = covers[0].get_content()
            cover_ext = "png" if covers[0].get_name().lower().endswith(".png") else "jpg"
    except Exception:
        cover = None

    return Book(title=title, author=author, chapters=chapters, cover=cover, cover_ext=cover_ext)


# --------------------------------------------------------------------------- PDF

_PAGE_NUM = re.compile(r"^\s*(page\s*)?\d{1,4}\s*$", re.I)


def _pdf_page_paragraphs(text: str) -> list[str]:
    lines = [_WS.sub(" ", ln).strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if not _PAGE_NUM.match(ln)]
    if not lines:
        return []
    avg = sum(len(ln) for ln in lines if ln.strip()) / max(1, sum(1 for ln in lines if ln.strip()))

    paras, cur = [], ""
    for ln in lines:
        s = ln.strip()
        if not s:
            if cur:
                paras.append(cur)
                cur = ""
            continue
        if cur.endswith("-") and not cur.endswith(" -"):
            cur = cur[:-1] + s  # re-join hyphenated word
        else:
            cur = f"{cur} {s}" if cur else s
        # A short line that ends a sentence is usually the end of a paragraph.
        if s[-1:] in ".!?\"'”" and len(s) < 0.7 * avg:
            paras.append(cur)
            cur = ""
    if cur:
        paras.append(cur)
    return [clean_text(p) for p in paras if _has_words(p)]


def parse_pdf(path: Path, pages_per_chapter: int = 10) -> Book:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    if reader.is_encrypted:
        reader.decrypt("")

    meta = reader.metadata or {}
    title = clean_text(str(meta.get("/Title") or "")) or path.stem
    author = clean_text(str(meta.get("/Author") or ""))

    page_paras = []
    for page in reader.pages:
        # Layout mode keeps the blank line between paragraphs; plain mode is the fallback.
        try:
            text = page.extract_text(extraction_mode="layout") or ""
        except Exception:
            text = ""
        if not text.strip():
            try:
                text = page.extract_text() or ""
            except Exception:
                text = ""
        page_paras.append(_pdf_page_paragraphs(text))

    # Chapter boundaries from the top-level outline (bookmarks), when present.
    starts: list[tuple[int, str]] = []
    try:
        for entry in reader.outline:
            if isinstance(entry, list):
                continue
            num = reader.get_destination_page_number(entry)
            if num is not None:
                starts.append((num, clean_text(entry.title)))
    except Exception:
        starts = []
    starts = sorted({n: t for n, t in starts}.items())

    if len(starts) < 2:
        n = len(page_paras)
        starts = [(i, f"Pages {i + 1}-{min(i + pages_per_chapter, n)}") for i in range(0, n, pages_per_chapter)]
    elif starts[0][0] > 0:
        starts.insert(0, (0, "Front matter"))

    chapters = []
    for idx, (start, ch_title) in enumerate(starts):
        end = starts[idx + 1][0] if idx + 1 < len(starts) else len(page_paras)
        paras = [p for pp in page_paras[start:end] for p in pp]
        if paras and paras[0].lower() == ch_title.lower():
            paras = paras[1:]  # the heading is spoken once as the chapter title
        if sum(len(p) for p in paras) >= 200:
            chapters.append(Chapter(ch_title[:120] or f"Part {idx + 1}", paras))

    return Book(title=title, author=author, chapters=chapters)


def parse_book(path: Path) -> Book:
    book = parse_pdf(path) if path.suffix.lower() == ".pdf" else parse_epub(path)
    book.characters = detect_characters(book)
    return book


# --------------------------------------------------------------------------- dialogue + characters

_QUOTE = re.compile(r'“([^”]+)”|"([^"]+)"')
_VERBS = (
    r"said|says|asked|asks|replied|replies|whispered|shouted|cried|exclaimed|muttered|"
    r"murmured|answered|called|added|continued|began|repeated|snapped|sighed|laughed|"
    r"yelled|screamed|demanded|insisted|declared|observed|remarked|returned|growled|"
    r"breathed|retorted|interrupted|protested|admitted|agreed|explained|told"
)
_TITLE = r"(?:Mr|Mrs|Ms|Miss|Dr|Sir|Lady|Lord|Captain|Professor|Aunt|Uncle|Madame|Monsieur|Father|Mother)"
_NAME = rf"((?:{_TITLE}\.?\s)?[A-Z][a-z]{{1,15}}(?:\s[A-Z][a-z]{{1,15}})?)"
_TAG_AFTER = re.compile(rf"^\W*(?:{_VERBS})\s+{_NAME}\b")  # "...," said Alice
_TAG_BEFORE = re.compile(rf"{_NAME}\s+(?:{_VERBS})\b")  # Alice said, "..."
_AFTER_VERB_NAME = re.compile(rf"^\W*(?:{_VERBS})\s+{_NAME}\b")  # '"Hi," said Bob'
_AFTER_NAME_VERB = re.compile(rf"^\W*{_NAME}\s+(?:{_VERBS})\b")  # '"Hi," Bob said'
_BEFORE_NAME_VERB = re.compile(rf"{_NAME}\s+(?:{_VERBS})\b[^.!?\"“”]{{0,40}}$")  # 'Bob said quietly, "Hi"'
_PRONOUN_TAG = re.compile(rf"\b(?:(?:he|she)\s+(?:{_VERBS})|(?:{_VERBS})\s+(?:he|she))\b", re.I)

_NOT_NAMES = {
    "He", "She", "They", "It", "I", "We", "You", "The", "This", "That", "Then", "There", "Here",
    "And", "But", "Yes", "No", "Oh", "Well", "What", "Who", "When", "Where", "Why", "How", "Now",
    "His", "Her", "Their", "Its", "One", "Someone", "Everyone", "Nobody", "Somebody", "Chapter",
    "Mr", "Mrs", "Ms", "Miss", "Dr", "Sir", "Lady", "Lord", "Captain", "Professor", "God",
}
_MALE_TITLES = ("Mr", "Sir", "Lord", "Uncle", "Monsieur", "Father", "Captain")
_FEMALE_TITLES = ("Mrs", "Ms", "Miss", "Lady", "Aunt", "Madame", "Mother")


def _norm_name(raw: str) -> str | None:
    name = re.sub(rf"^({_TITLE})\s", r"\1. ", raw.strip())
    words = name.replace(".", "").split()
    if not words or words[-1] in _NOT_NAMES or (len(words) == 1 and words[0] in _NOT_NAMES):
        return None
    # "Alice Then" style false positives: keep only the first word if the second is a stopword
    if len(words) >= 2 and words[1] in _NOT_NAMES:
        return words[0] if words[0] not in _NOT_NAMES else None
    return name


def split_quotes(paragraph: str) -> list[tuple[bool, str]]:
    """Split a paragraph into (is_quote, text) pieces."""
    pieces, pos = [], 0
    for m in _QUOTE.finditer(paragraph):
        if m.start() > pos:
            pieces.append((False, paragraph[pos : m.start()]))
        pieces.append((True, m.group(1) or m.group(2)))
        pos = m.end()
    if pos < len(paragraph):
        pieces.append((False, paragraph[pos:]))
    return pieces


def find_speaker(pieces: list[tuple[bool, str]]) -> str | None:
    """Find a dialogue tag ("said Alice" / "Alice asked") in the narration of a paragraph."""
    for i, (is_q, text) in enumerate(pieces):
        if is_q:
            continue
        if i > 0 and pieces[i - 1][0]:  # narration right after a quote: '"Hi," said Bob'
            m = _TAG_AFTER.search(text)
            if m and (n := _norm_name(m.group(1))):
                return n
        m = _TAG_BEFORE.search(text)
        if m and (n := _norm_name(m.group(1))):
            return n
    return None


def tag_quotes(pieces: list[tuple[bool, str]]) -> list[str | None]:
    """Attribute each quote on its own, using the tag right next to it.

    Works even when several speakers end up in one paragraph (common in PDFs).
    A quote with no tag of its own continues the previous quote's speaker when
    only a short tag separates them: '"Hi," said Bob. "How are you?"'.
    """
    speakers: list[str | None] = [None] * len(pieces)
    prev_q = None
    for i, (is_q, _text) in enumerate(pieces):
        if not is_q:
            continue
        spk = None
        if i + 1 < len(pieces) and not pieces[i + 1][0]:
            nxt = pieces[i + 1][1]
            m = _AFTER_VERB_NAME.match(nxt) or _AFTER_NAME_VERB.match(nxt)
            if m:
                spk = _norm_name(m.group(1))
        if not spk and i > 0 and not pieces[i - 1][0]:
            m = _BEFORE_NAME_VERB.search(pieces[i - 1][1])
            if m:
                spk = _norm_name(m.group(1))
        if not spk and prev_q is not None and speakers[prev_q]:
            between = " ".join(t for _, t in pieces[prev_q + 1 : i])
            if len(between) < 80:
                spk = speakers[prev_q]
        speakers[i] = spk
        prev_q = i
    return speakers


def detect_characters(book: Book, max_characters: int = 14) -> list[dict]:
    counts: Counter[str] = Counter()
    samples: dict[str, str] = {}
    he: Counter[str] = Counter()
    she: Counter[str] = Counter()

    for ch in book.chapters:
        for para in ch.paragraphs:
            if "\"" not in para and "“" not in para:
                continue
            pieces = split_quotes(para)
            tags = tag_quotes(pieces)
            names = {t for t in tags if t}
            for (_, text), name in zip(pieces, tags):
                if not name:
                    continue
                counts[name] += 1
                best = samples.get(name, "")
                if 30 <= len(text) <= 220 and not (30 <= len(best) <= 220 and len(best) >= len(text)):
                    samples[name] = text
                elif not best and len(text) > 8:
                    samples[name] = text[:220]
            if len(names) == 1:  # pronouns around a single speaker hint at their gender
                name = next(iter(names))
                low = f" {' '.join(t for q, t in pieces if not q).lower()} "
                he[name] += low.count(" he ") + low.count(" his ") + low.count(" him ")
                she[name] += low.count(" she ") + low.count(" her ")

    chars = []
    for name, n in counts.most_common():
        if n < 2 or len(chars) >= max_characters:
            break
        first = name.split(".")[0].split()[0]
        if first in _MALE_TITLES:
            gender = "male"
        elif first in _FEMALE_TITLES:
            gender = "female"
        elif he[name] > 1.5 * she[name]:
            gender = "male"
        elif she[name] > 1.5 * he[name]:
            gender = "female"
        else:
            gender = "unknown"
        chars.append({"name": name, "lines": n, "gender": gender, "sample": samples.get(name, "")})
    return chars


# --------------------------------------------------------------------------- segments for TTS


def chapter_segments(chapter: Chapter, known: set[str]) -> list[tuple[str, str, bool]]:
    """Return [(role, text, paragraph_start)] for one chapter.

    role is NARRATOR, OTHER, or a name from `known`. Quotes with no tag
    use the back-and-forth rule: in a two-person exchange, an untagged
    paragraph is spoken by whoever did not speak last.
    """
    out: list[tuple[str, str, bool]] = [(NARRATOR, chapter.title.rstrip(".") + ".", True)]
    last_two: list[str] = []
    last_named: str | None = None  # most recently mentioned known character
    name_re = (
        re.compile(r"\b(" + "|".join(re.escape(n) for n in sorted(known, key=len, reverse=True)) + r")\b")
        if known else None
    )

    for para in chapter.paragraphs:
        pieces = split_quotes(para) if ("\"" in para or "“" in para) else [(False, para)]
        has_quote = any(q for q, _ in pieces)
        narration = " ".join(t for q, t in pieces if not q)
        if name_re and (mentions := name_re.findall(narration)):
            last_named = mentions[0] if has_quote else mentions[-1]
        tags = tag_quotes(pieces) if has_quote else []

        # Fallback for quotes with no tag of their own.
        fallback = None
        if has_quote and not any(tags):
            fallback = find_speaker(pieces)
            if fallback not in known:
                fallback = None
            if not fallback and last_named and _PRONOUN_TAG.search(narration):
                fallback = last_named  # '"...," she said' right after Alice was named
            if not fallback and len(last_two) == 2 and last_two[0] != last_two[1]:
                fallback = last_two[0]  # back-and-forth: whoever spoke before the last speaker

        if not has_quote:
            last_two = []
        first = True
        for (is_q, text), tag in zip(pieces, tags or [None] * len(pieces)):
            text = text.strip(" ,;:") if not is_q else text.strip()
            if not _has_words(text):
                continue
            if is_q:
                role = (tag if tag in known else OTHER) if tag else (fallback or OTHER)
                if role in known and (not last_two or last_two[-1] != role):
                    last_two = (last_two + [role])[-2:]
                elif role == OTHER:
                    last_two = []
            else:
                role = NARRATOR
            out.append((role, text, first))
            first = False
    return out


def plan_chapter(chapter: Chapter, voice_map: dict[str, str], max_chars: int = 700) -> list[tuple[str, str, int]]:
    """Map roles to voices and merge consecutive same-voice pieces into larger TTS calls.

    Returns [(voice_id, text, pause_ms_before)]. Fewer, larger calls are faster.
    """
    narrator_voice = voice_map.get(NARRATOR) or "alba"
    other_voice = voice_map.get(OTHER) or narrator_voice
    known = {k for k in voice_map if k not in (NARRATOR, OTHER)}

    plan: list[list] = []
    for i, (role, text, para_start) in enumerate(chapter_segments(chapter, known)):
        voice = voice_map.get(role) or (other_voice if role != NARRATOR else narrator_voice)
        pause = 900 if i == 1 else (350 if para_start else 120)
        if plan and plan[-1][0] == voice and len(plan[-1][1]) + len(text) < max_chars and i != 1:
            plan[-1][1] += " " + text
        else:
            plan.append([voice, text, 0 if i == 0 else pause])
    return [tuple(p) for p in plan]


def summarize_chapters(book: Book) -> list[dict]:
    return [
        {
            "index": i,
            "title": ch.title,
            "words": ch.words,
            "minutes": round(ch.words / WORDS_PER_MINUTE, 1),
        }
        for i, ch in enumerate(book.chapters)
    ]
