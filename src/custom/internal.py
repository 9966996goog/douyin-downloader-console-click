from ..app_paths import app_home

# 与界面点击版共用桌面「抖音下载器点击版」文件夹：exe 放哪
# 都用同一份 Volume（设置含 Cookie 与保存账号、下载记录）。
# 源码直接跑时 app_home 返回仓库根目录。
ROOT = app_home()
VOLUME = ROOT.joinpath("Volume")
VOLUME.mkdir(parents=True, exist_ok=True)
VERSION_MAJOR = 5
VERSION_MINOR = 8
VERSION_BETA = False
__VERSION__ = f"{VERSION_MAJOR}.{VERSION_MINOR}.{'beta' if VERSION_BETA else 'stable'}"
PROJECT_NAME = "抖音下载器"

RELEASES = "https://github.com/JoeanAmier/TikTokDownloader/releases/latest"

RETRY = 5
TIMEOUT = 10

USERAGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36"
IMPERSONATE = "chrome146"
REFERER = "https://www.douyin.com/?recommend=1"
PARAMS_HEADERS = {
    "Accept": "*/*",
    "Accept-Encoding": "*/*",
    "Content-Type": "text/plain;charset=UTF-8",
    "Referer": REFERER,
}
DATA_HEADERS = {
    "Accept": "*/*",
    "Accept-Encoding": "*/*",
    "Referer": REFERER,
}
DOWNLOAD_HEADERS = {
    "Accept": "*/*",
    "Range": "bytes=0-",
    "Referer": REFERER,
}

VIDEO_INDEX: int = -1
IMAGE_INDEX: int = -1
DYNAMIC_COVER_INDEX: int = -1
STATIC_COVER_INDEX: int = -1
MUSIC_INDEX: int = -1
