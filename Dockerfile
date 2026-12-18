# Backup deployment route (Cloud Run, Hugging Face Spaces, any container host). Vercel is the primary route.
FROM python:3.12-slim
# Tesseract reads scanned pages that are not already in app/cache (for example if DATA_DIR changes).
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr && rm -rf /var/lib/apt/lists/*
WORKDIR /srv
COPY requirements.txt requirements-ingest.txt ./
RUN pip install --no-cache-dir -r requirements.txt pytesseract pymupdf pillow
COPY . .
# Set OPENROUTER_API_KEY (and optionally LLM_CHAIN) as secrets or environment variables on your host, never in this file.
ENV ALLOW_EXPENSIVE_PARSING=1 PORT=8000
CMD ["python", "app/app.py"]
