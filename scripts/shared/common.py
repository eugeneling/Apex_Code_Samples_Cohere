"""
Common utility functions used across different scripts.
"""
import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def load_json_file(file_path: str) -> dict[str, Any] | None:
    """Load JSON file safely."""
    try:
        with open(file_path) as f:
            return json.load(f)
    except Exception as e:
        logger.warning(f"Failed to load {file_path}: {e}")
        return None


def save_json_file(data: dict[str, Any], file_path: str) -> bool:
    """Save data to JSON file safely."""
    try:
        with open(file_path, "w") as f:
            json.dump(data, f, indent=2)
        return True
    except Exception as e:
        logger.error(f"Failed to save {file_path}: {e}")
        return False


def ensure_directory(path: str) -> bool:
    """Ensure directory exists."""
    try:
        Path(path).mkdir(parents=True, exist_ok=True)
        return True
    except Exception as e:
        logger.error(f"Failed to create directory {path}: {e}")
        return False


def get_script_root() -> Path:
    """Get the root directory of the scripts package."""
    return Path(__file__).parent.parent
