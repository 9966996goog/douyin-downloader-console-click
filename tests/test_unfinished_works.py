"""未完成作品列表与真报数测试。

原例：减一狗图文 7713612449118833961 文件 404 没下全，
以前只报编号、汇总还报失败 0 个。现在要进「未完成作品」
列表（作者-标题-链接），统计与汇总都带未完成数，
保存账号页可点开列表、点行用浏览器打开作品。
"""

import asyncio
import copy
from pathlib import Path
from types import SimpleNamespace

from src.application import main_terminal
from src.application.main_terminal import TikTok
from src.downloader.download import Downloader
from src.translation import switch_language

switch_language("zh_CN")

WORK_ID = "7713612449118833961"
TITLE = "男生不爱吃麻辣烫嘛？为什么女生都爱吃😃"


class FakeLogger:
    def __init__(self):
        self.lines = []

    def info(self, text, *args, **kwargs):
        self.lines.append(str(text))

    def warning(self, text, *args, **kwargs):
        self.lines.append(str(text))


class FakeRecorder:
    def __init__(self):
        self.updated = []
        self.deleted = []

    async def update_id(self, work_id, *args, **kwargs):
        self.updated.append(str(work_id))

    async def delete_id(self, work_id):
        self.deleted.append(str(work_id))


def make_downloader(existing=(), forbidden=()):
    dl = object.__new__(Downloader)
    dl.log = FakeLogger()
    dl.recorder = FakeRecorder()
    dl.record_source = ""
    dl.forbidden_works = set(forbidden)
    dl.unfinished_works = {}
    existing = {str(p) for p in existing}
    dl.file_exists_any_suffix = lambda p: str(p).replace("\\", "/") in existing
    return dl


def task(path, work_id=WORK_ID, show="【图集】x"):
    return (None, None, Path(path), show, work_id)


def record(dl, tasks, meta=None):
    return asyncio.run(
        dl._Downloader__record_completed_works(
            tasks,
            {WORK_ID: ("uid1", "减一狗")},
            meta or {WORK_ID: ("减一狗", TITLE)},
        )
    )


# ---------- 收集 ----------

def test_missing_file_goes_to_unfinished_with_author_title_url():
    dl = make_downloader(existing=["a/1.jpg"])
    result = record(dl, [task("a/1.jpg"), task("a/2.jpg")])
    assert result == [WORK_ID]
    assert dl.recorder.deleted == [WORK_ID]
    assert dl.recorder.updated == []
    work = dl.unfinished_works[WORK_ID]
    assert work["author"] == "减一狗"
    assert work["title"] == TITLE
    assert work["url"] == f"https://www.douyin.com/video/{WORK_ID}"
    assert work["reason"] == ""
    # 不再逐条只报编号刷屏
    assert dl.log.lines == []


def test_cover_missing_does_not_count_unfinished():
    dl = make_downloader(existing=["a/1.mp4"])
    result = record(
        dl,
        [task("a/1.mp4", show="【视频】x"), task("a/c.jpg", show="【封面】x")],
    )
    assert result == []
    assert dl.unfinished_works == {}
    assert dl.recorder.updated == [WORK_ID]


def test_forbidden_marked_platform_rejected():
    dl = make_downloader(forbidden={WORK_ID})
    record(dl, [task("a/1.jpg")])
    assert dl.unfinished_works[WORK_ID]["reason"] == "平台拒绝"


def test_accumulate_dedupe_and_remove_on_success():
    dl = make_downloader()
    record(dl, [task("a/1.jpg")])
    record(dl, [task("a/1.jpg")])  # 同一作品再失败，不重复列
    assert list(dl.unfinished_works) == [WORK_ID]
    other = "7715700368994290980"
    asyncio.run(
        dl._Downloader__record_completed_works(
            [task("b/1.mp4", work_id=other, show="【视频】y")],
            {other: ("uid1", "减一狗")},
            {other: ("减一狗", "依旧甜妹")},
        )
    )
    assert set(dl.unfinished_works) == {WORK_ID, other}  # 跨批累计
    dl.file_exists_any_suffix = lambda p: True
    record(dl, [task("a/1.jpg")])  # 这次下全了，移除
    assert list(dl.unfinished_works) == [other]


# ---------- 报数 ----------

