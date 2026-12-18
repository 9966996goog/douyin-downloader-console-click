"""Windows CI 冒烟：在伪控制台里启动打包好的 exe 喂键盘输入。

进下载规则设置一路回车保存，再输 q 退出。
用 ConPTY 而不是管道：管道下 Rich 走旧版渲染、英文代码页的
CI 机器中文输出会编码失败，那不是真机双击打开的样子；
伪控制台更接近用户双击打开的黑窗口。
真鼠标点击在 CI 里测不了，待用户真机实测。
用法：python tests/smoke_console.py <exe路径>
"""

import sys
import threading
import time


def main():
    exe = sys.argv[1]
    from winpty import PtyProcess

    proc = PtyProcess.spawn([exe], dimensions=(40, 120))
    chunks = []

    def reader():
        while True:
            try:
                data = proc.read(4096)
            except EOFError:
                return
            if not data:
                return
            chunks.append(data)

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()

    def output():
        return "".join(chunks)

    def wait_for(text, timeout=60):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if text in output():
                return True
            if not proc.isalive():
                return text in output()
            time.sleep(0.2)
        return False

    try:
        assert wait_for("DouK-Downloader"), "没看到横幅"
        assert wait_for("功能选项"), "没看到主菜单"
        proc.write("10\r\n")
        assert wait_for("问题一"), "没进下载规则设置"
        for _ in range(5):
            proc.write("\r\n")
            time.sleep(0.5)
        assert wait_for("已保存"), "设置没保存成功"
        assert wait_for("功能选项"), "保存后没回主菜单"
        proc.write("q\r\n")
        deadline = time.time() + 30
        while proc.isalive() and time.time() < deadline:
            time.sleep(0.2)
        assert not proc.isalive(), "输 q 后没退出"
    finally:
        print(output()[-4000:])
        if proc.isalive():
            proc.terminate(force=True)
    print("冒烟通过")


if __name__ == "__main__":
    main()
