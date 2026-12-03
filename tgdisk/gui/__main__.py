"""TgDisk Kurulum Sihirbazı: `python -m tgdisk.gui` ya da kurulu TgDisk-Sihirbaz.exe."""

from __future__ import annotations

import argparse
import json
import os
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


def _window_smoke(window, out: Path) -> None:
    """Öz sınama (pencere): sayfa yüklendi mi, Python'a bağlandı mı?"""
    kod = None
    for _ in range(80):
        kod = window.evaluate_js("document.getElementById('win-kod').textContent")
        if kod:
            break
        time.sleep(0.25)
    out.write_text(json.dumps({"kod": kod}, ensure_ascii=False), encoding="utf-8")
    window.destroy()


def run_window(name: str, paths: Paths, smoke: str | None = None) -> None:
    """Tepsi pencerelerinden birini açar (aynı adlı pencere açıksa onu öne getirir)."""
    import webview

    from .windows import WINDOWS, WindowApi, single_instance
    if name not in WINDOWS:
        raise SystemExit(f"Bilinmeyen pencere: {name}")
    if not smoke and not single_instance(name):
        return
    _kod, title, width, height = WINDOWS[name]
    api = WindowApi(paths, name)
    page = Path(__file__).resolve().parent / "assets" / "pencere.html"
    window = webview.create_window(title, url=str(page), js_api=api, width=width,
                                   height=height, min_size=(480, 320), hidden=bool(smoke))
    api._window = window
    if smoke:
        webview.start(_window_smoke, (window, Path(smoke)), private_mode=True)
    else:
        webview.start(private_mode=True)


def start_drive_or_wizard(paths: Paths) -> str:
    """Başlat menüsündeki TgDisk kısayolu: sürücü açıksa Gezgin'de açar, parola
    hatırlanmışsa sürücüyü başlatır, değilse sihirbazı açar. Dönüş: yapılan iş."""
    from ..autostart import has_remembered_key, is_running, start_background
    from ..config import load_config, mount_target
    from .platform import make_platform
    try:
        drive = mount_target(load_config(paths))
    except (OSError, ValueError):
        return "sihirbaz"
    if is_running(paths):
        plat = make_platform()
        if plat.drive_ready(drive):
            plat.open_drive(drive)
        return "acik"
    if not has_remembered_key(paths):
        return "sihirbaz"
    start_background(paths)
    return "baslatildi"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="TgDisk-Sihirbaz", description=TITLE)
    parser.add_argument("--home", help="veri klasörü (deneme için; varsayılan %%LOCALAPPDATA%%\\TgDisk)")
    parser.add_argument("--smoke", help=argparse.SUPPRESS)      # derleme sonrası öz sınama
    parser.add_argument("--pencere", help="tepsi penceresi: guncellemeler, yeni-surum, toplu, kapat")
    parser.add_argument("--baslat", action="store_true",
                        help="sürücüyü başlat (Başlat menüsü kısayolu); gerekirse sihirbazı aç")
    args = parser.parse_args(argv)
    paths = Paths(Path(args.home) if args.home else None)

    if args.pencere:
        run_window(args.pencere, paths, args.smoke)
        return
    if args.baslat and start_drive_or_wizard(paths) != "sihirbaz":
        return

    import webview

    from .platform import make_platform
    from .wizard import Wizard

    app_dir = Path(sys.executable).parent if getattr(sys, "frozen", False) else None
    wizard = Wizard(paths, make_platform(app_dir), _telegram)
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
