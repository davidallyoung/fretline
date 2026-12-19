"""Keep saved audio and downloaded models beside the source checkout."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = ROOT / ".models"
SESSION_DIR = ROOT / ".session"
