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

import json
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from src.core.config import TEMP_DIR
from src.core.logger import pr, wpr
from src.core.network import NetworkError, NetworkManager

APKSIGNER: Path = Path("bin/apksigner.jar")
_KNOWN_PREFIXES: tuple[str, ...] = ("gitlab:", "github:")


class PrebuiltsError(Exception):
    pass

def ver_key(ver: str) -> tuple[int, ...]:
    base = ver.partition("-")[0]
    return tuple(int(x) for x in re.findall(r"\d+", base)) or (0,)

def _strip_src_prefix(src: str) -> str:
    for prefix in _KNOWN_PREFIXES:
        if src.startswith(prefix):
            return src.removeprefix(prefix)
    raise PrebuiltsError(f"Unknown source scheme in {src!r}, expected one of {_KNOWN_PREFIXES}")

def get_highest_ver(versions: list[str]) -> str:
    clean = [v.strip() for v in versions if v.strip()]
    if not clean:
        raise ValueError("Empty version list")
    return max(clean, key=ver_key)

def fetch_cli(cli_src: str, cli_ver: str, net: NetworkManager) -> Path:
    cli_org = _strip_src_prefix(cli_src).partition("/")[0]
    cli_dir = TEMP_DIR / cli_org.lower()
    cli_dir.mkdir(parents=True, exist_ok=True)
    jar, changelog = _fetch_single_asset(cli_src, "CLI", cli_ver, "jar", cli_dir, net)
    if changelog:
        with (cli_dir / "changelog.md").open("a", encoding="utf-8") as f:
            f.write(changelog)
    return jar

def fetch_mpp(src: str, ver: str, net: NetworkManager) -> Path:
    org = _strip_src_prefix(src).partition("/")[0]
    cl_dir = TEMP_DIR / org.lower()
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

def _build_changelog(tag: str, org: str, name: str, tag_name: str, gitlab: bool, clean_src: str) -> str:
    changelog = f"> ⚙️ » {tag}: `{org}/{name}`  \n"
    if tag == "Patches" and tag_name:
        if gitlab:
            changelog += f"[🔗 » Changelog](https://gitlab.com/{clean_src}/-/releases/{tag_name})\n\n"
        else:
            changelog += f"[🔗 » Changelog](https://github.com/{clean_src}/releases/tag/{tag_name})\n\n"
    return changelog

