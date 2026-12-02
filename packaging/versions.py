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
RCLONE_LICENSE_URL = f"https://raw.githubusercontent.com/rclone/rclone/{RCLONE_VERSION}/COPYING"
RCLONE_LICENSE_SHA256 = "8cd2e9e750b90a04b7d82dbbca3930c696ae0309d7c10464f90a44f45754cd04"

WINFSP_VERSION = "2.2.26323"
WINFSP_MSI_URL = ("https://github.com/winfsp/winfsp/releases/download/v2.2/"
                  f"winfsp-{WINFSP_VERSION}.msi")
WINFSP_MSI_SHA256 = "36ce01f9eedbbe6842b7fb4bedc79d7d4f71983e8aceb6877b46a07b331c7e19"

# Microsoft'un sabit Evergreen önyükleyici bağlantısı (dosya Microsoft imzalı)
WEBVIEW2_BOOTSTRAPPER_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
