"""v6：下载规则一页点选、点完立即保存、随时返回；删切换语言。

规则页不再五问顺序问答：每一项一行带当前值，点一下切换
并立即落盘，最后一项「返回」随时退。主菜单删「切换语言」，
旧设置存了英文打开自动切回中文。
"""

import asyncio
from types import SimpleNamespace

import importlib

app_module = importlib.import_module("src.application.TikTokDownloader")
TikTokDownloader = app_module.TikTokDownloader


class FakeConsole:
    def __init__(self):
        self.printed = []
        self.warnings = []
        self.inputs = []

    def print(self, *args, **kwargs):
        self.printed.append(" ".join(str(a) for a in args))

    def warning(self, text):
        self.warnings.append(text)

    def input(self, prompt=""):
        return self.inputs.pop(0)


class FakeSettings:
    def __init__(self, data=None):
        self.data = dict(data or {"split": "-", "cookie": "keep-me"})
        self.updates = []

    def read(self):
        return dict(self.data)

    def update(self, data, quiet=False):
        self.data = dict(data)
        self.updates.append((dict(data), quiet))


def make_app():
    app = object.__new__(TikTokDownloader)
    app.console = FakeConsole()
    app.settings = FakeSettings()
    app.parameter = SimpleNamespace(
        album_threshold=2,
        live_folder_music=True,
        video_root_mode=True,
        folder_show_date=True,
        folder_show_type=True,
        folder_show_title=False,
        folder_show_id=False,
        file_show_date=True,
        file_show_type=True,
        file_show_author=True,
        file_show_title=True,
        file_show_id=False,
    )
    app.check_calls = 0

    async def fake_check_settings(restart=True):
        app.check_calls += 1

    app.check_settings = fake_check_settings
    return app


def run_rules(app, monkeypatch, picks, choose_pick=None):
    """picks 依次是规则页每次点选的返回值；记录每页的行。"""
    pages = []
    queue = list(picks)

    def fake_clickable(console, lines, prompt="", **kwargs):
        pages.append([line.text for line in lines])
        return queue.pop(0)

    monkeypatch.setattr(app_module, "clickable_lines", fake_clickable)
    if choose_pick is not None:
        monkeypatch.setattr(
            app_module,
            "choose",
            lambda title, options, console: choose_pick,
        )
    asyncio.run(app.download_rules_setting())
    return pages


def test_rules_page_one_page_sixteen_lines_with_return(monkeypatch):
    app = make_app()
    pages = run_rules(app, monkeypatch, ["13"])
    assert len(pages) == 1
    page = pages[0]
    # 16 行：标题+3 存法+文件夹组(标题+4)+文件名组(标题+5)+返回
    assert len(page) == 16
    assert "下载规则设置" in page[0]
    assert "1. 图片作品：2 张及以上" in page[1]
    assert "2. 实况作品：单独建文件夹" in page[2]
    assert "3. 视频作品：放根目录" in page[3]
    assert "文件夹名包含（示例：2024-10-01-实况）" in page[4]
    assert page[5].strip() == "4. 发布日期：开"
    assert page[7].strip() == "6. 作品标题：关"
    assert "文件名包含（示例：" in page[9]
    assert page[12].strip() == "10. 作者：开"
    assert page[15].strip() == "13. 返回"


def test_toggle_saves_immediately_and_example_refreshes(monkeypatch):
    app = make_app()
    saved_at_second_page = []
    pages = []
    queue = ["6", "13"]  # 点文件夹名「作品标题」关->开，再返回

    def fake_clickable(console, lines, prompt="", **kwargs):
        pages.append([line.text for line in lines])
        if len(pages) == 2:
            # 第二页出现时，第一下改动必须已经落盘
            saved_at_second_page.append(
                app.settings.data.get("folder_show_title")
            )
        return queue.pop(0)

    monkeypatch.setattr(app_module, "clickable_lines", fake_clickable)
    asyncio.run(app.download_rules_setting())
    assert saved_at_second_page == [True]
    assert app.settings.data["folder_show_title"] is True
    assert app.parameter.folder_show_title is True
    # 其他字段不被覆盖
    assert app.settings.data["cookie"] == "keep-me"
    # 示例随改动刷新，第二页示例带上标题
    assert "某个作品的标题" in pages[1][4]
    assert pages[1][7].strip() == "6. 作品标题：开"
    # 退出时统一重建一次参数并报已保存
    assert app.check_calls == 1
    assert any("已保存" in line for line in app.console.printed)


def test_live_and_video_toggle(monkeypatch):
    app = make_app()
    pages = run_rules(app, monkeypatch, ["2", "3", "13"])
    assert app.settings.data["live_folder_music"] is False
    assert app.settings.data["video_root_mode"] is False
    assert "2. 实况作品：放根目录" in pages[1][2]
    assert "3. 视频作品：单独建文件夹" in pages[2][3]


def test_threshold_sublist(monkeypatch):
    app = make_app()
    run_rules(app, monkeypatch, ["1", "13"], choose_pick="3")
    assert app.settings.data["album_threshold"] == 3
    assert app.parameter.album_threshold == 3


def test_threshold_sublist_return_keeps_value(monkeypatch):
    app = make_app()
    run_rules(app, monkeypatch, ["1", "13"], choose_pick="6")
    assert app.settings.updates == []
    assert app.check_calls == 0


def test_return_immediately_writes_nothing(monkeypatch):
    app = make_app()
    run_rules(app, monkeypatch, ["13"])
    assert app.settings.updates == []
    assert app.check_calls == 0
    assert app.settings.data == {"split": "-", "cookie": "keep-me"}


def test_empty_enter_and_q_return(monkeypatch):
    for pick in ("", "q"):
        app = make_app()
        run_rules(app, monkeypatch, [pick])
        assert app.settings.updates == []


def test_invalid_pick_warns_and_stays(monkeypatch):
    app = make_app()
    pages = run_rules(app, monkeypatch, ["99", "13"])
    assert len(pages) == 2
    assert app.console.warnings
    assert app.settings.updates == []


def test_disclaimer_forces_chinese_from_old_english():
    app = object.__new__(TikTokDownloader)
    app.option = {"Language": "en_US"}
    app.config = {"Disclaimer": 1}
    updated = []

    async def fake_update_option_data(key, value):
        updated.append((key, value))

    app.database = SimpleNamespace(
        update_option_data=fake_update_option_data,
        update_config_data=fake_update_option_data,
    )
    languages = []
    app.set_language = staticmethod(languages.append)
    assert asyncio.run(app.disclaimer()) is True
    assert app.option["Language"] == "zh_CN"
    assert ("Language", "zh_CN") in updated
    assert languages == ["zh_CN"]


def test_delete_author_keyword_q_returns():
    app = object.__new__(TikTokDownloader)
    app.console = FakeConsole()
    app.console.inputs = ["q"]
    app.config = {"Record": 1}

    async def fake_list_authors():
        return [("uid1", "作者甲", "账号作品", 3)]

    app.recorder = SimpleNamespace(list_authors=fake_list_authors)
    asyncio.run(app.delete_author_ids())
    # 输 q 直接返回，不进选作者名单、不删任何记录
    assert app.console.inputs == []
