from re import compile
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from ..custom import IMPERSONATE, wait
from ..tools import DownloaderError, Retry, capture_error_request

if TYPE_CHECKING:
    from curl_cffi.requests import AsyncSession, get, head

    from ..config import Parameter

__all__ = ["Requester"]

# 短链跳转时换个身份再试：手机浏览器 UA、不带 Cookie，
# 免得桌面端请求被拦时连最终地址都拿不到。
_MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) "
    "Version/17.4 Mobile/15E148 Safari/604.1"
)


class Requester:
    # 只认 ASCII 链接字符：整段分享文字里链接后面直接跟中文、
    # 乱码时，链接到中文前就停，不把后面的字吞进链接里。
    URL = compile(r"(https?://[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+)")

    def __init__(
        self,
        params: "Parameter",
        client: "AsyncSession",
        headers: dict[str, str],
        impersonate: str = IMPERSONATE,
    ):
        self.client = client
        self.headers = headers
        self.impersonate = impersonate
        self.log = params.logger
        self.max_retry = params.max_retry
        self.timeout = params.timeout

    @classmethod
    def extract_urls(cls, text: str) -> list[str]:
        """从整段分享文字里抠链接：前后中文乱码不用删，
        链接尾巴上的标点也不算链接的一部分。"""
        urls = []
        for match in cls.URL.finditer(text or ""):
            url = match.group(1).rstrip(".,;:!?")
            # 尾巴上的右括号多半是文字里的括号，不是链接的
            while url.endswith((")", "]", "}")) and url.count(
                url[-1]
            ) > url.count({")": "(", "]": "[", "}": "{"}[url[-1]]):
                url = url[:-1].rstrip(".,;:!?")
            if url and url not in urls:
                urls.append(url)
        return urls

    async def run(
        self,
        text: str,
        proxy: str = None,
    ) -> str:
        urls = self.extract_urls(text)
        if not urls:
            return ""
        result = []
        for url in urls:
            result.append(await self.resolve_url(url, proxy=proxy) or url)
            await wait()
        return " ".join(result)

    async def resolve_url(self, url: str, proxy: str = None) -> str | None:
        """跟跳转拿最终地址。最终页面状态码不正常也照用最终
        地址（抖音主页/作品页常对程序请求回 403，但跳转已经
        发生了）；一次不行换 HEAD、换不带 Cookie 的手机身份
        再试。实在拿不到返回 None，由调用方报「短链没打开」，
        不再拿原短链去匹配正则装认不出。"""
        attempts = (
            ("GET", self.headers),
            ("HEAD", self.headers),
            ("GET", self._mobile_headers()),
        )
        for method, headers in attempts:
            try:
                response = await self._request_once(
                    method, url, headers, proxy
                )
            except Exception as error:
                self.log.info(f"解析链接失败（{method}）: {error}", False)
                continue
            final = str(getattr(response, "url", "") or "")
            if not final:
                continue
            self.log.info(f"Response URL: {final}", False)
            self.log.info(
                f"Response Code: {getattr(response, 'status_code', '')}",
                False,
            )
            if self._is_short_host(url) and self._is_short_host(final):
                # 还停在短链域名上，等于没跳出去，换个办法再试
                continue
            return final
        return None

    @staticmethod
    def _is_short_host(url: str) -> bool:
        return (urlparse(url).hostname or "").lower() == "v.douyin.com"

    def _mobile_headers(self) -> dict:
        headers = {
            key: value
            for key, value in (self.headers or {}).items()
            if key.lower() not in {"cookie", "uifid"}
        }
        headers["User-Agent"] = _MOBILE_UA
        return headers

    async def _request_once(self, method, url, headers, proxy):
        if proxy:
            from curl_cffi.requests import get as sync_get
            from curl_cffi.requests import head as sync_head

            request = sync_head if method == "HEAD" else sync_get
            return request(
                url,
                headers=headers,
                proxy=proxy,
                impersonate=self.impersonate,
                allow_redirects=True,
                verify=False,
                timeout=self.timeout,
            )
        request = self.client.head if method == "HEAD" else self.client.get
        return await request(url, headers=headers)

    @Retry.retry
    @capture_error_request
    async def request_url(
        self,
        url: str,
        content="url",
        proxy: str = None,
    ):
        self.log.info(f"URL: {url}", False)
        if content == "url":
            # 只要最终地址：状态码不正常也不丢，见 resolve_url
            return await self.resolve_url(url, proxy=proxy)
        match bool(proxy):
            case True:
                response = self.request_url_get_proxy(
                    url,
                    proxy,
                )
            case False:
                response = await self.request_url_get(url)
            case _:
                raise DownloaderError
        self.log.info(f"Response URL: {response.url}", False)
        self.log.info(f"Response Code: {response.status_code}", False)
        self.log.info(f"Response Headers: {dict(response.headers)}", False)
        match content:
            case "text":
                return response.text
            case "content":
                return response.content
            case "json":
                return response.json()
            case "headers":
                return response.headers
            case _:
                raise DownloaderError

    async def request_url_head(
        self,
        url: str,
    ):
        return await self.client.head(
            url,
            headers=self.headers,
        )

    def request_url_head_proxy(
        self,
        url: str,
        proxy: str,
    ):
        from curl_cffi.requests import head

        return head(
            url,
            headers=self.headers,
            proxy=proxy,
            impersonate=self.impersonate,
            allow_redirects=True,
            verify=False,
            timeout=self.timeout,
        )

    async def request_url_get(
        self,
        url: str,
    ):
        response = await self.client.get(
            url,
            headers=self.headers,
        )
        response.raise_for_status()
        return response

    def request_url_get_proxy(
        self,
        url: str,
        proxy: str,
    ):
        from curl_cffi.requests import get

        response = get(
            url,
            headers=self.headers,
            proxy=proxy,
            impersonate=self.impersonate,
            allow_redirects=True,
            verify=False,
            timeout=self.timeout,
        )
        response.raise_for_status()
        return response
