"""命令行点击输入：原黑窗口里菜单/确认/设置选项可鼠标点选。

只改输入方式，不改任何文字、颜色、顺序和返回值语义：
- 点哪行，返回值就和原来在那行输入对应内容按回车一模一样；
- 输数字/字母+回车的老办法始终保留，鼠标不可用时自动退回原版输入；
- 等待选择期间才接管鼠标，选完立刻恢复原控制台模式，
  下载期间拖选复制日志、Ctrl+C 行为与原版一致。

Windows 下走 Win32 控制台鼠标事件（ReadConsoleInput），
旧版控制台窗口和 Windows Terminal（经 ConPTY）都能收到；
非 Windows、输入被重定向、菜单比窗口高、行数对不上时，
一律退回原版 console.input，绝不点错行。

等待点选期间其他线程的控制台输出由 ColorfulConsole 先攒着，
选完再补打（见 console.py 的 hold_output），后台绿字插不进
菜单行间，点击坐标不会被顶乱。
"""

import os
import sys
from dataclasses import dataclass
from math import ceil
from typing import TYPE_CHECKING, Optional

from rich.cells import cell_len
from rich.text import Text

from ..custom import GENERAL, PROMPT

if TYPE_CHECKING:
    from .console import ColorfulConsole

__all__ = [
    "ClickLine",
    "clickable_lines",
    "display_rows",
    "option_row_map",
]


@dataclass
class ClickLine:
    """一行已打印（或待打印）的文字；value 非 None 时这一行可点。

    value 是点中后返回的字符串，和原来打字输入的内容一致
    （菜单是序号，确认类是 ""/"YES" 等原语义）。
    echo 是点中后回显在输入处的内容，默认和 value 相同；
    value 为空（等同直接回车）时可给 echo 显示选项序号，
    让屏幕记录和点的是哪一项对得上，返回值仍是空。
    """

    text: str
    value: Optional[str] = None
    style: str = GENERAL
    echo: Optional[str] = None


def display_rows(text: str, width: int) -> int:
    """一段文字在给定窗口宽度下占几行（自动换行，含内嵌换行）。"""
    if width <= 0:
        return 1
    return sum(
        max(1, ceil(cell_len(segment) / width))
        for segment in text.split("\n")
    )


def option_row_map(lines, start_row: int, width: int) -> dict:
    """算出每个可点行在控制台缓冲区里的行号 -> (行下标, value)。

    可点行若换行占多行，每一行都可点，点中返回同一 value。
    """
    rows = {}
    row = start_row
    for index, line in enumerate(lines):
        count = display_rows(line.text, width)
        if line.value is not None:
            for offset in range(count):
                rows[row + offset] = (index, line.value)
        row += count
    return rows


def _total_rows(lines, prompt: str, width: int) -> int:
    """打印 lines+prompt 后光标所在行相对起始行的偏移。

    lines 每行带换行；prompt 不带换行，光标停在它最后一行，
    所以 prompt 只算它前面完整的行数。
    """
    total = sum(display_rows(line.text, width) for line in lines)
    if prompt and width > 0:
        segments = prompt.split("\n")
        total += sum(display_rows(segment, width) for segment in segments[:-1])
        total += cell_len(segments[-1]) // width
    return total


