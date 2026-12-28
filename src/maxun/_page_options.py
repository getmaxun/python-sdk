"""Client-side checks for page options (the server's ``scrapeOptions``).

The limits mirror the server's validator (utils/robotConfigValidation.ts), so a
mistake is reported before any request is sent. Wrong types raise TypeError;
wrong values and unknown keys raise ValueError.
"""

import dataclasses
import re
from typing import Any, Dict, List, Mapping, Optional

from ._utils import to_camel

WAIT_FOR_MAX = 60000
TIMEOUT_MIN = 1000
TIMEOUT_MAX = 120000
SELECTOR_MAX_LENGTH = 500
TAGS_MAX = 50
HEADERS_MAX = 50
HEADER_VALUE_MAX_LENGTH = 4096
COOKIES_MAX = 100
COOKIE_FIELD_MAX_LENGTH = 500
NETWORK_URLS_MAX = 10
NETWORK_SCROLLS_MAX = 50
NETWORK_URL_MAX_LENGTH = 2048

#: Options every page accepts (scrape, crawl and search), as snake_case names.
PAGE_OPTION_KEYS = (
    "only_main_content", "wait_for", "wait_for_selector", "timeout", "include_tags",
    "exclude_tags", "headers", "cookies", "block_ads",
)
#: Options only scrape robots accept.
SCRAPE_ONLY_KEYS = ("mobile", "network_urls", "network_scrolls")
SCRAPE_OPTION_KEYS = PAGE_OPTION_KEYS + SCRAPE_ONLY_KEYS

_DISALLOWED_HEADERS = ("host", "content-length", "cookie")
_HEADER_NAME = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")
_COOKIE_KEYS = ("name", "value", "domain", "path")


def _snake(key: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", key).lower()


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _as_dict(value: Any, field: str) -> Dict[str, Any]:
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: getattr(value, f.name) for f in dataclasses.fields(value)}
    if isinstance(value, Mapping):
        return dict(value)
    raise TypeError(f"{field} must be a PageOptions/ScrapePageOptions or a dict, not {type(value).__name__}.")


def _check_int(value: Any, name: str, low: int, high: int) -> int:
    if not _is_int(value):
        raise TypeError(f"{name} must be an integer number of milliseconds, not {type(value).__name__}.")
    if not low <= value <= high:
        raise ValueError(f"{name} must be between {low} and {high} (milliseconds), got {value}.")
    return value


