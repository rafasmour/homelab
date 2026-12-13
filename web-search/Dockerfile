FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates curl \
        tesseract-ocr tesseract-ocr-eng tesseract-ocr-ell \
        poppler-utils \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

USER nobody
EXPOSE 8000

CMD ["python", "-m", "app.mcp_adapter"]