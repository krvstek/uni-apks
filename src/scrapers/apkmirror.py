# ---------------------------------------------------------
# Copyright (C) 2026 krvstek (Original Author)
# Copyright (C) 2026 The uni-apks Contributors (Modifications)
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

import re  # noqa: I001
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import override
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from src.core.network import NetworkManager, ResourceNotFoundError
from src.scrapers.base import AppMetadata, BaseScraper, DownloadResult, ScraperError, parse_html

_BASE: str = "https://www.apkmirror.com"
_DEFAULT_ARCH: frozenset[str] = frozenset({"universal", "noarch", "arm64-v8a + armeabi-v7a", "arm64-v8a + armeabi"})
_DEFAULT_DPI: tuple[str, ...] = ("nodpi", "-480dpi", "-640dpi")
_ARCH_MISMATCH: int = 2
_NON_STABLE_RE: re.Pattern[str] = re.compile(r"(?<=\d)[\s._-]*(?:alpha|beta|secondary|extended)\d*\b", re.IGNORECASE)


class APKMirrorError(ScraperError):
    pass

class _NotHostedError(APKMirrorError):
    def __init__(self) -> None:
        super().__init__("APKMirror lists this build but only links to Google Play")

@dataclass(slots=True, frozen=True)
class _Variant:
    url: str
    is_bundle: bool
    arch: str
    dpi: str
    version_code: str | None
    title: str

def _slug(version: str) -> str:
    return re.sub(r"[\s._-]+", "-", re.sub(r"[^a-z0-9\s._-]", "", version.lower())).strip("-")

def _release_segment(href: str) -> str:
    return urlparse(href).path.rstrip("/").rpartition("/")[2]

def _match_release(hrefs: Iterable[str], wanted: list[str]) -> str | None:
    hrefs = list(hrefs)
    for v in wanted:
        target = _slug(v)
        for href in hrefs:
            seg = _release_segment(href).removesuffix("-release").removesuffix("-apk")
            if seg == target or (seg.endswith(f"-{target}") and not seg.removesuffix(f"-{target}").rpartition("-")[2].isdigit()):
                return href
    return None

def _arch_rank(cell: str, arch: str) -> int:
    if arch != "all" and arch in re.split(r"[\s,+]+", cell.lower()):
        return 0
    return 1 if cell in _DEFAULT_ARCH else _ARCH_MISMATCH

def _dpi_ok(dpi_text: str, target: str) -> bool:
    if target in ("all", "any"):
        return True
    if target in ("nodpi", "anydpi"):
        return not dpi_text or dpi_text in {"nodpi", "anydpi"}
    clean = target.lstrip("-").removesuffix("dpi")
    return dpi_text == target or dpi_text == f"{clean}dpi" or dpi_text.endswith(f"-{clean}dpi")

def _parse_row(row: Tag) -> _Variant | None:
    cells = row.select("div.table-cell")
    if len(cells) < 4:
        return None

    link = cells[0].select_one("a")
    if not link or not link.get("href"):
        return None

    badge = cells[0].select_one(".apkm-badge")
    kind = badge.get_text(strip=True).upper() if badge else "APK"
    if kind not in ("APK", "BUNDLE"):
        return None

    version_code = None
    for span in cells[0].select("span.colorLightBlack"):
        if "wrapText" not in (span.get("class") or []) and not span.select_one(".dateyear_utc"):
            txt = span.get_text(strip=True)
            if txt.isdigit():
                version_code = txt
                break

    return _Variant(url=urljoin(_BASE, str(link["href"])), is_bundle=kind == "BUNDLE", arch=cells[1].get_text(strip=True), dpi=cells[3].get_text(strip=True).lower(), version_code=version_code, title=link.get_text(strip=True))

def _download_button(soup: BeautifulSoup) -> Tag | None:
    buttons = [*soup.select("a.downloadButton[href]"), *soup.select("a[href*='/download/?key']")]
    return next((b for b in buttons if "forcebaseapk" not in str(b["href"]).lower()), buttons[0] if buttons else None)

def _is_play_listing(soup: BeautifulSoup) -> bool:
    return any("play.google.com/store/apps/details" in str(t.get("href") or t.get("content") or "") for t in soup.select("link[rel=canonical], meta[property='og:url']"))

