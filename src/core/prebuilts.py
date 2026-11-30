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

import hashlib
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from src.core.config import TEMP_DIR
from src.core.logger import pr, wpr
from src.core.network import NetworkError, NetworkManager

APKSIGNER: Path = Path("bin/apksigner.jar")
_KNOWN_PREFIXES: tuple[str, ...] = ("gitlab:", "github:", "codeberg:", "json:")


class PrebuiltsError(Exception):
    pass

def ver_key(ver: str) -> tuple[int, ...]:
    base = ver.partition("-")[0]
    return tuple(int(x) for x in re.findall(r"\d+", base)) or (0,)

def _parse_src(src: str) -> tuple[str, str]:
    for prefix in _KNOWN_PREFIXES:
        if src.startswith(prefix):
            scheme = prefix.removesuffix(":")
            value = src.removeprefix(prefix).strip()
            if scheme == "json":
                parsed = urlparse(value)
                if parsed.scheme not in ("http", "https") or not parsed.netloc or not parsed.path.lower().endswith(".json"):
                    raise PrebuiltsError(f"Invalid JSON source URL {src!r}")
                return scheme, value
            clean = value.strip("/").removesuffix(".git").strip("/")
            if "/" not in clean:
                raise PrebuiltsError(f"Invalid {scheme} source {src!r}, expected '{prefix}owner/repo'")
            return scheme, clean
    raise PrebuiltsError(f"Unknown source scheme in {src!r}, expected one of {_KNOWN_PREFIXES}")

def get_highest_ver(versions: list[str]) -> str:
    clean = [v.strip() for v in versions if v.strip()]
    if not clean:
        raise ValueError("Empty version list")
    return max(clean, key=ver_key)

def fetch_cli(cli_src: str, cli_ver: str, net: NetworkManager) -> Path:
    scheme, clean = _parse_src(cli_src)
    if scheme == "json":
        raise PrebuiltsError(f"JSON source is not supported for CLI: {cli_src!r}")
    cli_dir = TEMP_DIR / clean.partition("/")[0].lower()
    cli_dir.mkdir(parents=True, exist_ok=True)
    jar, changelog = _fetch_single_asset(cli_src, "CLI", cli_ver, "jar", cli_dir, net)
    if changelog:
        with (cli_dir / "changelog.md").open("a", encoding="utf-8") as f:
            f.write(changelog)
    return jar

def fetch_mpp(src: str, ver: str, net: NetworkManager) -> Path:
    scheme, clean = _parse_src(src)
    if scheme == "json":
        host = (urlparse(clean).hostname or "json").lower()
        cl_dir = TEMP_DIR / f"json-{host}-{hashlib.sha256(clean.encode()).hexdigest()[:8]}"
    else:
        cl_dir = TEMP_DIR / clean.partition("/")[0].lower()
    cl_dir.mkdir(parents=True, exist_ok=True)
    mpp, changelog = _fetch_single_asset(src, "Patches", ver, "mpp", cl_dir, net)
    if changelog:
        with (cl_dir / "changelog.md").open("a", encoding="utf-8") as f:
            f.write(changelog)
    return mpp

def _get_target_asset(assets: list[dict[str, Any]], ext: str, src: str, ver: str) -> dict[str, Any]:
    suffix = f".{ext}"
    matches: list[dict[str, Any]] = []
    non_dev: list[dict[str, Any]] = []
    for a in assets:
        name = a.get("name", "")
        if not name.endswith(suffix):
            continue
        matches.append(a)
        if "-dev" not in name:
            non_dev.append(a)

    target = non_dev if (len(matches) > 1 and non_dev) else matches
    if not target:
        raise PrebuiltsError(f"No asset (.{ext}) found for {src} @ {ver}")

    if len(target) > 1:
        wpr(f"More than 1 asset found for {src} @ {ver}, falling back to the first one")
    return target[0]

def _build_changelog(tag: str, label: str, name: str, tag_name: str, scheme: str, clean_src: str, page_url: str = "") -> str:
    changelog = f"> ⚙️ » {tag}: `{label}/{name}`  \n"
    if tag == "Patches":
        url = page_url
        if not url and tag_name:
            if scheme == "gitlab":
                url = f"https://gitlab.com/{clean_src}/-/releases/{tag_name}"
            elif scheme == "codeberg":
                url = f"https://codeberg.org/{clean_src}/releases/tag/{tag_name}"
            elif scheme == "github":
                url = f"https://github.com/{clean_src}/releases/tag/{tag_name}"
        if url:
            changelog += f"[🔗 » Changelog]({url})\n\n"
    return changelog

