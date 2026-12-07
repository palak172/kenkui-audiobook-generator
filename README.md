# Kenkui Audiobook Studio

A local single-page web application that converts EPUB and PDF books into multi-character M4B audiobooks.

## Setup & Installation

1. Create and activate a Python virtual environment:
   ```powershell
   python -m venv .venv
   ```

2. Install dependencies:
   ```powershell
   .venv\Scripts\pip.exe install flask EbookLib beautifulsoup4 pydub imageio-ffmpeg rich huggingface_hub scipy pocket-tts pypdf requests
   .venv\Scripts\pip.exe install --no-deps kenkui
   ```

3. Run the app:
   ```powershell
   .venv\Scripts\python.exe app.py
   ```

4. Open `http://127.0.0.1:5000` in your browser.
