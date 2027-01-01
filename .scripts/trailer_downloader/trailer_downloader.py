#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "colorama>=0.4.6",
#     "httpx>=0.29.0",
#     "python-dotenv>=1.2.4",
#     "truststore>=0.10.5",
# ]
# ///

"""
Interactive trailer downloader for Jellyfin Movies, Series, and Anime libraries.

Queries Jellyfin for items missing local trailers (`LocalTrailerCount == 0`),
resolves YouTube titles for each entry in `RemoteTrailers` (populated from NFO
`<trailer>` tags), prompts the user to choose which trailer to download, and
saves it as `<output>/<Library>/<Item Folder>/trailer.mp4` using `yt-dlp`.
"""

from __future__ import annotations

import argparse
import re
import shutil
import ssl
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import final
from urllib.parse import parse_qs, urlparse

import httpx
import truststore
from colorama import Fore, Style, just_fix_windows_console
from dotenv import dotenv_values

DEFAULT_LIBRARIES = ("Movies", "Series", "Anime")
DEFAULT_OUTPUT_DIR = Path("trailers_staging")
YT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


@dataclass(frozen=True)
class TrailerCandidate:
    """A single trailer URL/ID extracted from Jellyfin RemoteTrailers."""

    url: str
    video_id: str
    title: str = ""


@dataclass(frozen=True)
class MediaItem:
    """A Jellyfin Movie or Series item missing a local trailer."""

    item_id: str
    library_name: str
    item_type: str
    name: str
    year: int | None
    folder_name: str
    trailers: tuple[TrailerCandidate, ...]


def extract_youtube_id(raw: str) -> str:
    """Extract an 11-character YouTube video ID from a URL, plugin URI, or raw ID."""
    val = raw.strip()
    if YT_ID_RE.fullmatch(val):
        return val
    if val.startswith("plugin://"):
        parsed = urlparse(val)
        vid = parse_qs(parsed.query).get("video_id", [""])[0].strip()
        if YT_ID_RE.fullmatch(vid):
            return vid
    parsed = urlparse(val)
    host = parsed.netloc.lower()
    if "youtu.be" in host:
        seg = parsed.path.strip("/").split("/")[0]
        if YT_ID_RE.fullmatch(seg):
            return seg
    if "youtube.com" in host:
        vid = parse_qs(parsed.query).get("v", [""])[0].strip()
        if YT_ID_RE.fullmatch(vid):
            return vid
        parts = [p for p in parsed.path.split("/") if p]
        if (
            len(parts) >= 2
            and parts[0] in {"embed", "shorts", "v"}
            and YT_ID_RE.fullmatch(parts[1])
        ):
            return parts[1]
    return ""


def normalize_trailer_url(raw: str) -> TrailerCandidate | None:
    """Normalize a Jellyfin RemoteTrailer URL or YouTube ID into a watch URL."""
    val = raw.strip()
    if not val:
        return None
    vid = extract_youtube_id(val)
    if vid:
        return TrailerCandidate(
            url=f"https://www.youtube.com/watch?v={vid}",
            video_id=vid,
        )
    if val.startswith(("http://", "https://")):
        return TrailerCandidate(url=val, video_id="")
    return None


def _build_ssl_context() -> ssl.SSLContext:
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


def load_jellyfin_env(env_path: Path | None) -> tuple[str, str]:
    """Load `JELLYFIN_URL` and `JELLYFIN_API_KEY` from `.env`."""
    resolved: Path | None = None
    if env_path is not None:
        if not env_path.is_file():
            raise SystemExit(f"Error: .env file not found: {env_path}")
        resolved = env_path
    else:
        cwd_env = Path(".env")
        repo_env = Path(__file__).resolve().parents[2] / ".env"
        if cwd_env.is_file():
            resolved = cwd_env
        elif repo_env.is_file():
            resolved = repo_env

    if resolved is None:
        raise SystemExit(
            "Error: No .env file found. Provide --env <PATH> with JELLYFIN_URL and JELLYFIN_API_KEY."
        )

    values = dotenv_values(resolved)
    url = (values.get("JELLYFIN_URL") or "").strip().rstrip("/")
    api_key = (values.get("JELLYFIN_API_KEY") or "").strip()
    if not url or not api_key:
        raise SystemExit(
            f"Error: {resolved} must define both JELLYFIN_URL and JELLYFIN_API_KEY."
        )
    return url, api_key


