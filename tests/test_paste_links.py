"""粘贴入口认整段分享文字与作品链接（v4）。

两个用户原例一字不改做回归：
1. 主页分享整段，链接前后都有乱码；
2. 抖音极速版作品分享整段，短链跳单个作品、转作者。
短链跳转与详情接口全 mock，夹具不放真 Cookie。
"""

import asyncio

from src.link.extractor import Extractor
from src.link.requester import Requester
from test_saved_accounts import FakeLinks, base_data, entry, make_engine

# 用户原例一：主页分享整段（链接后面还跟乱码）
HOME_SHARE_TEXT = (
    "2- 长按复制此条消息，打开抖音搜索，查看TA的更多作品。 "
    "https://v.douyin.com/NR1r8J7mxnQ/ 5@3.com :5pm"
)
HOME_SHORT = "https://v.douyin.com/NR1r8J7mxnQ/"
# 已核实的真实最终地址（无参数主页）
HOME_FINAL = (
    "https://www.douyin.com/user/"
    "MS4wLjABAAAAJsZI7clANsJpjS5c3PrG3xTp3Ff48MOawqoB0yfYNoo"
)
HOME_SEC = "MS4wLjABAAAAJsZI7clANsJpjS5c3PrG3xTp3Ff48MOawqoB0yfYNoo"

# 用户原例二：作品分享整段，作者「减一狗」
WORK_SHARE_TEXT = (
    "7.92 08/25 yGV:/ :4pm Z@z.Gv 复制打开抖音极速版，"
    "看看【减一狗的作品】依旧甜妹  https://v.douyin.com/0FeGHS1S1tM/"
)
WORK_SHORT = "https://v.douyin.com/0FeGHS1S1tM/"
WORK_FINAL = (
    "https://www.douyin.com/video/7715700368994290980"
    "?previous_page=app_code_link"
)


def paste_engine(text, mapping, author=None):
    engine = make_engine(
        base_data([entry(url="")]),
        inputs=[text],
        links=FakeLinks(mapping),
    )

    async def handle(links, tiktok=False):
        engine.dealt.append(("paste", list(links)))

    engine._TikTok__account_detail_handle = handle
    if author is not None:
        async def fetch_author(detail_id):
            engine.dealt.append(("author", detail_id))
            return author

        engine._fetch_detail_author = fetch_author
    return engine


# ---------- 整段抠链接 ----------

def test_extract_urls_from_original_share_texts():
    assert Requester.extract_urls(HOME_SHARE_TEXT) == [HOME_SHORT]
    assert Requester.extract_urls(WORK_SHARE_TEXT) == [WORK_SHORT]


def test_extract_urls_chinese_and_punctuation_boundaries():
    # 链接后面直接跟中文、标点、括号，都不能吞进链接
    assert Requester.extract_urls(
        "看看https://v.douyin.com/abc123/复制打开抖音"
    ) == ["https://v.douyin.com/abc123/"]
    assert Requester.extract_urls(
        "链接：https://www.douyin.com/video/7715700368994290980"
        "?previous_page=app_code_link。后面还有字"
    ) == [
        "https://www.douyin.com/video/7715700368994290980"
        "?previous_page=app_code_link"
    ]
    assert Requester.extract_urls(
        "(https://www.douyin.com/user/MS4wLjABAAAAfakeA)"
    ) == ["https://www.douyin.com/user/MS4wLjABAAAAfakeA"]
    assert Requester.extract_urls("没有链接的一句话") == []


# ---------- 分类 ----------

def test_classify_home_and_work_urls():
    extractor = object.__new__(Extractor)
    assert extractor.classify(HOME_FINAL) == ("user", HOME_SEC)
    assert extractor.classify(
        "https://www.iesdouyin.com/share/user/MS4wLjABAAAAfakeA"
    ) == ("user", "MS4wLjABAAAAfakeA")
    assert extractor.classify(
        "https://www.iesdouyin.com/share/user/MS4wLjABAAAAfakeA?from=share"
    ) == ("user", "MS4wLjABAAAAfakeA")
    assert extractor.classify(WORK_FINAL) == (
        "detail", "7715700368994290980"
    )
    assert extractor.classify(
        "https://www.douyin.com/note/7715700368994290980"
    ) == ("detail", "7715700368994290980")
    assert extractor.classify(
        "https://www.iesdouyin.com/share/video/7715700368994290980"
    ) == ("detail", "7715700368994290980")
    assert extractor.classify("https://example.com/x") == (None, "")


# ---------- 短链跳转：状态码不正常也用最终地址 ----------

class FakeResponse:
    def __init__(self, url, status_code=200):
        self.url = url
        self.status_code = status_code


class FakeLogger:
    def info(self, *args, **kwargs):
        pass

    def warning(self, *args, **kwargs):
        pass

    def error(self, *args, **kwargs):
        pass


def make_requester(client):
    params = type("P", (), {
        "logger": FakeLogger(), "max_retry": 1, "timeout": 5,
    })()
    return Requester(
        params, client,
        {"User-Agent": "DesktopUA", "Cookie": "sessionid_ss=fake"},
    )


