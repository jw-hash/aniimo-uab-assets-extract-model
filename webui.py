#!/usr/bin/env python3
"""Start the local Aniimo WebUI: python webui.py --help."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from aniimo.server import main

if __name__ == '__main__':
    main()
