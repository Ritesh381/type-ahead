# One image, used by both the gateway and the shards.
# docker-compose picks which to run via the `command:` field.
FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY shared/ shared/
COPY shard/ shard/
COPY gateway/ gateway/

# Data is NOT copied into the image (it's huge). It's mounted as a volume.
EXPOSE 8000 9000
