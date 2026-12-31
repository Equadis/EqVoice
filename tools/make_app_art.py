"""The sea behind EqVoice's windows, cut from the still picture of EqUpdater's Bubbles skin.

    python tools/make_app_art.py <EqUpdater>/skins/bubbles/backgrounds/ocean-still.png

Writes eqvoice_client/ui/ocean.webp (the app window's background) and eqvoice_client/setup_art/setup-bg.png (the installer's window).
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageOps

CLIENT = Path(__file__).resolve().parent.parent / "eqvoice-client" / "eqvoice_client"


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    sea = Image.open(sys.argv[1]).convert("RGB")
    ImageOps.fit(sea, (1600, 900), Image.LANCZOS).save(CLIENT / "ui" / "ocean.webp", quality=88, method=6)
    ImageOps.fit(sea, (480, 270), Image.LANCZOS).save(CLIENT / "setup_art" / "setup-bg.png", optimize=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
