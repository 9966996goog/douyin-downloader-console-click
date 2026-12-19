"""攒字回归测试：等待点选期间后台线程的输出不能插进菜单。

真机 bug（v1）：粘贴完 Cookie 回主菜单，后台参数更新线程的
绿字「正在更新抖音参数，请稍等...」插在菜单标题与第 1 项、
第 1 项与第 2 项之间，行数对不上，点击退回键盘失效。
修法：ColorfulConsole.hold_output() 期间其他线程的输出先攒着，
选完按原顺序、原颜色补打；后台线程本身不被卡住。
"""

import re
import threading
from io import StringIO
from pathlib import Path

import pytest
from rich.text import Text

from src.custom import INFO, PROMPT
from src.tools.click_input import ClickLine, clickable_lines
from src.tools.console import ColorfulConsole

from test_click_input import FakeBackend

ANSI = re.compile(r"\x1b\[[0-9;]*m")


def make_console():
    return ColorfulConsole(
        file=StringIO(), width=80, force_terminal=True,
        legacy_windows=False,
    )


def plain(console):
    return ANSI.sub("", console.file.getvalue())


def bg_print(console, text, style=INFO):
    """在另一个线程里打一行并等它打完（模拟后台更新线程）。"""
    thread = threading.Thread(
        target=lambda: console.print(text, style=style)
    )
    thread.start()
    thread.join(timeout=5)
    assert not thread.is_alive(), "后台线程被攒字卡住了"


def main_menu_lines():
    """v6 主菜单 7 项（分隔线在第 2、6 项后），与 choose() 打印一致。"""
    items = [
        "从剪贴板读取 Cookie (抖音)",
        "批量下载账号作品",
        "禁用作品下载记录",
        "删除作者下载记录",
        "启用运行日志记录",
        "检查程序版本更新",
        "下载规则设置",
    ]
    lines = [ClickLine("DouK-Downloader 功能选项:", style=PROMPT)]
    for i, item in enumerate(items, start=1):
        lines.append(ClickLine(f"{i: >2d}. {item}", value=str(i), style=PROMPT))
        if i in (2, 6):
            lines.append(ClickLine("=" * 32, style=PROMPT))
    return lines


# ---------- 攒字机制本身 ----------

def test_hold_queues_background_and_flushes_in_order_with_color():
    console = make_console()
    with console.hold_output():
        console.print("菜单标题", style=PROMPT)
        bg_print(console, "正在更新抖音参数，请稍等...")
        bg_print(console, "抖音参数更新完毕！")
        # 攒着期间屏幕上只有主线程自己的字
        assert "正在更新" not in plain(console)
        console.print(" 1. 从剪贴板读取 Cookie (抖音)", style=PROMPT)
    out = plain(console)
    # 选完补打：顺序不变，且排在菜单之后
    assert out.index("菜单标题") < out.index(" 1. 从剪贴板")
    assert out.index(" 1. 从剪贴板") < out.index("正在更新抖音参数，请稍等...")
    assert out.index("正在更新") < out.index("抖音参数更新完毕！")
    # 颜色不变：绿字前面仍带 ANSI 颜色码
    raw = console.file.getvalue()
    assert "\x1b[" in raw[max(0, raw.index("正在更新") - 20):raw.index("正在更新")]


def test_hold_does_not_block_background_thread():
    # 后台线程第一句 info 就在网络请求前，攒字不能把它锁死
    console = make_console()
    done = threading.Event()

    def background():
        console.info("正在更新抖音参数，请稍等...")
        done.set()  # 模拟紧接着去发网络请求

    with console.hold_output():
        thread = threading.Thread(target=background)
        thread.start()
        assert done.wait(timeout=5), "后台线程被菜单等待卡住了"
        thread.join(timeout=5)
    assert "正在更新抖音参数，请稍等..." in plain(console)


def test_nested_hold_flushes_once_at_outermost():
    console = make_console()
    with console.hold_output():
        with console.hold_output():
            bg_print(console, "内层攒的字")
        assert "内层攒的字" not in plain(console)
    assert "内层攒的字" in plain(console)


def test_input_holds_background_output(monkeypatch):
    console = make_console()

    def fake_input(prompt=""):
        bg_print(console, "正在更新抖音参数，请稍等...")
        return "粘贴的内容"

    monkeypatch.setattr("builtins.input", fake_input)
    assert console.input("请输入链接: ") == "粘贴的内容"
    out = plain(console)
    assert out.index("请输入链接") < out.index("正在更新")


def test_hold_flushes_on_keyboard_interrupt():
    console = make_console()
    with pytest.raises(KeyboardInterrupt):
        with console.hold_output():
            bg_print(console, "正在更新抖音参数，请稍等...")
            raise KeyboardInterrupt
    assert "正在更新抖音参数，请稍等..." in plain(console)


# ---------- 菜单点选不被后台字顶乱 ----------

class HookBackend(FakeBackend):
    """read_event 时先跑钩子（模拟等待期间后台线程打印）。"""

    def __init__(self, events, on_read=None, **kwargs):
        super().__init__(events, **kwargs)
        self.on_read = on_read

    def read_event(self):
        if self.on_read:
            hook, self.on_read = self.on_read, None
            hook()
        return super().read_event()


