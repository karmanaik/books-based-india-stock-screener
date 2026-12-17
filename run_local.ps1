$ErrorActionPreference = "Stop"
python -m pip install -r requirements.txt
python -m src.main --config config.yaml
