#!/usr/bin/env python3
"""
An automation script that uses ffmpeg to convert `.wav` files into `.flac`.

Both codecs are lossless, but FLAC uses lossless compression meaning that
we'll save storage space if WAV files are converted to FLAC.

WARNING: THIS SCRIPT REMOVES THE SOURCE (.WAV) FILE.
"""

import argparse
from pathlib import Path
import subprocess
import sys

FROM_FORMAT = ".wav"
TO_FORMAT = ".flac"


def main(target: Path) -> int:
    print(
        f"Converting all {FROM_FORMAT.lstrip('.').upper()} files in {target} to {TO_FORMAT.lstrip('.').upper()}..."
    )
    for src in sorted(target.rglob("*")):
        if not (src.is_file() and src.suffix.lower() == FROM_FORMAT):
            continue

        print(f"Converting: {src.name} -> {src.with_suffix(TO_FORMAT).name}")
        dst = src.with_suffix(TO_FORMAT)
        cmd = [
            "ffmpeg",
            "-n",
            "-i",
            str(src),
            "-map_metadata",
            "0",
            "-c:a",
            "flac",
            str(dst),
        ]

        result = subprocess.run(
            cmd, check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        if result.returncode != 0:
            print(f"Failed to convert: {src.name}", file=sys.stderr)
            return result.returncode

        if dst.exists() and dst.stat().st_size > 0:
            src.unlink()

        else:
            print(
                f"Output missing or empty, keeping source: {src.name}", file=sys.stderr
            )
            return 1

    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Convert .wav files to .flac using ffmpeg."
    )
    _ = parser.add_argument(
        "target", help="The target directory containing .wav files to convert."
    )

    args = parser.parse_args()
    target_path = Path(args.target).absolute()
    if not target_path.is_dir():
        print(f"Target is not a directory: {target_path}", file=sys.stderr)
        sys.exit(1)

    sys.exit(main(target_path))
