"""Flask application factory and JSON API for metadata-handler."""

from __future__ import annotations

import json
import queue
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

from flask import (
    Flask,
    Response,
    jsonify,
    render_template,
    request,
    send_file,
    stream_with_context,
)
from loguru import logger

from metadata_handler.clients import JsonDecoder
from metadata_handler.handlers.base import IMAGE_EXTENSIONS
from metadata_handler.models import (
    HandlerError,
    LibraryScan,
    PayloadError,
    ProgressCallback,
    ProgressEvent,
)
from metadata_handler.service import LibraryService

ALLOWED_ARTWORK_EXTS = IMAGE_EXTENSIONS


def _parse_body() -> dict[str, object]:
    raw = request.get_data(as_text=True).strip()
    if not raw:
        return {}
    return JsonDecoder.parse_object(raw)


def _err(message: str, status: int = 400) -> tuple[Response, int]:
    logger.warning("HTTP {} -> {}", status, message)
    return jsonify({"error": message}), status


EventEmitter = Callable[[str, dict[str, object]], None]


def _sse_response(
    worker: Callable[[ProgressCallback, EventEmitter], dict[str, object]],
) -> Response:
    q: queue.Queue[tuple[str, dict[str, object]]] = queue.Queue()

    def on_progress(event: ProgressEvent) -> None:
        q.put(("progress", event.to_dict()))

    def emit_event(event_name: str, data: dict[str, object]) -> None:
        q.put((event_name, data))

    def runner() -> None:
        try:
            payload = worker(on_progress, emit_event)
            q.put(("done", payload))
        except (HandlerError, PayloadError) as exc:
            logger.warning("Stream error: {}", exc)
            q.put(("error", {"error": str(exc)}))
        except Exception as exc:  # noqa: BLE001
            logger.error("Unexpected stream error: {}", exc)
            q.put(("error", {"error": str(exc)}))

    thread = threading.Thread(target=runner, daemon=True)
    thread.start()

    def generate() -> Iterator[str]:
        try:
            while True:
                try:
                    event_name, data = q.get(timeout=0.5)
                except queue.Empty:
                    yield ": keepalive\n\n"
                    continue
                yield f"event: {event_name}\ndata: {json.dumps(data)}\n\n"
                if event_name in {"done", "error"}:
                    break
        except GeneratorExit:
            pass
        finally:
            thread.join(timeout=2.0)

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
        },
    )


