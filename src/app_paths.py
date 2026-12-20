# -*- coding: utf-8 -*-
"""程序文件放哪：默认 D 盘「抖音下载器点击版」文件夹。

不管 exe 放在哪，Volume（设置含 Cookie 与保存账号、下载记录、
缓存、默认下载）默认用 D:\\抖音下载器点击版 这一个文件夹。
用户把桌面旧文件夹整个移到 D 盘，程序就认 D 盘那份旧的，
Cookie、保存账号、下载记录都接着用。D 盘还没有这个文件夹、
桌面有旧的时，第一次运行把桌面旧文件夹复制一份到 D 盘
（原件不删）；没有 D 盘或 D 盘写不了时退回桌面旧位置，
再不行退回 exe 旁边，保证打得开。

共用语义：共享文件夹已有设置时直接用，绝不覆盖、绝不重置。
只有共享设置的 Cookie 缺失/残缺（没有 sessionid_ss 登录标记）
时，才从命令行旧版在 exe 旁边生成的 Volume 里只补 Cookie
（cookie 与 cookie_tiktok），其他东西一概不搬、不覆盖界面版
文件。补不到也不报错，用户在主菜单重新读一次 Cookie 即可。
不写诊断日志等新文件进共享文件夹。源码直接跑（没打包）时
用仓库根目录，免得开发测试碰真桌面。
"""

import json
import os
import shutil
import re
import sys
from pathlib import Path

APP_FOLDER_NAME = "抖音下载器点击版"

# 原版判 Cookie 登录状态看的标记（src/module/cookie.py 的
# STATE_KEY）：没有它就算有内容也是残缺的，下载会提示未登录。
_SESSION_KEY = "sessionid_ss"
_SESSION_RE = re.compile(r"(?:^|[;\s])sessionid_ss\s*=\s*([^;\s]+)")

_cached_home: Path | None = None


def app_home(
    exe_dir: Path | None = None,
    desktop: Path | None = None,
    user_home: Path | None = None,
    environ: dict | None = None,
    d_drive: Path | None = None,
) -> Path:
    """家目录：默认 D:\\抖音下载器点击版，没有 D 盘退回桌面。

    exe_dir / desktop / user_home / environ / d_drive 可注入
    （测试用）；不传时按真实 exe 位置、D 盘和 Windows 真桌面
    解析。源码直接跑时返回仓库根目录。
    """
    global _cached_home
    injected = (
        exe_dir is not None
        or desktop is not None
        or user_home is not None
        or environ is not None
        or d_drive is not None
    )
    if not injected:
        if not getattr(sys, "frozen", False):
            return Path(__file__).resolve().parent.parent
        if _cached_home is not None:
            return _cached_home
    if exe_dir is None:
        exe_dir = Path(sys.executable).resolve().parent
    desktop_candidates = _desktop_candidates(
        desktop, user_home, environ, injected
    )

    # D 盘优先：用户把旧文件夹移到 D 盘就认那份；D 盘还没有、
    # 桌面有旧的，第一次运行复制一份过去（原件不删），
    # 免得 Cookie、保存账号、下载记录找不回来。
    if d_drive is None and not injected and sys.platform == "win32":
        d_drive = Path("D:/")
    d_home = None
    if d_drive is not None and Path(d_drive).is_dir():
        d_home = Path(d_drive) / APP_FOLDER_NAME
        if not d_home.is_dir():
            for desktop_dir in desktop_candidates:
                old_home = desktop_dir / APP_FOLDER_NAME
                if old_home.is_dir():
                    try:
                        shutil.copytree(old_home, d_home)
                    except OSError:
                        pass
                    break
    ordered_desktops = [d for d in desktop_candidates if d.is_dir()] + [
        d for d in desktop_candidates if not d.is_dir()
    ]
    desktop_homes = [d / APP_FOLDER_NAME for d in ordered_desktops]
    # 没有 D 盘时的老办法：桌面旧位置，再不行 exe 旁边，
    # exe 本身就在这个文件夹里就用它自己。
    exe_home = (
        exe_dir if exe_dir.name == APP_FOLDER_NAME else exe_dir / APP_FOLDER_NAME
    )
    candidates = []
    if d_home is not None:
        candidates.append(d_home)
    candidates += [c for c in desktop_homes if c.is_dir()]
    candidates += [c for c in desktop_homes if c.parent.is_dir()]
    candidates.append(exe_home)
    candidates += [c for c in desktop_homes if not c.parent.is_dir()]
    seen_candidates = []
    for candidate in candidates:
        if candidate not in seen_candidates:
            seen_candidates.append(candidate)
    for home in seen_candidates:
        try:
            home.mkdir(parents=True, exist_ok=True)
        except OSError:
            continue
        # 补 Cookie 失败也不能让程序打不开，里面自己兜底。
        _fill_missing_cookie(exe_dir, desktop_candidates, home)
        if not injected:
            _cached_home = home
        return home
    # 连文件夹都建不了（极少见）：退回 exe 旁边，至少能打开。
    if not injected:
        _cached_home = exe_dir
    return exe_dir


