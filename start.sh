#!/usr/bin/env bash
# Starts Editroom in Docker on Linux or a DGX Spark (or a Mac, CPU only), then prints the address.
#   ./start.sh                         footage from ~/Videos, GPU and Ollama found by themselves
#   ./start.sh --media /data/footage   another footage folder (remembered in .env)
#   ./start.sh --ollama http://spark.local:11434   a model server on another machine
#   ./start.sh --no-gpu   --rebuild   --port 7860
#   ./start.sh --lan     open it to other machines (do this on a Spark you use from your PC; no login, trusted networks only)
set -euo pipefail
cd "$(dirname "$0")"
touch .env
get() { grep -E "^$1=" .env | tail -1 | cut -d= -f2- || true; }
put() { grep -vE "^$1=" .env > .env.tmp || true; echo "$1=$2" >> .env.tmp; mv .env.tmp .env; }

MEDIA=$(get MEDIA); EXPORTS=$(get EXPORTS); PORT=$(get EDITROOM_PORT); LLM=$(get EDITROOM_LLM_URL); BIND=$(get EDITROOM_BIND)
NOGPU=0; REBUILD=0
while [ $# -gt 0 ]; do
  case "$1" in
    --media) MEDIA=$(cd "$2" && pwd); shift ;;
    --exports) mkdir -p "$2"; EXPORTS=$(cd "$2" && pwd); shift ;;
    --port) PORT=$2; shift ;;
    --ollama) LLM=${2%/}; shift ;;
    --no-gpu) NOGPU=1 ;;
    --rebuild) REBUILD=1 ;;
    --lan) BIND=0.0.0.0 ;;
    *) echo "Unknown option $1"; exit 1 ;;
  esac; shift
done
MEDIA=${MEDIA:-$HOME/Videos}; mkdir -p "$MEDIA"
EXPORTS=${EXPORTS:-$PWD/exports}; mkdir -p "$EXPORTS"
PORT=${PORT:-7860}
BIND=${BIND:-127.0.0.1}

command -v docker >/dev/null || { echo "Install Docker first (and the NVIDIA Container Toolkit for the GPU)."; exit 1; }
docker info >/dev/null 2>&1 || { echo "Docker isn't running (or needs sudo / the docker group)."; exit 1; }

FILES=docker-compose.yml
GPU=""
if [ $NOGPU = 0 ] && command -v nvidia-smi >/dev/null && nvidia-smi -L >/dev/null 2>&1; then
  GPU=$(nvidia-smi --query-gpu=name --format=csv,noheader | head -1)
  FILES="$FILES:docker/gpu.yml"; echo "GPU: $GPU"
else
  echo "No NVIDIA GPU: running on the CPU."
fi

if [ -n "${LLM:-}" ] && [ "$LLM" != auto ]; then
  echo "Model server: $LLM"
else
  LLM=auto
  OURS=$(docker ps -a --filter "name=^editroom-ollama$" --format '{{.Names}}')
  if curl -fs -m 2 http://localhost:11434/api/version >/dev/null && [ -z "$OURS" ]; then
    echo "Using the Ollama already running on this machine."
    echo "  (Linux: it must listen beyond localhost for containers to reach it, e.g. OLLAMA_HOST=0.0.0.0.)"
  else
    echo "Ollama runs in its own container (editroom-ollama)."
    FILES="$FILES:docker/ollama.yml"; [ -n "$GPU" ] && FILES="$FILES:docker/ollama-gpu.yml"
  fi
fi

put EDITROOM_BIND "$BIND"; put MEDIA "$MEDIA"; put EXPORTS "$EXPORTS"; put EDITROOM_PORT "$PORT"; put EDITROOM_LLM_URL "$LLM"
put COMPOSE_FILE "$FILES"; put COMPOSE_PATH_SEPARATOR ":"

echo "Footage: $MEDIA   Exports: $EXPORTS"
BUILD=""; { [ $REBUILD = 1 ] || [ -z "$(docker images -q editroom:local)" ]; } && BUILD=--build
if ! docker compose up -d $BUILD; then
  if [ -n "$GPU" ]; then
    echo "Docker couldn't give the container the GPU (install the NVIDIA Container Toolkit). Starting on the CPU."
    FILES=$(echo "$FILES" | tr ':' '\n' | grep -v gpu.yml | paste -sd: -); put COMPOSE_FILE "$FILES"
    docker compose up -d $BUILD
  else exit 1; fi
fi
for i in $(seq 1 120); do curl -fs -m 2 "http://localhost:$PORT/api/settings" >/dev/null && break; sleep 2; done
IP=$(hostname -I 2>/dev/null | awk '{print $1}')
if [ "$BIND" = 0.0.0.0 ]; then echo "Editroom is at http://localhost:$PORT/${IP:+  (from other machines: http://$IP:$PORT/)}"; else echo "Editroom is at http://localhost:$PORT/  (add --lan to open it from other machines)"; fi
echo "Stop it with ./stop.sh. It downloads its AI models in the background on first run."
command -v xdg-open >/dev/null && [ -n "${DISPLAY:-}" ] && xdg-open "http://localhost:$PORT/" >/dev/null 2>&1 || true
