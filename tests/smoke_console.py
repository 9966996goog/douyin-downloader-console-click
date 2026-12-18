"""Windows CI 冒烟：喂键盘输入启动打包好的 exe。

进下载规则设置一路回车保存，再输 q 退出。
CI 里 stdin 是管道，鼠标自动退回键盘输入，正好验证兜底路径；
真鼠标点击在 CI 里测不了，待用户真机实测。
用法：python tests/smoke_console.py <exe路径>
"""

import os
import subprocess
import sys


def main():
    exe = sys.argv[1]
    proc = subprocess.run(
        [exe],
        input="10\n\n\n\n\n\nq\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        # CI 是英文代码页，不强制 UTF-8 中文输出会编码失败；
        # 用户中文 Windows 控制台原版一直正常，这里只为冒烟
        env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
    )
    out = proc.stdout + proc.stderr
    print(out[-4000:])
    assert "DouK-Downloader" in out, "没看到横幅"
    assert "功能选项" in out, "没看到主菜单"
    assert "下载规则" in out, "没进下载规则设置"
    assert "已保存" in out, "设置没保存成功"
    print("冒烟通过，退出码", proc.returncode)


if __name__ == "__main__":
    main()