@final
class JellyfinClient:
    """Minimal read-only Jellyfin client for virtual folders and trailer metadata."""

    def __init__(self, url: str, api_key: str, timeout: float = 30.0) -> None:
        self._client = httpx.Client(
            base_url=url,
            headers={"Authorization": f'MediaBrowser Token="{api_key}"'},
            verify=_build_ssl_context(),
            timeout=timeout,
        )

    def __enter__(self) -> JellyfinClient:
        return self

    def __exit__(self, *args: object) -> None:
        self._client.close()

    def get_libraries(self, requested_names: list[str]) -> list[tuple[str, str]]:
        """Return [(library_name, item_id)] matching requested names or movies/tvshows."""
        resp = self._client.get("/Library/VirtualFolders")
        _ = resp.raise_for_status()
        folders: object = resp.json()
        if not isinstance(folders, list):
            return []

        want_all = len(requested_names) == 1 and requested_names[0].lower() == "all"
        wanted_lower = {n.strip().lower() for n in requested_names if n.strip()}
        matched: list[tuple[str, str]] = []
        for entry in folders:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("Name") or "").strip()
            ctype = str(entry.get("CollectionType") or "").strip().lower()
            item_id = str(entry.get("ItemId") or "").strip()
            if not name or not item_id:
                continue
            if want_all:
                if ctype in {"movies", "tvshows"}:
                    matched.append((name, item_id))
            elif name.lower() in wanted_lower:
                matched.append((name, item_id))
        return matched

    def get_missing_trailer_items(
        self,
        library_name: str,
        library_id: str,
    ) -> list[MediaItem]:
        """Return Movie/Series items in `library_id` with LocalTrailerCount == 0."""
        resp = self._client.get(
            "/Items",
            params={
                "ParentId": library_id,
                "IncludeItemTypes": "Movie,Series",
                "Recursive": "true",
                "CollapseBoxSetItems": "false",
                "Fields": "Path,LocalTrailerCount,RemoteTrailers",
            },
        )
        _ = resp.raise_for_status()
        payload: object = resp.json()
        if not isinstance(payload, dict):
            return []
        raw_items: object = payload.get("Items")
        if not isinstance(raw_items, list):
            return []

        missing: list[MediaItem] = []
        for raw in raw_items:
            if not isinstance(raw, dict):
                continue
            local_count = raw.get("LocalTrailerCount")
            if isinstance(local_count, int) and local_count > 0:
                continue

            item_id = str(raw.get("Id") or "").strip()
            item_type = str(raw.get("Type") or "").strip()
            name = str(raw.get("Name") or "").strip()
            raw_year = raw.get("ProductionYear")
            year = raw_year if isinstance(raw_year, int) else None
            raw_path = str(raw.get("Path") or "").strip()
            if not item_id or not name or not raw_path:
                continue

            posix = PurePosixPath(raw_path.replace("\\", "/"))
            folder_name = posix.parent.name if item_type == "Movie" else posix.name
            if (
                not folder_name
                or item_type.lower() == "boxset"
                or folder_name.lower().endswith("[boxset]")
            ):
                continue

            trailers: list[TrailerCandidate] = []
            seen_urls: set[str] = set()
            raw_trailers: object = raw.get("RemoteTrailers")
            if isinstance(raw_trailers, list):
                for tr in raw_trailers:
                    if not isinstance(tr, dict):
                        continue
                    raw_url = str(tr.get("Url") or "").strip()
                    cand = normalize_trailer_url(raw_url)
                    if cand is not None and cand.url not in seen_urls:
                        seen_urls.add(cand.url)
                        trailers.append(cand)

            missing.append(
                MediaItem(
                    item_id=item_id,
                    library_name=library_name,
                    item_type=item_type,
                    name=name,
                    year=year,
                    folder_name=folder_name,
                    trailers=tuple(trailers),
                )
            )
        missing.sort(key=lambda it: (it.library_name.lower(), it.folder_name.lower()))
        return missing