class _Win32Backend:
    """Windows 控制台鼠标/键盘事件后端（ctypes 调 Win32）。"""

    # 控制台模式标志
    ENABLE_PROCESSED_INPUT = 0x0001
    ENABLE_LINE_INPUT = 0x0002
    ENABLE_ECHO_INPUT = 0x0004
    ENABLE_MOUSE_INPUT = 0x0010
    ENABLE_EXTENDED_FLAGS = 0x0080
    ENABLE_QUICK_EDIT_MODE = 0x0040
    # 事件类型
    KEY_EVENT = 0x0001
    MOUSE_EVENT = 0x0002
    WINDOW_BUFFER_SIZE_EVENT = 0x0004
    # 鼠标
    FROM_LEFT_1ST_BUTTON_PRESSED = 0x0001
    MOUSE_MOVED = 0x0001
    DOUBLE_CLICK = 0x0002
    MOUSE_WHEELED = 0x0004
    MOUSE_HWHEELED = 0x0008
    # 按键
    VK_RETURN = 0x0D
    VK_BACK = 0x08
    VK_ESCAPE = 0x1B

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        self._ctypes = ctypes
        kernel32 = ctypes.windll.kernel32
        self._kernel32 = kernel32

        class COORD(ctypes.Structure):
            _fields_ = [("X", wintypes.SHORT), ("Y", wintypes.SHORT)]

        class SMALL_RECT(ctypes.Structure):
            _fields_ = [
                ("Left", wintypes.SHORT),
                ("Top", wintypes.SHORT),
                ("Right", wintypes.SHORT),
                ("Bottom", wintypes.SHORT),
            ]

        class CONSOLE_SCREEN_BUFFER_INFO(ctypes.Structure):
            _fields_ = [
                ("dwSize", COORD),
                ("dwCursorPosition", COORD),
                ("wAttributes", wintypes.WORD),
                ("srWindow", SMALL_RECT),
                ("dwMaximumWindowSize", COORD),
            ]

        class KEY_EVENT_RECORD(ctypes.Structure):
            _fields_ = [
                ("bKeyDown", wintypes.BOOL),
                ("wRepeatCount", wintypes.WORD),
                ("wVirtualKeyCode", wintypes.WORD),
                ("wVirtualScanCode", wintypes.WORD),
                ("UnicodeChar", wintypes.WCHAR),
                ("dwControlKeyState", wintypes.DWORD),
            ]

        class MOUSE_EVENT_RECORD(ctypes.Structure):
            _fields_ = [
                ("dwMousePosition", COORD),
                ("dwButtonState", wintypes.DWORD),
                ("dwControlKeyState", wintypes.DWORD),
                ("dwEventFlags", wintypes.DWORD),
            ]

        class WINDOW_BUFFER_SIZE_RECORD(ctypes.Structure):
            _fields_ = [("dwSize", COORD)]

        class INPUT_RECORD(ctypes.Structure):
            class _Event(ctypes.Union):
                _fields_ = [
                    ("KeyEvent", KEY_EVENT_RECORD),
                    ("MouseEvent", MOUSE_EVENT_RECORD),
                    ("WindowBufferSizeEvent", WINDOW_BUFFER_SIZE_RECORD),
                ]

            _fields_ = [("EventType", wintypes.WORD), ("Event", _Event)]

        self._COORD = COORD
        self._CSBI = CONSOLE_SCREEN_BUFFER_INFO
        self._INPUT_RECORD = INPUT_RECORD

        kernel32.GetStdHandle.restype = wintypes.HANDLE
        kernel32.GetStdHandle.argtypes = [wintypes.DWORD]
        self._h_in = kernel32.GetStdHandle(-10)  # STD_INPUT_HANDLE
        self._h_out = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        self._orig_mode = None

    def _buffer_info(self):
        info = self._CSBI()
        if not self._kernel32.GetConsoleScreenBufferInfo(
            self._h_out, self._ctypes.byref(info)
        ):
            return None
        return info

    def geometry(self):
        """(光标行, 缓冲区高, 窗口可见高, 宽度)；拿不到返回 None。"""
        info = self._buffer_info()
        if info is None:
            return None
        return (
            info.dwCursorPosition.Y,
            info.dwSize.Y,
            info.srWindow.Bottom - info.srWindow.Top + 1,
            info.dwSize.X,
        )

    def cursor_pos(self):
        info = self._buffer_info()
        if info is None:
            return None
        return info.dwCursorPosition.X, info.dwCursorPosition.Y

    def move_cursor(self, x: int, y: int):
        self._kernel32.SetConsoleCursorPosition(self._h_out, self._COORD(x, y))

    def begin(self) -> bool:
        """接管鼠标：关快速编辑、开鼠标事件、关行输入与回显（自己回显）。

        ENABLE_PROCESSED_INPUT 保持开，Ctrl+C 仍按原版中断。
        """
        mode = self._ctypes.c_ulong(0)
        if not self._kernel32.GetConsoleMode(
            self._h_in, self._ctypes.byref(mode)
        ):
            return False
        self._orig_mode = mode.value
        new_mode = (
            (mode.value | self.ENABLE_MOUSE_INPUT | self.ENABLE_EXTENDED_FLAGS)
            & ~self.ENABLE_QUICK_EDIT_MODE
            & ~self.ENABLE_LINE_INPUT
            & ~self.ENABLE_ECHO_INPUT
        )
        new_mode |= self.ENABLE_PROCESSED_INPUT
        if not self._kernel32.SetConsoleMode(self._h_in, new_mode):
            self._orig_mode = None
            return False
        return True

    def restore(self):
        if self._orig_mode is not None:
            self._kernel32.SetConsoleMode(self._h_in, self._orig_mode)
            self._orig_mode = None

    def read_event(self):
        """等一个事件，返回统一格式元组；轮询等待让 Ctrl+C 能及时中断。

        ("key", 字符) / ("enter",) / ("backspace",) /
        ("press", x, y) 左键按下 / ("move", x, y) 鼠标移动 /
        ("resize",) / ("other",)
        """
        ctypes = self._ctypes
        record = self._INPUT_RECORD()
        read = ctypes.c_ulong(0)
        while True:
            # 100ms 轮询：阻塞在 ctypes 调用里时 Python 的
            # Ctrl+C 信号处理跑不了，轮询让它能及时抛 KeyboardInterrupt
            result = self._kernel32.WaitForSingleObject(self._h_in, 100)
            if result != 0:  # WAIT_OBJECT_0 之外（超时等）继续等
                continue
            if not self._kernel32.ReadConsoleInputW(
                self._h_in, ctypes.byref(record), 1, ctypes.byref(read)
            ):
                return ("other",)
            if record.EventType == self.KEY_EVENT:
                key = record.Event.KeyEvent
                if not key.bKeyDown:
                    continue
                if key.wVirtualKeyCode == self.VK_RETURN:
                    return ("enter",)
                if key.wVirtualKeyCode == self.VK_BACK:
                    return ("backspace",)
                char = key.UnicodeChar
                if char and char >= " " and char != "\x7f":
                    return ("key", char)
                continue
            if record.EventType == self.MOUSE_EVENT:
                mouse = record.Event.MouseEvent
                x = mouse.dwMousePosition.X
                y = mouse.dwMousePosition.Y
                flags = mouse.dwEventFlags
                if flags & (self.MOUSE_WHEELED | self.MOUSE_HWHEELED):
                    continue  # 滚轮不算点击，忽略
                if flags & self.MOUSE_MOVED:
                    return ("move", x, y)
                # 只认左键按下（flags=0 或双击的第二下），松开/右键忽略
                if mouse.dwButtonState & self.FROM_LEFT_1ST_BUTTON_PRESSED:
                    return ("press", x, y)
                continue
            if record.EventType == self.WINDOW_BUFFER_SIZE_EVENT:
                return ("resize",)
            # 其他事件忽略，继续等


