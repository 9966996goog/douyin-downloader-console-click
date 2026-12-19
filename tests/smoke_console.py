"""Windows CI 冒烟：在伪控制台里启动打包好的 exe 喂键盘输入。

新主菜单 7 项（手动输入 Cookie、图形界面模式、切换语言已删）；
剪贴板读 Cookie 先取消、再继续（CI 剪贴板为空，会提示不是
有效 Cookie 后回主菜单）；进下载规则设置一页点选切换一项、
点返回回主菜单；
主菜单第 2 项直达保存账号列表（CI 共享文件夹新建、列表为空），
粘贴整段认不出的文字、认不出的链接报错回列表，返回主菜单后输 q 退出。
直播/合集/终端交互入口已删，冒烟断言它们不出现。
用 ConPTY 而不是管道：管道下 Rich 走旧版渲染、英文代码页的
CI 机器中文输出会编码失败，那不是真机双击打开的样子；
伪控制台更接近用户双击打开的黑窗口。
真鼠标点击在 CI 里测不了，待用户真机实测；后台绿字攒字
逻辑由 tests/test_output_hold.py 覆盖。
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

    def count(text):
        return output().count(text)

    def wait_for(text, timeout=60, at_least=1):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if count(text) >= at_least:
                return True
            if not proc.isalive():
                return count(text) >= at_least
            time.sleep(0.2)
        return False

    try:
        assert wait_for("DouK-Downloader"), "没看到横幅"
        assert wait_for("功能选项"), "没看到主菜单"
        # v6 主菜单 7 项，删掉的三项不能再出现
        assert wait_for("1. 从剪贴板读取 Cookie"), "主菜单第 1 项不对"
        assert wait_for("7. 下载规则设置"), "主菜单第 7 项不对"
        assert "手动输入 Cookie" not in output(), "手动输入 Cookie 还在菜单里"
        assert "图形界面模式" not in output(), "图形界面模式还在菜单里"
        assert "切换语言" not in output(), "切换语言还在菜单里"
        assert wait_for("2. 批量下载账号作品"), "主菜单第 2 项不是批量下载账号作品"
        assert "终端交互模式" not in output(), "终端交互模式还在菜单里"
        assert "获取直播拉流地址" not in output(), "直播入口还在菜单里"
        assert "批量下载合集作品" not in output(), "合集入口还在菜单里"

        # 剪贴板读 Cookie：先点取消（键盘输 2），回主菜单
        proc.write("1\r")
        assert wait_for("1. 继续"), "没进剪贴板读 Cookie 确认"
        proc.write("2\r")
        assert wait_for("功能选项", at_least=2), "取消后没回主菜单"

        # 再进一次选继续：CI 剪贴板为空，提示无效后回主菜单，
        # 写 Cookie 流程完整走通、回菜单后仍能继续操作
        proc.write("1\r")
        assert wait_for("1. 继续", at_least=2), "第二次没进确认"
        # 键盘继续 = 直接回车（与原版一致；点「1. 继续」也是空值）
        proc.write("\r")
        assert wait_for("功能选项", at_least=3), "继续后没回主菜单"

        # 下载规则设置：第 7 项；一页点选，切换一项立即保存，
        # 点「返回」随时回主菜单（不用答完所有问题）
        proc.write("7\r")
        assert wait_for("下载规则设置（点一项改一项"), "没进下载规则设置"
        assert wait_for("13. 返回"), "规则页没有返回项"
        assert "问题一" not in output(), "还是旧的五问顺序问答"
        proc.write("6\r")         # 文件夹名「作品标题」关->开
        assert wait_for("6. 作品标题：开"), "切换后页面没刷新"
        proc.write("13\r")        # 返回
        assert wait_for("已保存"), "设置没保存成功"
        assert wait_for("功能选项", at_least=4), "返回后没回主菜单"
        # 再进规则页不改直接返回，也能退
        proc.write("7\r")
        assert wait_for("13. 返回", at_least=3), "第二次没进规则页"
        proc.write("13\r")
        assert wait_for("功能选项", at_least=5), "不改直接返回没回主菜单"

        # 主菜单第 2 项直达保存账号列表（空），没有中间子菜单
        proc.write("2\r")
        assert wait_for("保存账号"), "没进保存账号列表"
        assert "请选择采集功能" not in output(), "还留着一层子菜单"
        assert wait_for("还没有保存账号"), "空列表没提示"
        assert wait_for("1. 粘贴链接下载"), "空列表没有粘贴入口"
        # 没下过东西就没有未完成作品，入口不出现
        assert "未完成作品" not in output(), "无未完成时入口不该出现"
        # 整段分享文字原样粘（前后乱码全留着）、里面没链接：
        # 报错、不保存、回列表
        proc.write("1\r")
        assert wait_for("请粘贴链接"), "没让粘贴链接"
        proc.write(
            "2- 长按复制此条消息，打开抖音搜索，查看TA的更多作品。 "
            "hello 5@3.com :5pm\r"
        )
        assert wait_for("没认出链接"), "整段没链接没报错"
        assert wait_for("保存账号", at_least=2), "报错后没回保存账号列表"
        # 有链接但不是主页/作品：分清阶段报错
        proc.write("1\r")
        assert wait_for("请粘贴链接", at_least=2), "第二次没让粘贴链接"
        proc.write("看看这个 https://example.com/x 复制打开\r")
        assert wait_for("没认出这是主页或作品链接"), "认不出类型没报错"
        assert wait_for("保存账号", at_least=3), "报错后没回保存账号列表"
        # 返回主菜单，再输 q 退出
        proc.write("2\r")
        assert wait_for("功能选项", at_least=6), "没返回主菜单"

        proc.write("q\r")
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