def create_app(service: LibraryService) -> Flask:
    base_dir = Path(__file__).resolve().parent
    app = Flask(
        __name__,
        template_folder=str(base_dir / "templates"),
        static_folder=str(base_dir / "static"),
    )

    @app.after_request
    def _disable_api_cache(response: Response) -> Response:  # pyright: ignore[reportUnusedFunction]
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/")
    def index() -> str:  # pyright: ignore[reportUnusedFunction]
        return render_template("index.html")

    @app.get("/api/state")
    def api_state() -> tuple[Response, int] | Response:  # pyright: ignore[reportUnusedFunction]
        try:
            if request.args.get("lazy") == "1":
                return jsonify(
                    {
                        "services": service.service_status(),
                        "libraries": service.get_cached_summaries(),
                        "needs_scan": not service.has_all_scans(),
                    }
                )
            return jsonify(
                {
                    "services": service.service_status(),
                    "libraries": service.get_all_summaries(),
                }
            )
        except HandlerError as exc:
            return _err(str(exc), 500)

    @app.post("/api/rescan/stream")
    def api_rescan_stream() -> tuple[Response, int] | Response:  # pyright: ignore[reportUnusedFunction]
        try:
            body = _parse_body()
            lib_id = JsonDecoder.get_opt_str(body, "library_id")
            only_unscanned = JsonDecoder.get_bool(body, "only_unscanned", False)
        except (HandlerError, PayloadError) as exc:
            return _err(str(exc), 400)

        def run(
            on_progress: ProgressCallback, emit_event: EventEmitter
        ) -> dict[str, object]:
            if lib_id:
                scan = service.rescan_library(lib_id, on_progress=on_progress)
                return {
                    "services": service.service_status(),
                    "libraries": service.get_cached_summaries(),
                    "library": scan.to_detail_dict(),
                    "rescanned": scan.to_summary_dict(),
                }
            if only_unscanned and service.has_all_scans():
                return {
                    "services": service.service_status(),
                    "libraries": service.get_cached_summaries(),
                }

            def on_library_done(scan: LibraryScan) -> None:
                emit_event(
                    "library_done",
                    {
                        "library": scan.to_summary_dict(),
                        "libraries": service.get_cached_summaries(),
                        "services": service.service_status(),
                    },
                )

            _ = service.rescan_all(
                only_unscanned=only_unscanned,
                on_progress=on_progress,
                on_library_done=on_library_done,
            )
            return {
                "services": service.service_status(),
                "libraries": service.get_all_summaries(),
            }

        return _sse_response(run)

    @app.post("/api/rescan/item")
    def api_rescan_item() -> tuple[Response, int] | Response:  # pyright: ignore[reportUnusedFunction]
        try:
            body = _parse_body()
            lib_id = JsonDecoder.get_req_str(body, "library_id")
            item_id = JsonDecoder.get_opt_str(body, "item_id")
            raw_path = JsonDecoder.get_opt_str(body, "path")
            refresh_remote = JsonDecoder.get_bool(body, "refresh_remote", False)
            scan, item = service.rescan_item(
                lib_id,
                item_id=item_id,
                path=raw_path,
                refresh_remote=refresh_remote,
            )
            return jsonify(
                {
                    "services": service.service_status(),
                    "libraries": service.get_cached_summaries(),
                    "library": scan.to_detail_dict(),
                    "item": item.to_detail_dict() if item is not None else None,
                }
            )
        except (HandlerError, PayloadError) as exc:
            return _err(str(exc), 400)

    @app.post("/api/rescan")
    def api_rescan() -> tuple[Response, int] | Response:  # pyright: ignore[reportUnusedFunction]
        try:
            body = _parse_body()
            lib_id = JsonDecoder.get_opt_str(body, "library_id")
            if lib_id:
                scan = service.rescan_library(lib_id)
                return jsonify(
                    {
                        "services": service.service_status(),
                        "libraries": service.get_cached_summaries(),
                        "library": scan.to_detail_dict(),
                        "rescanned": scan.to_summary_dict(),
                    }
                )
            _ = service.rescan_all()
            return jsonify(
                {
                    "services": service.service_status(),
                    "libraries": service.get_all_summaries(),
                }
            )
        except (HandlerError, PayloadError) as exc:
            return _err(str(exc), 400)

    @app.get("/api/libraries/<lib_id>")
    def api_library(lib_id: str) -> tuple[Response, int] | Response:  # pyright: ignore[reportUnusedFunction]
        try:
            scan = service.get_scan(lib_id)
            return jsonify(scan.to_detail_dict())
        except HandlerError as exc:
            return _err(str(exc), 404)

    @app.get("/api/items/<lib_id>/<item_id>")
    def api_item(lib_id: str, item_id: str) -> tuple[Response, int] | Response:  # pyright: ignore[reportUnusedFunction]
        try:
            item = service.get_item(lib_id, item_id)
            return jsonify(item.to_detail_dict())
        except HandlerError as exc:
            return _err(str(exc), 404)

    @app.get("/api/nfo")
    def api_nfo_get() -> tuple[Response, int] | Response:  # pyright: ignore[reportUnusedFunction]
        raw_path = request.args.get("path", "")
        try:
            meta = service.read_nfo(raw_path)
            return jsonify(meta.to_dict())
        except HandlerError as exc:
            return _err(str(exc), 400)

    @app.post("/api/nfo/preview")
    def api_nfo_preview() -> tuple[Response, int] | Response:  # pyright: ignore[reportUnusedFunction]
        try:
            body = _parse_body()
            raw_path = JsonDecoder.get_req_str(body, "path")
            raw_xml = JsonDecoder.get_opt_str(body, "raw_xml")
            fields_obj = body.get("fields")
            fields = (
                JsonDecoder.get_object(body, "fields")
                if isinstance(fields_obj, dict)
                else None
            )
            xml, diff = service.preview_nfo_save(
                raw_path, raw_xml=raw_xml, fields=fields
            )
            return jsonify({"path": raw_path, "xml": xml, "diff": diff})
        except (HandlerError, PayloadError) as exc:
            return _err(str(exc), 400)

    @app.post("/api/nfo/save")
    def api_nfo_save() -> tuple[Response, int] | Response:  # pyright: ignore[reportUnusedFunction]
        try:
            body = _parse_body()
            raw_path = JsonDecoder.get_req_str(body, "path")
            raw_xml = JsonDecoder.get_opt_str(body, "raw_xml")
            fields_obj = body.get("fields")
            fields = (
                JsonDecoder.get_object(body, "fields")
                if isinstance(fields_obj, dict)
                else None
            )
            refresh = JsonDecoder.get_bool(body, "refresh_jellyfin", False)
            lib_id = JsonDecoder.get_opt_str(body, "library_id")
            item_id = JsonDecoder.get_opt_str(body, "item_id")
            refreshed = service.save_nfo(
                raw_path,
                raw_xml=raw_xml,
                fields=fields,
                refresh_jellyfin=refresh,
            )
            payload: dict[str, object] = {
                "ok": True,
                "jellyfin_refreshed": refreshed,
            }
            if lib_id:
                scan, item = service.rescan_item(
                    lib_id, item_id=item_id, path=raw_path
                )
                payload["services"] = service.service_status()
                payload["libraries"] = service.get_cached_summaries()
                payload["library"] = scan.to_detail_dict()
                payload["item"] = item.to_detail_dict() if item is not None else None
            return jsonify(payload)
        except (HandlerError, PayloadError) as exc:
            return _err(str(exc), 400)

    @app.post("/api/nfo/populate")
    def api_nfo_populate() -> tuple[Response, int] | Response:  # pyright: ignore[reportUnusedFunction]
        try:
            body = _parse_body()
            lib_id = JsonDecoder.get_req_str(body, "library_id")
            item_id = JsonDecoder.get_req_str(body, "item_id")
            unit_id = JsonDecoder.get_opt_str(body, "unit_id")
            dst, xml, diff = service.populate_nfo_from_source(
                lib_id, item_id, unit_id
            )
            return jsonify({"path": dst, "xml": xml, "diff": diff})
        except (HandlerError, PayloadError) as exc:
            return _err(str(exc), 400)

    @app.post("/api/plan/autofix")
    def api_plan_autofix() -> tuple[Response, int] | Response:  # pyright: ignore[reportUnusedFunction]
        try:
            body = _parse_body()
            lib_id = JsonDecoder.get_req_str(body, "library_id")
            item_id = JsonDecoder.get_opt_str(body, "item_id")
            unit_id = JsonDecoder.get_opt_str(body, "unit_id")
            fix_kind = JsonDecoder.get_opt_str(body, "fix_kind")
            season_name = JsonDecoder.get_opt_str(body, "season_name")
            plan = service.create_autofix_plan(
                lib_id,
                item_id=item_id,
                unit_id=unit_id,
                fix_kind=fix_kind,
                season_name=season_name,
            )
            return jsonify(plan.to_dict())
        except (HandlerError, PayloadError) as exc:
            return _err(str(exc), 400)

    @app.post("/api/plan/rename")
    def api_plan_rename() -> tuple[Response, int] | Response:  # pyright: ignore[reportUnusedFunction]
        try:
            body = _parse_body()
            lib_id = JsonDecoder.get_req_str(body, "library_id")
            item_id = JsonDecoder.get_req_str(body, "item_id")
            unit_id = JsonDecoder.get_req_str(body, "unit_id")
            new_dir_name = JsonDecoder.get_opt_str(body, "new_dir_name")
            new_stem = JsonDecoder.get_opt_str(body, "new_stem")
            plan = service.create_rename_plan(
                lib_id,
                item_id,
                unit_id,
                new_dir_name=new_dir_name,
                new_stem=new_stem,
            )
            return jsonify(plan.to_dict())
        except (HandlerError, PayloadError) as exc:
            return _err(str(exc), 400)

    @app.post("/api/plan/apply")
    def api_plan_apply() -> tuple[Response, int] | Response:  # pyright: ignore[reportUnusedFunction]
        try:
            body = _parse_body()
            plan_id = JsonDecoder.get_req_str(body, "plan_id")
            refresh = JsonDecoder.get_bool(body, "refresh_jellyfin", False)
            raw_indices = body.get("action_indices")
            action_indices: list[int] | None = None
            if raw_indices is not None:
                if not isinstance(raw_indices, list):
                    return _err("action_indices must be a list of integers.", 400)
                parsed: list[int] = []
                for entry in raw_indices:  # pyright: ignore[reportUnknownVariableType]
                    if isinstance(entry, bool) or not isinstance(entry, int):
                        return _err("action_indices must contain only integers.", 400)
                    parsed.append(entry)
                action_indices = parsed
            result = service.apply_plan(
                plan_id,
                refresh_jellyfin=refresh,
                action_indices=action_indices,
            )
            payload = result.to_dict()
            payload["services"] = service.service_status()
            payload["libraries"] = service.get_cached_summaries()
            if result.library_id:
                payload["library"] = service.get_scan(result.library_id).to_detail_dict()
            return jsonify(payload)
        except (HandlerError, PayloadError) as exc:
            return _err(str(exc), 400)

    @app.post("/api/plan/apply/stream")
    def api_plan_apply_stream() -> tuple[Response, int] | Response:  # pyright: ignore[reportUnusedFunction]
        try:
            body = _parse_body()
            plan_id = JsonDecoder.get_req_str(body, "plan_id")
            refresh = JsonDecoder.get_bool(body, "refresh_jellyfin", False)
            raw_indices = body.get("action_indices")
            action_indices: list[int] | None = None
            if raw_indices is not None:
                if not isinstance(raw_indices, list):
                    return _err("action_indices must be a list of integers.", 400)
                parsed: list[int] = []
                for entry in raw_indices:  # pyright: ignore[reportUnknownVariableType]
                    if isinstance(entry, bool) or not isinstance(entry, int):
                        return _err("action_indices must contain only integers.", 400)
                    parsed.append(entry)
                action_indices = parsed
        except (HandlerError, PayloadError) as exc:
            return _err(str(exc), 400)

        def run(
            on_progress: ProgressCallback, _emit_event: EventEmitter
        ) -> dict[str, object]:
            result = service.apply_plan(
                plan_id,
                refresh_jellyfin=refresh,
                action_indices=action_indices,
                on_progress=on_progress,
            )
            payload = result.to_dict()
            payload["services"] = service.service_status()
            payload["libraries"] = service.get_cached_summaries()
            if result.library_id:
                payload["library"] = service.get_scan(result.library_id).to_detail_dict()
            return payload

        return _sse_response(run)

    @app.get("/api/tags")
    def api_tags_get() -> tuple[Response, int] | Response:  # pyright: ignore[reportUnusedFunction]
        raw_path = request.args.get("path", "")
        try:
            meta = service.read_audio_tags(raw_path)
            return jsonify(meta.to_dict())
        except HandlerError as exc:
            return _err(str(exc), 400)

    @app.post("/api/tags/save")
    def api_tags_save() -> tuple[Response, int] | Response:  # pyright: ignore[reportUnusedFunction]
        try:
            body = _parse_body()
            raw_path = JsonDecoder.get_req_str(body, "path")
            fields = JsonDecoder.get_object(body, "fields")
            sync_nfo = JsonDecoder.get_bool(body, "sync_nfo", True)
            refresh = JsonDecoder.get_bool(body, "refresh_jellyfin", False)
            lib_id = JsonDecoder.get_opt_str(body, "library_id")
            item_id = JsonDecoder.get_opt_str(body, "item_id")
            refreshed = service.save_audio_tags(
                raw_path,
                fields,
                sync_nfo=sync_nfo,
                refresh_jellyfin=refresh,
            )
            payload: dict[str, object] = {
                "ok": True,
                "jellyfin_refreshed": refreshed,
            }
            if lib_id:
                scan, item = service.rescan_item(
                    lib_id, item_id=item_id, path=raw_path
                )
                payload["services"] = service.service_status()
                payload["libraries"] = service.get_cached_summaries()
                payload["library"] = scan.to_detail_dict()
                payload["item"] = item.to_detail_dict() if item is not None else None
            return jsonify(payload)
        except (HandlerError, PayloadError) as exc:
            return _err(str(exc), 400)

    @app.post("/api/jellyfin/refresh")
    def api_jellyfin_refresh() -> tuple[Response, int] | Response:  # pyright: ignore[reportUnusedFunction]
        try:
            service.refresh_jellyfin()
            return jsonify({"ok": True})
        except HandlerError as exc:
            return _err(str(exc), 400)

    @app.get("/api/artwork")
    def api_artwork() -> tuple[Response, int] | Response:  # pyright: ignore[reportUnusedFunction]
        raw_path = request.args.get("path", "")
        try:
            path = service.validate_path_in_libraries(raw_path)
            if not path.is_file() or path.suffix.lower() not in ALLOWED_ARTWORK_EXTS:
                return _err("Artwork file not found or unsupported.", 404)
            return send_file(path)
        except HandlerError as exc:
            return _err(str(exc), 403)

    return app