def _make_backend():
    """鼠标可用才返回后端，否则 None（退回原版输入）。"""
    if sys.platform != "win32":
        return None
    if os.environ.get("DOUK_NO_MOUSE"):
        return None
    try:
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            return None
    except Exception:
        return None
    try:
        return _Win32Backend()
    except Exception:
        return None


def _print_lines(console, lines):
    for line in lines:
        console.print(Text(line.text), style=line.style)


def _fallback_input(console, lines, prompt, prompt_style):
    """原版输入：行照原样打印，prompt 交给 console.input。"""
    _print_lines(console, lines)
    return console.input(prompt, style=prompt_style)


def clickable_lines(
    console: "ColorfulConsole",
    lines,
    prompt: str = "",
    prompt_style: str = PROMPT,
    backend=None,
) -> str:
    """打印 lines 并等用户选择：可点行点选，也可打字+回车。

    返回值语义与原版 console.input 完全一致。
    backend 仅供测试注入；正常调用不要传。

    整个打印+等待都包在 console.hold_output() 里：后台线程
    （如参数更新的绿字）这期间往控制台打的字先攒着，选完再
    按原顺序、原颜色补打，不会插进菜单行间顶乱点击坐标。
    攒字从量坐标之前就开始，坐标也不会被先一步打印的字顶偏。
    """
    hold = getattr(console, "hold_output", None)
    if hold is None:
        return _clickable_lines(console, lines, prompt, prompt_style, backend)
    with hold():
        return _clickable_lines(console, lines, prompt, prompt_style, backend)