def _check_tags(value: Any, name: str) -> List[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        raise TypeError(f"{name} must be a list of CSS selectors.")
    if len(value) > TAGS_MAX:
        raise ValueError(f"{name} accepts at most {TAGS_MAX} selectors, got {len(value)}.")
    out = []
    for i, selector in enumerate(value):
        if not isinstance(selector, str):
            raise TypeError(f"{name}[{i}] must be a string.")
        if not selector.strip():
            raise ValueError(f"{name}[{i}] must not be empty.")
        if len(selector) > SELECTOR_MAX_LENGTH:
            raise ValueError(f"{name}[{i}] must be at most {SELECTOR_MAX_LENGTH} characters.")
        out.append(selector.strip())
    return out


def _check_network_urls(value: Any, name: str) -> List[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        raise TypeError(f'{name} must be a list of URL patterns, e.g. ["*/api/products*"].')
    if len(value) > NETWORK_URLS_MAX:
        raise ValueError(f"{name} accepts at most {NETWORK_URLS_MAX} URL patterns, got {len(value)}.")
    out = []
    for i, pattern in enumerate(value):
        if not isinstance(pattern, str):
            raise TypeError(f"{name}[{i}] must be a string.")
        if not pattern.strip():
            raise ValueError(f"{name}[{i}] must not be empty.")
        if len(pattern) > NETWORK_URL_MAX_LENGTH:
            raise ValueError(f"{name}[{i}] must be at most {NETWORK_URL_MAX_LENGTH} characters.")
        out.append(pattern.strip())
    return out


def _check_headers(value: Any, name: str) -> Dict[str, str]:
    if not isinstance(value, Mapping):
        raise TypeError(f"{name} must be a dict of header names to string values.")
    if len(value) > HEADERS_MAX:
        raise ValueError(f"{name} accepts at most {HEADERS_MAX} headers, got {len(value)}.")
    out: Dict[str, str] = {}
    for header, header_value in value.items():
        if not isinstance(header, str):
            raise TypeError(f"{name} keys must be header names (strings).")
        if not _HEADER_NAME.match(header):
            raise ValueError(f'{name} has an invalid header name "{header}".')
        if header.lower() in _DISALLOWED_HEADERS:
            hint = " (use cookies=[...] instead)" if header.lower() == "cookie" else ""
            raise ValueError(f"{name} cannot set {header}{hint}.")
        if not isinstance(header_value, str):
            raise TypeError(f'{name}["{header}"] must be a string.')
        if len(header_value) > HEADER_VALUE_MAX_LENGTH or "\r" in header_value or "\n" in header_value:
            raise ValueError(
                f'{name}["{header}"] must be a single-line string of at most {HEADER_VALUE_MAX_LENGTH} characters.'
            )
        out[header] = header_value  # header names are sent exactly as given
    return out


def _check_cookies(value: Any, name: str) -> List[Dict[str, str]]:
    if not isinstance(value, (list, tuple)):
        raise TypeError(f"{name} must be a list of Cookie objects or dicts.")
    if len(value) > COOKIES_MAX:
        raise ValueError(f"{name} accepts at most {COOKIES_MAX} cookies, got {len(value)}.")
    out = []
    for i, cookie in enumerate(value):
        at = f"{name}[{i}]"
        cookie = _as_dict(cookie, at)
        unknown = [k for k in cookie if k not in _COOKIE_KEYS]
        if unknown:
            raise ValueError(f"Unknown {at} key(s): {', '.join(map(str, unknown))}. Allowed: {', '.join(_COOKIE_KEYS)}.")
        cookie_name, cookie_value = cookie.get("name"), cookie.get("value")
        if not isinstance(cookie_name, str):
            raise TypeError(f"{at}.name must be a string.")
        if not cookie_name.strip():
            raise ValueError(f"{at}.name must not be empty.")
        if not isinstance(cookie_value, str):
            raise TypeError(f"{at}.value must be a string.")
        if len(cookie_value) > HEADER_VALUE_MAX_LENGTH:
            raise ValueError(f"{at}.value must be at most {HEADER_VALUE_MAX_LENGTH} characters.")
        entry = {"name": cookie_name.strip(), "value": cookie_value}
        for key in ("domain", "path"):
            part = cookie.get(key)
            if part is None:
                continue
            if not isinstance(part, str):
                raise TypeError(f"{at}.{key} must be a string.")
            if len(part) > COOKIE_FIELD_MAX_LENGTH:
                raise ValueError(f"{at}.{key} must be at most {COOKIE_FIELD_MAX_LENGTH} characters.")
            if part.strip():
                entry[key] = part.strip()
        out.append(entry)
    return out


def build_page_options(value: Any, *, allow_mobile: bool, field: str = "page_options") -> Optional[Dict[str, Any]]:
    """Validate page options and return the camelCase ``scrapeOptions`` payload.

    ``value`` is a :class:`~maxun.PageOptions`, :class:`~maxun.ScrapePageOptions`
    or a dict with snake_case or camelCase keys. Returns ``None`` when nothing is
    set. ``allow_mobile`` is True only for scrape robots.
    """
    if value is None:
        return None
    allowed = SCRAPE_OPTION_KEYS if allow_mobile else PAGE_OPTION_KEYS
    options: Dict[str, Any] = {}
    for key, option in _as_dict(value, field).items():
        name = _snake(str(key))
        if name in SCRAPE_ONLY_KEYS and not allow_mobile:
            if option is None:
                continue
            raise ValueError(f"{field}.{name} only applies to scrape robots, not to crawl or search pages.")
        if name not in allowed:
            raise ValueError(f"Unknown {field} key(s): {key}. Allowed: {', '.join(allowed)}.")
        if option is not None:
            options[name] = option

    out: Dict[str, Any] = {}
    for key in ("only_main_content", "block_ads", "mobile"):
        if key in options:
            if not isinstance(options[key], bool):
                raise TypeError(f"{field}.{key} must be True or False.")
            out[key] = options[key]
    if "wait_for" in options:
        out["wait_for"] = _check_int(options["wait_for"], f"{field}.wait_for", 0, WAIT_FOR_MAX)
    if "timeout" in options:
        out["timeout"] = _check_int(options["timeout"], f"{field}.timeout", TIMEOUT_MIN, TIMEOUT_MAX)
    if "wait_for_selector" in options:
        selector = options["wait_for_selector"]
        if not isinstance(selector, str):
            raise TypeError(f"{field}.wait_for_selector must be a CSS selector string.")
        if len(selector) > SELECTOR_MAX_LENGTH:
            raise ValueError(f"{field}.wait_for_selector must be at most {SELECTOR_MAX_LENGTH} characters.")
        if selector.strip():
            out["wait_for_selector"] = selector.strip()
    for key in ("include_tags", "exclude_tags"):
        if key in options:
            tags = _check_tags(options[key], f"{field}.{key}")
            if tags:
                out[key] = tags
    if "network_scrolls" in options:
        scrolls = options["network_scrolls"]
        if not _is_int(scrolls):
            raise TypeError(f"{field}.network_scrolls must be an integer, not {type(scrolls).__name__}.")
        if not 0 <= scrolls <= NETWORK_SCROLLS_MAX:
            raise ValueError(f"{field}.network_scrolls must be between 0 and {NETWORK_SCROLLS_MAX}, got {scrolls}.")
        if scrolls:
            out["network_scrolls"] = scrolls
    if "network_urls" in options:
        urls = _check_network_urls(options["network_urls"], f"{field}.network_urls")
        if urls:
            out["network_urls"] = urls
    if "headers" in options:
        headers = _check_headers(options["headers"], f"{field}.headers")
        if headers:
            out["headers"] = headers
    if "cookies" in options:
        cookies = _check_cookies(options["cookies"], f"{field}.cookies")
        if cookies:
            out["cookies"] = cookies

    return {to_camel(key): option for key, option in out.items()} or None


def pop_page_options(config: Dict[str, Any]) -> Any:
    """Remove page options from a crawl/search config dict (any spelling) and return them."""
    found = None
    for key in ("page_options", "pageOptions", "scrape_options", "scrapeOptions"):
        if key in config:
            value = config.pop(key)
            if value is not None:
                found = value
    return found