def test_resolve_uses_final_url_even_when_status_abnormal():
    class Client:
        async def get(self, url, headers=None):
            # 跳转已发生、最终页回 403：最终地址照用，不丢
            return FakeResponse(HOME_FINAL, status_code=403)

    requester = make_requester(Client())
    assert asyncio.run(requester.resolve_url(HOME_SHORT)) == HOME_FINAL


def test_resolve_falls_back_to_head_then_mobile_no_cookie():
    seen = []

    class Client:
        async def get(self, url, headers=None):
            seen.append(("GET", dict(headers or {})))
            if "Cookie" in (headers or {}):
                raise RuntimeError("被拦")
            return FakeResponse(HOME_FINAL)

        async def head(self, url, headers=None):
            seen.append(("HEAD", dict(headers or {})))
            raise RuntimeError("被拦")

    requester = make_requester(Client())
    assert asyncio.run(requester.resolve_url(HOME_SHORT)) == HOME_FINAL
    # 第三次是不带 Cookie 的手机身份
    method, headers = seen[-1]
    assert method == "GET"
    assert "Cookie" not in headers
    assert "iPhone" in headers["User-Agent"]


def test_resolve_short_link_never_leaves_short_host_returns_none():
    class Client:
        async def get(self, url, headers=None):
            return FakeResponse(url, status_code=403)

        async def head(self, url, headers=None):
            return FakeResponse(url, status_code=403)

    requester = make_requester(Client())
    assert asyncio.run(requester.resolve_url(HOME_SHORT)) is None


# ---------- 粘贴流程：两个原例 ----------

def test_paste_original_home_share_text_saves_and_downloads():
    engine = paste_engine(HOME_SHARE_TEXT, {HOME_SHORT: HOME_FINAL})
    asyncio.run(engine._paste_new_account())
    saved = engine.settings.data["accounts_urls"]
    assert len(saved) == 1
    assert saved[0]["url"] == HOME_FINAL
    assert engine.dealt == [("paste", [HOME_SEC])]


def test_paste_original_work_share_text_turns_into_author():
    engine = paste_engine(
        WORK_SHARE_TEXT,
        {WORK_SHORT: WORK_FINAL},
        author=(HOME_SEC, "减一狗"),
    )
    asyncio.run(engine._paste_new_account())
    saved = engine.settings.data["accounts_urls"]
    assert len(saved) == 1
    assert saved[0]["url"] == HOME_FINAL
    assert saved[0]["mark"] == "减一狗"
    assert any(
        "认出作品，作者：减一狗" in line for line in engine.logger.lines
    )
    # 下的是这个账号的作品，不是只下这一个作品
    assert ("paste", [HOME_SEC]) in engine.dealt


def test_paste_direct_work_links():
    for text in (
        "看看 https://www.douyin.com/video/7715700368994290980 好看",
        "https://www.douyin.com/note/7715700368994290980。",
        "分享 https://www.iesdouyin.com/share/slides/7715700368994290980/ 给你",
    ):
        engine = paste_engine(text, {}, author=(HOME_SEC, "减一狗"))
        asyncio.run(engine._paste_new_account())
        assert ("paste", [HOME_SEC]) in engine.dealt, text
        assert engine.settings.data["accounts_urls"][0]["mark"] == "减一狗"


def test_paste_mixed_links_dedupes():
    text = (
        f"{HOME_SHARE_TEXT} 还有这个 "
        "https://www.douyin.com/video/7715700368994290980 "
        "和 https://www.douyin.com/user/MS4wLjABAAAAfakeB"
    )
    engine = paste_engine(
        text, {HOME_SHORT: HOME_FINAL}, author=(HOME_SEC, "减一狗")
    )
    asyncio.run(engine._paste_new_account())
    paste_calls = [d for d in engine.dealt if d[0] == "paste"]
    assert paste_calls == [("paste", [HOME_SEC, "MS4wLjABAAAAfakeB"])]
    assert len(engine.settings.data["accounts_urls"]) == 2


# ---------- 报错分阶段 ----------

def test_paste_author_lookup_failure_message():
    engine = paste_engine(
        WORK_SHARE_TEXT, {WORK_SHORT: WORK_FINAL}, author=("", "")
    )
    asyncio.run(engine._paste_new_account())
    assert any(
        "认出是作品，但没查到作者" in line
        for line in engine.logger.lines
    )
    assert not any("没认出" in line for line in engine.logger.lines)
    assert engine.dealt == [("author", "7715700368994290980")]


def test_paste_short_link_failure_message():
    engine = paste_engine(HOME_SHARE_TEXT, {HOME_SHORT: None})
    asyncio.run(engine._paste_new_account())
    assert any("短链没打开" in line for line in engine.logger.lines)
    assert engine.dealt == []


def test_paste_unrecognized_url_message():
    engine = paste_engine("看看这个 https://example.com/x 复制打开", {})
    asyncio.run(engine._paste_new_account())
    assert any(
        "没认出这是主页或作品链接" in line
        for line in engine.logger.lines
    )


def test_paste_no_url_message():
    engine = paste_engine("随便一句话，没有链接", {})
    asyncio.run(engine._paste_new_account())
    assert any("没认出链接" in line for line in engine.logger.lines)
