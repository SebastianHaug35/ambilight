from __future__ import annotations

import json
from typing import Any

import streamlit as st
import streamlit.components.v1 as components

from esp_http_client import command_light, get_status, get_system_status_snapshot


DEFAULT_HOST = "192.168.178.44"
DEFAULT_PORT = 80
DEFAULT_DEVICES = "23067:11"
DEFAULT_INTERVAL_MS = 30000
DEFAULT_LAMP_TIMEOUT_MS = 10000


def render_auto_refresh(interval_seconds: int) -> None:
    safe_interval = max(5, int(interval_seconds))
    components.html(
        f"""
        <script>
        window.clearTimeout(window.__statusRefreshTimer);
        window.__statusRefreshTimer = window.setTimeout(function() {{
            window.parent.location.reload();
        }}, {safe_interval * 1000});
        </script>
        """,
        height=0,
    )


def parse_devices_input(raw_value: str) -> list[tuple[int, int]]:
    devices: list[tuple[int, int]] = []
    for token in [part.strip() for part in raw_value.split(",") if part.strip()]:
        nwk_text, endpoint_text = token.split(":", 1)
        devices.append((int(nwk_text, 0), int(endpoint_text, 0)))
    if not devices:
        raise ValueError("Mindestens ein Geraet im Format nwk:endpoint angeben.")
    return devices


def format_nwk(value: Any) -> str:
    if isinstance(value, int):
        return f"0x{value:04X}"
    return str(value)


def lamp_card(device: dict[str, Any]) -> str:
    reachable = bool(device.get("reachable"))
    state = str(device.get("state") or "unbekannt")
    brightness = device.get("brightness")
    brightness_text = str(brightness) if isinstance(brightness, int) else "-"
    model_id = str(device.get("model_id") or "unbekannt")
    message = str(device.get("message") or "")
    ring = "#3ddc97" if reachable else "#ff6b6b"
    glow = "rgba(61,220,151,0.18)" if reachable else "rgba(255,107,107,0.15)"
    return f"""
    <div class="lamp-card" style="--ring:{ring}; --glow:{glow};">
      <div class="lamp-card-head">
        <div>
          <div class="lamp-title">{model_id}</div>
          <div class="lamp-sub">NWK {format_nwk(device.get('nwk'))} | Endpoint {device.get('endpoint')}</div>
        </div>
        <div class="lamp-badge {'ok' if reachable else 'err'}">{'online' if reachable else 'offline'}</div>
      </div>
      <div class="lamp-metrics">
        <div><span>Status</span><strong>{state}</strong></div>
        <div><span>Helligkeit</span><strong>{brightness_text}</strong></div>
      </div>
      <div class="lamp-message">{message or 'Kein Fehler gemeldet.'}</div>
    </div>
    """


