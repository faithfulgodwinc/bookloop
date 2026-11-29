# BookLoop - production image (Railway). Live data lives on a persistent volume:
#   mount a Railway volume at /data and set BOOKLOOP_DATA_DIR=/data
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    BOOKLOOP_DATA_DIR=/data \
    BOOKLOOP_MODE=pilot

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
RUN mkdir -p /data

EXPOSE 8501
CMD ["sh", "-c", "streamlit run app.py --server.address 0.0.0.0 --server.port ${PORT:-8501} --server.headless true"]
