"""保存账号流程测试：与界面点击版同一份 accounts_urls，
列表点选单下/全部/删除/返回、粘贴自动保存去重补备注、
停用语义、设置格式往返互通。账号链接全是假的。"""

import asyncio
import copy
import sqlite3

import pytest

from src.application import main_terminal
from src.application.main_terminal import TikTok, _account_key
from src.manager.database import Database, is_database_locked

URL_A = "https://www.douyin.com/user/MS4wLjABAAAAfakeA"
URL_B = "https://www.douyin.com/user/MS4wLjABAAAAfakeB"


def entry(mark="", url=URL_A, enable=True, **extra):
    data = {
        "mark": mark,
        "url": url,
        "tab": "post",
        "earliest": "",
        "latest": "",
        "enable": enable,
    }
    data.update(extra)
    return data


class FakeSettings:
    def __init__(self, data):
        self.data = copy.deepcopy(data)
        self.writes = 0

    def read(self):
        return copy.deepcopy(self.data)

    def update(self, data):
        self.writes += 1
        self.data = copy.deepcopy(data)


class FakeLogger:
    def __init__(self):
        self.lines = []

    def info(self, text):
        self.lines.append(str(text))

    def warning(self, text):
        self.lines.append(str(text))

    def error(self, text):
        self.lines.append(str(text))


class FakeConsole:
    def __init__(self, inputs=()):
        self.inputs = list(inputs)
        self.printed = []

    def info(self, text, **kwargs):
        self.printed.append(str(text))

    def print(self, *args, **kwargs):
        self.printed.append(str(args[0]) if args else "")

    def input(self, prompt="", **kwargs):
        return self.inputs.pop(0)


class FakeLinks:
    """mapping: 原链接 -> 跳转后最终地址（None 表示短链没打开）。
    没给映射的链接按原样返回，分类走真正则。"""

    def __init__(self, mapping=None):
        self.mapping = mapping or {}

    @staticmethod
    def extract_urls(text):
        from src.link.requester import Requester

        return Requester.extract_urls(text)

    @staticmethod
    def classify(url):
        from src.link.extractor import Extractor

        return object.__new__(Extractor).classify(url)

    async def resolve_url(self, url, proxy=None):
        return self.mapping.get(url, url)


def make_engine(data, inputs=(), links=None):
    engine = object.__new__(TikTok)
    engine.settings = FakeSettings(data)
    engine.console = FakeConsole(inputs)
    engine.logger = FakeLogger()
    engine.links = links or FakeLinks()
    engine.accounts = []
    engine.parameter = type("P", (), {"accounts_urls": []})()
    engine.running = True
    engine.run_command = []
    engine.dealt = []
    engine.batch_calls = 0

    async def deal(index, sec_user_id="", tiktok=False, **kwargs):
        engine.dealt.append((index, sec_user_id, kwargs))
        return True

    async def batch(*args):
        engine.batch_calls += 1

    async def check(url, tiktok=False):
        return url.rsplit("/", 1)[-1]

    async def info(tiktok=False, sec_user_id=""):
        return {"nickname": f"昵称{sec_user_id[-1]}"}

    engine.deal_account_detail = deal
    engine.account_detail_batch = batch
    engine.check_sec_user_id = check
    engine.get_user_info_data = info
    return engine


def base_data(accounts):
    return {
        "cookie": "sessionid_ss=fake",
        "album_threshold": 5,
        "dark_mode": True,
        "accounts_urls": accounts,
    }


def choose_queue(monkeypatch, answers, seen=None):
    answers = list(answers)

    def fake_choose(title, options, console, separate=None):
        if seen is not None:
            seen.append((title, list(options), separate))
        return answers.pop(0)

    monkeypatch.setattr(main_terminal, "choose", fake_choose)


# ---------- 列表与单下 ----------

def test_list_saved_accounts_gui_format():
    engine = make_engine(base_data([
        entry(mark="甲", url=URL_A),
        entry(mark="", url="", enable=True),          # 默认空条不算
        entry(mark="乙", url=URL_B, enable=False),
        "不是字典的条目",
    ]))
    rows = engine.list_saved_accounts()
    assert [(r["mark"], r["url"], r["enable"]) for r in rows] == [
        ("甲", URL_A, True),
        ("乙", URL_B, False),
    ]


