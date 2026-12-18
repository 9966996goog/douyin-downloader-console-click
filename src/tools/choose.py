from typing import TYPE_CHECKING, Union

from ..custom import PROMPT
from .click_input import ClickLine, clickable_lines

if TYPE_CHECKING:
    from rich.console import Console

    from src.tools import ColorfulConsole

__all__ = ["choose"]


def choose(
    title: str,
    options: tuple | list,
    console: Union["ColorfulConsole", "Console"],
    separate=None,
) -> str:
    # 文字、顺序、颜色与原版一模一样，只是每一行可鼠标点选；
    # 输序号+回车的老办法保留，鼠标不可用时与原版完全一致
    lines = [ClickLine(f"{title}:", style=PROMPT)]
    for i, j in enumerate(options, start=1):
        lines.append(ClickLine(f"{i: >2d}. {j}", value=str(i), style=PROMPT))
        if separate and i in separate:
            lines.append(ClickLine(f"{'=' * 32}", style=PROMPT))
    return clickable_lines(console, lines)
