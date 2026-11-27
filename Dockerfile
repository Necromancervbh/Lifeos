FROM python:3.13-slim

# ffmpeg: voice-note conversion; fonts: crisp text on cards and charts
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY lifeos ./lifeos
COPY main.py .

# Keep the SQLite database on a mounted volume so memories survive redeploys
ENV DB_PATH=/data/lifeos.db PYTHONUNBUFFERED=1
VOLUME /data
RUN useradd --create-home lifeos && mkdir -p /data && chown lifeos /data
USER lifeos

CMD ["python", "main.py"]