def _desktop_candidates(
    primary: Path | None,
    user_home: Path | None,
    environ: dict | None,
    injected: bool,
) -> list[Path]:
    """所有可能的桌面位置，按可信顺序排，去重。

    顺序：注入/Windows 已知文件夹桌面 → 用户目录 Desktop/桌面
    → OneDrive 环境变量下的 Desktop/桌面 → 用户目录
    OneDrive*/Desktop。测试注入了 desktop 时不去碰真实用户
    目录，除非同时注入了 user_home/environ。
    """
    candidates: list[Path] = []

    def add(path) -> None:
        if path is None:
            return
        try:
            candidate = Path(path)
        except (TypeError, ValueError):
            return
        if candidate not in candidates:
            candidates.append(candidate)

    if primary is not None:
        add(primary)
    elif not injected:
        add(_known_folder_desktop())

    if user_home is not None or environ is not None or not injected:
        home = None
        if user_home is not None:
            home = Path(user_home)
        elif not injected:
            try:
                home = Path.home()
            except (OSError, RuntimeError):
                home = None
        env = environ if environ is not None else (os.environ if not injected else {})
        if home is not None:
            add(home / "Desktop")
            add(home / "桌面")
        for key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
            value = env.get(key) if env else None
            if value:
                add(Path(value) / "Desktop")
                add(Path(value) / "桌面")
        if home is not None:
            add(home / "OneDrive" / "Desktop")
            add(home / "OneDrive" / "桌面")
            try:
                for onedrive in sorted(home.glob("OneDrive*")):
                    if onedrive.is_dir():
                        add(onedrive / "Desktop")
                        add(onedrive / "桌面")
            except OSError:
                pass
    return candidates


def _known_folder_desktop() -> Path | None:
    """用 Windows 已知文件夹 API 拿桌面，桌面被 OneDrive 重定向也准。"""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from uuid import UUID

        # FOLDERID_Desktop，微软文档里的固定编号。
        folder_id = ctypes.create_string_buffer(
            UUID("{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}").bytes_le, 16
        )
        path_ptr = ctypes.c_wchar_p()
        result = ctypes.windll.shell32.SHGetKnownFolderPath(
            folder_id, 0, None, ctypes.byref(path_ptr)
        )
        if result != 0 or not path_ptr.value:
            return None
        try:
            return Path(path_ptr.value)
        finally:
            ctypes.windll.ole32.CoTaskMemFree(path_ptr)
    except Exception:
        return None


def _cookie_has_session(value) -> bool:
    """Cookie 里有没有 sessionid_ss 登录标记且值非空。"""
    if isinstance(value, dict):
        item = value.get(_SESSION_KEY)
        return bool(item is not None and str(item).strip())
    if isinstance(value, str):
        match = _SESSION_RE.search(value)
        return bool(match and match.group(1).strip())
    return False


def _read_settings(path: Path) -> dict | None:
    """读 settings.json，编码兜底：utf-8-sig → gb18030 → utf-16。

    读不懂返回 None（调用方据此不碰这个文件）。
    """
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    text = None
    for encoding in ("utf-8-sig", "gb18030", "utf-16"):
        try:
            text = raw.decode(encoding)
            break
        except (UnicodeDecodeError, LookupError):
            continue
    if text is None:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _fill_missing_cookie(
    exe_dir: Path, desktop_candidates: list[Path], home: Path
) -> None:
    """共享 Cookie 缺失/残缺时，从旧 Volume 只补 Cookie。

    来源只有命令行旧版在 exe 旁边、桌面上生成的 Volume，
    只读不写；只补 cookie / cookie_tiktok 两项，共享设置
    其余内容（保存账号、下载规则等）原样保留。共享设置
    已有带 sessionid_ss 的 Cookie 时直接返回，什么都不碰；
    共享设置读不懂时也不碰它，绝不覆盖界面版文件。
    """
    target = home / "Volume" / "settings.json"
    if target.is_file():
        current = _read_settings(target)
        if current is None:
            return  # 读不懂的设置不覆盖、不重置
    else:
        current = {}
    missing = [
        key
        for key in ("cookie", "cookie_tiktok")
        if not _cookie_has_session(current.get(key))
    ]
    if not missing:
        return
    sources = [exe_dir / "Volume" / "settings.json"] + [
        source
        for d in desktop_candidates
        for source in (
            d / APP_FOLDER_NAME / "Volume" / "settings.json",
            d / "Volume" / "settings.json",
        )
    ]
    try:
        target_resolved = target.resolve()
    except OSError:
        target_resolved = target
    seen = set()
    filled = False
    for source_path in sources:
        if not missing:
            break
        try:
            resolved = source_path.resolve()
        except OSError:
            continue
        if resolved == target_resolved or resolved in seen:
            continue
        seen.add(resolved)
        if not source_path.is_file():
            continue
        source = _read_settings(source_path)
        if source is None:
            continue
        for key in list(missing):
            if _cookie_has_session(source.get(key)):
                current[key] = source[key]
                missing.remove(key)
                filled = True
    if not filled:
        return  # 一项都没补上，不写文件（设置由原版按默认生成）
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        encoding = "utf-8-sig" if sys.platform == "win32" else "utf-8"
        with target.open("w", encoding=encoding) as f:
            json.dump(current, f, indent=4, ensure_ascii=False)
    except OSError:
        pass
