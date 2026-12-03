#!/usr/bin/env bash
# Editroom on Linux (or the DGX Spark without Docker): python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-ai.txt
cd "$(dirname "$0")/.."
exec .venv/bin/python -m server "$@"
