import sys
from pathlib import Path

SIM = str(Path(__file__).resolve().parents[3] / "tools" / "whatsapp-sim")
if SIM not in sys.path:
    sys.path.insert(0, SIM)