def test_statistics_seventh_line_unfinished():
    dl = make_downloader()
    count = SimpleNamespace(
        downloaded_video=set(), skipped_video=set(range(58)),
        downloaded_image=set(), skipped_image=set(),
        downloaded_live=set(), skipped_live=set(), unfinished=1,
    )
    dl.statistics_count(count)
    assert dl.log.lines[-1] == "未完成作品 1 个"
    assert len(dl.log.lines) == 7
    count.unfinished = 0
    dl.log.lines.clear()
    dl.statistics_count(count)
    assert dl.log.lines[-1] == "未完成作品 0 个"


class FakeSettings:
    def __init__(self, data):
        self.data = copy.deepcopy(data)

    def read(self):
        return copy.deepcopy(self.data)

    def update(self, data):
        self.data = copy.deepcopy(data)


def make_engine(unfinished=None, accounts=None):
    engine = object.__new__(TikTok)
    engine.settings = FakeSettings({
        "accounts_urls": accounts if accounts is not None else [{
            "mark": "甲",
            "url": "https://www.douyin.com/user/MS4wLjABAAAAfakeA",
            "tab": "post", "earliest": "", "latest": "", "enable": True,
        }],
    })
    engine.console = SimpleNamespace(
        info=lambda text, **kw: None,
        input=lambda prompt="": "",
    )
    engine.logger = FakeLogger()
    engine.downloader = SimpleNamespace(unfinished_works=unfinished or {})
    engine.running = True
    engine.run_command = []
    return engine


def sample_work(**extra):
    work = {
        "id": WORK_ID, "author": "减一狗", "title": TITLE,
        "url": f"https://www.douyin.com/video/{WORK_ID}", "reason": "",
    }
    work.update(extra)
    return work


def test_summarize_reports_unfinished_and_prints_list():
    engine = make_engine({WORK_ID: sample_work()})
    count = SimpleNamespace(time=0, success=4, failed=0)
    engine._TikTok__summarize_results(count)
    assert "成功 4 个，失败 0 个，未完成作品 1 个" in engine.logger.lines[0]
    assert engine.logger.lines[1] == "未完成作品（1 个）："
    assert engine.logger.lines[2] == f"1. 减一狗 - {TITLE}"
    assert engine.logger.lines[3] == f"   https://www.douyin.com/video/{WORK_ID}"


def test_summarize_no_unfinished_no_list():
    engine = make_engine()
    count = SimpleNamespace(time=0, success=1, failed=0)
    engine._TikTok__summarize_results(count)
    assert "未完成作品 0 个" in engine.logger.lines[0]
    assert len(engine.logger.lines) == 1


def test_label_truncates_and_fallbacks():
    label = TikTok._unfinished_label(sample_work(title="题" * 60))
    assert label == "减一狗 - " + "题" * 40 + "…"
    label = TikTok._unfinished_label(sample_work(author="", title=""))
    assert label == f"作品{WORK_ID} - {WORK_ID}"
    label = TikTok._unfinished_label(sample_work(reason="平台拒绝"))
    assert label.endswith("（平台拒绝）")


# ---------- 可点入口 ----------

def choose_queue(monkeypatch, answers, seen):
    answers = list(answers)

    def fake_choose(title, options, console, separate=None):
        seen.append((title, list(options)))
        return answers.pop(0)

    monkeypatch.setattr(main_terminal, "choose", fake_choose)


def test_unfinished_entry_opens_work_in_browser(monkeypatch):
    seen = []
    # 保存账号页点「未完成作品（1 个）」→ 点第 1 行打开 → 返回 → 返回
    choose_queue(monkeypatch, ["4", "1", "2", "6"], seen)
    opened = []
    monkeypatch.setattr(
        main_terminal.webbrowser, "open", lambda url: opened.append(url)
    )
    engine = make_engine({WORK_ID: sample_work()})
    asyncio.run(engine.account_acquisition_interactive())
    assert seen[0][1] == [
        "甲", "下载全部主播", "粘贴链接下载",
        "未完成作品（1 个）", "删除主播", "返回",
    ]
    assert seen[1][0] == "未完成作品"
    assert seen[1][1] == [f"减一狗 - {TITLE}", "返回"]
    assert opened == [f"https://www.douyin.com/video/{WORK_ID}"]


def test_no_unfinished_no_entry(monkeypatch):
    seen = []
    choose_queue(monkeypatch, ["5"], seen)
    engine = make_engine()
    asyncio.run(engine.account_acquisition_interactive())
    assert seen[0][1] == [
        "甲", "下载全部主播", "粘贴链接下载", "删除主播", "返回",
    ]
