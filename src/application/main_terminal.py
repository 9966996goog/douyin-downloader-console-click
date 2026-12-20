import webbrowser
from asyncio import CancelledError, wait_for
from datetime import date
from re import compile as re_compile
from time import time
from types import SimpleNamespace
from typing import TYPE_CHECKING, Union

from ..custom import suspend
from ..downloader import Downloader
from ..extract import Extractor
from ..interface import API, Account, Detail, Info
from ..link import Extractor as LinkExtractor
from ..manager import Cache
from ..tools import DownloaderError, choose, safe_pop
from ..translation import _

if TYPE_CHECKING:
    from ..config import Parameter
    from ..manager import Database

__all__ = [
    "TikTok",
]

_USER_ID_RE = re_compile(r"/user/([A-Za-z0-9_\-]+)")


def _account_key(url: str) -> str:
    """判重用的键：主页链接里的账号 ID 优先（带不带参数、
    末尾斜杠都算同一个账号），没有 ID 就用链接本身。
    与界面点击版同一口径，两边存的账号互认。"""
    match = _USER_ID_RE.search(url or "")
    if match:
        return f"user:{match.group(1)}"
    return (url or "").strip().rstrip("/").lower()


class TikTok:

    def __init__(
        self,
        parameter: "Parameter",
        database: "Database",
    ):
        self.run_command = None
        self.parameter = parameter
        self.database = database
        self.console = parameter.console
        self.logger = parameter.logger
        API.init_progress_object()
        self.links = LinkExtractor(parameter)
        self.downloader = Downloader(parameter)
        self.extractor = Extractor(parameter)
        self.settings = parameter.settings
        self.accounts = parameter.accounts_urls
        self.running = True
        self.cache = Cache(
            parameter,
            self.database,
            "mark" in parameter.name_format,
            "nickname" in parameter.name_format,
        )

    def __summarize_results(self, count: SimpleNamespace, name=_("账号")):
        time_ = time() - count.time
        self.logger.info(
            _(
                "程序共处理 {0} 个{1}，成功 {2} 个，失败 {3} 个，"
                "未完成作品 {4} 个，耗时 {5} 分钟 {6} 秒"
            ).format(
                count.success + count.failed,
                name,
                count.success,
                count.failed,
                len(self._unfinished_works()),
                int(time_ // 60),
                int(time_ % 60),
            )
        )
        self._print_unfinished_works()

    # ---------- 未完成作品（本次运行累计，下全了自动移除） ----------

    def _unfinished_works(self) -> list[dict]:
        downloader = getattr(self, "downloader", None)
        works = getattr(downloader, "unfinished_works", None) or {}
        return list(works.values())

    @staticmethod
    def _unfinished_label(work: dict) -> str:
        author = str(work.get("author") or "").strip()
        title = str(work.get("title") or "").strip()
        if len(title) > 40:
            title = title[:40] + "…"
        label = f"{author or '作品' + str(work.get('id') or '')} - {title or work.get('id') or ''}"
        if work.get("reason"):
            label += f"（{work['reason']}）"
        return label

    def _print_unfinished_works(self) -> None:
        works = self._unfinished_works()
        if not works:
            return
        self.logger.info(f"未完成作品（{len(works)} 个）：")
        for index, work in enumerate(works, start=1):
            self.logger.info(f"{index}. {self._unfinished_label(work)}")
            self.logger.info(f"   {work.get('url') or ''}")

    def _unfinished_interactive(self) -> None:
        """点开未完成作品列表，点哪行用浏览器打开哪个作品。"""
        while True:
            works = self._unfinished_works()
            if not works:
                return
            options = [self._unfinished_label(w) for w in works] + ["返回"]
            select = choose("未完成作品", options, self.console)
            if select.strip().upper() in {"", "Q"}:
                return
            try:
                n = int(select) - 1
            except ValueError:
                return
            if n not in range(len(works)):
                return
            url = works[n].get("url") or ""
            if url:
                webbrowser.open(url)

    # ---------- 保存账号（与界面点击版同一份 accounts_urls） ----------

    @staticmethod
    def _saved_label(row: dict) -> str:
        label = row["mark"] or row["url"]
        return label if row["enable"] else f"{label}（停用）"

    def list_saved_accounts(self) -> list[dict]:
        """列出设置文件里已保存的账号，口径与界面版一致：
        默认那条空链接不算，备注/链接/启用状态原样读。"""
        data = self.settings.read()
        rows = []
        for index, item in enumerate(data.get("accounts_urls") or []):
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            if not url:
                continue
            rows.append(
                {
                    "mark": str(item.get("mark") or "").strip(),
                    "url": url,
                    "enable": bool(item.get("enable", True)),
                    "index": index,
                }
            )
        return rows

    def _sync_saved_accounts(self) -> None:
        """保存列表改完马上同步到引擎：只同步启用的，
        条目其他字段原样带上，不重读全部设置。"""
        data = self.settings.read()
        synced = []
        for item in data.get("accounts_urls") or []:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            if not url or not item.get("enable", True):
                continue
            entry = dict(item)
            entry["url"] = url
            entry["mark"] = str(item.get("mark") or "")
            # 旧保存账号 tab 可能是空的，按默认 post 同步，
            # 不让原版校验每次下载都报 tab 设置错误
            entry["tab"] = str(item.get("tab") or "").strip() or "post"
            entry.setdefault("earliest", "")
            entry.setdefault("latest", "")
            entry["enable"] = True
            synced.append(SimpleNamespace(**entry))
        self.accounts = synced
        if getattr(self, "parameter", None) is not None:
            self.parameter.accounts_urls = synced

    def _find_saved_entry(self, data: dict, row: dict):
        """按原位置找条目，位置对不上再按账号键找。"""
        accounts = data.get("accounts_urls") or []
        index = row.get("index")
        if isinstance(index, int) and 0 <= index < len(accounts):
            item = accounts[index]
            if isinstance(item, dict) and _account_key(
                str(item.get("url") or "")
            ) == _account_key(row["url"]):
                return item
        for item in accounts:
            if isinstance(item, dict) and _account_key(
                str(item.get("url") or "")
            ) == _account_key(row["url"]):
                return item
        return None

    def _store_saved_account(
        self, url: str, mark: str = "", auto: bool = False
    ) -> None:
        """存一个主播，格式与界面版完全一致；同一主播去重成
        一份，已有备注绝不覆盖，其他设置字段原样保留。"""
        data = self.settings.read()
        accounts = [
            item
            for item in (data.get("accounts_urls") or [])
            if isinstance(item, dict) and str(item.get("url") or "").strip()
        ]
        key = _account_key(url)
        for item in accounts:
            if _account_key(str(item.get("url") or "")) == key:
                changed = False
                if not str(item.get("tab") or "").strip():
                    item["tab"] = "post"
                    changed = True
                mark_filled = bool(
                    (mark or "").strip()
                    and not str(item.get("mark") or "").strip()
                )
                if mark_filled:
                    item["mark"] = mark.strip()
                    changed = True
                if changed:
                    data["accounts_urls"] = accounts
                    self.settings.update(data)
                    self._sync_saved_accounts()
                if mark_filled:
                    self.logger.info(f"已保存主播：{mark.strip()}")
                else:
                    name = str(item.get("mark") or "").strip()
                    self.logger.info(
                        f"已保存过{f'：{name}' if name else ''}。"
                    )
                return
        accounts.append(
            {
                "mark": (mark or "").strip(),
                "url": url,
                "tab": "post",
                "earliest": "",
                "latest": "",
                "enable": True,
            }
        )
        data["accounts_urls"] = accounts
        self.settings.update(data)
        self._sync_saved_accounts()
        name = (mark or "").strip()
        self.logger.info(f"已保存主播{f'：{name}' if name else ''}。")

    def _delete_saved_account(self, row: dict) -> bool:
        data = self.settings.read()
        accounts = data.get("accounts_urls") or []
        entry = self._find_saved_entry(data, row)
        if entry is None:
            self.logger.info("这个账号已经不在保存列表里了。")
            return False
        kept = [item for item in accounts if item is not entry]
        data["accounts_urls"] = kept
        self.settings.update(data)
        self._sync_saved_accounts()
        name = str(entry.get("mark") or "").strip()
        self.logger.info(
            f"已删除保存的账号{f'「{name}」' if name else ''}。"
        )
        return True

    async def _fetch_nickname(self, sec_user_id: str) -> str:
        """用原版账号信息接口拿主播昵称；拿不到返回空，不报错。"""
        sec_user_id = (sec_user_id or "").strip()
        if not sec_user_id:
            return ""
        try:
            info = await wait_for(
                self.get_user_info_data(sec_user_id=sec_user_id),
                timeout=15,
            )
        except CancelledError:
            raise
        except Exception:
            return ""
        if isinstance(info, dict):
            return str(info.get("nickname") or "").strip()
        return ""

    async def _fill_empty_marks(self, only_keys=None) -> None:
        """给备注为空的已保存账号补主播昵称（下载完再补）。

        已有备注绝不覆盖，拿不到昵称就空着，不报错；
        几个账号一起补时只写一次设置、只同步一次。
        """
        targets = [
            row
            for row in self.list_saved_accounts()
            if row["enable"]
            and not row["mark"]
            and (only_keys is None or _account_key(row["url"]) in only_keys)
        ]
        if not targets:
            return
        nicknames = {}
        for row in targets:
            match = _USER_ID_RE.search(row["url"])
            sec_user_id = match.group(1) if match else ""
            if not sec_user_id:
                try:
                    sec_user_id = await self.check_sec_user_id(row["url"])
                except CancelledError:
                    raise
                except Exception:
                    sec_user_id = ""
            nickname = await self._fetch_nickname(sec_user_id)
            if nickname:
                nicknames[_account_key(row["url"])] = nickname
        if not nicknames:
            return
        data = self.settings.read()
        accounts = data.get("accounts_urls") or []
        changed = []
        for item in accounts:
            if not isinstance(item, dict):
                continue
            key = _account_key(str(item.get("url") or ""))
            if key in nicknames and not str(item.get("mark") or "").strip():
                item["mark"] = nicknames[key]
                changed.append(nicknames[key])
        if not changed:
            return
        data["accounts_urls"] = accounts
        self.settings.update(data)
        self._sync_saved_accounts()
        self.logger.info("已保存主播：" + "、".join(changed))

    async def _download_saved_one(self, row: dict) -> None:
        """只下载点选的这一个主播；停用的直接启用他。"""
        data = self.settings.read()
        entry = self._find_saved_entry(data, row)
        if entry is None:
            self.logger.info("这个账号已经不在保存列表里了。")
            return
        url = str(entry.get("url") or "").strip()
        if not entry.get("enable", True):
            entry["enable"] = True
            self.settings.update(data)
            self._sync_saved_accounts()
            name = str(entry.get("mark") or "").strip()
            self.logger.info(
                f"「{name or url}」原来是停用状态，已启用并开始下载。"
            )
        sec_user_id = await self.check_sec_user_id(url)
        if not sec_user_id:
            self.logger.warning("没认出这个保存账号的主页链接，可能链接已经失效。")
            return
        await self.deal_account_detail(
            1,
            **{k: v for k, v in entry.items() if k != "url"},
            sec_user_id=sec_user_id,
        )
        self._print_unfinished_works()
        if not str(entry.get("mark") or "").strip():
            try:
                await self._fill_empty_marks({_account_key(url)})
            except CancelledError:
                raise
            except Exception:
                pass

    async def _download_saved_all(self) -> None:
        rows = self.list_saved_accounts()
        if not rows:
            self.logger.info("还没有保存账号。")
            return
        if not any(row["enable"] for row in rows):
            names = "、".join(row["mark"] or row["url"] for row in rows)
            self.logger.info(
                f"保存的账号都是停用状态，这次没有下载：{names}。"
            )
            return
        disabled = [r for r in rows if not r["enable"]]
        if disabled:
            names = "、".join(r["mark"] or r["url"] for r in disabled)
            self.logger.info(
                f"有 {len(disabled)} 个保存的账号是停用状态，这次跳过：{names}"
            )
        self._sync_saved_accounts()
        await self.account_detail_batch()
        try:
            await self._fill_empty_marks()
        except CancelledError:
            raise
        except Exception:
            pass

    async def _fetch_detail_author(
        self, detail_id: str
    ) -> tuple[str, str]:
        """认出是作品后查作者：复用原版 Detail 接口，
        返回 (sec_user_id, 昵称)；查不到返回 ("", "")。"""
        try:
            data = await wait_for(
                Detail(self.parameter, detail_id=detail_id).run(),
                timeout=30,
            )
        except CancelledError:
            raise
        except Exception:
            return "", ""
        if not isinstance(data, dict):
            return "", ""
        author = data.get("author") or {}
        if not isinstance(author, dict):
            return "", ""
        sec_user_id = str(
            author.get("sec_uid") or author.get("secUid") or ""
        ).strip()
        nickname = str(author.get("nickname") or "").strip()
        return sec_user_id, nickname

    async def _paste_new_account(self) -> None:
        """粘贴链接下载：整段分享文字直接粘，前后乱码不用删。
        主页链接直接下这个账号；作品链接先查作者，转成主页
        保存并下这个账号的作品。多个链接逐个认、去重后下。"""
        text = self.console.input(_("请粘贴链接: ")).strip()
        if not text or text.upper() == "Q":
            return
        urls = self.links.extract_urls(text)
        if not urls:
            self.logger.warning("没认出链接。把分享文字整段粘过来就行。")
            return
        users: dict[str, str] = {}  # sec_user_id -> 备注昵称（可空）
        detail_ids: list[str] = []
        short_failed = False
        unrecognized = False
        for url in urls:
            resolved = await self.links.resolve_url(url)
            kind, value = self.links.classify(resolved or url)
            if kind == "user":
                users.setdefault(value, "")
            elif kind == "detail":
                if value not in detail_ids:
                    detail_ids.append(value)
            elif resolved is None and "v.douyin.com" in url:
                short_failed = True
            else:
                unrecognized = True
        author_failed = False
        for detail_id in detail_ids:
            sec_user_id, nickname = await self._fetch_detail_author(
                detail_id
            )
            if not sec_user_id:
                author_failed = True
                continue
            self.logger.info(
                f"认出作品，作者{f'：{nickname}' if nickname else ''}"
            )
            if sec_user_id not in users or nickname:
                users[sec_user_id] = nickname or users.get(sec_user_id, "")
        if not users:
            if author_failed:
                self.logger.warning("认出是作品，但没查到作者。")
            elif short_failed:
                self.logger.warning("短链没打开。检查网络或 Cookie 再试。")
            elif unrecognized:
                self.logger.warning("没认出这是主页或作品链接。")
            return
        if author_failed:
            self.logger.warning("有作品没查到作者，先下认出来的。")
        if short_failed:
            self.logger.warning("有短链没打开，先下认出来的。")
        links = list(users)
        try:
            for sec_user_id, nickname in users.items():
                self._store_saved_account(
                    f"https://www.douyin.com/user/{sec_user_id}",
                    mark=nickname,
                    auto=True,
                )
        except CancelledError:
            raise
        except Exception:
            self.logger.warning("自动保存账号失败，不影响这次下载。")
        await self.__account_detail_handle(links, False)
        try:
            await self._fill_empty_marks(
                {f"user:{sec_user_id}" for sec_user_id in links}
            )
        except CancelledError:
            raise
        except Exception:
            pass

    async def _delete_saved_interactive(self) -> None:
        rows = self.list_saved_accounts()
        if not rows:
            self.logger.info("还没有保存账号。")
            return
        options = [self._saved_label(row) for row in rows] + ["返回"]
        select = choose("删除主播", options, self.console)
        if select.strip().upper() in {"", "Q"}:
            return
        try:
            n = int(select) - 1
        except ValueError:
            return
        if n in range(len(rows)):
            self._delete_saved_account(rows[n])

    async def account_acquisition_interactive(
        self,
        select="",
    ):
        """批量下载账号作品：先进保存账号列表，点哪个下哪个，
        与界面点击版同一份保存列表。"""
        # 旧 run_command 预设的来源序号按原意走：1=全部、2=粘贴新链接
        initial = {"1": "all", "2": "paste"}.get(
            str(select or safe_pop(self.run_command) or "")
        )
        while self.running:
            rows = self.list_saved_accounts()
            if initial:
                action, initial = initial, None
            else:
                unfinished = self._unfinished_works()
                if not rows:
                    self.console.info("还没有保存账号。")
                    options = ["粘贴链接下载"]
                    actions = ["paste"]
                    if unfinished:
                        options.append(f"未完成作品（{len(unfinished)} 个）")
                        actions.append("unfinished")
                    options.append("返回")
                    actions.append("return")
                    separate = None
                else:
                    # 尾部顺序（用户定）：粘贴链接下载、未完成作品、
                    # 下载全部主播、删除主播、返回
                    options = [self._saved_label(row) for row in rows] + [
                        "粘贴链接下载",
                    ]
                    actions = [None] * len(rows) + ["paste"]
                    if unfinished:
                        options.append(f"未完成作品（{len(unfinished)} 个）")
                        actions.append("unfinished")
                    options += ["下载全部主播", "删除主播", "返回"]
                    actions += ["all", "delete", "return"]
                    separate = (len(rows),)
                select = choose(
                    "保存账号",
                    options,
                    self.console,
                    separate=separate,
                )
                if select.strip().upper() in {"", "Q"}:
                    break
                try:
                    n = int(select) - 1
                except ValueError:
                    continue
                if rows and n in range(len(rows)):
                    await self._download_saved_one(rows[n])
                    continue
                action = actions[n] if n in range(len(actions)) else None
                if action is None:
                    continue
            if action == "all":
                await self._download_saved_all()
            elif action == "paste":
                await self._paste_new_account()
            elif action == "unfinished":
                self._unfinished_interactive()
            elif action == "delete":
                await self._delete_saved_interactive()
            else:
                break
        self.logger.info(_("已退出批量下载账号作品(抖音)模式"))


    async def account_detail_batch(self):
        await self.__account_detail_batch(self.accounts)

    async def __account_detail_batch(
        self,
        accounts: list[SimpleNamespace],
    ) -> None:
        count = SimpleNamespace(time=time(), success=0, failed=0)
        self.logger.info(
            _("共有 {count} 个账号的作品等待下载").format(count=len(accounts))
        )
        for index, data in enumerate(accounts, start=1):
            if not (sec_user_id := await self.check_sec_user_id(data.url)):
                self.logger.warning(
                    _(
                        "配置文件 {name} 参数的 url {url} 提取 sec_user_id 失败，错误配置：{data}"
                    ).format(
                        name="accounts_urls",
                        url=data.url,
                        data=vars(data),
                    )
                )
                count.failed += 1
                continue
            if not await self.deal_account_detail(
                index,
                **vars(data) | {"sec_user_id": sec_user_id},
            ):
                count.failed += 1
                continue
            count.success += 1
            if index != len(accounts):
                await suspend(index, self.console)
        self.__summarize_results(count, _("账号"))

    async def check_sec_user_id(self, sec_user_id: str) -> str:
        result = await self.links.run(sec_user_id, "user")
        return result[0] if len(result) > 0 else ""

    async def __account_detail_handle(self, links: list[str]):
        count = SimpleNamespace(time=time(), success=0, failed=0)
        for index, sec in enumerate(links, start=1):
            if not await self.deal_account_detail(index, sec_user_id=sec):
                count.failed += 1
                continue
            count.success += 1
            if index != len(links):
                await suspend(index, self.console)
        self.__summarize_results(count, _("账号"))

    async def deal_account_detail(
        self,
        index: int,
        sec_user_id: str,
        mark="",
        tab="post",
        earliest="",
        latest="",
        pages: int = None,
        cookie: str = None,
        proxy: str = None,
        **kwargs,
    ):
        # kwargs 容纳保存账号条目里界面版的额外字段（enable 等），原样忽略
        self.logger.info(
            _("开始处理第 {index} 个账号").format(index=index)
            if index
            else _("开始处理账号")
        )
        if not (
            info := await self.get_user_info_data(
                cookie,
                proxy,
                sec_user_id=sec_user_id,
            )
        ):
            self.logger.info(
                _("{sec_user_id} 获取账号信息失败，请检查 Cookie 登录状态！").format(
                    sec_user_id=sec_user_id
                )
            )
            if tab in {"favorite", "collection"}:
                return None
            self.logger.info(
                _(
                    "如果账号发布作品均为共创作品且该账号均不是作品作者时，请配置已登录的 Cookie 后重新运行程序，其余情况请无视该提示！"
                )
            )
        account_data, earliest, latest = await self._get_account_data(
            cookie=cookie,
            proxy=proxy,
            sec_user_id=sec_user_id,
            tab=tab,
            earliest=earliest,
            latest=latest,
            pages=pages,
        )
        if not any(account_data):
            return None
        return await self._batch_process_detail(
            account_data,
            user_id=sec_user_id,
            mark=mark,
            earliest=earliest,
            latest=latest,
            mode=tab or "post",
            info=info,
        )

    async def _get_account_data(
        self,
        cookie: str = None,
        proxy: str = None,
        sec_user_id: Union[str] = ...,
        tab: str = "post",
        earliest: str = "",
        latest: str = "",
        pages: int = None,
    ):
        return await Account(
            self.parameter,
            cookie,
            proxy,
            sec_user_id,
            tab,
            earliest,
            latest,
            pages,
        ).run()

    async def get_user_info_data(
        self,
        cookie: str = None,
        proxy: str = None,
        sec_user_id: Union[str, list[str]] = ...,
    ):
        return await Info(
            self.parameter,
            cookie,
            proxy,
            sec_user_id,
        ).run()

    async def _batch_process_detail(
        self,
        data: list[dict],
        info: dict = None,
        mode: str = "",
        mark: str = "",
        user_id: str = "",
        earliest: date = None,
        latest: date = None,
    ):
        self.logger.info(_("开始提取作品数据"))
        id_, name, mark = self.extractor.preprocessing_data(
            info or data,
            mode,
            mark,
            user_id,
        )
        if not all((id_, name, mark)):
            self.logger.error(_("提取账号或合集信息发生错误！"))
            return False
        self.__display_extracted_information(id_, name, mark)
        prefix = self._generate_prefix(mode)
        suffix = self._generate_suffix(mode)
        data = await self.extractor.run(
            data,
            name=name,
            mark=mark,
            earliest=earliest or date(2016, 9, 20),
            latest=latest or date.today(),
            same=mode == "post",
        )
        await self.cache.update_cache(
            self.parameter.folder_mode,
            prefix,
            suffix,
            id_,
            name,
            mark,
        )
        await self.download_detail_batch(
            data,
            mode=mode,
            mark=mark,
            user_id=id_,
            user_name=name,
        )
        return True

    @staticmethod
    def _generate_prefix(mode: str):
        match mode:
            case "post" | "favorite" | "collection":
                return "UID"
            case _:
                raise DownloaderError

    @staticmethod
    def _generate_suffix(mode: str):
        match mode:
            case "post":
                return _("发布作品")
            case "favorite":
                return _("喜欢作品")
            case "collection":
                return _("收藏作品")
            case _:
                raise DownloaderError

    def __display_extracted_information(
        self,
        id_: str,
        name: str,
        mark: str,
    ) -> None:
        self.logger.info(
            _("昵称/标题：{name}；标识：{mark}；ID：{id}").format(
                name=name,
                mark=mark,
                id=id_,
            ),
        )

    async def download_detail_batch(
        self,
        data: list[dict],
        mode: str = "",
        mark: str = "",
        user_id: str = "",
        user_name: str = "",
    ):
        # 记下这批作品的下载来源，写下载记录时一并存下，
        # 之后“删除作者下载记录”就能按来源分开处理、互不牵连。
        # 收藏等来源的记录可能由界面版写入，映射保留齐全。
        self.downloader.record_source = {
            "post": _("账号作品"),
            "favorite": _("账号作品"),
            "collection": _("收藏作品"),
            "mix": _("合集作品"),
            "collects": _("收藏夹"),
        }.get(mode, "")
        await self.downloader.run(
            data,
            mode=mode,
            mark=mark,
            user_id=user_id,
            user_name=user_name,
        )
