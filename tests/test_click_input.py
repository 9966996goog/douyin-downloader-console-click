"""命令行点击输入的审计测试：坐标映射、悬停恢复、键盘兜底、
确认类返回值语义、设置点选、长菜单与鼠标不可用退回原版。"""

from rich.text import Text

from src.custom import GENERAL, PROMPT, WARNING
from src.tools.choose import choose
from src.tools.click_input import (
    ClickLine,
    clickable_lines,
    display_rows,
    option_row_map,
)


class FakeConsole:
    width = 80

    def __init__(self, typed=""):
        self.printed = []  # (text, style, end)
        self.typed = typed
        self.input_prompts = []

    def print(self, *args, style=GENERAL, highlight=False, end="\n", **kwargs):
        text = args[0].plain if args and isinstance(args[0], Text) else (
            str(args[0]) if args else ""
        )
        self.printed.append((text, style, end))

    def input(self, prompt="", style=PROMPT, **kwargs):
        self.input_prompts.append((prompt, style))
        return self.typed


class FakeBackend:
    """模拟 Windows 控制台：几何、光标、事件队列。"""

    def __init__(self, events, start_row=10, end_row=None,
                 viewport_height=40, width=80, buffer_height=9001):
        self.events = list(events)
        self.start_row = start_row
        self.end_row = end_row
        self.viewport_height = viewport_height
        self.width = width
        self.buffer_height = buffer_height
        self.began = False
        self.restored = False
        self.cursor_moves = []

    def geometry(self):
        return (self.start_row, self.buffer_height,
                self.viewport_height, self.width)

    def begin(self):
        self.began = True
        return True

    def restore(self):
        self.restored = True

    def cursor_pos(self):
        return (0, self.end_row)

    def move_cursor(self, x, y):
        self.cursor_moves.append((x, y))

    def read_event(self):
        return self.events.pop(0)


def menu_lines():
    return [
        ClickLine("DouK-Downloader 功能选项:", style=PROMPT),
        ClickLine(" 1. 手动输入 Cookie (抖音)", value="1", style=PROMPT),
        ClickLine(" 2. 从剪贴板读取 Cookie (抖音)", value="2", style=PROMPT),
        ClickLine(" 3. 终端交互模式", value="3", style=PROMPT),
    ]


# ---------- 纯函数：换行与坐标 ----------

def test_display_rows_chinese_wrap():
    assert display_rows("中文中文", 4) == 2
    # 内嵌换行的提示文字（如重试提示两行）按段算行数
    assert display_rows("第一行提示\n第二行提示", 120) == 2
    assert display_rows("如需重新尝试处理该对象，请关闭所有正在访问该对象的窗口或程序，然后直接按下回车键！\n如需跳过处理该对象，请输入任意字符后按下回车键！", 120) == 2
    assert display_rows("如需重新尝试处理该对象，请关闭所有正在访问该对象的窗口或程序，然后直接按下回车键！\n如需跳过处理该对象，请输入任意字符后按下回车键！", 80) == 3
    assert display_rows("ab", 80) == 1
    assert display_rows("", 80) == 1


def test_option_row_map_with_separator_and_wrap():
    lines = [
        ClickLine("标题:", style=PROMPT),
        ClickLine(" 1. 甲", value="1", style=PROMPT),
        ClickLine("=" * 32, style=PROMPT),
        ClickLine(" 2. " + "长" * 50, value="2", style=PROMPT),  # 占 2 行
    ]
    rows = option_row_map(lines, start_row=10, width=80)
    assert rows[11] == (1, "1")
    assert 12 not in rows  # 分隔线不可点
    assert rows[13] == (3, "2")
    assert rows[14] == (3, "2")  # 换行的第二行也可点


# ---------- 点击与悬停 ----------

def test_click_option_returns_number(capsys):
    backend = FakeBackend([("press", 5, 12)], end_row=14)
    console = FakeConsole()
    result = clickable_lines(console, menu_lines(), backend=backend)
    assert result == "2"
    assert backend.began and backend.restored
    assert capsys.readouterr().out.endswith("2\n")


def test_click_non_option_row_ignored_then_click():
    backend = FakeBackend(
        [("press", 5, 10), ("press", 5, 13)], end_row=14
    )
    result = clickable_lines(FakeConsole(), menu_lines(), backend=backend)
    assert result == "3"


def test_hover_highlights_one_line_and_restores():
    backend = FakeBackend(
        [("move", 5, 11), ("move", 5, 12), ("move", 5, 10),
         ("press", 5, 11)],
        end_row=14,
    )
    console = FakeConsole()
    result = clickable_lines(console, menu_lines(), backend=backend)
    assert result == "1"
    repaints = [(t, s) for t, s, e in console.printed if e == ""]
    # 悬停 1 亮、移开恢复、悬停 2 亮、移开恢复，始终只亮一行
    assert repaints == [
        (" 1. 手动输入 Cookie (抖音)", f"{PROMPT} reverse"),
        (" 1. 手动输入 Cookie (抖音)", PROMPT),
        (" 2. 从剪贴板读取 Cookie (抖音)", f"{PROMPT} reverse"),
        (" 2. 从剪贴板读取 Cookie (抖音)", PROMPT),
    ]


# ---------- 键盘兜底 ----------

def test_keyboard_typing_still_works(capsys):
    backend = FakeBackend(
        [("key", "3"), ("enter",)], end_row=14
    )
    result = clickable_lines(FakeConsole(), menu_lines(), backend=backend)
    assert result == "3"


def test_keyboard_backspace_and_q():
    backend = FakeBackend(
        [("key", "1"), ("backspace",), ("key", "Q"), ("enter",)],
        end_row=14,
    )
    result = clickable_lines(FakeConsole(), menu_lines(), backend=backend)
    assert result == "Q"


