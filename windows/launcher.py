"""PyInstaller entry point for OpenPrintScan Windows Edition (Made by Upangshu Basak)."""

from __future__ import annotations

import os
import sys


def _setup_paths() -> None:
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
        if base not in sys.path:
            sys.path.insert(0, base)
    else:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if root not in sys.path:
            sys.path.insert(0, root)


def main() -> int:
    _setup_paths()
    from windows.app_win import run

    return run()


if __name__ == "__main__":
    raise SystemExit(main())