def test_background_output_during_menu_print_and_wait():
    console = make_console()
    printed_title = []

    original_print = console.print

    def print_with_background(*args, **kwargs):
        original_print(*args, **kwargs)
        text = args[0].plain if args and isinstance(args[0], Text) else ""
        if "功能选项" in text and not printed_title:
            printed_title.append(True)
            # 菜单刚打印标题，后台绿字就来了（截图里的情形）
            bg_print(console, "正在更新抖音参数，请稍等...")

    console.print = print_with_background
    # 菜单 10 行：标题(10) 1(11) 2(12) 分隔(13) 3..6(14-17)
    # 分隔(18) 7(19)，光标停在 20
    backend = HookBackend(
        [("press", 5, 12)],  # 点第 2 项「批量下载账号作品」
        on_read=lambda: bg_print(console, "抖音参数更新完毕！"),
        start_row=10, end_row=20,
    )
    result = clickable_lines(console, main_menu_lines(), backend=backend)
    assert result == "2"  # 坐标没被顶乱，点选仍准
    out = plain(console)
    menu = out[out.index("DouK-Downloader 功能选项:"):out.index("正在更新")]
    # 菜单行连贯，绿字一行都没插进来，补打在整张菜单之后
    lines = [line.strip() for line in menu.splitlines() if line.strip()]
    assert lines == [
        "DouK-Downloader 功能选项:",
        "1. 从剪贴板读取 Cookie (抖音)",
        "2. 批量下载账号作品",
        "=" * 32,
        "3. 禁用作品下载记录",
        "4. 删除作者下载记录",
        "5. 启用运行日志记录",
        "6. 检查程序版本更新",
        "=" * 32,
        "7. 下载规则设置",
    ]
    # 两句绿字选完后按原顺序补打在回显之后
    assert out.index("正在更新") < out.index("抖音参数更新完毕！")


def test_cookie_flow_back_to_menu_still_clickable():
    """模拟写完 Cookie 回主菜单：确认点继续 -> 后台线程重启打绿字
    -> 主菜单仍可点，绿字补打在选择之后。"""
    console = make_console()
    confirm = [
        ClickLine("复制 Cookie 内容至剪贴板后……", style=PROMPT),
        ClickLine(" 1. 继续", value="", style=PROMPT, echo="1"),
        ClickLine(" 2. 取消", value="2", style=PROMPT),
    ]
    backend = FakeBackend([("press", 3, 11)], start_row=10, end_row=13)
    assert clickable_lines(console, confirm, backend=backend) == ""

    # check_settings 重启后台线程，它立刻打绿字并继续更新
    backend = HookBackend(
        [("press", 5, 19)],  # 点第 7 项「下载规则设置」
        on_read=lambda: (
            bg_print(console, "正在更新抖音参数，请稍等..."),
            bg_print(console, "抖音参数更新完毕！"),
        ),
        start_row=10, end_row=20,
    )
    assert clickable_lines(console, main_menu_lines(), backend=backend) == "7"
    out = plain(console)
    assert out.index("7. 下载规则设置") < out.index("正在更新")
    assert out.index("正在更新") < out.index("抖音参数更新完毕！")


def test_keyboard_fallback_with_background_output():
    console = make_console()
    backend = HookBackend(
        [("key", "3"), ("enter",)],
        on_read=lambda: bg_print(console, "正在更新抖音参数，请稍等..."),
        start_row=10, end_row=20,
    )
    assert clickable_lines(console, main_menu_lines(), backend=backend) == "3"
    assert "正在更新抖音参数，请稍等..." in plain(console)


def test_long_menu_fallback_still_holds(monkeypatch):
    console = make_console()
    lines = [ClickLine("请选择要删除下载记录的作者:", style=PROMPT)] + [
        ClickLine(f"{i: >2d}. 作者{i}", value=str(i), style=PROMPT)
        for i in range(1, 60)
    ]
    backend = FakeBackend([], start_row=10, end_row=70, viewport_height=40)

    def fake_input(prompt=""):
        bg_print(console, "正在更新抖音参数，请稍等...")
        return "7"

    monkeypatch.setattr("builtins.input", fake_input)
    assert clickable_lines(console, lines, backend=backend) == "7"
    out = plain(console)
    # 名单连贯打印，绿字补打在最后
    assert out.index("59. 作者59") < out.index("正在更新")


# ---------- v2 菜单与删除项 ----------

def test_main_menu_seven_items_and_deleted_code_gone():
    root = Path(__file__).resolve().parent.parent
    source = (root / "src/application/TikTokDownloader.py").read_text(
        encoding="utf-8"
    )
    assert "手动输入 Cookie" not in source
    assert "图形界面" not in source
    assert "gui_mode" not in source
    assert "write_cookie_input" not in source
    assert not (root / "src/application/main_gui.py").exists()
    # 分隔线在第 2、6 项后
    assert re.search(r"separate=\(\s*2,\s*6,\s*\)", source)
    # 剩余 7 项顺序不变，切换语言已删
    menu = source[source.index("__function_menu = ("):source.index("async def __modify_record")]
    order = [
        "从剪贴板读取 Cookie (抖音)", "批量下载账号作品", "作品下载记录",
        "删除作者下载记录", "运行日志记录", "检查程序版本更新",
        "下载规则设置",
    ]
    assert "切换语言" not in menu
    assert "_switch_language" not in source
    assert "__init_language" not in source
    positions = [menu.index(item) for item in order]
    assert positions == sorted(positions)
