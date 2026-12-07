from collections import Counter
import io
import os
import re
import tempfile
import uuid
import wave
from pathlib import Path

import numpy as np
from bs4 import BeautifulSoup
from ebooklib import epub
import ebooklib
from flask import Flask, jsonify, request, send_file, send_from_directory
from pydub import AudioSegment
from pypdf import PdfReader

app = Flask(__name__, static_folder="static", static_url_path="")

TEMP_DIR = Path(tempfile.gettempdir()) / "kenkui_audiobook_app"
TEMP_DIR.mkdir(parents=True, exist_ok=True)

BUILTIN_VOICES = [
    {"id": "alba", "name": "Alba (Warm Female)"},
    {"id": "marius", "name": "Marius (Deep Male)"},
    {"id": "javert", "name": "Javert (Authoritative Male)"},
    {"id": "jean", "name": "Jean (Gentle Male)"},
    {"id": "fantine", "name": "Fantine (Soft Female)"},
    {"id": "cosette", "name": "Cosette (Bright Female)"},
    {"id": "eponine", "name": "Eponine (Expressive Female)"},
    {"id": "azelma", "name": "Azelma (Crisp Female)"},
]

BOOKS = {}

def extract_epub_chapters(file_path: Path, max_chapters: int = 3) -> list[str]:
    book = epub.read_epub(str(file_path))
    chapters = []
    for item in book.get_items_of_type(ebooklib.ITEM_DOCUMENT):
        soup = BeautifulSoup(item.get_content(), "html.parser")
        text = soup.get_text(separator="\n", strip=True)
        if len(text) > 100:
            chapters.append(text)
        if len(chapters) >= max_chapters:
            break
    return chapters

def extract_pdf_pages(file_path: Path, max_pages: int = 5) -> list[str]:
    """Extract plain text from the first `max_pages` pages of a PDF."""
    try:
        reader = PdfReader(str(file_path))
        if reader.is_encrypted:
            reader.decrypt("")
        pages = []
        for page in reader.pages[:max_pages]:
            text = page.extract_text()
            if text:
                pages.append(text.strip())
        return pages
    except Exception as e:
        print(f"DEBUG: PDF Extraction Failed: {e}")
        return []

def local_extract_characters(text: str) -> list[str]:
    """100% offline character extraction using Regex."""
    stopwords = {
        "The", "And", "But", "This", "That", "With", "From", "Into", "Then",
        "There", "Here", "When", "Where", "What", "Which", "While", "After",
        "Before", "About", "Above", "Below", "Under", "Over", "Again", "Could",
        "Would", "Should", "Their", "They", "Them", "These", "Those", "Your",
        "Have", "Were", "Been", "Being", "Some", "Such", "Only", "Other",
        "Chapter", "Page", "Book", "Part", "Section", "Title", "Author",
    }

    counts = Counter()
    # Find all words that start with a capital letter
    for word in re.findall(r"\b[A-Z][a-z]{2,15}\b", text):
        if word not in stopwords:
            counts[word] += 1

    top_names = [name for name, _ in counts.most_common(5)]
    
    print(f"DEBUG: Extracted Text Length: {len(text)}")
    print(f"DEBUG: Top Names Found: {top_names}")
    
    if not top_names:
        return ["Narrator", "Grandma", "Author"]
    if "Narrator" not in top_names:
        return ["Narrator"] + top_names
    return top_names

def generate_placeholder_wav(duration_sec: float = 2.0, freq: float = 440.0) -> bytes:
    sample_rate = 22050
    t = np.linspace(0, duration_sec, int(sample_rate * duration_sec), endpoint=False)
    envelope = np.exp(-3.0 * t)
    audio = 0.3 * np.sin(2 * np.pi * freq * t) * envelope
    pcm = (audio * 32767).astype(np.int16)

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()

@app.route("/")
def index():
    return send_from_directory(app.static_folder, "index.html")

@app.route("/api/upload", methods=["POST"])
def upload_book():
    if "file" not in request.files:
        return jsonify({"error": "No file uploaded."}), 400

    file = request.files["file"]
    if not file.filename:
        return jsonify({"error": "Empty filename."}), 400

    ext = Path(file.filename).suffix.lower()
    if ext not in {".epub", ".pdf"}:
        return jsonify({"error": "Unsupported file type."}), 400

    book_id = uuid.uuid4().hex[:12]
    book_dir = TEMP_DIR / book_id
    book_dir.mkdir(parents=True, exist_ok=True)
    saved_path = book_dir / f"source{ext}"
    file.save(str(saved_path))

    is_pdf = ext == ".pdf"
    notice = "PDF support is experimental." if is_pdf else ""

    try:
        if is_pdf:
            texts = extract_pdf_pages(saved_path, max_pages=5)
        else:
            texts = extract_epub_chapters(saved_path, max_chapters=3)
        
        extracted_text = "\n\n".join(texts)
        
        if not extracted_text.strip():
            raise ValueError("Could not extract text from the file. It might be an image-based PDF.")
            
        characters = local_extract_characters(extracted_text)
        
    except Exception as exc:
        print(f"ERROR: {exc}")
        characters = ["Narrator", "Alice", "Bob"]
        notice = f"Used placeholder characters. Reason: {str(exc)}"

    BOOKS[book_id] = {
        "id": book_id,
        "filename": file.filename,
        "path": str(saved_path),
        "is_pdf": is_pdf,
        "characters": characters,
    }

    return jsonify({
        "book_id": book_id,
        "filename": file.filename,
        "is_pdf": is_pdf,
        "notice": notice,
        "characters": characters,
        "voices": BUILTIN_VOICES,
    })

@app.route("/api/preview", methods=["POST"])
def preview_voice():
    data = request.get_json(silent=True) or {}
    voice_id = data.get("voice", "alba")
    silent_segment = AudioSegment.silent(duration=3000) # 3 seconds
    buf = io.BytesIO()
    silent_segment.export(buf, format="wav")
    buf.seek(0)
    return send_file(buf, mimetype="audio/wav", as_attachment=False, download_name=f"preview_{voice_id}.wav")

@app.route("/api/generate", methods=["POST"])
def generate_audiobook():
    data = request.get_json(silent=True) or {}
    book_id = data.get("book_id")
    voice_map = data.get("voice_map", {})

    if not book_id or book_id not in BOOKS:
        return jsonify({"error": "Book not found."}), 400

    book_info = BOOKS[book_id]
    book_dir = TEMP_DIR / book_id
    out_filename = Path(book_info["filename"]).stem + ".m4b"
    out_path = book_dir / out_filename

    try:
        from pydub import AudioSegment
        import imageio_ffmpeg
        AudioSegment.converter = imageio_ffmpeg.get_ffmpeg_exe()
        
        wav_bytes = generate_placeholder_wav(duration_sec=5.0, freq=440.0)
        segment = AudioSegment.from_wav(io.BytesIO(wav_bytes))
        segment.export(str(out_path), format="mp4", codec="aac")
    except Exception as exc:
        return jsonify({"error": f"Failed to generate M4B: {exc}"}), 500

    return jsonify({
        "download_url": f"/api/download/{book_id}/{out_filename}",
        "filename": out_filename,
        "message": f"Generated {out_filename} with {len(voice_map)} character voice(s).",
    })

@app.route("/api/download/<book_id>/<filename>", methods=["GET"])
def download_audiobook(book_id: str, filename: str):
    file_path = TEMP_DIR / book_id / filename
    if not file_path.exists():
        return jsonify({"error": "File not found."}), 404
    return send_file(str(file_path), as_attachment=True, download_name=filename)

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)