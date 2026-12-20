"""共用文件夹解析测试：与界面点击版同一个桌面文件夹，
已有设置绝不覆盖，旧 Volume 只补 Cookie。"""

import json
from pathlib import Path

from src.app_paths import APP_FOLDER_NAME, app_home

FAKE_COOKIE = "sessionid_ss=fake-session-value; other=1"


def write_settings(volume: Path, data: dict) -> Path:
    volume.mkdir(parents=True, exist_ok=True)
    path = volume / "settings.json"
    path.write_text(
        json.dumps(data, indent=4, ensure_ascii=False), encoding="utf-8-sig"
    )
    return path


def read_settings(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def test_exe_elsewhere_uses_desktop_shared_folder(tmp_path):
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    exe_dir = tmp_path / "Downloads"
    exe_dir.mkdir()
    home = app_home(exe_dir=exe_dir, desktop=desktop, environ={})
    assert home == desktop / APP_FOLDER_NAME
    assert home.is_dir()


def test_onedrive_desktop_candidate(tmp_path):
    user_home = tmp_path / "user"
    onedrive_desktop = user_home / "OneDrive" / "Desktop"
    onedrive_desktop.mkdir(parents=True)
    exe_dir = tmp_path / "elsewhere"
    exe_dir.mkdir()
    home = app_home(
        exe_dir=exe_dir,
        user_home=user_home,
        environ={"OneDrive": str(user_home / "OneDrive")},
    )
    # 用户目录 Desktop 不存在，OneDrive 桌面真实存在，建在那里
    assert home == onedrive_desktop / APP_FOLDER_NAME


def test_existing_shared_folder_wins_and_settings_untouched(tmp_path):
    desktop = tmp_path / "Desktop"
    shared = desktop / APP_FOLDER_NAME
    settings = write_settings(
        shared / "Volume",
        {
            "cookie": FAKE_COOKIE,
            "accounts_urls": [
                {"mark": "甲", "url": "https://www.douyin.com/user/AAA",
                 "tab": "post", "earliest": "", "latest": "", "enable": True}
            ],
            "album_threshold": 5,
        },
    )
    before = settings.read_bytes()
    exe_dir = tmp_path / "Downloads"
    # 旧 Volume 有另一份 Cookie，也不能覆盖共享的
    write_settings(exe_dir / "Volume", {"cookie": "sessionid_ss=old-value"})
    home = app_home(exe_dir=exe_dir, desktop=desktop, environ={})
    assert home == shared
    assert settings.read_bytes() == before


def test_shared_missing_created_new(tmp_path):
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    exe_dir = tmp_path / "Downloads"
    exe_dir.mkdir()
    home = app_home(exe_dir=exe_dir, desktop=desktop, environ={})
    assert home == desktop / APP_FOLDER_NAME
    assert home.is_dir()
    # 没旧 Cookie 可补时不写 settings，留给原版按默认生成
    assert not (home / "Volume" / "settings.json").exists()
    # 不写诊断日志等新文件进共享文件夹
    assert list(home.iterdir()) == []


def test_old_volume_only_fills_cookie(tmp_path):
    desktop = tmp_path / "Desktop"
    shared = desktop / APP_FOLDER_NAME
    settings = write_settings(
        shared / "Volume",
        {
            "cookie": "",
            "accounts_urls": [
                {"mark": "甲", "url": "https://www.douyin.com/user/AAA",
                 "tab": "post", "earliest": "", "latest": "", "enable": True}
            ],
            "album_threshold": 5,
            "dark_mode": True,
        },
    )
    exe_dir = tmp_path / "Downloads"
    write_settings(
        exe_dir / "Volume",
        {"cookie": FAKE_COOKIE, "album_threshold": 99,
         "accounts_urls": []},
    )
    home = app_home(exe_dir=exe_dir, desktop=desktop, environ={})
    assert home == shared
    data = read_settings(settings)
    assert data["cookie"] == FAKE_COOKIE
    # 只补 Cookie：保存账号、下载规则、界面版字段原样
    assert data["accounts_urls"][0]["mark"] == "甲"
    assert data["album_threshold"] == 5
    assert data["dark_mode"] is True


def test_desktop_old_volume_fills_cookie_when_shared_missing(tmp_path):
    # 用户现状：exe 在桌面，旧 Volume 在桌面，共享文件夹还没建
    desktop = tmp_path / "Desktop"
    write_settings(desktop / "Volume", {"cookie": FAKE_COOKIE})
    home = app_home(exe_dir=desktop, desktop=desktop, environ={})
    assert home == desktop / APP_FOLDER_NAME
    data = read_settings(home / "Volume" / "settings.json")
    assert data == {"cookie": FAKE_COOKIE}
    # 旧 Volume 原样留着，不搬不删
    assert (desktop / "Volume" / "settings.json").exists()


def test_partial_cookie_filled_but_valid_not_overwritten(tmp_path):
    desktop = tmp_path / "Desktop"
    shared = desktop / APP_FOLDER_NAME
    settings = write_settings(
        shared / "Volume", {"cookie": "other=1", "cookie_tiktok": FAKE_COOKIE}
    )
    exe_dir = tmp_path / "Downloads"
    write_settings(
        exe_dir / "Volume",
        {"cookie": FAKE_COOKIE, "cookie_tiktok": "sessionid_ss=tiktok-old"},
    )
    app_home(exe_dir=exe_dir, desktop=desktop, environ={})
    data = read_settings(settings)
    assert data["cookie"] == FAKE_COOKIE
    # cookie_tiktok 本来有效，绝不覆盖
    assert data["cookie_tiktok"] == FAKE_COOKIE


def test_unreadable_shared_settings_not_touched(tmp_path):
    desktop = tmp_path / "Desktop"
    shared = desktop / APP_FOLDER_NAME
    volume = shared / "Volume"
    volume.mkdir(parents=True)
    settings = volume / "settings.json"
    settings.write_text("{不是JSON", encoding="utf-8")
    exe_dir = tmp_path / "Downloads"
    write_settings(exe_dir / "Volume", {"cookie": FAKE_COOKIE})
    app_home(exe_dir=exe_dir, desktop=desktop, environ={})
    assert settings.read_text(encoding="utf-8") == "{不是JSON"


def test_d_drive_old_folder_wins_over_desktop(tmp_path):
    # 用户把桌面旧文件夹整个移到 D 盘：认 D 盘那份旧的
    desktop = tmp_path / "Desktop"
    write_settings(
        desktop / APP_FOLDER_NAME / "Volume",
        {"cookie": "sessionid_ss=desktop-value"},
    )
    d_drive = tmp_path / "D"
    d_home = d_drive / APP_FOLDER_NAME
    settings = write_settings(
        d_home / "Volume",
        {
            "cookie": FAKE_COOKIE,
            "accounts_urls": [
                {"mark": "甲", "url": "https://www.douyin.com/user/AAA",
                 "tab": "post", "earliest": "", "latest": "", "enable": True}
            ],
        },
    )
    before = settings.read_bytes()
    exe_dir = tmp_path / "Downloads"
    exe_dir.mkdir()
    home = app_home(
        exe_dir=exe_dir, desktop=desktop, environ={}, d_drive=d_drive
    )
    assert home == d_home
    assert settings.read_bytes() == before


def test_d_drive_default_created_when_no_old_folder(tmp_path):
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    d_drive = tmp_path / "D"
    d_drive.mkdir()
    exe_dir = tmp_path / "Downloads"
    exe_dir.mkdir()
    home = app_home(
        exe_dir=exe_dir, desktop=desktop, environ={}, d_drive=d_drive
    )
    assert home == d_drive / APP_FOLDER_NAME
    assert home.is_dir()
    assert not (desktop / APP_FOLDER_NAME).exists()


def test_desktop_old_folder_copied_to_d_drive_first_run(tmp_path):
    # 还没移：第一次运行把桌面旧文件夹复制到 D 盘，原件不删
    desktop = tmp_path / "Desktop"
    write_settings(
        desktop / APP_FOLDER_NAME / "Volume", {"cookie": FAKE_COOKIE}
    )
    d_drive = tmp_path / "D"
    d_drive.mkdir()
    exe_dir = tmp_path / "Downloads"
    exe_dir.mkdir()
    home = app_home(
        exe_dir=exe_dir, desktop=desktop, environ={}, d_drive=d_drive
    )
    assert home == d_drive / APP_FOLDER_NAME
    data = read_settings(home / "Volume" / "settings.json")
    assert data == {"cookie": FAKE_COOKIE}
    assert (desktop / APP_FOLDER_NAME / "Volume" / "settings.json").exists()


def test_no_d_drive_falls_back_to_desktop(tmp_path):
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    exe_dir = tmp_path / "Downloads"
    exe_dir.mkdir()
    home = app_home(
        exe_dir=exe_dir,
        desktop=desktop,
        environ={},
        d_drive=tmp_path / "不存在的D盘",
    )
    assert home == desktop / APP_FOLDER_NAME
