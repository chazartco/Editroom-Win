# syntax=docker/dockerfile:1
# Editroom, one image for any machine: x86-64 PCs (Windows through Docker Desktop, Linux) and ARM64 boxes
# such as the DGX Spark. Docker picks the right base for the CPU it builds on.
#   x86-64: PyTorch with CUDA 12.8 (RTX 20 to 50 series). Whisper runs on CTranslate2 (faster-whisper).
#   ARM64:  NVIDIA's PyTorch container, which supports GB10. Whisper runs through transformers.
# Without an NVIDIA GPU everything still runs, on the CPU.
ARG AMD64_BASE=pytorch/pytorch:2.9.1-cuda12.8-cudnn9-runtime
ARG ARM64_BASE=nvcr.io/nvidia/pytorch:25.10-py3

FROM ${AMD64_BASE} AS base-amd64
FROM ${ARM64_BASE} AS base-arm64
FROM base-${TARGETARCH}
ARG TARGETARCH

ENV DEBIAN_FRONTEND=noninteractive PIP_NO_CACHE_DIR=1 PIP_BREAK_SYSTEM_PACKAGES=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends curl xz-utils ca-certificates fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*

# FFmpeg with NVENC/NVDEC built in (static build for this CPU type).
RUN set -e; case "$TARGETARCH" in arm64) A=linuxarm64;; *) A=linux64;; esac; \
    curl -fsSL "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-${A}-gpl.tar.xz" | tar -xJ -C /tmp; \
    cp /tmp/ffmpeg-*/bin/ffmpeg /tmp/ffmpeg-*/bin/ffprobe /usr/local/bin/; rm -rf /tmp/ffmpeg-*; ffmpeg -hide_banner -version | head -1

WORKDIR /app
COPY requirements.txt .
# The image's own PyTorch stays: the AI packages go in without pulling another one.
# (NVIDIA's container pins its own packages with PIP_CONSTRAINT; ours don't need that.)
RUN unset PIP_CONSTRAINT; pip install -r requirements.txt \
 && pip install "transformers>=4.45" "faster-whisper>=1.1" ftfy regex huggingface_hub safetensors pyyaml psutil \
 && pip install --no-deps open_clip_torch timm accelerate \
 && python -c "import torch, open_clip, transformers; print('torch', torch.__version__)"

# Display fonts for titles, captions and thumbnails (SIL Open Font License / Apache, from Google Fonts).
RUN set -e; mkdir -p /app/fonts; cd /app/fonts; B=https://raw.githubusercontent.com/google/fonts/main; \
    get() { curl -fsSL -o "$1" "$B/$2"; }; \
    get Anton-Regular.ttf ofl/anton/Anton-Regular.ttf; get BebasNeue-Regular.ttf ofl/bebasneue/BebasNeue-Regular.ttf; \
    get Bangers-Regular.ttf ofl/bangers/Bangers-Regular.ttf; get ArchivoBlack-Regular.ttf ofl/archivoblack/ArchivoBlack-Regular.ttf; \
    get LuckiestGuy-Regular.ttf apache/luckiestguy/LuckiestGuy-Regular.ttf; \
    get PermanentMarker-Regular.ttf apache/permanentmarker/PermanentMarker-Regular.ttf; \
    get Poppins-Black.ttf ofl/poppins/Poppins-Black.ttf; get Poppins-Bold.ttf ofl/poppins/Poppins-Bold.ttf; \
    get Montserrat-Variable.ttf "ofl/montserrat/Montserrat%5Bwght%5D.ttf"; get Oswald-Variable.ttf "ofl/oswald/Oswald%5Bwght%5D.ttf"; \
    get Inter-Variable.ttf "ofl/inter/Inter%5Bopsz,wght%5D.ttf"; get Lobster-Regular.ttf ofl/lobster/Lobster-Regular.ttf; \
    get Pacifico-Regular.ttf ofl/pacifico/Pacifico-Regular.ttf; get BlackOpsOne-Regular.ttf ofl/blackopsone/BlackOpsOne-Regular.ttf; \
    get RussoOne-Regular.ttf ofl/russoone/RussoOne-Regular.ttf; get TitanOne-Regular.ttf ofl/titanone/TitanOne-Regular.ttf; \
    get BowlbyOneSC-Regular.ttf ofl/bowlbyonesc/BowlbyOneSC-Regular.ttf; get RubikMonoOne-Regular.ttf ofl/rubikmonoone/RubikMonoOne-Regular.ttf; \
    get CaveatBrush-Regular.ttf ofl/caveatbrush/CaveatBrush-Regular.ttf; ls /app/fonts | wc -l

# Claude for Magic (Settings › Service › Claude) goes through Anthropic's SDK.
RUN pip install "anthropic>=1"

COPY server ./server
COPY web ./web
COPY mcp_server.py .

ENV EDITROOM_DOCKER=1 \
    EDITROOM_HOST=0.0.0.0 \
    EDITROOM_DATA=/data \
    EDITROOM_MEDIA_ROOTS=/media \
    HF_HOME=/models/huggingface \
    NVIDIA_VISIBLE_DEVICES=all \
    NVIDIA_DRIVER_CAPABILITIES=compute,video,utility
VOLUME ["/data", "/models"]
EXPOSE 7860
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s CMD curl -fs http://127.0.0.1:7860/api/settings >/dev/null || exit 1
CMD ["python", "-m", "server", "--no-browser"]
