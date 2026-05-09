"""Entrypoint shim for hosts that expect a top-level main.py (Pterodactyl, etc.).

Equivalent to running `python -m strex_bot`.
"""

from __future__ import annotations

from strex_bot.__main__ import main

if __name__ == "__main__":
    main()
