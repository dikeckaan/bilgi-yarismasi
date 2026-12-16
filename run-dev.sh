#!/usr/bin/env bash
# Yerel geliştirme çalıştırıcısı (host üzerinde, EVREN router'a 127.0.0.1:8790'dan ulaşır).
set -euo pipefail
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
. .venv/bin/activate
pip -q install -r requirements.txt
set -a; . ./.env; set +a
exec python -m uvicorn bilgi.main:app --host 127.0.0.1 --port "${PORT:-8077}" --reload
