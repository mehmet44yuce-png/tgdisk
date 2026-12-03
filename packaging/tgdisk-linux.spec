# PyInstaller (Linux): iki program, tek klasör (dist/TgDisk). build_deb.py çalıştırır.
#   tgdisk           komutlar ve arka plan sürücüsü
#   TgDisk-Sihirbaz  pencereli kurulum sihirbazı (pywebview GTK)
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

HERE = Path(SPECPATH)
ROOT = HERE.parent

# pystray ve pywebview arka uçlarını çalışırken seçer: elle eklenmeli
hidden = (collect_submodules("uvicorn") + collect_submodules("tgdisk")
          + collect_submodules("pystray") + collect_submodules("secretstorage")
          + ["cryptg", "argon2", "_cffi_backend", "PIL", "PIL.Image", "PIL.ImageDraw",
             "gi", "gi.repository.Gtk", "gi.repository.GLib", "jeepney",
             # tepsi simgesi (pystray AppIndicator): typelib pakete girsin
             "gi.repository.AyatanaAppIndicator3"])
gui_hidden = hidden + collect_submodules("webview.platforms.gtk") + [
    "webview.platforms.gtk", "gi.repository.WebKit2"]
datas = [(str(ROOT / "tgdisk" / "gui" / "assets"), "tgdisk/gui/assets")]
excludes = ["tkinter", "pytest", "_pytest", "clr", "pythonnet"]

cli_a = Analysis([str(HERE / "entry_cli.py")], pathex=[str(ROOT)], hiddenimports=hidden,
                 datas=datas, excludes=excludes)
gui_a = Analysis([str(HERE / "entry_gui.py")], pathex=[str(ROOT)], hiddenimports=gui_hidden,
                 datas=datas, excludes=excludes)

cli_pyz = PYZ(cli_a.pure)
gui_pyz = PYZ(gui_a.pure)

cli_exe = EXE(cli_pyz, cli_a.scripts, [], exclude_binaries=True,
              name="tgdisk", console=True, upx=False)
gui_exe = EXE(gui_pyz, gui_a.scripts, [], exclude_binaries=True,
              name="TgDisk-Sihirbaz", console=False, upx=False)

coll = COLLECT(cli_exe, cli_a.binaries, cli_a.datas,
               gui_exe, gui_a.binaries, gui_a.datas,
               name="TgDisk", upx=False)
