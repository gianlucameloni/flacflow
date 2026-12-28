"""Administration stays under FlacFlow's private API. Only /rest is for music clients."""

from __future__ import annotations

import logging
import re
from urllib.parse import parse_qsl
from xml.etree import ElementTree as ET

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError
from sqlmodel import Session
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MultiDict

from ..core import library, library_listening, listening_profiles, subsonic_collections
from ..core.subsonic_catalog import _integer, catalog
from ..core.subsonic_devices import DeviceOptions, Devices
from ..core.subsonic_media import media
from ..db.models import LibraryFolder
from ..db.session import begin_write
from ..i18n import fail
from .deps import get_session

router = APIRouter()
PRIVATE = {"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"}


class AccessFilter(logging.Filter):
    """Uvicorn's normal access log includes the query, which can contain reusable tokens."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and len(record.args) == 5:
            client, method, url, version, status = record.args
            if isinstance(url, str) and "/rest/" in url.partition("?")[0]:
                record.args = client, method, url.partition("?")[0], version, status
        return True


access_filter = AccessFilter()


def store(request: Request, response: Response) -> Devices:
    response.headers.update(PRIVATE)
    return request.app.state.subsonic


class Switch(BaseModel):
    enabled: bool


@router.get("/api/subsonic")
def info(devices: Devices = Depends(store)) -> dict:
    return devices.read().public()


@router.put("/api/subsonic")
def configure(body: Switch, devices: Devices = Depends(store)) -> dict:
    with devices.lock:
        state = devices.read()
        state.enabled = body.enabled
        devices.save(state)
        return state.public()


def validate_options(session: Session, body: DeviceOptions) -> None:
    for folder_id in set(body.folder_ids or []):
        folder = session.get(LibraryFolder, folder_id)
        if folder is None or folder.kind != "export":
            raise fail(404, "library.not_found")
    if body.profile_id is not None:
        try:
            listening_profiles.require(session, body.profile_id)
        except KeyError as exc:
            raise fail(404, "library.listener_missing") from exc


@router.post("/api/subsonic/devices")
def issue(body: DeviceOptions, devices: Devices = Depends(store), session: Session = Depends(get_session)) -> dict:
    with devices.lock:
        validate_options(session, body)
        state = devices.read()
        device = state.issue(body)
        devices.save(state)
        return {"username": device.username, "password": device.password.get_secret_value()}


@router.put("/api/subsonic/devices/{username}")
def update(username: str, body: DeviceOptions, devices: Devices = Depends(store), session: Session = Depends(get_session)) -> dict:
    with devices.lock:
        validate_options(session, body)
        state = devices.read()
        device = state.find(username)
        if not device:
            raise fail(404, "subsonic.device_missing")
        device.name, device.format = body.name, body.format
        if "folder_ids" in body.model_fields_set:
            device.folder_ids = body.folder_ids
        if "profile_id" in body.model_fields_set:
            device.profile_id = body.profile_id
        devices.save(state)
        return device.model_dump(exclude={"password"}, exclude_none=True)


@router.delete("/api/subsonic/devices/{username}")
def revoke(username: str, devices: Devices = Depends(store)) -> dict:
    with devices.lock:
        state = devices.read()
        state.devices = [d for d in state.devices if d.username != username]
        devices.save(state)
        return {"ok": True}


def _xml(node: ET.Element, obj: dict) -> None:
    for key, value in obj.items():
        if isinstance(value, dict):
            _xml(ET.SubElement(node, key), value)
        elif isinstance(value, list):
            for item in value:
                _xml(node, {key: item if isinstance(item, dict) else {"value": item}})
        elif key == "value":
            node.text = str(value)
        elif value is not None:
            node.set(key, str(value).lower() if isinstance(value, bool) else str(value))


def _reply(params: dict, version: str, payload: dict) -> Response:
    body = {
        "status": "failed" if "error" in payload else "ok",
        "version": "1.16.1",
        "type": "FlacFlow",
        "serverVersion": version,
        "openSubsonic": True,
        **payload,
    }
    if params.get("f") == "json":
        return JSONResponse({"subsonic-response": body}, headers=PRIVATE)
    node = ET.Element("subsonic-response", xmlns="http://subsonic.org/restapi")
    _xml(node, body)
    raw = ET.tostring(node, encoding="utf-8", xml_declaration=True)
    return Response(re.sub(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]", b"", raw), media_type="application/xml", headers=PRIVATE)


def dispatch(request: Request, method: str, values: MultiDict[str, str]) -> Response:
    params = dict(values)
    app = request.app.state
    try:
        state = app.subsonic.read()
    except (OSError, ValidationError):
        return Response(status_code=503)
    if not state.enabled:
        return Response(status_code=404, headers=PRIVATE)

    def reply(payload: dict) -> Response:
        return _reply(params, app.settings.version, payload)

    def error(code: int, message: str) -> Response:
        return reply({"error": {"code": code, "message": message}})

    # Discovery is public. Keep device and library data behind authentication.
    if method == "getOpenSubsonicExtensions":
        # An empty list normally emits no XML elements. Clients expect a container here.
        extensions = [] if params.get("f") == "json" else {}
        return reply({"openSubsonicExtensions": extensions})
    device = state.find(params.get("u", ""))
    if not device or not device.accepts(params):
        return error(40, "Use a valid device username and token.")
    if method == "ping":
        return reply({})
    if method == "getBookmarks":
        # Clients request bookmarks at login even when the server stores none.
        return reply({"bookmarks": {"bookmark": []}})
    if method == "getLicense":
        return reply({"license": {"valid": True}})
    try:
        with Session(app.engine) as session:
            scope = device.profile_id or 0
            if method in subsonic_collections.MUTATIONS or method == "scrobble":
                begin_write(session)
                if app.subsonic.read().find(device.username) != device:
                    return error(40, "Device access changed.")
            if scope:
                listening_profiles.require(session, scope)
            access = library.Access(app.settings, folder_ids=device.folder_ids)
            if method in {"startScan", "getScanStatus"}:
                start = method == "startScan"
                if start and request.method == "HEAD":
                    return error(10, "Use GET or POST to start a scan.")
                if start and app.subsonic.read().find(device.username) != device:
                    return error(40, "Device access changed.")
                folders = catalog(session, app.settings, "getMusicFolders", {}, device.format, access=access)
                ids = {f["id"] for f in folders["musicFolders"]["musicFolder"]}
                return reply({"scanStatus": app.library.export_scan(ids, start=start)})
            if method in {"stream", "download", "getCoverArt"}:
                result = media(
                    session, app.settings, method, params, device.format, gate=app.gate, access=access,
                    error=error,
                )
                result.headers.update(PRIVATE)
                return result
            if method == "scrobble":
                if request.method == "HEAD" or params.get("submission", "true").lower() == "false":
                    logging.getLogger(__name__).debug("Subsonic scrobble ignored: no play submitted")
                    return reply({})
                if params.get("submission", "true").lower() != "true":
                    raise ValueError("submission")
                ids, times = values.getlist("id"), values.getlist("time")
                if not ids or (times and len(times) != len(ids)):
                    raise ValueError("id")
                reports = [(_integer({"id": track_id}, "id", minimum=1),
                            _integer({"time": times[i]}, "time", minimum=1) if times else None)
                           for i, track_id in enumerate(ids)]
                library_listening.scrobble(session, access, device.username, reports, scope or 1)
                return reply({})
            if method in subsonic_collections.METHODS:
                if request.method == "HEAD" and method in subsonic_collections.MUTATIONS:
                    return error(10, "Use GET or POST to edit collections.")
                payload = subsonic_collections.dispatch(session, access, method, device.username, values, scope)
                if method in {"getPlaylist", "createPlaylist"}:
                    subsonic_collections.decorate_favorites(session, access, payload, scope)
                return reply(payload)
            if method == "getUser":
                if params.get("username", device.username) != device.username:
                    return error(50, "Access denied.")
                folders = catalog(session, app.settings, "getMusicFolders", {}, device.format, access=access)
                return reply({"user": {
                    "username": device.username, "streamRole": True, "downloadRole": True,
                    "adminRole": False, "playlistRole": True, "folder": [f["id"] for f in folders["musicFolders"]["musicFolder"]],
                }})

            payload = catalog(session, app.settings, method, params, device.format, access=access)
            return reply(subsonic_collections.decorate_favorites(session, access, payload, scope))
    except NotImplementedError:
        # Submariner treats HTTP 200 with a generic error as a connection failure.
        response = error(0, "Unsupported method.")
        response.status_code = 501
        return response
    except PermissionError:
        return error(50, "Access denied.")
    except (KeyError, FileNotFoundError):
        return error(70, "Resource unavailable.")
    except (ValueError, OverflowError):
        if method == "scrobble":
            logging.getLogger(__name__).warning("Subsonic scrobble rejected: invalid parameters (10)")
        return error(10, "Invalid or missing parameter.")


@router.api_route("/rest/{method}", methods=["GET", "POST", "HEAD"], include_in_schema=False)
async def rest(method: str, request: Request) -> Response:
    data = bytearray(request.scope["query_string"])
    if request.method == "POST":
        data.extend(b"&")
        async for part in request.stream():
            if len(data) + len(part) > 16384:
                return Response(status_code=413)
            data.extend(part)
    if len(data) > 16384:
        return Response(status_code=413)
    try:
        params = MultiDict(parse_qsl(data.decode(), max_num_fields=3000, keep_blank_values=True))
    except ValueError:
        return Response(status_code=400)
    return await run_in_threadpool(dispatch, request, method.removesuffix(".view"), params)