class APKMirrorScraper(BaseScraper):
    def __init__(self, net: NetworkManager) -> None:
        super().__init__(net)
        self._category: str = ""
        self._release_urls: dict[str, str] = {}

    @override
    def fetch_metadata(self, url: str) -> AppMetadata:
        resp_html = self.net.get(url)
        self._category = url.rstrip("/").rpartition("/")[2]
        m = re.search(r"play\.google\.com/store/apps/details\?id=([\w.]+)", resp_html)
        if not m:
            raise APKMirrorError("Package name not found")

        soup = parse_html(self.net.get(f"https://www.apkmirror.com/uploads/?appcategory={self._category}"))
        versions: list[str] = []
        for a in soup.select("#primary a.fontBlack[href*='-release/']"):
            text = a.get_text(strip=True)
            if _NON_STABLE_RE.search(text):
                continue
            v = text.split()[-1]
            self._release_urls[v] = urljoin("https://www.apkmirror.com", str(a["href"]))
            versions.append(v)
        return AppMetadata(pkg_name=m.group(1), versions=versions)

    @override
    def download(self, url: str, version: str, dest: Path, arch: str, dpi: str, version_code: str | None = None) -> DownloadResult:
        soup_release = parse_html(self._release_html(url, version))
        if not soup_release.select_one("div.table-row.headerFont:last-child"):
            return self._download_from_page(soup_release, None, dest)

        variants = self._pick_variants(soup_release, dpi, arch, version_code=version_code, version=version)
        if not variants:
            raise APKMirrorError("No matching variant found")

        for variant in variants:
            try:
                return self._download_from_page(parse_html(self.net.get(variant.url)), variant.is_bundle, dest)
            except _NotHostedError:
                continue
        raise _NotHostedError

    def _release_html(self, url: str, version: str) -> str:
        clean_ver = version.partition("-")[0]
        wanted = [version] if clean_ver == version or _NON_STABLE_RE.search(version) else [version, clean_ver]
        release_url = next((self._release_urls[v] for v in wanted if v in self._release_urls), None) or _match_release(self._release_urls.values(), wanted)
        if release_url is None:
            if html := self._constructed_release_html(version):
                return html

            soup = parse_html(self.net.get(f"{url.rstrip('/')}/?s={clean_ver}"))
            hrefs = (urljoin(_BASE, str(a["href"])) for a in soup.select("a.fontBlack[href*='-release/']"))
            release_url = _match_release((h for h in hrefs if f"/{self._category}/" in h), wanted)

        if release_url is None:
            raise APKMirrorError("Version not found")

        try:
            return self.net.get(release_url)
        except ResourceNotFoundError:
            raise APKMirrorError("Version not found") from None

    def _constructed_release_html(self, version: str) -> str | None:
        for v, href in self._release_urls.items():
            suffix = f"{_slug(v)}-release"
            seg = _release_segment(href)
            if not seg.endswith(suffix):
                continue

            app_url = href.rstrip("/").rpartition("/")[0]
            try:
                return self.net.get(f"{app_url}/{seg.removesuffix(suffix)}{_slug(version)}-release/")
            except ResourceNotFoundError:
                return None
        return None

    def _download_from_page(self, soup: BeautifulSoup, is_bundle: bool | None, dest: Path) -> DownloadResult:
        btn = _download_button(soup)
        if btn is None:
            raise APKMirrorError("Download button not found")

        label = btn.get_text(" ", strip=True).lower()
        if "play store" in label or "google play" in label:
            raise _NotHostedError
        if is_bundle is None:
            is_bundle = "bundle" in label

        btn_url = urljoin(_BASE, str(btn["href"]))
        soup_final = parse_html(self.net.get(btn_url))
        if _is_play_listing(soup_final):
            raise _NotHostedError

        dl_link = soup_final.select_one("a#download-link[href]") or soup_final.select_one("a[href*='download.php']")
        if dl_link is None:
            raise APKMirrorError("Download link not found")

        final_url = urljoin(_BASE, str(dl_link["href"]))
        if "forcebaseapk=true" in f"{btn_url} {final_url}".lower():
            is_bundle = False
        out_path = dest.with_suffix(".apkm") if is_bundle else dest
        self.net.download(final_url, out_path)
        return DownloadResult(path=out_path, is_bundle=is_bundle)

    @staticmethod
    def _pick_variants(soup: BeautifulSoup, dpi: str, arch: str, version_code: str | None = None, version: str = "") -> list[_Variant]:
        rows: list[_Variant] = []
        for row in reversed(soup.select("div.table-row.headerFont")):
            variant = _parse_row(row)
            if variant is not None:
                rows.append(variant)
        for word in ("beta", "lite"):
            if version and word not in version.lower():
                rows = [v for v in rows if word not in v.title.lower()]

        pinned = False
        if version_code is not None:
            exact = [v for v in rows if v.version_code == version_code]
            if not exact and any(v.version_code for v in rows):
                return []
            rows, pinned = exact or rows, bool(exact)

        targets = tuple(d.strip().lower() for d in dpi.split(",") if d.strip()) if dpi else _DEFAULT_DPI
        if pinned and not dpi:
            targets = (*targets, "all")

        ranked: list[_Variant] = []
        for target in targets:
            for is_bundle in (False, True):
                matches = [v for v in rows if v.is_bundle == is_bundle and _dpi_ok(v.dpi, target) and (pinned or _arch_rank(v.arch, arch) < _ARCH_MISMATCH)]
                matches.sort(key=lambda v: _arch_rank(v.arch, arch))
                ranked.extend(v for v in matches if v not in ranked)
        return ranked
