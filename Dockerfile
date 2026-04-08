FROM python:3.11-slim

WORKDIR /app

# Dependencias del sistema para lxml y requests
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libxml2-dev \
    libxslt-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Directorio de datos persistentes
RUN mkdir -p /data
ENV DB_PATH=/data/cerebro.db

CMD ["python", "bot.py"]