def fetch_youtube_title(
    http_client: httpx.Client,
    url: str,
    cache: dict[str, str],
) -> str:
    """Fetch only the video title via YouTube oEmbed, falling back to yt-dlp."""
    if url in cache:
        return cache[url]

    title = ""
    try:
        resp = http_client.get(
            "https://www.youtube.com/oembed",
            params={"url": url, "format": "json"},
            timeout=8.0,
        )
        if resp.status_code == 200:
            data: object = resp.json()
            if isinstance(data, dict):
                title = str(data.get("title") or "").strip()
    except httpx.HTTPError:
        title = ""

    if not title and shutil.which("yt-dlp"):
        try:
            proc = subprocess.run(
                ["yt-dlp", "--no-warnings", "--print", "%(title)s", url],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                title = proc.stdout.strip().splitlines()[0].strip()
        except (OSError, subprocess.SubprocessError):
            title = ""

    cache[url] = title
    return title


def build_ytdlp_command(
    url: str,
    dst_mp4: Path,
    *,
    cookies_from_browser: str,
) -> list[str]:
    """Build the yt-dlp command targeting `<dst_mp4.parent>/trailer.%(ext)s`."""
    output_template = str(dst_mp4.with_name("trailer.%(ext)s"))
    cmd = [
        "yt-dlp",
        "-f",
        "bestvideo[vcodec^=avc][height<=1080]+bestaudio[ext=m4a]/best[ext=mp4][height<=1080]",
        "--merge-output-format",
        "mp4",
        "--embed-subs",
        "--windows-filenames",
    ]
    if cookies_from_browser and cookies_from_browser.lower() != "none":
        cmd.extend(["--cookies-from-browser", cookies_from_browser])
    cmd.extend(["-o", output_template, url])
    return cmd


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Interactively download missing trailer.mp4 files from Jellyfin NFO <trailer> tags."
    )
    _ = parser.add_argument(
        "--env",
        type=Path,
        default=None,
        help="Path to .env file containing JELLYFIN_URL and JELLYFIN_API_KEY (defaults to ./.env or repo .env).",
    )
    _ = parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Local staging folder where <Library>/<Item Folder>/trailer.mp4 files are saved.",
    )
    _ = parser.add_argument(
        "--library",
        action="append",
        dest="libraries",
        default=None,
        help="Jellyfin library name to scan (repeatable, or 'all' for all movie/tvshow libraries; defaults to Movies, Series, Anime).",
    )
    _ = parser.add_argument(
        "--cookies-from-browser",
        default="none",
        help="Browser passed to yt-dlp --cookies-from-browser (default: none).",
    )
    _ = parser.add_argument(
        "--include-no-trailers",
        action="store_true",
        help="Also prompt for items whose NFO has no <trailer> entries (so you can paste a URL/ID).",
    )
    _ = parser.add_argument(
        "--dry-run",
        action="store_true",
        help="List missing trailers and fetched titles without prompting or downloading.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    just_fix_windows_console()
    args = parse_args(argv)

    env_path: Path | None = args.env
    output_dir: Path = args.output
    requested_libs: list[str] = args.libraries or list(DEFAULT_LIBRARIES)
    cookies_browser: str = args.cookies_from_browser
    include_no_trailers: bool = bool(args.include_no_trailers)
    dry_run: bool = bool(args.dry_run)

    if not dry_run and not shutil.which("yt-dlp"):
        print(
            f"{Fore.RED}Error: yt-dlp is not installed or not on PATH.{Style.RESET_ALL}"
        )
        return 1

    jf_url, jf_api_key = load_jellyfin_env(env_path)
    print(f"{Fore.CYAN}Connecting to Jellyfin:{Style.RESET_ALL} {jf_url}")

    all_items: list[MediaItem] = []
    with JellyfinClient(jf_url, jf_api_key) as jf:
        libs = jf.get_libraries(requested_libs)
        if not libs:
            print(
                f"{Fore.YELLOW}No matching Jellyfin libraries found for: {', '.join(requested_libs)}{Style.RESET_ALL}"
            )
            return 1
        for lib_name, lib_id in libs:
            items = jf.get_missing_trailer_items(lib_name, lib_id)
            print(
                f"  {Fore.GREEN}{lib_name}{Style.RESET_ALL}: {len(items)} item(s) missing local trailer in Jellyfin"
            )
            all_items.extend(items)

    pending: list[tuple[MediaItem, Path]] = []
    already_staged = 0
    no_nfo_trailer = 0
    for item in all_items:
        dst_mp4 = output_dir / item.library_name / item.folder_name / "trailer.mp4"
        if dst_mp4.is_file():
            already_staged += 1
            continue
        if not item.trailers and not include_no_trailers:
            no_nfo_trailer += 1
            continue
        pending.append((item, dst_mp4))

    print(
        f"\n{Fore.CYAN}Summary:{Style.RESET_ALL} {len(pending)} to review"
        + (f", {already_staged} already in {output_dir}" if already_staged else "")
        + (
            f", {no_nfo_trailer} without NFO <trailer> tags (use --include-no-trailers to include)"
            if no_nfo_trailer
            else ""
        )
    )
    if not pending:
        return 0

    title_cache: dict[str, str] = {}
    downloaded = 0
    skipped = 0

    with httpx.Client(
        verify=_build_ssl_context(), follow_redirects=True
    ) as oembed_http:
        total = len(pending)
        for idx, (item, dst_mp4) in enumerate(pending, start=1):
            year_label = f" ({item.year})" if item.year else ""
            print(
                f"\n{Fore.CYAN}[{idx}/{total}] {item.library_name}{Style.RESET_ALL} | "
                f"{Style.BRIGHT}{item.name}{year_label}{Style.RESET_ALL}"
            )
            print(f"  Folder: {item.folder_name}")
            print(f"  Output: {dst_mp4}")

            resolved_candidates: list[TrailerCandidate] = []
            for cand in item.trailers:
                yt_title = (
                    fetch_youtube_title(oembed_http, cand.url, title_cache)
                    if cand.video_id
                    else ""
                )
                resolved_candidates.append(
                    TrailerCandidate(
                        url=cand.url,
                        video_id=cand.video_id,
                        title=yt_title,
                    )
                )

            if resolved_candidates:
                for c_idx, cand in enumerate(resolved_candidates, start=1):
                    title_part = (
                        f"{Style.BRIGHT}{cand.title}{Style.RESET_ALL} "
                        if cand.title
                        else f"{Fore.YELLOW}(title unavailable){Style.RESET_ALL} "
                    )
                    print(f"  [{c_idx}] {title_part}({cand.url})")
            else:
                print(f"  {Fore.YELLOW}(no <trailer> entries in NFO){Style.RESET_ALL}")

            if dry_run:
                continue

            chosen_url = ""
            while True:
                prompt_hint = (
                    f"Choose [1-{len(resolved_candidates)}], paste YouTube URL/ID, [s]kip, or [q]uit (default: skip): "
                    if resolved_candidates
                    else "Paste YouTube URL/ID, [s]kip, or [q]uit (default: skip): "
                )
                try:
                    raw_choice = input(prompt_hint).strip()
                except (EOFError, KeyboardInterrupt):
                    print("\nInterrupted.")
                    return 130

                lower = raw_choice.lower()
                if lower in {"", "s", "skip"}:
                    skipped += 1
                    break
                if lower in {"q", "quit"}:
                    print(f"\nStopped. Downloaded {downloaded}, skipped {skipped}.")
                    return 0
                if raw_choice.isdigit():
                    choice_num = int(raw_choice)
                    if 1 <= choice_num <= len(resolved_candidates):
                        chosen_url = resolved_candidates[choice_num - 1].url
                        break
                    print(f"  {Fore.RED}Invalid selection.{Style.RESET_ALL}")
                    continue

                custom = normalize_trailer_url(raw_choice)
                if custom is not None:
                    chosen_url = custom.url
                    break
                print(
                    f"  {Fore.RED}Invalid input. Enter a number, YouTube URL/ID, 's', or 'q'.{Style.RESET_ALL}"
                )

            if not chosen_url:
                continue

            dst_mp4.parent.mkdir(parents=True, exist_ok=True)
            cmd = build_ytdlp_command(
                chosen_url,
                dst_mp4,
                cookies_from_browser=cookies_browser,
            )
            print(f"  {Fore.GREEN}Downloading -> {dst_mp4}{Style.RESET_ALL}")
            proc = subprocess.run(cmd, check=False)
            if proc.returncode == 0 and dst_mp4.is_file():
                downloaded += 1
                print(f"  {Fore.GREEN}Saved {dst_mp4}{Style.RESET_ALL}")
            else:
                print(
                    f"  {Fore.RED}yt-dlp exited with code {proc.returncode} for {chosen_url}{Style.RESET_ALL}"
                )

    if dry_run:
        print(f"\n{Fore.CYAN}Dry run complete.{Style.RESET_ALL}")
    else:
        print(
            f"\n{Fore.GREEN}Done.{Style.RESET_ALL} Downloaded {downloaded}, skipped {skipped}."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