def test_keyboard_enter_empty():
    backend = FakeBackend([("enter",)], end_row=14)
    result = clickable_lines(FakeConsole(), menu_lines(), backend=backend)
    assert result == ""


# ---------- 确认类语义 ----------

def confirm_lines():
    return [
        ClickLine("复制 Cookie 内容至剪贴板后……", style=PROMPT),
        ClickLine(" 1. 继续", value="", style=PROMPT, echo="1"),
        ClickLine(" 2. 取消", value="2", style=PROMPT),
    ]


def test_click_continue_returns_empty(capsys):
    backend = FakeBackend([("press", 3, 11)], end_row=13)
    result = clickable_lines(FakeConsole(), confirm_lines(), backend=backend)
    assert result == ""  # 与直接回车一致
    assert capsys.readouterr().out.endswith("1\n")


def test_click_cancel_returns_truthy():
    backend = FakeBackend([("press", 3, 12)], end_row=13)
    result = clickable_lines(FakeConsole(), confirm_lines(), backend=backend)
    assert result  # 非空 = 取消，与原版语义一致


def test_yes_no_click_and_typing():
    lines = [
        ClickLine("是否恢复(YES/NO): ", style=WARNING),
        ClickLine(" 1. YES", value="YES", style=WARNING),
        ClickLine(" 2. NO", value="NO", style=WARNING),
    ]
    backend = FakeBackend([("press", 3, 11)], end_row=13)
    assert clickable_lines(
        FakeConsole(), lines, prompt_style=WARNING, backend=backend
    ) == "YES"
    backend = FakeBackend(
        [("key", "N"), ("key", "O"), ("enter",)], end_row=13
    )
    assert clickable_lines(
        FakeConsole(), lines, prompt_style=WARNING, backend=backend
    ) == "NO"


def test_retry_skip_semantics():
    lines = [
        ClickLine("如需重新尝试……", style=PROMPT),
        ClickLine(" 1. 重试", value="", style=PROMPT, echo="1"),
        ClickLine(" 2. 跳过", value="2", style=PROMPT),
    ]
    backend = FakeBackend([("press", 3, 11)], end_row=13)
    assert clickable_lines(FakeConsole(), lines, backend=backend) == ""
    backend = FakeBackend([("press", 3, 12)], end_row=13)
    assert clickable_lines(FakeConsole(), lines, backend=backend)


# ---------- 设置选项 ----------

def test_settings_toggle_and_finish_click():
    lines = [
        ClickLine("  1. 发布日期：开", value="1", style=GENERAL),
        ClickLine("  2. 作品类型：开", value="2", style=GENERAL),
        ClickLine("  3. 结束", value="", style=GENERAL, echo="3"),
    ]
    backend = FakeBackend([("press", 3, 11)], end_row=13)
    result = clickable_lines(
        FakeConsole(), lines, prompt="输入序号，回车结束：", backend=backend
    )
    assert result == "2"
    backend = FakeBackend([("press", 3, 12)], end_row=13)
    result = clickable_lines(
        FakeConsole(), lines, prompt="输入序号，回车结束：", backend=backend
    )
    assert result == ""  # 点结束 = 回车结束


def test_settings_q1_click_no_change_and_type_number():
    lines = [ClickLine(" 1. 不改", value="", style=PROMPT, echo="1")]
    backend = FakeBackend([("press", 3, 10)], end_row=11)
    result = clickable_lines(
        FakeConsole(), lines, prompt="输入数字修改，回车不改：",
        backend=backend,
    )
    assert result == ""
    backend = FakeBackend(
        [("key", "1"), ("key", "0"), ("enter",)], end_row=11
    )
    result = clickable_lines(
        FakeConsole(), lines, prompt="输入数字修改，回车不改：",
        backend=backend,
    )
    assert result == "10"


# ---------- 长菜单 / 错位 / 缩放：退回键盘，绝不点错 ----------

def test_long_menu_falls_back_to_original_input():
    lines = [ClickLine("请选择要删除下载记录的作者:", style=PROMPT)] + [
        ClickLine(f"{i: >2d}. 作者{i}", value=str(i), style=PROMPT)
        for i in range(1, 60)
    ]
    backend = FakeBackend([], end_row=70, viewport_height=40)
    console = FakeConsole(typed="7")
    result = clickable_lines(console, lines, backend=backend)
    assert result == "7"
    assert not backend.began  # 没接管鼠标
    assert console.input_prompts == [("", PROMPT)]
    assert len(console.printed) == 60  # 行照原样全打印


def test_row_mismatch_disables_mouse_keeps_keyboard():
    # 打印后光标行与预算对不上：点击被忽略，只能打字
    backend = FakeBackend(
        [("press", 5, 12), ("key", "1"), ("enter",)], end_row=99
    )
    result = clickable_lines(FakeConsole(), menu_lines(), backend=backend)
    assert result == "1"
    assert backend.restored


def test_resize_disables_mouse_keeps_keyboard():
    backend = FakeBackend(
        [("resize",), ("press", 5, 12), ("key", "3"), ("enter",)],
        end_row=14,
    )
    result = clickable_lines(FakeConsole(), menu_lines(), backend=backend)
    assert result == "3"


def test_no_backend_falls_back_original():
    # 非 Windows / 输入重定向时 backend 为 None，走原版 console.input
    # 测 choose 的退回路径（测试环境无真鼠标，stdin 非终端）
    console = FakeConsole(typed="2")
    result = choose("功能选项", ["甲", "乙"], console, separate=(1,))
    assert result == "2"
    assert [t for t, s, e in console.printed] == [
        "功能选项:", " 1. 甲", "=" * 32, " 2. 乙",
    ]
    assert all(s == PROMPT for t, s, e in console.printed)
