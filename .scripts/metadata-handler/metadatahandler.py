#!/usr/bin/env python3
# /// script
# requires-python = ">=3.14"
# dependencies = [
#     "flask>=3.1.3",
#     "httpx>=0.29.0",
#     "loguru>=0.7.3",
#     "mutagen>=1.47.0",
#     "python-dotenv>=1.2.4",
#     "truststore>=0.10.5",
# ]
# ///

"""Entry point for the HomeTheater metadata handler web server."""

from __future__ import annotations

import sys
from pathlib import Path

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from metadata_handler.cli import main

if __name__ == "__main__":
    sys.exit(main())
