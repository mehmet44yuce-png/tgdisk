# PyInstaller: iki program, tek klasör (dist/TgDisk). build.py çalıştırır.
#   tgdisk.exe          konsol programı (komutlar, arka plan sürücüsü)
#   TgDisk-Sihirbaz.exe pencereli kurulum sihirbazı
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

HERE = Path(SPECPATH)
ROOT = HERE.parent
ICON = str(ROOT / "tgdisk" / "gui" / "assets" / "tgdisk.ico")

# pystray arka ucunu (Windows: pystray._win32) çalışırken seçer: elle eklenmeli
hidden = (collect_submodules("uvicorn") + collect_submodules("tgdisk")
          + collect_submodules("pystray")
          + ["cryptg", "argon2", "_cffi_backend", "PIL", "PIL.Image", "PIL.ImageDraw"])
datas = [(str(ROOT / "tgdisk" / "gui" / "assets"), "tgdisk/gui/assets")]
excludes = ["tkinter", "pytest", "_pytest"]

cli_a = Analysis([str(HERE / "entry_cli.py")], pathex=[str(ROOT)], hiddenimports=hidden,
                 datas=datas, excludes=excludes)
gui_a = Analysis([str(HERE / "entry_gui.py")], pathex=[str(ROOT)],
                 hiddenimports=hidden + ["webview", "clr"], datas=datas, excludes=excludes)

cli_pyz = PYZ(cli_a.pure)
gui_pyz = PYZ(gui_a.pure)

cli_exe = EXE(cli_pyz, cli_a.scripts, [], exclude_binaries=True,
              name="tgdisk", console=True, icon=ICON, upx=False)
gui_exe = EXE(gui_pyz, gui_a.scripts, [], exclude_binaries=True,
              name="TgDisk-Sihirbaz", console=False, icon=ICON, upx=False)

coll = COLLECT(cli_exe, cli_a.binaries, cli_a.datas,
               gui_exe, gui_a.binaries, gui_a.datas,
               name="TgDisk", upx=False)
