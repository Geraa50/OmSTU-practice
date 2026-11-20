#!/usr/bin/env python3
"""Reject unexpected output aliases before invoking the C compiler."""
from pathlib import Path
import sys
from lab import BUILD, LabError, writable_output

if __name__ == "__main__":
    try:
        if len(sys.argv) != 2:
            raise LabError("Expected exactly one local output path")
        writable_output(Path(sys.argv[1]), BUILD)
    except (LabError, OSError) as error:
        print(f"STOP: {error}", file=sys.stderr)
        raise SystemExit(1)
