import os
import sys
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
DOCS_DIR = BASE_DIR / "docs"

load_dotenv(BASE_DIR / ".env")


def check_imports():
    print("1) Checking packages...")
    packages = ["fastapi", "uvicorn", "dotenv", "groq", "chromadb", "sentence_transformers", "fitz"]
    ok = True
    for pkg in packages:
        try:
            __import__(pkg)
            print(f"   OK   {pkg}")
        except ImportError:
            print(f"   FAIL {pkg}  -> run: pip install -r requirements.txt")
            ok = False
    return ok


def check_pdfs():
    print("2) Checking PDFs in backend/docs ...")
    if not DOCS_DIR.exists():
        print("   FAIL docs/ folder not found")
        return False
    pdfs = sorted(DOCS_DIR.glob("*.pdf"))
    if not pdfs:
        print("   FAIL no PDF files found in docs/")
        return False

    import fitz

    ok = True
    for pdf in pdfs:
        try:
            doc = fitz.open(pdf)
            pages = len(doc)
            chars = sum(len(page.get_text()) for page in doc)
            doc.close()
            status = "OK  " if chars > 500 else "WARN"
            note = "" if chars > 500 else "  (very little text - may be a scanned PDF)"
            print(f"   {status} {pdf.name}: {pages} pages, {chars} characters{note}")
            if chars <= 500:
                ok = False
        except Exception as e:
            print(f"   FAIL {pdf.name}: {e}")
            ok = False
    return ok


def check_groq():
    print("3) Checking Groq API key ...")
    api_key = os.getenv("GROQ_API_KEY")
    model = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
    if not api_key or api_key == "your_groq_api_key_here":
        print("   FAIL GROQ_API_KEY missing in .env")
        return False
    try:
        from groq import Groq

        client = Groq(api_key=api_key)
        response = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": "Reply with exactly: Groq connection OK"}],
            max_tokens=20,
            temperature=0,
        )
        print(f"   OK   {response.choices[0].message.content.strip()}")
        return True
    except Exception as e:
        print(f"   FAIL {e}")
        return False


if __name__ == "__main__":
    print(f"Python {sys.version.split()[0]}\n")
    results = [check_imports(), check_pdfs(), check_groq()]
    print()
    if all(results):
        print("All checks passed. Ready for ingest.py!")
    else:
        print("Some checks failed. Fix the items above and rerun.")