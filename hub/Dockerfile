FROM python:3.11-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HUB_DATA_DIR=/data

COPY hub/requirements-hub.txt /app/requirements-hub.txt
RUN pip install --no-cache-dir -r /app/requirements-hub.txt

COPY config.py /app/config.py
COPY core/ /app/core/
COPY utils/indicators.py /app/utils/indicators.py
COPY hub/ /app/hub/

EXPOSE 8000

CMD ["uvicorn", "hub.main:app", "--host", "0.0.0.0", "--port", "8000"]
