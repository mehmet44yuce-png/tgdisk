"""Pakete giren / kurulumda indirilen üçüncü taraf dosyaların sabit sürümleri ve özetleri.

Özetler resmi yayın sayfalarından alındı (2026-12-02):
- rclone: GitHub sürüm varlığı özeti ve rclone'un yayımladığı SHA256SUMS (ikisi aynı).
- WinFsp: GitHub sürüm varlığı özeti.
Sürüm yükseltirken URL ile özeti birlikte değiştirin; build.py özet tutmazsa durur.
"""

RCLONE_VERSION = "v1.76.0"
RCLONE_ZIP_URL = ("https://github.com/rclone/rclone/releases/download/"
                  f"{RCLONE_VERSION}/rclone-{RCLONE_VERSION}-windows-amd64.zip")
RCLONE_ZIP_SHA256 = "8b4fd2737ade4e70c057ef4a49deb7cffe94b0fb9d7587c189d149823f21a1dc"
# Linux paketi (.deb) için; özet rclone'un SHA256SUMS dosyasından (2026-12-03)
RCLONE_LINUX_ZIP_URL = ("https://github.com/rclone/rclone/releases/download/"
                        f"{RCLONE_VERSION}/rclone-{RCLONE_VERSION}-linux-amd64.zip")
RCLONE_LINUX_ZIP_SHA256 = "b00f00b3266c3764413afe599d3ec316f6f43b3e0ea8a0bc1d186d2133e46df7"
RCLONE_LICENSE_URL = f"https://raw.githubusercontent.com/rclone/rclone/{RCLONE_VERSION}/COPYING"
RCLONE_LICENSE_SHA256 = "8cd2e9e750b90a04b7d82dbbca3930c696ae0309d7c10464f90a44f45754cd04"

# WinFsp: program da (sihirbazın "WinFsp'i kur" düğmesi) indirdiği için değerler pakette
from tgdisk.thirdparty import WINFSP_MSI_SHA256, WINFSP_MSI_URL, WINFSP_VERSION  # noqa: F401,E402

# Microsoft'un sabit Evergreen önyükleyici bağlantısı (dosya Microsoft imzalı)
WEBVIEW2_BOOTSTRAPPER_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
