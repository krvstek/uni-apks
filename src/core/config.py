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

import os
import shlex
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, TypedDict

TEMP_DIR: Path = Path("temp")
BUILD_DIR: Path = Path("build")
CONFIG_PATH: Path = Path("config.toml")
CONFIGS_DIR: Path = Path("configs")
SOURCES: tuple[str, ...] = ("apkmirror", "uptodown", "github")
VALID_ARCHES: frozenset[str] = frozenset({"both", "all", "arm64-v8a", "armeabi-v7a", "x86_64", "x86"})


@dataclass(slots=True, frozen=True)
class Config:
    parallel_jobs: int
    cli_version: str
    cli_source: str
    strict_sigcheck: bool
    track_apk: bool
    arch: str
    dpi: str

_GLOBAL_KEYS: frozenset[str] = frozenset(f.name.replace("_", "-") for f in fields(Config))
_BRAND_KEYS: frozenset[str] = (_GLOBAL_KEYS - {"parallel-jobs", "strict-sigcheck"}) | {"brand", "enabled"}

class PatchSpec(TypedDict):
    version: str
    include: list[str]
    exclude: list[str]

@dataclass(slots=True, frozen=True)
class AppEntry:
    table: str
    app_name: str
    brand: str
    arch: str
    explicit_arch: bool
    dpi: str
    version: str
    dl_urls: dict[str, str]
    patcher_args: list[str]
    patches: dict[str, PatchSpec]
    exclusive_patches: bool
    cli_source: str
    cli_version: str
    skip_sigcheck: bool
    enabled: bool
    changelog_keywords: list[str]
    track_apk: bool

def load_toml(path: Path) -> dict[str, Any]:
    with path.open("rb") as fp:
        return tomllib.load(fp)

def _parse_bool(d: dict[str, Any], key: str, default: bool) -> bool:
    value = d.get(key, default)
    if isinstance(value, bool):
        return value

    raise ValueError(f"'{key}' must be a boolean (true/false without quotes), got {type(value).__name__}")

def load_global_config(path: Path = CONFIG_PATH) -> Config:
    data = load_toml(path) if path.is_file() else {}
    return parse_config(data)

def discover_brand_configs(configs_dir: Path = CONFIGS_DIR) -> dict[str, Path]:
    if not configs_dir.is_dir():
        return {}

    configs: dict[str, Path] = {}
    for cfg_path in sorted(configs_dir.glob("*/config.toml")):
        if not cfg_path.is_file():
            continue
        key = cfg_path.parent.name.lower()
        if key in configs:
            raise ValueError(f"Duplicate brand config directory for '{key}' in '{configs_dir}'")
        configs[key] = cfg_path
    return configs

def parse_config(data: dict[str, Any]) -> Config:
    tables = [k for k, v in data.items() if isinstance(v, dict)]
    if tables:
        names = ", ".join(f"[{t}]" for t in tables)
        raise ValueError(f"Unexpected app table(s) {names} in '{CONFIG_PATH}'. Move app configs to '{CONFIGS_DIR}/<brand>/config.toml'")

    invalid = sorted(data.keys() - _GLOBAL_KEYS)
    if invalid:
        names = ", ".join(f"'{k}'" for k in invalid)
        raise ValueError(f"Invalid global option(s) {names} in '{CONFIG_PATH}'")
    arch = ""
    if "arch" in data and (arch := str(data["arch"])) not in VALID_ARCHES:
        raise ValueError(f"Wrong arch '{arch}' in '{CONFIG_PATH}'")
    return Config(
        parallel_jobs=int(str(data.get("parallel-jobs", os.process_cpu_count() or 1))),
        cli_version=str(data.get("cli-version", "latest")),
        cli_source=str(data.get("cli-source", "github:MorpheApp/morphe-desktop")),
        strict_sigcheck=_parse_bool(data, "strict-sigcheck", True),
        track_apk=_parse_bool(data, "track-apk", False),
        arch=arch,
        dpi=str(data.get("dpi", "")),
    )

def parse_app_entries(data: dict[str, Any], main: Config, brand: str) -> list[AppEntry]:
    invalid = sorted(k for k, v in data.items() if not isinstance(v, dict) and k not in _BRAND_KEYS)
    if invalid:
        names = ", ".join(f"'{k}'" for k in invalid)
        raise ValueError(f"Invalid brand option(s) {names} for '{brand}'")

    brand_name = str(data.get("brand", brand))
    brand_cli_source = str(data.get("cli-source", main.cli_source))
    brand_cli_version = str(data.get("cli-version", main.cli_version))
    brand_track_apk = _parse_bool(data, "track-apk", main.track_apk)
    brand_arch = main.arch
    if "arch" in data and (brand_arch := str(data["arch"])) not in VALID_ARCHES:
        raise ValueError(f"Wrong arch '{brand_arch}' for '{brand}'")
    brand_dpi = str(data.get("dpi", main.dpi))
    brand_enabled = _parse_bool(data, "enabled", True)

    entries: list[AppEntry] = []
    for table_name, t in data.items():
        if not isinstance(t, dict):
            continue

        raw_arch = brand_arch
        if "arch" in t and (raw_arch := str(t["arch"])) not in VALID_ARCHES:
            raise ValueError(f"Wrong arch '{raw_arch}' for '{table_name}'")

        dl_urls: dict[str, str] = {}
        for src in SOURCES:
            url = t.get(f"{src}-dlurl")
            if isinstance(url, str):
                dl_urls[src] = url.rstrip("/").removesuffix("download").rstrip("/")

        raw_patches = t.get("patches", {})
        if not isinstance(raw_patches, dict):
            raise ValueError(f"'patches' for '{table_name}' must be a TOML table")

        patches: dict[str, PatchSpec] = {}
        for k, v in raw_patches.items():
            if isinstance(v, list):
                patches[str(k)] = PatchSpec(version="latest", include=[str(p) for p in v], exclude=[])
            elif isinstance(v, dict):
                patches[str(k)] = PatchSpec(version=str(v.get("version", "latest")), include=[str(p) for p in v.get("include", [])], exclude=[str(p) for p in v.get("exclude", [])])

        raw_keywords = t.get("changelog-keywords")
        if raw_keywords is not None and not isinstance(raw_keywords, list):
            raise ValueError(f"'changelog-keywords' must be a list for '{table_name}'")

        keywords = [s.lower() for k in (raw_keywords or []) if (s := str(k).strip())]

        entries.append(AppEntry(
            table=table_name,
            app_name=str(t.get("app-name", table_name.replace("-", " "))),
            brand=str(t.get("brand", brand_name)),
            arch=raw_arch or "arm64-v8a",
            explicit_arch=bool(raw_arch),
            dpi=str(t.get("dpi", brand_dpi)),
            version=str(t.get("version", "auto")),
            dl_urls=dl_urls,
            patcher_args=shlex.split(str(t.get("patcher-args", ""))),
            patches=patches,
            exclusive_patches=_parse_bool(t, "exclusive-patches", False),
            cli_source=str(t.get("cli-source", brand_cli_source)),
            cli_version=str(t.get("cli-version", brand_cli_version)),
            skip_sigcheck=_parse_bool(t, "skip-sigcheck", False),
            enabled=brand_enabled and _parse_bool(t, "enabled", True),
            changelog_keywords=keywords,
            track_apk=_parse_bool(t, "track-apk", brand_track_apk),
        ))
    return entries
