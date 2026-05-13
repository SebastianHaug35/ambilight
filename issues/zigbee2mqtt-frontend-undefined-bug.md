# Zigbee2MQTT frontend crash page shows only `undefined`

## Summary

The Zigbee2MQTT frontend displayed its built-in crash/bug page:

```text
You've found a bug!
Save this file
For use in next step
Create a Github Issue
Attach the previously saved file
In the github issue write a detailed description. How did it happen? What were you trying to do? Etc.

Error details

undefined
undefined

undefined
```

The error details did not contain a stack trace or message beyond `undefined`.

## What I was trying to do

I was setting up Zigbee2MQTT on Windows with an ESP32-C6 coordinator in order to pair and control a Philips Hue Zigbee lamp.

The ESP32-C6 initially had a USB transport build of `esp-coordinator`, but the board is exposed as `COM6` via a CH343 USB-UART bridge. I then built `esp-coordinator` from source with UART transport enabled and flashed it to the ESP32-C6. After that, Zigbee2MQTT started successfully and the frontend became reachable at `http://localhost:8080`.

After opening/using the frontend for the pairing flow, the frontend showed the bug page above.

## Environment

- OS: Windows
- Zigbee2MQTT version: `2.10.1`
- Node.js version: `v22.21.1`
- Package manager from project: `pnpm@10.18.3`
- MQTT broker: local Node.js `aedes` broker on `mqtt://localhost:1883`
- Adapter: `zboss`
- Serial port: `COM6`
- Serial RTS/CTS: `false`
- Coordinator hardware: ESP32-C6-WROOM-1-N8 development board
- Coordinator firmware: `esp-coordinator` built from Git, based on `V0.0.5.4-dirty`
- Coordinator reported by Zigbee2MQTT:

```json
{
  "meta": {
    "coordinator": 0,
    "protocol": "0.0.0.2",
    "revision": "0.0.5.4",
    "stack": "3.15.0.0"
  },
  "type": "zboss"
}
```

## Sanitized configuration

```yaml
version: 5
mqtt:
  base_topic: zigbee2mqtt
  server: mqtt://localhost:1883
serial:
  port: COM6
  adapter: zboss
  rtscts: false
frontend:
  enabled: true
  port: 8080
homeassistant:
  enabled: false
permit_join: true
advanced:
  network_key: REDACTED
  pan_id: REDACTED
  ext_pan_id: REDACTED
devices:
  '0x001788010b5f32e4':
    friendly_name: '0x001788010b5f32e4'
```

## Relevant backend log excerpt

Zigbee2MQTT started successfully:

```text
[2026-05-08 20:42:15] info:  z2m: zigbee-herdsman started (reset)
[2026-05-08 20:42:15] info:  z2m: Coordinator firmware version: '{"meta":{"coordinator":0,"protocol":"0.0.0.2","revision":"0.0.5.4","stack":"3.15.0.0"},"type":"zboss"}'
[2026-05-08 20:42:15] info:  z2m: Currently 0 devices are joined.
[2026-05-08 20:42:15] info:  z2m: Connecting to MQTT server at mqtt://localhost:1883
[2026-05-08 20:42:16] info:  z2m: Connected to MQTT server
[2026-05-08 20:42:16] info:  z2m: Started frontend on port 8080
[2026-05-08 20:42:16] info:  z2m: Zigbee2MQTT started!
```

Shortly after startup, there was incoming ZBOSS traffic from a Hue device:

```text
[2026-05-08 20:45:06] debug: zh:zboss:read: <<< DATA [dead190006c409032b00021502e4325f0b01881700f3fd01000000]
```

## Expected behavior

The frontend should either show the pairing/device state or, if there is a frontend exception, the generated bug report should contain actionable error details rather than three `undefined` entries.

## Actual behavior

The frontend showed the crash page, but the error details were:

```text
undefined
undefined

undefined
```

## Notes

I do not have the browser-generated saved crash file available from the frontend prompt. This report was reconstructed from the local Zigbee2MQTT configuration and logs.
