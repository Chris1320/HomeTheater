"""Collision-checked fix planning and Windows-safe execution."""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from typing import final

from loguru import logger

from metadata_handler.audio_tags import AudioTagStore
from metadata_handler.clients import JellyfinClient, RadarrClient, SonarrClient
from metadata_handler.handlers.base import build_bundle_rename_actions
from metadata_handler.models import (
    ExecutionResult,
    FixPlan,
    HandlerError,
    MediaUnit,
    PlanAction,
    ProgressCallback,
    ProgressEvent,
)
from metadata_handler.nfo import NfoStore


def _safe_move_path(src: Path, dst: Path) -> None:
    """Move `src` to `dst`, handling case-only renames on Windows safely."""
    if not src.exists():
        raise HandlerError(f"Source does not exist: {src}")

    dst.parent.mkdir(parents=True, exist_ok=True)
    if str(src).lower() == str(dst).lower() and str(src) != str(dst):
        tmp = src.with_name(f".__rename_tmp_{uuid.uuid4().hex}_{src.name}")
        _ = shutil.move(str(src), str(tmp))
        _ = shutil.move(str(tmp), str(dst))
        return
    if dst.exists():
        raise HandlerError(f"Destination already exists: {dst}")
    _ = shutil.move(str(src), str(dst))


@final
class FixPlanner:
    """Validate and construct previewable FixPlan objects."""

    @staticmethod
    def build_plan(
        *,
        library_id: str,
        scope: str,
        actions: list[PlanAction],
        warnings: list[str] | None = None,
    ) -> FixPlan:
        seen_dsts: dict[str, PlanAction] = {}
        collisions: list[str] = []
        for action in actions:
            if action.action_type in {"move_file", "rename_dir", "write_nfo"}:
                key = action.dst.lower()
                if key in seen_dsts:
                    prev = seen_dsts[key]
                    if not (
                        prev.action_type == "move_file"
                        and action.action_type == "write_nfo"
                    ):
                        collisions.append(f"Destination collision: {action.dst}")
                else:
                    seen_dsts[key] = action
        if collisions:
            raise HandlerError("\n".join(collisions))
        return FixPlan(
            plan_id=uuid.uuid4().hex,
            library_id=library_id,
            scope=scope,
            actions=actions,
            warnings=list(warnings or ()),
        )

    @staticmethod
    def build_manual_rename_plan(
        *,
        library_id: str,
        unit: MediaUnit,
        new_dir_name: str | None,
        new_stem: str | None,
    ) -> FixPlan:
        if unit.video_path is None:
            raise HandlerError("Selected item has no video file to rename.")
        target_stem = (new_stem or unit.video_path.stem).strip()
        if not target_stem or "/" in target_stem or "\\" in target_stem:
            raise HandlerError("Invalid target filename stem.")

        target_dir = unit.dir_path
        if new_dir_name is not None and new_dir_name.strip():
            cleaned_dir = new_dir_name.strip()
            if "/" in cleaned_dir or "\\" in cleaned_dir or cleaned_dir in {".", ".."}:
                raise HandlerError("Invalid target folder name.")
            target_dir = unit.dir_path.parent / cleaned_dir

        actions = build_bundle_rename_actions(
            unit,
            target_dir=target_dir,
            target_stem=target_stem,
            thumb_rename_to_dash_thumb=False,
        )
        return FixPlanner.build_plan(
            library_id=library_id,
            scope=f"Rename {unit.video_path.name}",
            actions=actions,
        )


