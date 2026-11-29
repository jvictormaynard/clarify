# Use the same Python image and locked dependencies as the computer relay.
FROM python:3.12-slim@sha256:e70237b264442328526ff29d6b3c43bd8abcf6cbab78a949322fb69b7d91d6b6
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends gosu nginx-light \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 signaling \
    && useradd --uid 10001 --gid 10001 --no-create-home signaling
WORKDIR /app
COPY requirements-lock-linux.txt /app/requirements-lock-linux.txt
COPY connect/requirements.txt /app/connect/requirements.txt
RUN pip install --no-cache-dir -r connect/requirements.txt
COPY connect/webrtc/*.py /app/connect/webrtc/
COPY connect/webrtc/railway-start.sh connect/webrtc/nginx.conf /app/
EXPOSE 8080
ENTRYPOINT ["bash", "/app/railway-start.sh"]