def fetch_patches_manifest(src: str, ver: str, net: NetworkManager) -> dict[str, Any] | None:
    if ver not in ("latest", "dev"):
        return None

    gitlab = src.startswith("gitlab:")
    clean_src = _strip_src_prefix(src)
    branch = "dev" if ver == "dev" else "main"
    url = (
        f"https://gitlab.com/{clean_src}/-/raw/{branch}/patches-bundle.json"
        if gitlab
        else f"https://raw.githubusercontent.com/{clean_src}/{branch}/patches-bundle.json"
    )
    try:
        data = json.loads(net.get(url))
    except (NetworkError, json.JSONDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None

def _asset_name_from_url(download_url: str, version: str, ext: str) -> str:
    raw_name = re.sub(r'[<>:"/\\|?*]', "_", urlparse(download_url).path.rsplit("/", 1)[-1]).strip()
    if raw_name.lower().endswith(f".{ext.lower()}"):
        return raw_name

    if raw_name:
        return f"{raw_name}.{ext}"

    return f"patches-{version.lstrip('vV')}.{ext}"

def _resolve_raw_asset(src: str, clean_src: str, ver: str, ext: str, gitlab: bool, net: NetworkManager) -> tuple[str, str, str] | None:
    if ext == "mpp" and ver in ("latest", "dev"):
        manifest = fetch_patches_manifest(src, ver, net)
        if not manifest:
            return None

        version = str(manifest.get("version") or "").strip()
        download_url = str(manifest.get("download_url") or "").strip()
        if not version or not download_url:
            return None

        tag_name = version if version.lower().startswith("v") else f"v{version}"
        return tag_name, _asset_name_from_url(download_url, version, ext), download_url

    if gitlab:
        return None

    if ext == "jar":
        repo = clean_src.partition("/")[2]
        if not repo:
            return None

        if ver in ("latest", "dev"):
            branch = "dev" if ver == "dev" else "main"
            props_url = f"https://raw.githubusercontent.com/{clean_src}/refs/heads/{branch}/gradle.properties?t={int(time.time() // 60)}"
            try:
                props = net.get(props_url, headers={"Cache-Control": "no-cache"})
            except NetworkError:
                return None
            m = re.search(r"^\s*version\s*=\s*(\S+)", props, re.MULTILINE)
            if not m:
                return None
            raw_ver = m.group(1).strip()
            if ver == "latest" and "dev" in raw_ver.lower():
                return None
            clean_ver = raw_ver.lstrip("vV")
            tag_name = f"v{clean_ver}"
        elif ver != "*":
            clean_ver = ver.lstrip("vV")
            tag_name = ver
        else:
            return None
        asset_name = f"{repo}-{clean_ver}-all.jar"
        return tag_name, asset_name, f"https://github.com/{clean_src}/releases/download/{tag_name}/{asset_name}"

    if ext == "mpp" and ver not in ("latest", "dev", "*"):
        clean_ver = ver.lstrip("vV")
        asset_name = f"patches-{clean_ver}.mpp"
        return ver, asset_name, f"https://github.com/{clean_src}/releases/download/{ver}/{asset_name}"

    return None

def _cleanup_old_assets(cl_dir: Path, keep: Path, ext: str) -> None:
    for old_file in cl_dir.glob(f"*.{ext}"):
        if old_file != keep and old_file.is_file() and not old_file.name.startswith("tmp."):
            old_file.unlink(missing_ok=True)

def _fetch_single_asset(src: str, tag: str, ver: str, ext: str, cl_dir: Path, net: NetworkManager) -> tuple[Path, str]:
    gitlab = src.startswith("gitlab:")
    clean_src = _strip_src_prefix(src)
    org = clean_src.partition("/")[0]
    if resolved := _resolve_raw_asset(src, clean_src, ver, ext, gitlab, net):
        tag_name, asset_name, download_url = resolved
        if file := _find_cached(cl_dir, tag_name, ext):
            return file, _build_changelog(tag, org, file.name, tag_name, gitlab, clean_src)

        file = cl_dir / asset_name
        pr(f"Getting '{asset_name}' from '{download_url}'")
        try:
            net.download(download_url, file)
            _cleanup_old_assets(cl_dir, file, ext)
            return file, _build_changelog(tag, org, asset_name, tag_name, gitlab, clean_src)
        except NetworkError as exc:
            wpr(f"Direct download failed for {src} @ {tag_name}, falling back to releases API: {exc}")

    if gitlab:
        project = clean_src.replace("/", "%2F")
        base_url = f"https://gitlab.com/api/v4/projects/{project}/releases"
    else:
        base_url = f"https://api.github.com/repos/{clean_src}/releases"

    release: dict[str, Any] = {}
    if ver == "dev":
        releases = json.loads(net.get(base_url) if gitlab else net.get(base_url, headers=net.gh_headers))
        ver = get_highest_ver([r["tag_name"] for r in releases if r.get("tag_name")])
    elif ver == "latest":
        latest_url = f"{base_url}/permalink/latest" if gitlab else f"{base_url}/latest"
        release = json.loads(net.get(latest_url) if gitlab else net.get(latest_url, headers=net.gh_headers))
        ver = release.get("tag_name", "")

    if file := _find_cached(cl_dir, ver, ext):
        tag_name = _tag_from_filename(file)
        return file, _build_changelog(tag, org, file.name, tag_name, gitlab, clean_src)

    if not release:
        release_url = f"{base_url}/{ver}" if gitlab else f"{base_url}/tags/{ver}"
        release = json.loads(net.get(release_url) if gitlab else net.get(release_url, headers=net.gh_headers))

    raw_assets = release.get("assets", {}).get("links", []) if gitlab else release.get("assets", [])
    asset = _get_target_asset(raw_assets, ext, src, ver)
    file = cl_dir / asset["name"]

    if gitlab:
        asset_url = asset.get("direct_asset_url") or asset["url"]
        pr(f"Getting '{asset['name']}' from '{asset_url}'")
        net.download(asset_url, file)
    elif browser_url := asset.get("browser_download_url"):
        pr(f"Getting '{asset['name']}' from '{browser_url}'")
        try:
            net.download(browser_url, file)
        except NetworkError:
            asset_url = asset["url"]
            pr(f"Retrying '{asset['name']}' from '{asset_url}'")
            net.download(asset_url, file, headers=net.gh_headers | {"Accept": "application/octet-stream"})
    else:
        asset_url = asset["url"]
        pr(f"Getting '{asset['name']}' from '{asset_url}'")
        net.download(asset_url, file, headers=net.gh_headers | {"Accept": "application/octet-stream"})

    _cleanup_old_assets(cl_dir, file, ext)
    tag_name = release.get("tag_name", "")
    return file, _build_changelog(tag, org, asset["name"], tag_name, gitlab, clean_src)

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