def selected_device_options(devices_payload: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    options: dict[str, dict[str, Any]] = {}
    for device in devices_payload:
        key = f"{format_nwk(device.get('nwk'))} | EP {device.get('endpoint')} | {device.get('model_id') or 'unbekannt'}"
        options[key] = device
    return options


st.set_page_config(page_title="Lamp Status Stream", page_icon=":bulb:", layout="wide")

st.markdown(
    """
    <style>
      :root {
        --page-bg: #f6efe3;
        --page-accent: #f2c572;
        --panel-bg: rgba(255, 252, 246, 0.9);
        --panel-border: rgba(115, 88, 48, 0.14);
        --text-strong: #2d2418;
        --text-soft: #6f624f;
        --input-bg: #fffdf9;
        --input-border: #d8c2a0;
        --input-focus: #d08d2f;
        --button-bg: #cf7b2f;
        --button-bg-hover: #b86824;
      }
      .stApp {
        background:
          radial-gradient(circle at top left, rgba(255, 215, 138, 0.55), transparent 26%),
          radial-gradient(circle at right 10%, rgba(232, 153, 72, 0.18), transparent 24%),
          linear-gradient(180deg, #fbf5ea 0%, var(--page-bg) 100%);
        color: var(--text-strong);
      }
      [data-testid="stAppViewContainer"] {
        background: transparent;
      }
      [data-testid="stSidebar"] {
        background: linear-gradient(180deg, #f8efe0 0%, #f3e6d2 100%);
        border-right: 1px solid rgba(115, 88, 48, 0.12);
      }
      [data-testid="stSidebar"] * {
        color: var(--text-strong);
      }
      .stMarkdown,
      .stCaption,
      label,
      p {
        color: var(--text-strong);
      }
      .status-shell {
        padding: 1.2rem 0 0.4rem 0;
      }
      .status-title {
        font-size: 2.2rem;
        font-weight: 700;
        color: var(--text-strong);
        margin-bottom: 0.35rem;
      }
      .status-copy {
        color: var(--text-soft);
        margin-bottom: 1.2rem;
      }
      .lamp-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
        gap: 1rem;
      }
      .lamp-card {
        background: var(--panel-bg);
        border: 1px solid var(--panel-border);
        border-left: 4px solid var(--ring);
        border-radius: 18px;
        padding: 1rem;
        box-shadow: 0 20px 40px var(--glow);
        backdrop-filter: blur(8px);
      }
      .lamp-card-head {
        display: flex;
        justify-content: space-between;
        gap: 1rem;
        align-items: start;
        margin-bottom: 1rem;
      }
      .lamp-title {
        color: var(--text-strong);
        font-size: 1.2rem;
        font-weight: 700;
      }
      .lamp-sub {
        color: var(--text-soft);
        font-size: 0.92rem;
        margin-top: 0.15rem;
      }
      .lamp-badge {
        border-radius: 999px;
        padding: 0.3rem 0.7rem;
        font-size: 0.8rem;
        font-weight: 700;
        text-transform: uppercase;
      }
      .lamp-badge.ok {
        background: rgba(61,220,151,0.14);
        color: #1d8f5a;
      }
      .lamp-badge.err {
        background: rgba(255,107,107,0.12);
        color: #b84f4f;
      }
      .lamp-metrics {
        display: grid;
        grid-template-columns: repeat(2, minmax(0, 1fr));
        gap: 0.8rem;
        margin-bottom: 0.9rem;
      }
      .lamp-metrics div {
        background: rgba(255,255,255,0.74);
        border: 1px solid rgba(115, 88, 48, 0.1);
        border-radius: 12px;
        padding: 0.8rem;
      }
      .lamp-metrics span {
        display: block;
        color: var(--text-soft);
        font-size: 0.82rem;
        margin-bottom: 0.2rem;
      }
      .lamp-metrics strong {
        color: var(--text-strong);
        font-size: 1.05rem;
      }
      .lamp-message {
        color: var(--text-soft);
        font-size: 0.92rem;
      }
      [data-testid="stMetric"] {
        background: var(--panel-bg);
        border: 1px solid var(--panel-border);
        border-radius: 16px;
        padding: 0.85rem 1rem;
      }
      [data-testid="stMetricLabel"] *,
      [data-testid="stMetricValue"] * {
        color: var(--text-strong) !important;
      }
      [data-testid="stForm"] {
        background: var(--panel-bg);
        border: 1px solid var(--panel-border);
        border-radius: 20px;
        padding: 1rem 1rem 0.4rem 1rem;
        box-shadow: 0 16px 30px rgba(100, 73, 30, 0.08);
      }
      [data-baseweb="select"] > div,
      [data-baseweb="input"] > div,
      [data-testid="stTextInput"] input,
      [data-testid="stNumberInput"] input,
      [data-testid="stSelectbox"] [role="combobox"],
      [data-testid="stColorPicker"] input {
        background: var(--input-bg) !important;
        color: var(--text-strong) !important;
        border-color: var(--input-border) !important;
      }
      [data-baseweb="base-input"] {
        background: var(--input-bg) !important;
        border-radius: 12px;
      }
      [data-baseweb="select"] > div:focus-within,
      [data-baseweb="input"] > div:focus-within,
      [data-testid="stTextInput"] input:focus,
      [data-testid="stNumberInput"] input:focus {
        border-color: var(--input-focus) !important;
        box-shadow: 0 0 0 1px var(--input-focus) !important;
      }
      [data-testid="stSlider"] [data-baseweb="slider"] {
        padding-top: 0.4rem;
      }
      [data-testid="stSlider"] [role="slider"] {
        background: var(--button-bg) !important;
        box-shadow: 0 0 0 4px rgba(207, 123, 47, 0.18);
      }
      [data-testid="stSliderTrack"] {
        background: rgba(208, 141, 47, 0.18) !important;
      }
      [data-testid="stColorPicker"] > div,
      [data-testid="stTextInput"] > div,
      [data-testid="stNumberInput"] > div,
      [data-testid="stSelectbox"] > div,
      [data-testid="stToggleSwitch"] {
        color: var(--text-strong) !important;
      }
      [data-testid="stFormSubmitButton"] button {
        background: var(--button-bg);
        color: #fffaf4;
        border: 0;
        border-radius: 999px;
      }
      [data-testid="stFormSubmitButton"] button:hover {
        background: var(--button-bg-hover);
      }
      code {
        background: rgba(208, 141, 47, 0.12);
        color: #8a541b;
        padding: 0.14rem 0.35rem;
        border-radius: 6px;
      }
    </style>
    """,
    unsafe_allow_html=True,
)

with st.sidebar:
    st.header("Status Stream")
    host = st.text_input("ESP Host", value=DEFAULT_HOST)
    port = st.number_input("HTTP Port", min_value=1, max_value=65535, value=DEFAULT_PORT, step=1)
    devices_raw = st.text_input("Geraete", value=DEFAULT_DEVICES, help="Format: nwk:endpoint, z. B. 23067:11,4660:1")
    interval_ms = st.number_input("Stream-Intervall (ms)", min_value=5000, max_value=120000, value=DEFAULT_INTERVAL_MS, step=1000)
    lamp_timeout_ms = st.number_input("Lamp Timeout (ms)", min_value=1000, max_value=30000, value=DEFAULT_LAMP_TIMEOUT_MS, step=500)
    auto_refresh = st.toggle("Seite automatisch neu laden", value=True)
    refresh_seconds = max(5, int(interval_ms // 1000))
    if auto_refresh:
        render_auto_refresh(refresh_seconds)

st.markdown('<div class="status-shell">', unsafe_allow_html=True)
st.markdown('<div class="status-title">Lamp Status Stream</div>', unsafe_allow_html=True)
st.markdown(
    '<div class="status-copy">Diese Ansicht nutzt ausschliesslich den neuen Status-Stream <code>/api/system/status</code> und zeigt die zuletzt empfangenen Snapshot-Daten an.</div>',
    unsafe_allow_html=True,
)

status_ok, esp_status = get_status(host, int(port))

try:
    devices = parse_devices_input(devices_raw)
except ValueError as exc:
    devices = []
    snapshot_ok = False
    snapshot = {"status": "error", "message": str(exc)}
else:
    snapshot_ok, snapshot = get_system_status_snapshot(
        host,
        int(port),
        devices,
        interval_ms=int(interval_ms),
        lamp_timeout_ms=int(lamp_timeout_ms),
        timeout=max(30, int(lamp_timeout_ms / 1000) * max(1, len(devices)) + 10),
    )

col1, col2, col3 = st.columns(3)
col1.metric("ESP HTTP", "online" if status_ok else "offline")
col2.metric("Snapshot", "ok" if snapshot_ok and snapshot.get("status") == "ok" else "fehler")
col3.metric("Lampen", int(snapshot.get("device_count", 0)) if isinstance(snapshot.get("device_count"), int) else 0)

if not status_ok:
    st.error(esp_status.get("message", "ESP HTTP nicht erreichbar"))

if snapshot_ok and snapshot.get("status") == "ok":
    devices_payload = snapshot.get("devices") if isinstance(snapshot.get("devices"), list) else []
    st.markdown(
        f"Letzter Snapshot: {snapshot.get('at_ms', '-')} ms | Intervall: {int(interval_ms)} ms",
    )
    html = '<div class="lamp-grid">' + ''.join(lamp_card(device) for device in devices_payload) + '</div>'
    st.markdown(html, unsafe_allow_html=True)

    st.subheader("Lampe steuern")
    options = selected_device_options(devices_payload)
    if options:
        selected_label = st.selectbox("Zielgeraet", options=list(options.keys()))
        selected_device = options[selected_label]
        default_brightness = int(selected_device.get("brightness") or 128)
        default_color = "#ffcc66"

        with st.form("lamp_command_form"):
            state_choice = st.selectbox("State", options=["UNVERAENDERT", "ON", "OFF"], index=0)
            brightness_col, color_col = st.columns(2)
            with brightness_col:
                use_brightness = st.toggle("Helligkeit senden", value=False)
                brightness = st.slider("Helligkeit", min_value=1, max_value=254, value=default_brightness)
                st.caption("Wird nur gesendet, wenn der Schalter aktiv ist.")
            with color_col:
                use_color = st.toggle("Farbe senden", value=False)
                color = st.color_picker("Farbe", value=default_color)
                st.caption("Wird nur gesendet, wenn der Schalter aktiv ist.")
            submitted = st.form_submit_button("Befehl senden", use_container_width=True)

        if submitted:
            command_ok, command_result = command_light(
                host,
                int(port),
                int(selected_device["nwk"]),
                int(selected_device.get("endpoint") or 11),
                state=None if state_choice == "UNVERAENDERT" else state_choice,
                brightness=brightness if use_brightness else None,
                color=color if use_color else None,
                timeout_ms=int(lamp_timeout_ms),
            )
            st.session_state["status_app_last_command"] = command_result
            if command_ok:
                st.success("Befehl gesendet")
            else:
                st.error(command_result.get("message", "Befehl fehlgeschlagen"))

        last_command = st.session_state.get("status_app_last_command")
        if last_command:
            st.caption("Letzte Antwort des Schreib-Endpunkts")
            st.json(last_command)
else:
    st.error(snapshot.get("message", "Kein Snapshot empfangen"))

with st.expander("Rohdaten", expanded=True):
    st.json(snapshot)

st.caption(f"Quelle: http://{host}:{int(port)}/api/system/status?devices={devices_raw}")
st.markdown('</div>', unsafe_allow_html=True)