"""Locate the built clients in the image or a source checkout."""
import os
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
WEB_DIST = Path(os.environ["ISFEED_WEB_DIST"]) if "ISFEED_WEB_DIST" in os.environ else (
    BASE / "web/dist" if (BASE / "web/dist").is_dir() else BASE.parents[1] / "FECode/web/dist"
)
