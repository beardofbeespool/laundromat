# Laundromat AppImage builder. Debian bookworm base: old-enough glibc for wide AppImage compatibility, tesseract 5.
FROM debian:bookworm
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl file python3 tesseract-ocr tesseract-ocr-eng \
      libnss3 libxkbcommon0 libxkbfile1 libdbus-1-3 libfontconfig1 libfreetype6 libegl1 libgl1 libopengl0 \
      libglib2.0-0 libxcomposite1 libxdamage1 libxrandr2 libxtst6 libxshmfence1 libgbm1 libasound2 libx11-xcb1 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src
ENTRYPOINT ["/src/docker/entrypoint.sh"]
