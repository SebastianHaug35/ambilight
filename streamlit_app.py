from __future__ import annotations

import json
import math
import re
import socket
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import streamlit as st
import streamlit.components.v1 as components

from esp_http_client import get_status as esp_get_status
from esp_http_client import ncp_request as esp_ncp_request
from esp_http_client import probe_light
from esp_http_client import query_light_attribute
from esp_http_client import set_light_brightness as esp_set_light_brightness
from esp_http_client import set_light_state as esp_set_light_state


ROOT = Path(__file__).resolve().parent
DEFAULT_DEVICE_ID = "0x001788010b5f32e4"
MQTT_PORT = 1883
Z2M_UI_PORT = 8080
ESP_HOST = "192.168.178.44"
ESP_PORT = 17754
ESP_HTTP_PORT = 80
RECENT_DEVICE_SECONDS = 20 * 60
RECENT_LOG_ONLINE_SECONDS = 30 * 60
AUTO_REFRESH_DEFAULT_SECONDS = 5


def clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


def port_open(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def run_command(args: list[str], timeout: int = 20) -> tuple[bool, str]:
    try:
        completed = subprocess.run(
            args,
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=timeout,
            shell=False,
        )
    except Exception as exc:
        return False, str(exc)

    output = "\n".join(
        part.strip()
        for part in (completed.stdout, completed.stderr)
        if part and part.strip()
    )
    return completed.returncode == 0, output


def publish_helper(*args: str) -> tuple[bool, str]:
    return run_command(["node", "scripts\\mqtt_publish.js", *args])


def start_cmd(script_name: str) -> tuple[bool, str]:
    try:
        subprocess.Popen(
            ["cmd.exe", "/c", script_name],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS,
        )
        return True, f"{script_name} started"
    except Exception as exc:
        return False, str(exc)


def read_state() -> dict:
    state_path = ROOT / "zigbee2mqtt" / "data" / "state.json"
    if not state_path.exists():
        return {}
    try:
        return json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def latest_log_path() -> Path | None:
    log_root = ROOT / "zigbee2mqtt" / "data" / "log"
    log_candidates = sorted(
        log_root.glob("*/*.log") if log_root.exists() else [],
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    log_candidates.append(ROOT / "logs" / "zigbee2mqtt.log")
    return next((path for path in log_candidates if path.exists()), None)


def read_devices() -> list[dict]:
    database_path = ROOT / "zigbee2mqtt" / "data" / "database.db"
    if not database_path.exists():
        return []

    devices = []
    for line in database_path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue

        if item.get("type") == "Coordinator":
            continue

        endpoints = item.get("endpoints") or {}
        endpoint_numbers = sorted(
            int(endpoint_id)
            for endpoint_id in endpoints.keys()
            if str(endpoint_id).isdigit()
        )
        preferred_endpoint = endpoint_numbers[0] if endpoint_numbers else 11
        supports_color = any(
            "lightingColorCtrl" in (endpoint.get("clusters") or {})
            or 768 in (endpoint.get("inClusterList") or [])
            for endpoint in endpoints.values()
        )
        supports_brightness = any(
            8 in (endpoint.get("inClusterList") or [])
            for endpoint in endpoints.values()
        )

        devices.append(
            {
                "ieee": item.get("ieeeAddr"),
                "name": item.get("friendlyName") or item.get("modelId") or item.get("ieeeAddr"),
                "model": item.get("modelId", "unknown"),
                "manufacturer": item.get("manufName", "unknown"),
                "interview": item.get("interviewState", "unknown"),
                "last_seen": item.get("lastSeen"),
                "nwk": item.get("networkAddress") or item.get("network_address"),
                "endpoint": preferred_endpoint,
                "supports_color": supports_color,
                "supports_brightness": supports_brightness,
            }
        )
    return [device for device in devices if device.get("ieee")]


def latest_log_lines(count: int = 80) -> str:
    log_path = latest_log_path()
    if log_path is None:
        return "No log file yet."
    try:
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        return str(exc)
    return "\n".join(lines[-count:])


def read_recent_online_devices(max_age_seconds: int = RECENT_LOG_ONLINE_SECONDS) -> set[str]:
    log_path = latest_log_path()
    if log_path is None:
        return set()

    try:
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return set()

    online: set[str] = set()
    now = datetime.now().astimezone()
    timestamp_pattern = re.compile(r"^\[(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})]")
    ieee_pattern = re.compile(r"0x[0-9a-fA-F]{16}")

    for line in lines[-1200:]:
        timestamp_match = timestamp_pattern.match(line)
        if not timestamp_match:
            continue
        try:
            timestamp = datetime.strptime(timestamp_match.group("ts"), "%Y-%m-%d %H:%M:%S").astimezone()
        except ValueError:
            continue
        if (now - timestamp).total_seconds() > max_age_seconds:
            continue

        has_successful_transport = '"status":0' in line and '"ieee":"0x' in line
        has_device_publish = "MQTT publish: topic 'zigbee2mqtt/0x" in line and "bridge/" not in line
        has_zigbee_message = "Received Zigbee message from '0x" in line
        if has_successful_transport or has_device_publish or has_zigbee_message:
            online.update(match.group(0).lower() for match in ieee_pattern.finditer(line))

    return online


def show_result(ok: bool, output: str) -> None:
    if ok:
        st.success(output or "Done")
    else:
        st.error(output or "Command failed")


def render_auto_refresh(interval_seconds: int) -> None:
    safe_interval = max(2, int(interval_seconds))
    components.html(
        f"""
        <script>
        window.clearTimeout(window.__ambilightRefreshTimer);
        window.__ambilightRefreshTimer = window.setTimeout(function() {{
            window.parent.location.reload();
        }}, {safe_interval * 1000});
        </script>
        """,
        height=0,
    )


def remember_result(ok: bool, output: str, label: str) -> None:
    st.session_state["last_command_result"] = {
        "ok": ok,
        "output": output or "Done",
        "label": label,
        "at": datetime.now().astimezone().strftime("%H:%M:%S"),
    }


def run_publish_action(*args: str, label: str) -> tuple[bool, str]:
    ok, output = publish_helper(*args)
    remember_result(ok, output, label)
    return ok, output


def format_api_result(result: dict[str, Any]) -> str:
    return json.dumps(result, indent=2, ensure_ascii=False)


def device_http_ready(device: dict[str, Any]) -> bool:
    return isinstance(device.get("nwk"), int) and isinstance(device.get("endpoint"), int)


def remember_api_result(ok: bool, result: dict[str, Any], label: str) -> None:
    remember_result(ok, format_api_result(result), label)


def get_probe_cache() -> dict[str, dict[str, Any]]:
    return st.session_state.setdefault("http_probe_cache", {})


def get_state_cache() -> dict[str, dict[str, Any]]:
    return st.session_state.setdefault("http_state_cache", {})


def refresh_device_http_snapshot(device: dict[str, Any], include_attributes: bool = True) -> dict[str, Any]:
    probe_cache = get_probe_cache()
    state_cache = get_state_cache()

    if not device_http_ready(device):
        snapshot = {"reachable": False, "message": "Keine NWK-Adresse oder kein Endpoint in database.db gefunden."}
        probe_cache[device["ieee"]] = snapshot
        return snapshot

    ok_probe, probe_result = probe_light(ESP_HOST, ESP_HTTP_PORT, int(device["nwk"]), int(device["endpoint"]))
    reachable = ok_probe and probe_result.get("status") == "ok" and probe_result.get("reachable") is True
    snapshot: dict[str, Any] = {
        "reachable": reachable,
        "probe": probe_result,
        "at": datetime.now().astimezone().strftime("%H:%M:%S"),
        "model": probe_result.get("model_id") or device.get("model"),
    }

    if reachable and include_attributes:
        ok_state, state_result = query_light_attribute(
            ESP_HOST,
            ESP_HTTP_PORT,
            int(device["nwk"]),
            int(device["endpoint"]),
            "state",
        )
        ok_brightness, brightness_result = query_light_attribute(
            ESP_HOST,
            ESP_HTTP_PORT,
            int(device["nwk"]),
            int(device["endpoint"]),
            "brightness",
        )
        snapshot["state_result"] = state_result
        snapshot["brightness_result"] = brightness_result
        if ok_state and state_result.get("status") == "ok" and isinstance(state_result.get("value"), str):
            snapshot["state"] = state_result["value"]
        if ok_brightness and brightness_result.get("status") == "ok" and isinstance(brightness_result.get("value"), int):
            snapshot["brightness"] = brightness_result["value"]

    probe_cache[device["ieee"]] = snapshot
    state_cache[device["ieee"]] = {
        "state": snapshot.get("state", "unbekannt"),
        "brightness": snapshot.get("brightness"),
    }
    return snapshot


def run_http_state_action(device: dict[str, Any], state: str) -> tuple[bool, str]:
    if not device_http_ready(device):
        result = {"status": "error", "message": "Keine NWK-Adresse oder kein Endpoint verfuegbar."}
        remember_api_result(False, result, f"http state {device['ieee']} {state}")
        return False, format_api_result(result)

    ok, result = esp_set_light_state(ESP_HOST, ESP_HTTP_PORT, int(device["nwk"]), int(device["endpoint"]), state)
    remember_api_result(ok, result, f"http state {device['ieee']} {state}")
    if ok:
        get_state_cache().setdefault(device["ieee"], {})["state"] = state.upper()
        get_probe_cache().setdefault(device["ieee"], {})["reachable"] = True
    return ok, format_api_result(result)


def run_http_brightness_action(device: dict[str, Any], brightness: int) -> tuple[bool, str]:
    if not device_http_ready(device):
        result = {"status": "error", "message": "Keine NWK-Adresse oder kein Endpoint verfuegbar."}
        remember_api_result(False, result, f"http brightness {device['ieee']} {brightness}")
        return False, format_api_result(result)

    ok, result = esp_set_light_brightness(
        ESP_HOST,
        ESP_HTTP_PORT,
        int(device["nwk"]),
        int(device["endpoint"]),
        int(brightness),
    )
    remember_api_result(ok, result, f"http brightness {device['ieee']} {brightness}")
    if ok:
        get_state_cache().setdefault(device["ieee"], {})["brightness"] = int(brightness)
        get_state_cache().setdefault(device["ieee"], {})["state"] = "ON"
        get_probe_cache().setdefault(device["ieee"], {})["reachable"] = True
    return ok, format_api_result(result)


def run_http_probe_action(device: dict[str, Any]) -> tuple[bool, str]:
    snapshot = refresh_device_http_snapshot(device)
    ok = snapshot.get("reachable", False)
    remember_api_result(ok, snapshot.get("probe", {"status": "error", "message": snapshot.get("message", "Probe failed")}), f"http probe {device['ieee']}")
    return ok, format_api_result(snapshot)


def last_seen_datetime(value: Any) -> datetime | None:
    if not isinstance(value, (int, float)):
        return None
    try:
        return datetime.fromtimestamp(value / 1000, tz=timezone.utc).astimezone()
    except (OSError, OverflowError, ValueError):
        return None


def last_seen_label(value: Any) -> str:
    seen = last_seen_datetime(value)
    if seen is None:
        return "unbekannt"

    age_seconds = max(0, int((datetime.now().astimezone() - seen).total_seconds()))
    if age_seconds < 60:
        age = f"vor {age_seconds}s"
    elif age_seconds < 3600:
        age = f"vor {age_seconds // 60}min"
    else:
        age = f"vor {age_seconds // 3600}h"
    return f"{age} ({seen.strftime('%H:%M:%S')})"


def is_device_online(device: dict, state: dict, recent_online: set[str] | None = None) -> bool:
    if recent_online and str(device.get("ieee", "")).lower() in recent_online:
        return True
    if state.get("linkquality") is not None:
        return True
    seen = last_seen_datetime(device.get("last_seen"))
    if seen is None:
        return bool(state)
    age_seconds = (datetime.now().astimezone() - seen).total_seconds()
    return age_seconds <= RECENT_DEVICE_SECONDS


def preferred_device_id(devices: list[dict], all_states: dict, recent_online: set[str]) -> str:
    if not devices:
        return DEFAULT_DEVICE_ID

    online_devices = [
        device for device in devices if is_device_online(device, all_states.get(device["ieee"], {}), recent_online)
    ]
    if online_devices:
        preferred_online = next(
            (device for device in online_devices if device["ieee"] != DEFAULT_DEVICE_ID),
            online_devices[0],
        )
        return preferred_online["ieee"]

    known_state_devices = [device for device in devices if all_states.get(device["ieee"])]
    if known_state_devices:
        return known_state_devices[0]["ieee"]

    return devices[0]["ieee"]


def xy_to_rgb(x: float, y: float, brightness: int = 254) -> str:
    if y <= 0:
        return "#ffd166"

    z = 1.0 - x - y
    Y = clamp(brightness / 254, 0.02, 1)
    X = (Y / y) * x
    Z = (Y / y) * z

    red = X * 1.656492 - Y * 0.354851 - Z * 0.255038
    green = -X * 0.707196 + Y * 1.655397 + Z * 0.036152
    blue = X * 0.051713 - Y * 0.121364 + Z * 1.011530

    rgb = []
    for channel in (red, green, blue):
        channel = 12.92 * channel if channel <= 0.0031308 else 1.055 * (channel ** (1 / 2.4)) - 0.055
        rgb.append(int(clamp(channel, 0, 1) * 255))
    return f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"


def color_temp_to_rgb(mired: int | float) -> str:
    kelvin = clamp(1_000_000 / max(float(mired), 1), 2000, 6500) / 100

    if kelvin <= 66:
        red = 255
        green = 99.4708025861 * math.log(kelvin) - 161.1195681661
        blue = 0 if kelvin <= 19 else 138.5177312231 * math.log(kelvin - 10) - 305.0447927307
    else:
        red = 329.698727446 * ((kelvin - 60) ** -0.1332047592)
        green = 288.1221695283 * ((kelvin - 60) ** -0.0755148492)
        blue = 255

    return f"#{int(clamp(red, 0, 255)):02x}{int(clamp(green, 0, 255)):02x}{int(clamp(blue, 0, 255)):02x}"


def device_color(state: dict, supports_color: bool) -> str:
    brightness = int(state.get("brightness") or 180)
    color = state.get("color") if isinstance(state.get("color"), dict) else {}

    if isinstance(color.get("hex"), str):
        return color["hex"]
    if color.get("x") is not None and color.get("y") is not None:
        return xy_to_rgb(float(color["x"]), float(color["y"]), brightness)
    if state.get("color_temp") is not None:
        return color_temp_to_rgb(state["color_temp"])
    return "#ffd166" if supports_color else "#f8f4dc"


def brightness_percent(state: dict) -> int:
    value = state.get("brightness")
    if not isinstance(value, (int, float)):
        return 0 if state.get("state") == "OFF" else 70
    return int(round(clamp(value, 0, 254) / 254 * 100))


def lamp_icon_svg(fill: str, brightness: int, is_on: bool) -> str:
    glow = clamp(brightness / 100, 0.18, 1) if is_on else 0.08
    fill_color = fill if is_on else "#7f8792"
    return f"""
    <svg viewBox="0 0 64 64" role="img" aria-label="Lampe">
      <defs>
        <filter id="glow">
          <feGaussianBlur stdDeviation="3.2" result="blur"/>
          <feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>
        </filter>
      </defs>
      <circle cx="32" cy="27" r="21" fill="{fill_color}" opacity="{glow}" filter="url(#glow)"/>
      <path d="M20 27c0-7.2 5.4-13 12-13s12 5.8 12 13c0 4.8-2.3 8.1-5.2 11.5-1.5 1.8-2.2 3.7-2.2 5.9h-9.2c0-2.2-.7-4.1-2.2-5.9C22.3 35.1 20 31.8 20 27Z" fill="{fill_color}" stroke="#2f3542" stroke-width="2"/>
      <path d="M27 47h10M28 52h8M30 57h4" stroke="#2f3542" stroke-width="3" stroke-linecap="round"/>
    </svg>
    """


def lamp_card_html(device: dict, state: dict, recent_online: set[str], selected: bool = False) -> str:
    is_on = state.get("state") == "ON"
    online = is_device_online(device, state, recent_online)
    color = device_color(state, device.get("supports_color", False))
    brightness = brightness_percent(state)
    opacity = 0.34 + (brightness / 100 * 0.66) if is_on else 0.18
    ring = color if online else "#8d96a3"
    status = "online" if online else "offline"
    mode = state.get("color_mode") or ("farbe" if device.get("supports_color") else "weiss")
    selected_class = " selected" if selected else ""

    return f"""
    <div class="lamp-card{selected_class}" style="--lamp-color:{color}; --lamp-ring:{ring}; --lamp-opacity:{opacity};">
      <div class="lamp-card-top">
        <div class="lamp-icon">{lamp_icon_svg(color, brightness, is_on)}</div>
        <div class="lamp-state">
          <span class="status-dot {'online' if online else 'offline'}"></span>
          <span>{status}</span>
        </div>
      </div>
      <div class="lamp-name">{device.get('model') or 'Hue Lampe'}</div>
      <div class="lamp-id">{device.get('ieee')}</div>
      <div class="lamp-meta">
        <span>{state.get('state', 'unbekannt')}</span>
        <span>{brightness}%</span>
        <span>{mode}</span>
      </div>
      <div class="brightness-track"><span style="width:{brightness}%;"></span></div>
      <div class="lamp-seen">Zuletzt gesehen: {last_seen_label(device.get('last_seen'))}</div>
    </div>
    """


st.set_page_config(page_title="Hue Zigbee Control", page_icon=":bulb:", layout="wide")

st.markdown(
    """
    <style>
      .lamp-grid {
        display: none;
      }
      .lamp-card {
        position: relative;
        overflow: hidden;
        border: 1px solid rgba(126, 137, 151, 0.28);
        border-radius: 8px;
        padding: 14px;
        min-height: 226px;
        height: 100%;
        background:
          radial-gradient(circle at 22% 18%, color-mix(in srgb, var(--lamp-color) 54%, transparent) 0, transparent 44%),
          linear-gradient(145deg, rgba(255,255,255,0.95), rgba(244,247,251,0.9));
        box-shadow: inset 0 0 0 999px rgba(255,255,255, calc(0.55 - var(--lamp-opacity) * 0.28));
      }
      .lamp-card.selected {
        border-color: color-mix(in srgb, var(--lamp-ring) 72%, #1f2937);
        box-shadow:
          0 0 0 2px color-mix(in srgb, var(--lamp-ring) 52%, transparent),
          inset 0 0 0 999px rgba(255,255,255, calc(0.52 - var(--lamp-opacity) * 0.28));
      }
      .lamp-card::before {
        content: "";
        position: absolute;
        inset: 0;
        border-left: 5px solid var(--lamp-ring);
        opacity: 0.86;
        pointer-events: none;
      }
      .lamp-card-top {
        display: flex;
        align-items: flex-start;
        justify-content: space-between;
        gap: 10px;
      }
      .lamp-icon {
        width: 74px;
        height: 74px;
      }
      .lamp-state {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        color: #303846;
        font-size: 0.82rem;
        font-weight: 650;
        text-transform: uppercase;
      }
      .status-dot {
        display: inline-block;
        width: 9px;
        height: 9px;
        border-radius: 999px;
      }
      .status-dot.online { background: #1f9d55; }
      .status-dot.offline { background: #9aa3af; }
      .lamp-name {
        color: #1f2937;
        font-size: 1.05rem;
        font-weight: 740;
        margin-top: 8px;
      }
      .lamp-id {
        color: #566071;
        font-size: 0.78rem;
        font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
        margin-top: 2px;
        overflow-wrap: anywhere;
      }
      .lamp-meta {
        display: grid;
        grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 6px;
        margin-top: 12px;
      }
      .lamp-meta span {
        border: 1px solid rgba(83, 94, 110, 0.18);
        border-radius: 6px;
        background: rgba(255,255,255,0.72);
        color: #252d39;
        font-size: 0.78rem;
        font-weight: 650;
        padding: 6px 7px;
        text-align: center;
        min-width: 0;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .brightness-track {
        height: 8px;
        border-radius: 999px;
        background: rgba(37,45,57,0.12);
        margin-top: 12px;
        overflow: hidden;
      }
      .brightness-track span {
        display: block;
        height: 100%;
        border-radius: inherit;
        background: var(--lamp-color);
        opacity: 0.95;
      }
      .lamp-seen {
        color: #566071;
        font-size: 0.78rem;
        margin-top: 10px;
      }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("Hue Zigbee Control")
st.caption("ESP32-C6 direkt ueber HTTP API, gleiche NCP-Kommandoschicht wie ueber COM6/TCP")

all_states = get_state_cache()
devices = read_devices()
recent_online_devices = {ieee for ieee, entry in get_probe_cache().items() if entry.get("reachable")}
device_options = {
    device["ieee"]: device
    for device in devices
}
if not device_options:
    device_options = {
        DEFAULT_DEVICE_ID: {
            "ieee": DEFAULT_DEVICE_ID,
            "name": DEFAULT_DEVICE_ID,
            "model": "unknown",
            "manufacturer": "unknown",
            "interview": "unknown",
            "last_seen": None,
            "nwk": None,
            "endpoint": 11,
            "supports_color": True,
            "supports_brightness": True,
        }
    }
 
device_list = list(device_options.values())

with st.sidebar:
    st.header("Verbindung")
    auto_refresh_enabled = st.toggle("Auto-Refresh", value=True)
    auto_refresh_seconds = st.slider(
        "Refresh alle Sekunden",
        min_value=2,
        max_value=30,
        value=AUTO_REFRESH_DEFAULT_SECONDS,
        disabled=not auto_refresh_enabled,
    )
    if auto_refresh_enabled:
        render_auto_refresh(auto_refresh_seconds)

    esp_http_ok, esp_http_status = esp_get_status(ESP_HOST, ESP_HTTP_PORT)
    st.metric("ESP HTTP", "online" if esp_http_ok else "offline")
    st.metric("ESP TCP NCP", "verbunden" if esp_http_status.get("tcp_client_connected") else "frei")
    st.metric("ESP WLAN", "online" if esp_http_status.get("wifi_connected") else "offline")
    st.caption(f"ESP: http://{ESP_HOST}:{ESP_HTTP_PORT}")
    st.caption(f"NCP: {ESP_HOST}:{ESP_PORT}")
    st.caption(f"Stand: {datetime.now().astimezone().strftime('%H:%M:%S')}")
    if not esp_http_ok:
        st.caption(esp_http_status.get("message", "HTTP API nicht erreichbar"))

    st.divider()
    if st.button("Status aktualisieren", use_container_width=True):
        st.rerun()
    if st.button("Alle Lampen per HTTP pruefen", use_container_width=True):
        results = []
        all_ok = True
        for device in device_list:
            ok, output = run_http_probe_action(device)
            results.append(f"{device['ieee']}: {'online' if ok else 'offline'}")
            all_ok = all_ok and ok
        show_result(all_ok, "\n".join(results))

st.subheader("Lampen")
if "selected_device_id" not in st.session_state or st.session_state.selected_device_id not in device_options:
    st.session_state.selected_device_id = preferred_device_id(device_list, all_states, recent_online_devices)

if device_list:
    lamp_columns = st.columns(len(device_list), gap="small")
    for column, device in zip(lamp_columns, device_list):
        selected = st.session_state.selected_device_id == device["ieee"]
        with column:
            st.markdown(
                lamp_card_html(
                    device,
                    all_states.get(device["ieee"], {}),
                    recent_online_devices,
                    selected=selected,
                ),
                unsafe_allow_html=True,
            )
            if st.button(
                "Ausgewählt" if selected else "Auswählen",
                key=f"select_{device['ieee']}",
                use_container_width=True,
                disabled=selected,
            ):
                st.session_state.selected_device_id = device["ieee"]
                st.rerun()
else:
    st.info("Noch keine Lampen in zigbee2mqtt/data/database.db gefunden.")

left, right = st.columns([1.1, 0.9], gap="large")

with left:
    st.subheader("Lampe")
    selected_device = device_options[st.session_state.selected_device_id]
    device_id = selected_device["ieee"]
    selected_snapshot = refresh_device_http_snapshot(selected_device)
    recent_online_devices = {ieee for ieee, entry in get_probe_cache().items() if entry.get("reachable")}
    state = all_states.get(device_id, {})

    st.write(f"`{device_id}`")
    st.caption(
        f"{selected_device['manufacturer']} | {selected_snapshot.get('model') or selected_device['model']} | "
        f"NWK: {selected_device.get('nwk')} | Endpoint: {selected_device.get('endpoint')}"
    )

    if not selected_snapshot.get("reachable", False):
        st.warning(
            "Die aktuell ausgewaehlte Lampe hat auf den HTTP-Probe-Read nicht geantwortet. "
            "Das ist die direkte Reachability ueber die neue ESP-HTTP-API."
        )

    c1, c2, c3 = st.columns(3)
    c1.metric("Status", state.get("state", "unbekannt"))
    c2.metric("Helligkeit", state.get("brightness", "-"))
    c3.metric("Reachable", "ja" if selected_snapshot.get("reachable") else "nein")

    st.divider()
    b1, b2, b3 = st.columns(3)
    if b1.button("Einschalten", use_container_width=True):
        show_result(*run_http_state_action(selected_device, "ON"))
    if b2.button("Ausschalten", use_container_width=True):
        show_result(*run_http_state_action(selected_device, "OFF"))
    if b3.button("HTTP-Probe", use_container_width=True):
        show_result(*run_http_probe_action(selected_device))

    brightness = st.slider("Helligkeit", min_value=1, max_value=254, value=int(state.get("brightness", 80) or 80))
    if st.button("Helligkeit setzen", use_container_width=True):
        show_result(*run_http_brightness_action(selected_device, brightness))

    color = st.color_picker("Farbe", "#ffcc66", disabled=not selected_device["supports_color"])
    if st.button("Farbe setzen", use_container_width=True, disabled=not selected_device["supports_color"]):
        show_result(False, "Farbsteuerung ist im HTTP-UI noch nicht als High-Level-Endpoint verdrahtet. Verwende unten den Raw-NCP-Request fuer Farbkommandos.")

with right:
    st.subheader("Schnelltests")
    col_a, col_b = st.columns(2)
    if col_a.button("Aus, kurz warten, an", use_container_width=True):
        ok1, out1 = run_http_state_action(selected_device, "OFF")
        ok2, out2 = run_http_state_action(selected_device, "ON")
        show_result(ok1 and ok2, "\n".join([out1, out2]).strip())
    if col_b.button("Auf 80 dimmen", use_container_width=True):
        show_result(*run_http_brightness_action(selected_device, 80))

    st.subheader("API Schreibtest")
    api_test_default = device_id if selected_snapshot.get("reachable") else preferred_device_id(device_list, all_states, recent_online_devices)
    api_test_device = st.selectbox(
        "Testgeraet",
        options=[device["ieee"] for device in device_list],
        index=next(
            (index for index, device in enumerate(device_list) if device["ieee"] == api_test_default),
            0,
        ),
        key="api_test_device",
    )
    api_test_selected = device_options[api_test_device]
    api_a, api_b = st.columns(2)
    if api_a.button("API-Test ON", use_container_width=True):
        show_result(*run_http_state_action(api_test_selected, "ON"))
    if api_b.button("API-Test OFF", use_container_width=True):
        show_result(*run_http_state_action(api_test_selected, "OFF"))

    last_result = st.session_state.get("last_command_result")
    if last_result:
        st.caption(f"Letzter Schreibtest: {last_result['label']} um {last_result['at']}")
        st.code(last_result["output"], language="text")

    st.subheader("Live HTTP Snapshot")
    st.json(selected_snapshot)

    st.subheader("Gefundene Lampen")
    device_table = [
        {
            **device,
            "online": get_probe_cache().get(device["ieee"], {}).get("reachable", False),
            "state": all_states.get(device["ieee"], {}).get("state", "unbekannt"),
            "brightness": brightness_percent(all_states.get(device["ieee"], {})),
            "last_seen_text": last_seen_label(device.get("last_seen")),
        }
        for device in devices
    ]
    st.dataframe(device_table, use_container_width=True, hide_index=True)

    st.subheader("Raw NCP Request")
    raw_command_id = st.number_input("Command ID", min_value=1, max_value=0xFFFF, value=0x0301, step=1, format="%d")
    raw_payload = st.text_area("Payload (hex)", value="150300fefb0000000000040106000b01030202000000010100")
    raw_indication = st.toggle("Auf APSDE_DATA_IND warten", value=False)
    raw_cluster = st.number_input("Indication Cluster ID", min_value=0, max_value=0xFFFF, value=0x0006, step=1, format="%d", disabled=not raw_indication)
    raw_src_endpoint = st.number_input("Indication Source Endpoint", min_value=0, max_value=255, value=int(selected_device.get("endpoint") or 11), step=1, format="%d", disabled=not raw_indication)
    raw_zcl_tsn = st.number_input("Indication ZCL TSN", min_value=0, max_value=255, value=1, step=1, format="%d", disabled=not raw_indication)
    if st.button("Raw Request senden", use_container_width=True):
        ok, result = esp_ncp_request(
            ESP_HOST,
            ESP_HTTP_PORT,
            int(raw_command_id),
            raw_payload,
            indication_command_id=0x0306 if raw_indication else None,
            indication_cluster_id=int(raw_cluster) if raw_indication else None,
            indication_src_endpoint=int(raw_src_endpoint) if raw_indication else None,
            indication_zcl_tsn=int(raw_zcl_tsn) if raw_indication else None,
        )
        remember_api_result(ok, result, f"raw ncp {raw_command_id}")
        show_result(ok, format_api_result(result))

st.divider()
st.caption("Die App benutzt fuer Lampen-Kommunikation jetzt nur noch die ESP-HTTP-API. Zigbee2MQTT/MQTT wird hier nicht mehr fuer Schalten oder Reachability verwendet.")
