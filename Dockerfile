FROM python:3.13-slim
RUN sed -i 's/^Components: main$/Components: main contrib/' /etc/apt/sources.list.d/debian.sources && echo ttf-mscorefonts-installer msttcorefonts/accepted-mscorefonts-eula select true | debconf-set-selections && apt-get update && apt-get install -y --no-install-recommends chromium gcc libc6-dev fonts-dejavu-core fonts-inter fonts-liberation fonts-noto-color-emoji ttf-mscorefonts-installer && rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir pillow pillow-heif numpy
WORKDIR /app
COPY spectra_ink spectra_ink
CMD ["python", "-u", "-m", "spectra_ink.server"]
