# ---------------------------------------------------------
# Copyright (C) 2026 krvstek
#
# DO NOT REMOVE OR ALTER THIS COPYRIGHT HEADER.
# This file is part of uni-apks.
# Canonical source: https://github.com/krvstek/uni-apks
#
# Licensed under the GNU GPLv3. You may modify this file,
# but you MUST keep this original copyright notice intact
# and prominently state any changes made.
# See the AUTHORS file in the root directory for details.
# ---------------------------------------------------------

import hashlib  # noqa: I001
import hmac
import json
import re
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import override

from bs4 import BeautifulSoup
from curl_cffi.requests.exceptions import RequestException

from src.core.network import NetworkError, NetworkManager
from src.scrapers.base import AppMetadata, BaseScraper, DownloadResult, ScraperError, parse_html

_API: str = "https://www.uptodown.app/eapi"
_API_HEADERS: dict[str, str] = {"User-Agent": "Dalvik/2.1.0 (Linux; U; Android 16; Pixel 8 Pro Build/BP4A.260205.001)", "Identificador": "Uptodown_Android", "Identificador-Version": "739"}
_API_HMAC_KEY: bytes = b"MDGMXUMdvHJBG/vjdFgmqX6LUdy7ecfwvYNd0gyfOCs="
_ABIS: frozenset[str] = frozenset({"arm64-v8a", "armeabi-v7a", "armeabi", "x86_64", "x86"})
_MAX_PAGES: int = 100
_NON_STABLE_RE: re.Pattern[str] = re.compile(r"(?<=\d)[\s._-]*(?:alpha|beta|secondary|extended)\d*\b", re.IGNORECASE)


class UptodownError(ScraperError):
    pass

@dataclass(slots=True, frozen=True)
class _Variant:
    file_id: str
    is_bundle: bool
    arch: str
    min_os: float = 0.0

def _info_row(soup: BeautifulSoup, label: str) -> str:
    for tr in soup.select("tr"):
        th, tds = tr.select_one("th"), tr.select("td")
        if th and tds and th.get_text(strip=True).lower() == label.lower():
            return tds[-1].get_text(" ", strip=True)
    return ""

def _arch_ok(label: str, arch: str) -> bool:
    abis = {a for a in re.split(r"[\s,]+", label.lower()) if a in _ABIS}
    if not abis:
        return True
    return {"arm64-v8a", "armeabi-v7a"} <= abis if arch == "all" else arch in abis

def _min_os(text: str) -> float:
    m = re.search(r"(\d+(?:\.\d+)?)(L?)", text)
    return float(m.group(1)) + (0.5 if m.group(2) else 0) if m else 0.0

def _parse_variants(html: str) -> list[_Variant]:
    content = parse_html(html).select_one(".content")
    variants: list[_Variant] = []
    arch = ""
    for child in content.find_all(recursive=False) if content else []:
        if "variant" not in (child.get("class") or []):
            arch = child.get_text(" ", strip=True)
            continue

        report = child.select_one(".v-report[data-file-id]")
        if report is None:
            continue

        kind = child.select_one(".v-file span")
        os_req = child.select_one(".v-os")
        variants.append(_Variant(file_id=str(report["data-file-id"]), is_bundle=kind is not None and kind.get_text(strip=True).lower() != "apk", arch=arch, min_os=_min_os(os_req.get_text(strip=True)) if os_req else 0.0))
    return variants

class UptodownScraper(BaseScraper):
    def __init__(self, net: NetworkManager) -> None:
        super().__init__(net)
        self._app_id: str = ""
        self._page: int = 0
        self._version_urls: dict[str, str] = {}

    @override
    def fetch_metadata(self, url: str) -> AppMetadata:
        soup = parse_html(self.net.get(f"{url}/download"))
        code = soup.select_one("#detail-app-name[data-code]")
        pkg_name = _info_row(soup, "Package Name")
        if code is None or not pkg_name:
            raise UptodownError("Package name not found")

        self._app_id, self._page, self._version_urls = str(code["data-code"]), 0, {}
        self._load_page(url)
        versions = [v for v in self._version_urls if not _NON_STABLE_RE.search(v)]
        return AppMetadata(pkg_name=pkg_name, versions=versions)

    @override
    def download(self, url: str, version: str, dest: Path, arch: str, dpi: str, version_code: str | None = None) -> DownloadResult:
        if version_code:
            raise UptodownError(f"Uptodown doesn't expose versionCodes, can't match pinned '{version_code}'")

        self.cached_metadata(url)
        while version not in self._version_urls and self._page < _MAX_PAGES and self._load_page(url):
            pass
        if version not in self._version_urls:
            raise UptodownError("Version not found")

        page_url = self._version_urls[version]
        soup = parse_html(self.net.get(page_url))
        if btn := soup.select_one(".button.variants[data-version]"):
            variants = _parse_variants(json.loads(self.net.get(f"{url.rpartition('/')[0]}/app/{self._app_id}/version/{btn['data-version']}/files", headers={"Referer": page_url})).get("content") or "")
        elif btn := soup.select_one("#detail-download-button[data-file-id]"):
            variants = [_Variant(file_id=str(btn["data-file-id"]), is_bundle=_info_row(soup, "File type").lower() != "apk", arch=_info_row(soup, "Architecture"))]
        else:
            raise UptodownError("Download button not found")

        matches = [v for v in variants if _arch_ok(v.arch, arch)]
        if not matches:
            raise UptodownError("No matching variant found")

        api_headers = self._api_headers()
        last_exc: NetworkError | None = None
        for variant in sorted(matches, key=lambda v: (v.is_bundle, v.min_os)):
            data = json.loads(self.net.get(f"{_API}/apps/{self._app_id}/file/{variant.file_id}/downloadUrl?update=0", headers=api_headers)).get("data") or {}
            if not (link := data.get("downloadURL")):
                continue

            out_path = dest.with_suffix(".apkm") if variant.is_bundle else dest
            try:
                self.net.download(str(link), out_path, parts=4)
            except NetworkError as exc:
                last_exc = exc
                continue
            return DownloadResult(path=out_path, is_bundle=variant.is_bundle)
        raise UptodownError("No hosted variant found") from last_exc

    def _load_page(self, url: str) -> bool:
        self._page += 1
        items = json.loads(self.net.get(f"{url}/apps/{self._app_id}/versions/{self._page}")).get("data") or []
        for item in items:
            v_url = item["versionURL"]
            self._version_urls.setdefault(item["version"].strip(), f"{v_url['url']}/{v_url['extraURL']}/{v_url['versionID']}")
        return bool(items)

    def _api_headers(self) -> dict[str, str]:
        ts = str(int(time.time()))
        ident = secrets.token_hex(8)
        form = {"identifier": ident, "id_plataforma": "13", "lang": "en", "unixtime": ts, "hmac": hmac.new(_API_HMAC_KEY, ts.encode(), hashlib.sha256).hexdigest()}
        try:
            resp = self.net.session.post(f"{_API}/auth/token?identifier={ident}", data=form, headers=_API_HEADERS, timeout=30)
        except RequestException as exc:
            raise UptodownError(f"API auth failed: {exc}") from exc
        if resp.status_code != 200 or not (token := resp.json().get("token")):
            raise UptodownError(f"API auth failed (HTTP {resp.status_code})")
        return _API_HEADERS | {"Authorization": f"Bearer {token}"}
