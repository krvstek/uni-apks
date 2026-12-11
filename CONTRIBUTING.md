<div align="center">
<a href="#-features"><img src="https://readme-typing-svg.demolab.com/?font=Google+Sans&size=25&pause=1000&color=4500FF&center=true&vCenter=true&random=false&width=550&lines=%F0%9F%93%A6+Pre-built+APKs+from+various+patch+sources"></a>

[![Build Status](https://img.shields.io/github/actions/workflow/status/krvstek/uni-apks/ci.yml?style=flat-square&logo=githubactions&logoColor=%23FFFFFF&label=Build%20Status&color=%234500FF)](https://github.com/krvstek/uni-apks/actions/workflows/ci.yml)   [![Python 3.14](https://img.shields.io/badge/Python-3.14+-4500FF?style=flat-square&logo=python&logoColor=%23FFFFFF)](https://www.python.org/downloads/)   [![Telegram](https://img.shields.io/badge/Telegram-Channel-4500FF?style=flat-square&logo=telegram&logoColor=%23FFFFFF)](https://t.me/uni_apks)
<br>
[![Downloads](https://img.shields.io/github/downloads/krvstek/uni-apks/total?style=flat-square&logo=simpleanalytics&logoColor=%23FFFFFF&label=Downloads&color=%234500FF)](https://github.com/krvstek/uni-apks/blob/main/configs/README.md)   [![Views](https://hitscounter.dev/api/hit?url=https%3A%2F%2Fgithub.com%2Fkrvstek%2Funi-apks&label=Views&icon=eye-fill&color=%234500ff&message=&style=flat-square&tz=Europe%2FWarsaw)](https://github.com/krvstek/uni-apks/blob/main/configs/README.md)
<br>

Here you will find a step-by-step technical guide on how to set up your environment, run the patching script, customize the build configuration, and contribute to the project's development.
</div>

## 💻 Build Locally

1. 📋 **Requirements**:

- [Git](https://git-scm.com/downloads)
- [Python](https://www.python.org/downloads/latest/python3.14)
- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- [Java](https://adoptium.net/temurin/releases?version=21&os=any&arch=any)

2. 📥 **Installation**:

```bash
git clone --depth 1 https://github.com/krvstek/uni-apks.git
cd uni-apks
```

No further setup needed, as `uv` handles the Python environment and dependencies automatically.

3. ▶️ **Running**:

```bash
uv run main.py # build all apps from all brands
uv run main.py --brand morphe # build all apps for a specific brand
uv run main.py --brand morphe --target SomeApp # build a specific app from a brand
uv run main.py --target SomeApp OtherApp # build multiple specific apps
uv run main.py --arch arm64-v8a # build all apps with arch override
uv run main.py --target SomeApp --arch arm64-v8a # build with arch override
uv run main.py --target SomeApp --dpi nodpi # build with dpi override
uv run main.py --target SomeApp --arch arm64-v8a --dpi nodpi # build with arch and dpi override
uv run main.py --clear # remove build/, temp/ and build.md
```

Output APKs are saved to `build/`.

> [!TIP]
> If a scraper encounters a Cloudflare challenge locally, run the solver in the background on port 8000:
> ```bash
> # Native with uv:
> git clone https://github.com/sarperavci/CloudflareBypassForScraping.git
> cd CloudflareBypassForScraping && uv run python server.py
>
> # Or via Docker:
> docker run -d -p 8000:8000 ghcr.io/sarperavci/cloudflarebypassforscraping:latest
> ```

## ⚙️ Configuration

> [!TIP]
> You can use **[uni-gen](https://krvstek.github.io/uni-gen/)** to generate and validate `configs/<brand>/config.toml` (as well as optional root `config.toml` and `sig.txt`) directly in your browser, including loading supported apps and patches from a patch list.

Configuration is split into two tiers:

- **`config.toml`** (project root, optional) - global options only (`parallel-jobs`, `strict-sigcheck`, and global defaults for `cli-source`, `cli-version`, `arch`, `dpi`, `track-apk`). App tables are not allowed here.
- **`configs/<brand>/config.toml`** - per-brand configuration. The folder name identifies the brand; top-level keys define brand-level defaults inherited by every `[App]` table in that file. Brand-specific assets (e.g. icons, headers) can live alongside it in `configs/<brand>/assets/`.

```toml
# configs/<brand>/config.toml
[SomeApp]
apkmirror-dlurl = "https://www.apkmirror.com/apk/inc/app"
# uptodown-dlurl = "https://app.en.uptodown.com/android"
# github-dlurl = "https://github.com/owner/repo/releases/tag/app"

[SomeApp.patches]
# Simple form - fetches latest version, applies listed patches
"github:owner/some-patches" = ["Patch name A", "Patch name B"]

# Full form - pin a specific version and/or list patches to include
"github:owner/some-other-patches" = { version = "v1.2.3", include = ["Patch name C"] }
```

1. 📱 **Available options**:

| 🔑 Key | 📝 Description | 🔤 Default | 📌 Scope |
|:------:|:--------------:|:----------:|:--------:|
| `parallel-jobs` | Number of concurrent builds | `CPU count` | **Global only** |
| `strict-sigcheck` | Fail the build if an app is missing from `sig.txt` (see note below) | `true` | **Global only** |
| `cli-version` | CLI version to fetch (`latest`, `dev`, or a specific version string) | `latest` | Global / Brand / Per-app |
| `cli-source` | GitHub, GitLab, or Codeberg repo for CLI (`github:owner/repo`, `gitlab:owner/repo`, or `codeberg:owner/repo`) | `github:MorpheApp/morphe-desktop` | Global / Brand / Per-app |
| `arch` | Target architecture (`arm64-v8a`, `armeabi-v7a`, `both`, `all`, `x86_64`, `x86`) | `arm64-v8a` (`armeabi-v7a` for TV, Wear OS and car apps) | Global / Brand / Per-app |
| `dpi` | Target screen DPI (`nodpi`, `480dpi`, `all`, or comma-separated fallback list) | `nodpi` (with fallback, any DPI for TV, Wear OS and car apps) | Global / Brand / Per-app |
| `track-apk` | Trigger builds when a newer APK version is found on download source, even if there are no new patch releases | `false` | Global / Brand / Per-app |
| `brand` | Used in output filenames | `brand folder name` | Brand / Per-app |
| `enabled` | Set to `false` to skip this brand or entry | `true` | Brand / Per-app |
| `app-name` | Display name used in output filename and build label | `table name (hyphens replaced by spaces)` | Per-app |
| `version` | Target version (`auto`, `latest`, `exp`, or a specific version string) - `latest` fetches the newest APK available in the download source, `exp` also considers experimental patch versions, `auto` only stable ones. If no patch lists the chosen version, patching is forced with `-f` | `auto` | Per-app |
| `changelog-keywords` | List of keywords used to detect if this app was updated in the release notes | `[]` | Per-app |
| `apkmirror-dlurl` | APKMirror page URL | `-` | Per-app |
| `uptodown-dlurl` | Uptodown page URL. Not used when patches pin a versionCode | `-` | Per-app |
| `github-dlurl` | GitHub Releases page URL | `-` | Per-app |
| `exclusive-patches` | Only apply patches listed in `[AppName.patches]`, exclude everything else | `false` | Per-app |
| `patcher-args` | Extra arguments passed directly to Morphe CLI | `-` | Per-app |
| `skip-sigcheck` | Completely bypasses signature checks for this app (see note below) | `false` | **Per-app only** |

**`[AppName.patches]` table** - defines which patch bundles to use and which patches to apply from each:

| Field | Description | Default |
|:-----:|:-----------:|:-------:|
| key | Patch source (`github:owner/repo`, `gitlab:owner/repo`, `codeberg:owner/repo`, or `json:https://.../patches-bundle.json`) | - |
| `version` | Version to fetch (`latest`, `dev`, or a specific tag) | `latest` |
| `include` | List of patch names to apply from this source. Empty list applies all patches | `[]` |
| `exclude` | List of patch names to explicitly disable from this source | `[]` |

Each patch source is fetched exactly once and reused across all apps that reference the same `(source, version)` pair.

2. 🔏 **Signature verification flags**:

The build system includes two independent flags for controlling APK signature verification.

* `strict-sigcheck` **(Global root level only | Default: `true`)**  
Controls the strict requirement for `sig.txt`:
> - When set to `false`, the build will not fail if an app is missing from `sig.txt` (useful for forks and local testing). If a signature entry does exist, it is still verified normally.

* `skip-sigcheck` **(Per-app [AppName] level only | Default: `false`)**  
Acts as a total bypass of signature verification for one specific app.
> - When set to `true`, the build completely ignores `sig.txt` and native APK certificate checks for that app. Use this only for pre-modified APKs (e.g. with PairIP removed) where the original certificate is gone.


**How to add a signature entry to `sig.txt`** (only needed when `skip-sigcheck` is `false`):

> * **Method 1 (Quick):** Copy the original SHA-256 fingerprint directly from a trusted source like **APKMirror** (listed on every APK download page).
> * **Method 2 (Manual):** Use the provided toolchain on the original, unmodified APK: `java -jar apksigner.jar verify --print-certs <app.apk>`
> 
> Format for `sig.txt`: `<sha256-fingerprint>  <package.name>`

3. 🤖 **Smart Build**:

When `changelog-keywords` are defined for an application, the CI will only build that app if its keywords are found in the upstream patch release notes.

* `changelog-keywords` **(Per-app level only | Default: `[]`)**  
A list of keyword strings to search for in the release notes. If not specified, the app will always be built regardless of changelog content.

4. ➕ **Adding a new patch source**:

- Create a new lowercase directory `configs/<brand>/` with a `config.toml` containing your app entries and `[AppName.patches]` tables (plus an optional `assets/` folder for custom icons/headers).
- Both `.github/workflows/ci.yml` (dynamic brand matrix) and `.github/workflows/build.yml` (string `patch_source` input) pick up new brands automatically.
- Optionally add `configs/<brand>/README.md` with your app list / Obtainium links and add the brand to `configs/README.md`.

5. 🔑 **Keystore**:

To sign APKs with a custom keystore, create a `.env` file in the project root:

```env
KEYSTORE_BASE64=<base64-encoded keystore>
KEYSTORE_PASS=<keystore password>
KEYSTORE_ALIAS=<keystore alias>
```

To encode an existing keystore:

```bash
base64 -w 0 my.keystore
```

On **GitHub Actions**, set `KEYSTORE_BASE64`, `KEYSTORE_PASS` and `KEYSTORE_ALIAS` as repository secrets under **Settings → Secrets and variables → Actions** instead of a `.env` file, as they are passed to the build automatically.

If no keystore is configured, `uni-apks.keystore` (a public PKCS12 fallback keystore with alias and password `uni-apks`) is used if it exists in the project root. If neither is present, the CLI signs with its built-in debug keystore. On **GitHub Actions** this means every release will have a different signature, making app updates **impossible**.

## 🤝 Contributing

1. 🐞 **Bug reports**:

For bugs in the **build script itself**, use the [Script Bug Report](https://github.com/krvstek/uni-apks/issues/new?template=script.yml) template. For bugs in **patched applications**, use the [Build Result Bug Report](https://github.com/krvstek/uni-apks/issues/new?template=build.yml) template.

2. **💡 Suggestions**:

Feature ideas belong in the [Discussions](https://github.com/krvstek/uni-apks/discussions) tab, as this keeps the issue tracker focused on bugs.

3. **🛠️ Pull Requests**:

Pull requests are welcome. AI-assisted contributions are accepted, but all changes must be manually reviewed before submitting, as you are responsible for every line you put your name on. I reserve the right to reject any contribution that does not align with the project's vision. By submitting a pull request, you agree to license your contribution under the terms of the GNU GPLv3 license.

---

<p align="center"><i>Maintained with ❤️ by <a href="https://github.com/krvstek">krvstek</a></i></p>
