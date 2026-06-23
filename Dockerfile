# Dockerfile محسّن لـ Google Cloud Run
# يدعم جميع ميزات البوت (تحويل صور/صوت/فيديو/مستندات/كتب/ترجمات)

FROM python:3.11-slim

# تثبيت كل أدوات التحويل
RUN apt-get update && apt-get install -y --no-install-recommends \
    libreoffice \
    libreoffice-impress \
    ffmpeg \
    imagemagick \
    ghostscript \
    wkhtmltopdf \
    poppler-utils \
    calibre \
    chromium \
    qpdf \
    tesseract-ocr \
    tesseract-ocr-ara \
    tesseract-ocr-eng \
    fonts-dejavu \
    fonts-liberation \
    fonts-noto \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# إصلاح سياسة ImageMagick للسماح بكتابة PDF
RUN sed -i 's/rights="none" pattern="PDF"/rights="read|write" pattern="PDF"/' /etc/ImageMagick-6/policy.xml 2>/dev/null || true

WORKDIR /app

# تثبيت مكتبات Python
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# نسخ باقي الملفات
COPY . .

# إعداد البيئة
ENV PORT=8080
ENV STATS_FILE=/tmp/bot_stats.json
ENV WORK_DIR=/tmp/bot_files
ENV PYTHONUNBUFFERED=1

# Cloud Run يرسل SIGTERM لإيقاف الحاوية برفق
STOPSIGNAL SIGTERM

CMD ["python", "bot.py"]
