"""TgDisk Kurulum Sihirbazı: `python -m tgdisk.gui` ya da kurulu TgDisk-Sihirbaz.exe."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ..config import Config, Paths

TITLE = "TgDisk Kurulum Sihirbazı"


def _telegram(cfg: Config):
    from ..backends.telegram import TelegramBackend
    return TelegramBackend(cfg.api_id, cfg.api_hash, "")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="TgDisk-Sihirbaz", description=TITLE)
    parser.add_argument("--home", help="veri klasörü (deneme için; varsayılan %%LOCALAPPDATA%%\\TgDisk)")
    args = parser.parse_args(argv)

    import webview

    from .platform import Platform
    from .wizard import Wizard

    paths = Paths(Path(args.home) if args.home else None)
    app_dir = Path(sys.executable).parent if getattr(sys, "frozen", False) else None
    wizard = Wizard(paths, Platform(app_dir), _telegram)
    index = Path(__file__).resolve().parent / "assets" / "index.html"
    window = webview.create_window(TITLE, url=str(index), js_api=wizard,
                                   width=600, height=700, resizable=False)
    wizard._window = window
    try:
        webview.start(private_mode=True)
    finally:
        wizard._shutdown()


if __name__ == "__main__":
    main()
