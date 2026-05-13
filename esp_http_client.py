from __future__ import annotations

import json
from collections.abc import Iterator
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


DEFAULT_TIMEOUT_SECONDS = 12


def _build_url(host: str, port: int, path: str, params: dict[str, Any] | None = None) -> str:
    query = urllib.parse.urlencode({key: value for key, value in (params or {}).items() if value is not None})
    base = f"http://{host}:{port}{path}"
    return f"{base}?{query}" if query else base


def _json_request(
    host: str,
    port: int,
    path: str,
    *,
    method: str = "GET",
    params: dict[str, Any] | None = None,
    body: str | bytes | None = None,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> tuple[bool, dict[str, Any]]:
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = body.encode("utf-8") if isinstance(body, str) else body
        headers["Content-Type"] = "text/plain; charset=utf-8"

    request = urllib.request.Request(
        _build_url(host, port, path, params),
        data=data,
        method=method,
        headers=headers,
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        payload = exc.read().decode("utf-8", errors="replace")
        try:
            return False, json.loads(payload)
        except json.JSONDecodeError:
            return False, {"status": "error", "message": payload or str(exc)}
    except OSError as exc:
        return False, {"status": "error", "message": str(exc)}

    try:
        return True, json.loads(payload)
    except json.JSONDecodeError:
        return False, {"status": "error", "message": payload or "Invalid JSON response"}


def get_status(host: str, port: int) -> tuple[bool, dict[str, Any]]:
    return _json_request(host, port, "/status")


def probe_light(host: str, port: int, nwk: int, endpoint: int, timeout_ms: int = 10000) -> tuple[bool, dict[str, Any]]:
    return _json_request(
        host,
        port,
        "/api/lights/probe",
        params={"nwk": nwk, "endpoint": endpoint, "timeout_ms": timeout_ms},
    )


def query_light_attribute(
    host: str,
    port: int,
    nwk: int,
    endpoint: int,
    attribute: str,
    timeout_ms: int = 10000,
) -> tuple[bool, dict[str, Any]]:
    return _json_request(
        host,
        port,
        "/api/lights/query",
        params={"nwk": nwk, "endpoint": endpoint, "attribute": attribute, "timeout_ms": timeout_ms},
    )


def set_light_state(host: str, port: int, nwk: int, endpoint: int, state: str) -> tuple[bool, dict[str, Any]]:
    return _json_request(
        host,
        port,
        "/api/lights/state",
        method="POST",
        params={"nwk": nwk, "endpoint": endpoint, "state": state.upper()},
        body="",
    )


def set_light_brightness(host: str, port: int, nwk: int, endpoint: int, level: int) -> tuple[bool, dict[str, Any]]:
    return _json_request(
        host,
        port,
        "/api/lights/brightness",
        method="POST",
        params={"nwk": nwk, "endpoint": endpoint, "level": level},
        body="",
    )


def build_light_command_payload(
    nwk: int,
    endpoint: int,
    *,
    state: str | None = None,
    brightness: int | None = None,
    color: str | None = None,
    timeout_ms: int = 5000,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "nwk": nwk,
        "endpoint": endpoint,
        "timeout_ms": timeout_ms,
    }
    if state is not None:
        body["state"] = state.upper()
    if brightness is not None:
        body["brightness"] = int(brightness)
    if color is not None:
        body["color"] = color
    return body


def command_light(
    host: str,
    port: int,
    nwk: int,
    endpoint: int,
    *,
    state: str | None = None,
    brightness: int | None = None,
    color: str | None = None,
    timeout_ms: int = 5000,
) -> tuple[bool, dict[str, Any]]:
    body = build_light_command_payload(
        nwk,
        endpoint,
        state=state,
        brightness=brightness,
        color=color,
        timeout_ms=timeout_ms,
    )

    return _json_request(
        host,
        port,
        "/api/lights/command",
        method="POST",
        body=json.dumps(body),
    )


def stream_light_commands(
    host: str,
    port: int,
    commands: list[dict[str, Any]],
    *,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> tuple[bool, dict[str, Any]]:
    body = "\n".join(json.dumps(command) for command in commands if command)
    if not body:
        return False, {"status": "error", "message": "no commands to stream"}

    return _json_request(
        host,
        port,
        "/api/lights/stream",
        method="POST",
        body=body,
        timeout=timeout,
    )


def ncp_request(
    host: str,
    port: int,
    command_id: int,
    payload_hex: str,
    *,
    timeout_ms: int = 10000,
    indication_command_id: int | None = None,
    indication_cluster_id: int | None = None,
    indication_src_endpoint: int | None = None,
    indication_zcl_tsn: int | None = None,
) -> tuple[bool, dict[str, Any]]:
    return _json_request(
        host,
        port,
        "/api/ncp/request",
        method="POST",
        params={
            "command_id": command_id,
            "timeout_ms": timeout_ms,
            "indication_command_id": indication_command_id,
            "indication_cluster_id": indication_cluster_id,
            "indication_src_endpoint": indication_src_endpoint,
            "indication_zcl_tsn": indication_zcl_tsn,
        },
        body=payload_hex,
    )


def stream_system_status(
    host: str,
    port: int,
    devices: list[dict[str, int]] | list[tuple[int, int]],
    *,
    interval_ms: int = 30000,
    lamp_timeout_ms: int = 5000,
    cycles: int = 0,
    timeout: int = 90,
) -> Iterator[dict[str, Any]]:
    device_tokens: list[str] = []
    for item in devices:
        if isinstance(item, tuple):
            nwk, endpoint = item
        else:
            nwk = int(item["nwk"])
            endpoint = int(item.get("endpoint", 11))
        device_tokens.append(f"{nwk}:{endpoint}")

    request = urllib.request.Request(
        _build_url(
            host,
            port,
            "/api/system/status",
            {
                "devices": ",".join(device_tokens),
                "interval_ms": interval_ms,
                "lamp_timeout_ms": lamp_timeout_ms,
                "cycles": cycles or None,
            },
        ),
        headers={"Accept": "text/event-stream"},
        method="GET",
    )

    with urllib.request.urlopen(request, timeout=timeout) as response:
        for raw_line in response:
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line or not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if not payload:
                continue
            yield json.loads(payload)


def get_system_status_snapshot(
    host: str,
    port: int,
    devices: list[dict[str, int]] | list[tuple[int, int]],
    *,
    interval_ms: int = 30000,
    lamp_timeout_ms: int = 5000,
    timeout: int = 90,
) -> tuple[bool, dict[str, Any]]:
    try:
        snapshot = next(
            stream_system_status(
                host,
                port,
                devices,
                interval_ms=interval_ms,
                lamp_timeout_ms=lamp_timeout_ms,
                cycles=1,
                timeout=timeout,
            )
        )
    except StopIteration:
        return False, {"status": "error", "message": "no snapshot received"}
    except urllib.error.HTTPError as exc:
        payload = exc.read().decode("utf-8", errors="replace")
        try:
            return False, json.loads(payload)
        except json.JSONDecodeError:
            return False, {"status": "error", "message": payload or str(exc)}
    except OSError as exc:
        return False, {"status": "error", "message": str(exc)}

    return True, snapshot