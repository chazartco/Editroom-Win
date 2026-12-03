#!/usr/bin/env bash
# Stops Editroom (and its own Ollama container, if it started one). Projects, models and exports stay.
cd "$(dirname "$0")" && docker compose down