def test_click_one_downloads_that_account(monkeypatch):
    seen = []
    choose_queue(monkeypatch, ["2", "6"], seen)  # 点乙，再点返回
    engine = make_engine(base_data([
        entry(mark="甲", url=URL_A),
        entry(mark="乙", url=URL_B, earliest="2026-01-01"),
    ]))
    asyncio.run(engine.account_acquisition_interactive())
    assert seen[0][0] == "保存账号"
    assert seen[0][1] == [
        "甲", "乙", "粘贴链接下载", "下载全部主播", "删除主播", "返回",
    ]
    assert seen[0][2] == (2,)
    assert len(engine.dealt) == 1
    index, sec, kwargs = engine.dealt[0]
    assert sec == "MS4wLjABAAAAfakeB"
    assert kwargs["mark"] == "乙"
    assert kwargs["earliest"] == "2026-01-01"


def test_click_disabled_one_enables_and_downloads(monkeypatch):
    choose_queue(monkeypatch, ["1", "5"])
    engine = make_engine(base_data([entry(mark="甲", url=URL_A, enable=False)]))
    asyncio.run(engine.account_acquisition_interactive())
    saved = engine.settings.data["accounts_urls"][0]
    assert saved["enable"] is True
    assert len(engine.dealt) == 1
    assert any("已启用并开始下载" in line for line in engine.logger.lines)


def test_empty_list_paste_or_return(monkeypatch):
    seen = []
    choose_queue(monkeypatch, ["2"], seen)
    engine = make_engine(base_data([entry(url="")]))
    asyncio.run(engine.account_acquisition_interactive())
    assert seen[0][1] == ["粘贴链接下载", "返回"]
    assert "还没有保存账号。" in engine.console.printed
    assert engine.dealt == []


# ---------- 下载全部与停用 ----------

def test_download_all_skips_disabled_and_reports(monkeypatch):
    choose_queue(monkeypatch, ["4", "6"])  # 全部（粘贴在前），再返回
    engine = make_engine(base_data([
        entry(mark="甲", url=URL_A),
        entry(mark="乙", url=URL_B, enable=False),
    ]))
    asyncio.run(engine.account_acquisition_interactive())
    assert engine.batch_calls == 1
    # 同步到引擎的只有启用的
    assert [a.url for a in engine.accounts] == [URL_A]
    assert [a.url for a in engine.parameter.accounts_urls] == [URL_A]
    assert any("停用状态，这次跳过：乙" in line for line in engine.logger.lines)


def test_download_all_all_disabled_downloads_nothing():
    engine = make_engine(base_data([
        entry(mark="甲", url=URL_A, enable=False),
        entry(mark="乙", url=URL_B, enable=False),
    ]))
    asyncio.run(engine._download_saved_all())
    assert engine.batch_calls == 0
    assert any("都是停用状态，这次没有下载" in line
               for line in engine.logger.lines)


# ---------- 删除 ----------

def test_delete_via_second_list_then_back(monkeypatch):
    seen = []
    choose_queue(monkeypatch, ["5", "1", "5"], seen)  # 删除→删甲→返回
    engine = make_engine(base_data([
        entry(mark="甲", url=URL_A),
        entry(mark="乙", url=URL_B),
    ]))
    asyncio.run(engine.account_acquisition_interactive())
    assert seen[1][0] == "删除主播"
    assert seen[1][1] == ["甲", "乙", "返回"]
    saved = engine.settings.data["accounts_urls"]
    assert [item["mark"] for item in saved] == ["乙"]
    # 其他设置字段原样
    assert engine.settings.data["album_threshold"] == 5
    assert engine.settings.data["dark_mode"] is True


# ---------- 粘贴新链接：自动保存、去重、补备注 ----------

def test_paste_share_text_auto_saves_and_fills_mark(monkeypatch):
    choose_queue(monkeypatch, ["1", "5"])  # 空列表→粘贴；回来后→返回
    share = f"看看这个主播 https://v.douyin.com/fake/ 复制打开"
    engine = make_engine(
        base_data([entry(url="")]),
        inputs=[share],
        links=FakeLinks({"https://v.douyin.com/fake/": URL_A}),
    )

    async def handle(links, tiktok=False):
        engine.dealt.append(("paste", links))

    engine._TikTok__account_detail_handle = handle
    asyncio.run(engine.account_acquisition_interactive())
    saved = engine.settings.data["accounts_urls"]
    assert len(saved) == 1
    # 统一存主页链接，格式与界面版一致，备注自动补昵称
    assert saved[0]["url"] == URL_A
    assert saved[0]["mark"] == "昵称A"
    assert saved[0]["tab"] == "post"
    assert saved[0]["enable"] is True
    assert engine.dealt == [("paste", ["MS4wLjABAAAAfakeA"])]


