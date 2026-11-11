#!/bin/bash
set -eu
cd /opt/healthbox
exec .venv/bin/uvicorn backend.server:app --host 0.0.0.0 --port 8000 --workers 1
