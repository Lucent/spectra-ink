FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends chromium gcc libc6-dev fonts-dejavu-core fonts-inter fonts-liberation fonts-noto-color-emoji && rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir pillow pillow-heif numpy
WORKDIR /app
COPY spectra_ink spectra_ink
CMD ["python", "-u", "-m", "spectra_ink.server"]
