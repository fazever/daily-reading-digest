from __future__ import annotations

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}


def build_session(timeout: int = 15, proxy_url: str | None = None) -> requests.Session:
    """构建带自动重试与系统代理支持的 HTTP Session。"""
    session = requests.Session()
    session.headers.update(DEFAULT_HEADERS)
    # 默认 trust_env=True，会自动识别 Windows 系统代理与 HTTP(S)_PROXY 环境变量
    session.trust_env = True
    if proxy_url:
        session.proxies.update({"http": proxy_url, "https": proxy_url})

    retry = Retry(
        total=2,
        backoff_factor=0.6,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET", "HEAD"),
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    session.request_timeout = timeout  # type: ignore[attr-defined]
    return session
