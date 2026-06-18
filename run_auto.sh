#!/usr/bin/env bash
set -euo pipefail
cd /root/longb-paper-sim
exec /root/longb-paper-sim/.venv/bin/python -u main.py auto
