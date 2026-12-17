from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml


def load_config(path: str | Path) -> dict[str, Any]:
    config_path = Path(path)
    with config_path.open("r", encoding="utf-8") as handle:
        cfg = yaml.safe_load(handle) or {}
    required = ("universe", "market_data", "screen", "risk", "output")
    missing = [key for key in required if key not in cfg]
    if missing:
        raise ValueError(f"Configuration missing sections: {missing}")
    return cfg
