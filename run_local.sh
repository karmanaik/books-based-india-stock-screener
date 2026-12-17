#!/usr/bin/env bash
set -euo pipefail
python -m pip install -r requirements.txt
python -m src.main --config config.yaml
