FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends libreoffice-writer fonts-noto-core fonts-hosny-amiri fonts-liberation \
    libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b libharfbuzz-subset0 libffi-dev \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py ./

# التخزين الدائم (قاعدة البيانات + الملفات + الجلسات) بيتحط في DATA_DIR.
# - Railway: أضف Volume للخدمة (Mount Path = /data). مفيش تعليمة VOLUME هنا لأن Railway بيرفض أي Dockerfile فيه VOLUME.
#   ولو الـ Volume اتربط على مسار تاني، البوت بيلقطه لوحده من RAILWAY_VOLUME_MOUNT_PATH.
# - Docker عادي: -v "$(pwd)/data:/data"
RUN mkdir -p /data
ENV DATA_DIR=/data
# وقت النشر: النسخة الجديدة بتستنى القديمة تقفل (لحد دقيقتين) بدل ما تقع. ده بيمنع نسختين على نفس القاعدة.
ENV LOCK_WAIT=120

CMD ["python", "bot.py"]
