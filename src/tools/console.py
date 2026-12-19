import threading
from contextlib import contextmanager

from rich.console import Console
from rich.text import Text

from src.custom import (
    PROMPT,
    GENERAL,
    INFO,
    WARNING,
    ERROR,
    DEBUG,
)

__all__ = ["ColorfulConsole"]


class ColorfulConsole(Console):
    """原版彩色控制台，多一件事：等待用户点选/输入期间，
    其他线程往控制台打的字先攒着，选完再按原顺序、原颜色补打。

    后台参数更新线程的绿字（「正在更新抖音参数，请稍等...」等）
    以前会插进菜单行间、顶乱点击坐标，菜单就点不了了。
    攒字只攒打印、不锁后台线程本身：它打完第一句照样去发
    网络请求，不会被菜单等待卡住。日志写文件不受影响，
    只有往屏幕上打的那一份延后。
    """

    def __init__(self, *args, debug: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        self.debug_mode = debug
        # _print_lock 保证「判断攒不攒 + 真正打印」是一个整体，
        # 攒字开始前已在打印的那一行不会半路插进菜单；
        # _hold_lock 只护攒字状态和队列，持有时间都很短。
        self._print_lock = threading.RLock()
        self._hold_lock = threading.Lock()
        self._hold_owner = None
        self._hold_depth = 0
        self._held = []

    def print(self, *args, style=GENERAL, highlight=False, **kwargs):
        with self._print_lock:
            with self._hold_lock:
                if (
                    self._hold_depth
                    and self._hold_owner != threading.get_ident()
                ):
                    # 等待点选期间其他线程的输出先攒着，立刻返回，
                    # 不阻塞后台线程；选完后由等待的线程补打
                    self._held.append((args, style, highlight, kwargs))
                    return
            super().print(*args, style=style, highlight=highlight, **kwargs)

    @contextmanager
    def hold_output(self):
        """等待用户选择期间攒住其他线程的控制台输出。

        菜单打印和等待都包在里面：打印期间后台字也插不进来，
        菜单行坐标不会被顶乱。退出时（包括 Ctrl+C）把攒下的
        字按原顺序、原颜色补打出来，一个不丢。可嵌套。
        """
        self._begin_hold()
        try:
            yield
        finally:
            self._end_hold()

    def _begin_hold(self):
        with self._print_lock:
            with self._hold_lock:
                if not self._hold_depth:
                    self._hold_owner = threading.get_ident()
                self._hold_depth += 1

    def _end_hold(self):
        with self._print_lock:
            with self._hold_lock:
                self._hold_depth -= 1
                if self._hold_depth > 0:
                    return
                # 还没补打完之前继续攒：补打期间新来的字排到
                # 队列后面，顺序不会乱
                self._hold_depth = 1
        while True:
            # 与 print 的判断在同一把锁下收尾：要么新字先进队列
            # 被这一轮看到，要么攒字已结束、它排在补打之后直接打
            with self._print_lock:
                with self._hold_lock:
                    if not self._held:
                        self._hold_depth = 0
                        self._hold_owner = None
                        return
                    batch, self._held = self._held, []
            for args, style, highlight, kwargs in batch:
                self.print(*args, style=style, highlight=highlight, **kwargs)

    def info(self, *args, highlight=False, **kwargs):
        self.print(*args, style=INFO, highlight=highlight, **kwargs)

    def warning(self, *args, highlight=False, **kwargs):
        self.print(*args, style=WARNING, highlight=highlight, **kwargs)

    def error(self, *args, highlight=False, **kwargs):
        self.print(*args, style=ERROR, highlight=highlight, **kwargs)

    def debug(self, *args, highlight=False, **kwargs):
        if self.debug_mode:
            self.print(*args, style=DEBUG, highlight=highlight, **kwargs)

    def input(self, prompt="", style=PROMPT, *args, **kwargs):
        # 打字输入期间同样攒住后台输出，免得绿字插进提示行；
        # 输入完立刻补打，文字顺序与原来一致
        with self.hold_output():
            try:
                return super().input(Text(prompt, style=style), *args, **kwargs)
            except EOFError as e:
                raise KeyboardInterrupt from e