def _clickable_lines(console, lines, prompt, prompt_style, backend) -> str:
    lines = list(lines)
    if backend is None:
        backend = _make_backend()
    if backend is None:
        return _fallback_input(console, lines, prompt, prompt_style)

    geometry = backend.geometry()
    if geometry is None:
        return _fallback_input(console, lines, prompt, prompt_style)
    start_row, buffer_height, viewport_height, width = geometry
    # Rich 的实际打印宽度可能比缓冲区窄，按窄的算换行才不会错位
    width = min(width, console.width) if console.width else width
    total = _total_rows(lines, prompt, width)
    # 菜单比窗口还高（或贴到缓冲区底会滚动错位）时退回键盘，
    # 打印和提示与原版一模一样，绝不冒点错行的风险
    if total + 1 > viewport_height or start_row + total >= buffer_height:
        return _fallback_input(console, lines, prompt, prompt_style)
    if not backend.begin():
        return _fallback_input(console, lines, prompt, prompt_style)

    hover_index = None
    typed = ""
    try:
        _print_lines(console, lines)
        if prompt:
            console.print(Text(prompt), style=prompt_style, end="")
        sys.stdout.flush()
        cursor = backend.cursor_pos()
        # 打印后光标行与预算对不上（换行算法与实际不一致等）时，
        # 本次只用键盘：已打印的内容不动，打字+回车照常
        mouse_ok = cursor is not None and cursor[1] - start_row == total
        prompt_x, prompt_y = cursor if cursor else (0, start_row + total)
        row_map = option_row_map(lines, start_row, width) if mouse_ok else {}

        def repaint(index, hover):
            line = lines[index]
            row = start_row + sum(
                display_rows(item.text, width) for item in lines[:index]
            )
            backend.move_cursor(0, row)
            style = f"{line.style} reverse" if hover else line.style
            console.print(Text(line.text), style=style, end="")
            sys.stdout.flush()
            # 光标移回输入处（已打字部分之后）
            typed_width = cell_len(typed)
            back_x = prompt_x + typed_width
            back_y = prompt_y + (back_x // width if width else 0)
            backend.move_cursor(back_x % width if width else back_x, back_y)

        def finish(value, echo):
            nonlocal hover_index
            if hover_index is not None:
                repaint(hover_index, False)
                hover_index = None
            # 清掉已打的字，换成点选/确认的回显，和打字按回车后
            # 屏幕上留下的记录一致
            if typed:
                sys.stdout.write("\b" * cell_len(typed))
                sys.stdout.write(" " * cell_len(typed))
                sys.stdout.write("\b" * cell_len(typed))
            sys.stdout.write(echo)
            sys.stdout.write("\n")
            sys.stdout.flush()
            return value

        while True:
            event = backend.read_event()
            kind = event[0]
            if kind == "enter":
                return finish(typed, typed)
            if kind == "backspace":
                if typed:
                    width_char = cell_len(typed[-1])
                    typed = typed[:-1]
                    sys.stdout.write("\b" * width_char)
                    sys.stdout.write(" " * width_char)
                    sys.stdout.write("\b" * width_char)
                    sys.stdout.flush()
                continue
            if kind == "key":
                typed += event[1]
                sys.stdout.write(event[1])
                sys.stdout.flush()
                continue
            if kind == "resize":
                # 窗口缩放后行可能重排，本次停用鼠标只用键盘，
                # 避免点错行；下一次菜单重新算位置
                if hover_index is not None:
                    repaint(hover_index, False)
                    hover_index = None
                mouse_ok = False
                row_map = {}
                continue
            if not mouse_ok:
                continue
            if kind == "move":
                hit = row_map.get(event[2])
                index = hit[0] if hit else None
                if index != hover_index:
                    if hover_index is not None:
                        repaint(hover_index, False)
                    hover_index = index
                    if hover_index is not None:
                        repaint(hover_index, True)
                continue
            if kind == "press":
                hit = row_map.get(event[2])
                if hit:
                    index, value = hit
                    line = lines[index]
                    echo = line.echo if line.echo is not None else value
                    return finish(value, echo)
                continue
    finally:
        backend.restore()
