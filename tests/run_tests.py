#!/usr/bin/env python3

import subprocess
import sys
from pathlib import Path

if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    subprocess.check_call([sys.executable, "-m", "pytest"], cwd=root)

    for example in sorted((root.parent / "examples").iterdir()):
        if example.is_dir() and (example / "robot.py").is_file():
            print(f"Testing example: {example.name}", flush=True)
            subprocess.check_call(
                [sys.executable, "-m", "robotpy", "test", "--builtin"], cwd=example
            )

            print(f"Type checking example with mypy: {example.name}", flush=True)
            subprocess.check_call(
                [sys.executable, "-m", "mypy", "--check-untyped-defs", "."],
                cwd=example,
            )
            print(f"Type checking example with pyrefly: {example.name}", flush=True)
            subprocess.check_call(
                [
                    sys.executable,
                    "-m",
                    "pyrefly",
                    "check",
                    "--search-path=.",
                    "--preset=default",
                    ".",
                ],
                cwd=example,
            )