def test_paste_existing_account_dedupes_and_keeps_mark():
    engine = make_engine(
        base_data([entry(mark="原备注", url=URL_A + "?from=share")]),
        inputs=[URL_A],
        links=FakeLinks(),
    )

    async def handle(links, tiktok=False):
        pass

    engine._TikTok__account_detail_handle = handle
    asyncio.run(engine._paste_new_account())
    saved = engine.settings.data["accounts_urls"]
    assert len(saved) == 1               # 同一主播不重复存
    assert saved[0]["mark"] == "原备注"   # 已有备注绝不覆盖
    assert any("已保存过" in line for line in engine.logger.lines)


def test_paste_unrecognized_not_saved():
    engine = make_engine(
        base_data([]), inputs=["随便一句话"], links=FakeLinks()
    )
    asyncio.run(engine._paste_new_account())
    assert engine.settings.data["accounts_urls"] == []
    assert any("没认出链接" in line
               for line in engine.logger.lines)


def test_account_key_matches_gui():
    assert _account_key(URL_A + "?a=1") == _account_key(URL_A + "/")
    assert _account_key("https://example.com/x/") == "https://example.com/x"


# ---------- 与界面版格式往返 ----------

def test_settings_roundtrip_preserves_gui_fields():
    gui_data = base_data([
        entry(mark="甲", url=URL_A, custom_field="界面版的字段"),
        entry(mark="乙", url=URL_B, enable=False),
    ])
    engine = make_engine(gui_data)
    # 命令行版存新账号，界面版字段一个不丢
    engine._store_saved_account(
        "https://www.douyin.com/user/MS4wLjABAAAAfakeC", mark="丙"
    )
    data = engine.settings.data
    assert data["dark_mode"] is True
    assert data["album_threshold"] == 5
    assert data["accounts_urls"][0]["custom_field"] == "界面版的字段"
    assert data["accounts_urls"][2] == {
        "mark": "丙",
        "url": "https://www.douyin.com/user/MS4wLjABAAAAfakeC",
        "tab": "post",
        "earliest": "",
        "latest": "",
        "enable": True,
    }
    # 界面版读法（list_saved_accounts 同口径）能读命令行版存的
    rows = engine.list_saved_accounts()
    assert [r["mark"] for r in rows] == ["甲", "乙", "丙"]
    assert rows[1]["enable"] is False


# ---------- 下载记录被占 ----------

def test_database_locked_plain_message(tmp_path):
    db_file = tmp_path / "DouK-Downloader.db"
    holder = sqlite3.connect(db_file)
    holder.execute("CREATE TABLE t (x)")
    holder.commit()
    holder.execute("BEGIN EXCLUSIVE")
    holder.execute("INSERT INTO t VALUES (1)")
    database = Database()
    database.file = db_file
    database.timeout = 0.2
    with pytest.raises(sqlite3.OperationalError) as excinfo:
        asyncio.run(database.__aenter__())
    assert is_database_locked(excinfo.value)
    # 没连上就关，不能再崩
    asyncio.run(database.close())
    holder.rollback()
    holder.close()


def test_live_and_mix_entries_removed():
    """直播/合集连入口带交互代码删掉，主菜单直达保存账号。"""
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    terminal = (root / "src/application/main_terminal.py").read_text(
        encoding="utf-8"
    )
    app = (root / "src/application/TikTokDownloader.py").read_text(
        encoding="utf-8"
    )
    for gone in (
        "live_interactive", "mix_interactive", "deal_mix_detail",
        "get_live_data", "show_live", "获取直播拉流地址",
        "批量下载合集作品", "请选择合集链接来源",
    ):
        assert gone not in terminal, gone
    assert "终端交互模式" not in app
    assert '(_("批量下载账号作品"), self.complete)' in app
    assert not hasattr(TikTok, "live_interactive")
    assert not hasattr(TikTok, "mix_interactive")