def fetch_patches_manifest(src: str, ver: str, net: NetworkManager) -> dict[str, Any] | None:
    scheme, clean_src = _parse_src(src)
    if scheme == "json":
        url = clean_src
    else:
        if ver not in ("latest", "dev"):
            return None
        branch = "dev" if ver == "dev" else "main"
        if scheme == "gitlab":
            url = f"https://gitlab.com/{clean_src}/-/raw/{branch}/patches-bundle.json"
        elif scheme == "codeberg":
            url = f"https://codeberg.org/{clean_src}/raw/branch/{branch}/patches-bundle.json"
        else:
            url = f"https://raw.githubusercontent.com/{clean_src}/{branch}/patches-bundle.json"
    try:
        data = json.loads(net.get(url))
    except (NetworkError, json.JSONDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None

def _resolve_raw_asset(src: str, scheme: str, clean_src: str, ver: str, ext: str, net: NetworkManager) -> tuple[str, str, str, str] | None:
    if ext == "mpp" and (scheme == "json" or ver in ("latest", "dev")):
        manifest = fetch_patches_manifest(src, ver, net)
        if not manifest:
            if scheme == "json":
                raise PrebuiltsError(f"Failed to fetch JSON patch manifest from '{src}'")
            return None

        version = str(manifest.get("version") or "").strip()
        download_url = str(manifest.get("download_url") or "").strip()
        if not version or not download_url:
            if scheme == "json":
                raise PrebuiltsError(f"Invalid JSON patch manifest from '{src}': missing 'version' or 'download_url'")
            return None

        if scheme == "json" and ver not in ("latest", "dev", "*") and version.lstrip("vV").lower() != ver.lstrip("vV").lower():
            raise PrebuiltsError(f"JSON source '{src}' provides version '{version}', requested '{ver}'")

        clean_ver = version.lstrip("vV")
        tag_name = version if version.lower().startswith("v") else f"v{version}"
        page_url = str(manifest.get("page_url") or "").strip()
        name = Path(urlparse(download_url).path).name
        if not name.lower().endswith(f".{ext.lower()}"):
            name = f"patches-{clean_ver}.{ext}"
        elif clean_ver and clean_ver.lower() not in name.lower():
            name = f"{name[: -(len(ext) + 1)]}-{clean_ver}.{ext}"
        return tag_name, name, download_url, page_url

    if scheme == "gitlab":
        return None

    if scheme == "codeberg":
        if ext == "mpp" and ver not in ("latest", "dev", "*"):
            clean_ver = ver.lstrip("vV")
            asset_name = f"patches-{clean_ver}.mpp"
            return ver, asset_name, f"https://codeberg.org/{clean_src}/releases/download/{ver}/{asset_name}", ""
        return None

    if ext == "jar" and ver in ("latest", "dev"):
        repo = clean_src.partition("/")[2]
        branch = "dev" if ver == "dev" else "main"
        try:
            props = net.get(f"https://raw.githubusercontent.com/{clean_src}/{branch}/gradle.properties")
        except NetworkError:
            return None
        if not (m := re.search(r"^\s*version\s*=\s*(\S+)", props, re.MULTILINE)):
            return None
        clean_ver = m.group(1).lstrip("vV")
        asset_name = f"{repo}-{clean_ver}-all.jar"
        return f"v{clean_ver}", asset_name, f"https://github.com/{clean_src}/releases/download/v{clean_ver}/{asset_name}", ""

    return None

def _cleanup_old_assets(cl_dir: Path, keep: Path, ext: str) -> None:
    for old_file in cl_dir.glob(f"*.{ext}"):
        if old_file != keep and old_file.is_file() and not old_file.name.startswith("tmp."):
            old_file.unlink(missing_ok=True)

def _fetch_single_asset(src: str, tag: str, ver: str, ext: str, cl_dir: Path, net: NetworkManager) -> tuple[Path, str]:
    scheme, clean_src = _parse_src(src)
    label = (urlparse(clean_src).hostname or "json").lower() if scheme == "json" else clean_src.partition("/")[0]
    if resolved := _resolve_raw_asset(src, scheme, clean_src, ver, ext, net):
        tag_name, asset_name, download_url, page_url = resolved
        if file := _find_cached(cl_dir, tag_name, ext):
            return file, _build_changelog(tag, label, file.name, tag_name, scheme, clean_src, page_url)

        file = cl_dir / asset_name
        pr(f"Getting '{asset_name}' from '{download_url}'")
        try:
            net.download(download_url, file)
            _cleanup_old_assets(cl_dir, file, ext)
            return file, _build_changelog(tag, label, asset_name, tag_name, scheme, clean_src, page_url)
        except NetworkError as exc:
            if scheme == "json":
                raise PrebuiltsError(f"Failed to download '{asset_name}' from '{download_url}': {exc}") from exc
            wpr(f"Direct download failed for {src} @ {tag_name}, falling back to releases API: {exc}")

    is_gitlab = scheme == "gitlab"
    is_codeberg = scheme == "codeberg"
    cb_headers = {"Accept": "application/json"}

    if is_gitlab:
        project = clean_src.replace("/", "%2F")
        base_url = f"https://gitlab.com/api/v4/projects/{project}/releases"
    elif is_codeberg:
        base_url = f"https://codeberg.org/api/v1/repos/{clean_src}/releases"
    else:
        base_url = f"https://api.github.com/repos/{clean_src}/releases"

    release: dict[str, Any] = {}
    if ver == "dev":
        if is_codeberg:
            raw_releases = json.loads(net.get(f"{base_url}?limit=50", headers=cb_headers))
            releases = [r for r in raw_releases if isinstance(r, dict) and r.get("tag_name") and not r.get("draft")]
            if not releases:
                raise PrebuiltsError(f"No releases found for {src}")
            ver = get_highest_ver([r["tag_name"] for r in releases])
            release = next((r for r in releases if r["tag_name"] == ver), {})
        else:
            releases = json.loads(net.get(base_url) if is_gitlab else net.get(base_url, headers=net.gh_headers))
            ver = get_highest_ver([r["tag_name"] for r in releases if r.get("tag_name")])
    elif ver == "latest":
        if is_codeberg:
            release = json.loads(net.get(f"{base_url}/latest", headers=cb_headers))
        else:
            latest_url = f"{base_url}/permalink/latest" if is_gitlab else f"{base_url}/latest"
            release = json.loads(net.get(latest_url) if is_gitlab else net.get(latest_url, headers=net.gh_headers))
        ver = release.get("tag_name", "")

    if file := _find_cached(cl_dir, ver, ext):
        tag_name = _tag_from_filename(file) or ver
        return file, _build_changelog(tag, label, file.name, tag_name, scheme, clean_src)

    if not release:
        if is_codeberg:
            release = json.loads(net.get(f"{base_url}/tags/{ver}", headers=cb_headers))
        else:
            release_url = f"{base_url}/{ver}" if is_gitlab else f"{base_url}/tags/{ver}"
            release = json.loads(net.get(release_url) if is_gitlab else net.get(release_url, headers=net.gh_headers))

    if is_gitlab:
        raw_assets = (release.get("assets") or {}).get("links") or []
    else:
        raw_assets = release.get("assets") or []
    asset = _get_target_asset(raw_assets, ext, src, ver)
    file = cl_dir / asset["name"]

    if is_gitlab:
        asset_url = asset.get("direct_asset_url") or asset["url"]
        pr(f"Getting '{asset['name']}' from '{asset_url}'")
        net.download(asset_url, file)
    elif is_codeberg:
        asset_url = asset.get("browser_download_url") or asset["url"]
        pr(f"Getting '{asset['name']}' from '{asset_url}'")
        net.download(asset_url, file, headers={"Accept": "application/octet-stream"})
    else:
        asset_url = asset.get("browser_download_url") or asset["url"]
        pr(f"Getting '{asset['name']}' from '{asset_url}'")
        headers = (net.gh_headers | {"Accept": "application/octet-stream"}) if asset_url == asset["url"] else None
        net.download(asset_url, file, headers=headers)

    _cleanup_old_assets(cl_dir, file, ext)
    tag_name = release.get("tag_name", "")
    return file, _build_changelog(tag, label, asset["name"], tag_name, scheme, clean_src)

def _find_cached(dir_path: Path, name_ver: str, ext: str) -> Path | None:
    pattern = f"*.{ext}" if name_ver == "*" else f"*{name_ver.lstrip('v')}*.{ext}"
    candidates: list[Path] = []
    for path in dir_path.glob(pattern):
        if not path.is_file() or path.name.startswith("tmp."):
            continue
        candidates.append(path)
    return max(candidates, key=lambda p: ver_key(p.name), default=None)

def _tag_from_filename(file: Path) -> str:
    if m := re.search(r"-(\d[\w.]*)(?:-[^.]+)?\.\w+$", file.name):
        return f"v{m.group(1)}"
    return ""