@final
class FixExecutor:
    """Execute a confirmed FixPlan with optional *arr path sync and Jellyfin refresh."""

    sonarr: SonarrClient | None
    radarr: RadarrClient | None
    jellyfin: JellyfinClient | None
    library_root: Path | None

    def __init__(
        self,
        *,
        sonarr: SonarrClient | None = None,
        radarr: RadarrClient | None = None,
        jellyfin: JellyfinClient | None = None,
        library_root: Path | None = None,
    ) -> None:
        self.sonarr = sonarr
        self.radarr = radarr
        self.jellyfin = jellyfin
        self.library_root = library_root.resolve() if library_root is not None else None

    def execute(
        self,
        plan: FixPlan,
        *,
        refresh_jellyfin: bool = False,
        on_progress: ProgressCallback | None = None,
    ) -> ExecutionResult:
        applied = 0
        errors: list[str] = []
        arr_synced: list[str] = []
        old_dirs: list[Path] = []

        # Order: audio tags -> deletes -> file moves -> dir renames -> NFO writes -> remote syncs
        ordered_audio_tags = [
            a for a in plan.actions if a.action_type == "write_audio_tags"
        ]
        ordered_files = [
            a for a in plan.actions if a.action_type in {"delete_file", "move_file"}
        ]
        ordered_dirs = [a for a in plan.actions if a.action_type == "rename_dir"]
        ordered_nfos = [a for a in plan.actions if a.action_type == "write_nfo"]
        ordered_syncs = [
            a
            for a in plan.actions
            if a.action_type in {"sync_sonarr_path", "sync_radarr_path"}
        ]

        # Rename deepest dirs first when moving nested folders
        ordered_dirs.sort(key=lambda a: len(Path(a.src).parts), reverse=True)

        total_steps = (
            len(ordered_audio_tags)
            + len(ordered_files)
            + len(ordered_dirs)
            + len(ordered_nfos)
            + len(ordered_syncs)
            + (1 if refresh_jellyfin and self.jellyfin is not None else 0)
        )
        done = 0

        for action in ordered_audio_tags:
            if on_progress is not None:
                on_progress(
                    ProgressEvent(
                        phase="apply",
                        message=action.description,
                        current=done,
                        total=total_steps,
                    )
                )
            try:
                if action.audio_tags is None:
                    raise HandlerError("Missing audio tag payload.")
                target = Path(action.dst or action.src)
                AudioTagStore.write(target, action.audio_tags)
                logger.info("WRITE AUDIO TAGS {}", target)
                applied += 1
            except (OSError, HandlerError) as exc:
                logger.error("Action failed ({}): {}", action.description, exc)
                errors.append(f"{action.description}: {exc}")
            done += 1

        for action in ordered_files:
            if on_progress is not None:
                on_progress(
                    ProgressEvent(
                        phase="apply",
                        message=action.description,
                        current=done,
                        total=total_steps,
                    )
                )
            try:
                src = Path(action.src)
                if action.action_type == "delete_file":
                    old_dirs.append(src.parent)
                    if src.is_file():
                        src.unlink()
                    logger.info("DELETE {}", src)
                    applied += 1
                else:
                    old_dirs.append(src.parent)
                    dst = Path(action.dst)
                    _safe_move_path(src, dst)
                    logger.info("MOVE {} -> {}", src, dst)
                    applied += 1
            except (OSError, HandlerError) as exc:
                logger.error("Action failed ({}): {}", action.description, exc)
                errors.append(f"{action.description}: {exc}")
            done += 1

        for action in ordered_dirs:
            if on_progress is not None:
                on_progress(
                    ProgressEvent(
                        phase="apply",
                        message=action.description,
                        current=done,
                        total=total_steps,
                    )
                )
            try:
                src = Path(action.src)
                old_dirs.append(src.parent)
                dst = Path(action.dst)
                _safe_move_path(src, dst)
                logger.info("RENAME DIR {} -> {}", src, dst)
                applied += 1
            except (OSError, HandlerError) as exc:
                logger.error("Action failed ({}): {}", action.description, exc)
                errors.append(f"{action.description}: {exc}")
            done += 1

        for action in ordered_nfos:
            if on_progress is not None:
                on_progress(
                    ProgressEvent(
                        phase="apply",
                        message=action.description,
                        current=done,
                        total=total_steps,
                    )
                )
            try:
                dst = Path(action.dst)
                NfoStore.write_raw(dst, action.nfo_content)
                logger.info("WRITE NFO {}", dst)
                applied += 1
            except (OSError, HandlerError) as exc:
                logger.error("Action failed ({}): {}", action.description, exc)
                errors.append(f"{action.description}: {exc}")
            done += 1

        # Remove emptied source episode/album directories and empty parent dirs up to library_root
        for directory in sorted(set(old_dirs), key=lambda p: len(p.parts), reverse=True):
            try:
                cur = directory.resolve()
                while cur.is_dir() and not any(cur.iterdir()):
                    if self.library_root is not None and cur == self.library_root:
                        break
                    cur.rmdir()
                    logger.debug("Pruned empty directory: {}", cur)
                    if self.library_root is None:
                        break
                    parent = cur.parent
                    if (
                        parent == self.library_root
                        or self.library_root not in parent.parents
                    ):
                        break
                    cur = parent
            except OSError:
                pass

        for action in ordered_syncs:
            if on_progress is not None:
                on_progress(
                    ProgressEvent(
                        phase="apply",
                        message=action.description,
                        current=done,
                        total=total_steps,
                    )
                )
            if action.remote_id is None:
                done += 1
                continue
            try:
                if action.action_type == "sync_sonarr_path" and self.sonarr is not None:
                    new_path = self.sonarr.update_series_path_and_rescan(
                        action.remote_id, action.remote_new_path
                    )
                    logger.info("SYNC Sonarr #{} -> {}", action.remote_id, new_path)
                    arr_synced.append(f"Sonarr #{action.remote_id} -> {new_path}")
                    applied += 1
                elif action.action_type == "sync_radarr_path" and self.radarr is not None:
                    new_path = self.radarr.update_movie_path_and_rescan(
                        action.remote_id, action.remote_new_path
                    )
                    logger.info("SYNC Radarr #{} -> {}", action.remote_id, new_path)
                    arr_synced.append(f"Radarr #{action.remote_id} -> {new_path}")
                    applied += 1
            except HandlerError as exc:
                logger.error("Remote sync failed ({}): {}", action.description, exc)
                errors.append(f"{action.description}: {exc}")
            done += 1

        jellyfin_refreshed = False
        if refresh_jellyfin and self.jellyfin is not None:
            if on_progress is not None:
                on_progress(
                    ProgressEvent(
                        phase="jellyfin",
                        message="Triggering Jellyfin library refresh...",
                        current=done,
                        total=total_steps,
                    )
                )
            try:
                self.jellyfin.refresh_library()
                logger.info("REFRESH Jellyfin library completed")
                jellyfin_refreshed = True
            except HandlerError as exc:
                logger.error("Jellyfin refresh failed: {}", exc)
                errors.append(f"Jellyfin refresh failed: {exc}")
            done += 1

        if on_progress is not None and total_steps > 0:
            on_progress(
                ProgressEvent(
                    phase="apply",
                    message=f"Applied {applied} action(s).",
                    current=done,
                    total=total_steps,
                )
            )

        return ExecutionResult(
            applied=applied,
            errors=errors,
            jellyfin_refreshed=jellyfin_refreshed,
            arr_synced=arr_synced,
            library_id=plan.library_id,
        )
