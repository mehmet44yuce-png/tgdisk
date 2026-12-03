"""TgDisk Kurulum Sihirbazı: `python -m tgdisk.gui` ya da kurulu TgDisk-Sihirbaz.exe."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from ..config import Config, Paths

TITLE = "TgDisk Kurulum Sihirbazı"


def _telegram(cfg: Config):
    from ..backends.telegram import TelegramBackend
    # Telegram 1 dakikadan uzun bekletirse sessizce beklemek yerine hata verir; pencere
    # "yaklaşık N dk sonra yeniden deneyin" der (sürücü hizmeti ise uzun bekletmeyi bekler).
    return TelegramBackend(cfg.api_id, cfg.api_hash, "", flood_sleep_threshold=60)


def _smoke(window, out: Path) -> None:
    """Öz sınama: gizli pencerede sayfa yüklendi mi, Python'a bağlandı mı? Sonuç out'a."""
    band = None
    for _ in range(80):
        band = window.evaluate_js("document.getElementById('band-step').textContent")
        if band and band.startswith("Adım 1"):
            break
        time.sleep(0.25)
    result = {"band": band, "api": window.evaluate_js("typeof window.pywebview.api.state")}
    out.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    window.evaluate_js("window.pywebview.api.close_window()")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="TgDisk-Sihirbaz", description=TITLE)
    parser.add_argument("--home", help="veri klasörü (deneme için; varsayılan %%LOCALAPPDATA%%\\TgDisk)")
    parser.add_argument("--smoke", help=argparse.SUPPRESS)      # derleme sonrası öz sınama
    args = parser.parse_args(argv)

    import webview

    from .platform import Platform
    from .wizard import Wizard

    paths = Paths(Path(args.home) if args.home else None)
    app_dir = Path(sys.executable).parent if getattr(sys, "frozen", False) else None
    wizard = Wizard(paths, Platform(app_dir), _telegram)
    index = Path(__file__).resolve().parent / "assets" / "index.html"
    window = webview.create_window(TITLE, url=str(index), js_api=wizard, width=600, height=700,
                                   resizable=False, hidden=bool(args.smoke))
    wizard._window = window
    try:
        if args.smoke:
            webview.start(_smoke, (window, Path(args.smoke)), private_mode=True)
        else:
            webview.start(private_mode=True)
    finally:
        wizard._shutdown()


if __name__ == "__main__":
    main()
