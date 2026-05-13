# Screen Ambilight Preview

Kleines Python-Tool, das die Bildschirmraender sampled und die Farben als
virtuelle LEDs in einer UI anzeigt. So kannst du Ambilight erst ohne Hardware
testen. WLED/DDP bleibt optional fuer spaeter.

## Ohne Hardware

Beim normalen Start wird nur eine UI geoeffnet. Es wird nichts an LEDs oder
Netzwerkgeraete gesendet.

## Installation

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Falls PowerShell das Aktivieren blockiert:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Konfiguration

Du kannst direkt starten. Solange keine `config.json` existiert, nutzt das Tool
automatisch `config.example.json`.

Wenn du eigene LED-Zahlen speichern willst, kopiere die Beispielkonfiguration:

```powershell
Copy-Item config.example.json config.json
```

Passe in `config.json` mindestens diese Werte an:

- `leds.top`, `leds.right`, `leds.bottom`, `leds.left`: Anzahl LEDs je Monitorseite
- `capture.monitor`: Bildschirmnummer, meistens `1`
- `capture.fps`: Aktualisierungen pro Sekunde
- `color.smoothing`: hoeher = ruhiger, niedriger = direkter

## UI starten

```powershell
py -3.11 screen_ambilight.py --config config.json
```

Alternativ explizit:

```powershell
py -3.11 screen_ambilight.py --mode ui --config config.json
```

Terminal-Vorschau ohne Fenster:

```powershell
py -3.11 screen_ambilight.py --mode terminal --config config.json
```

## Hue Streamlit App starten

Die Hue-Lampe kann auch ueber eine kleine Streamlit-Oberflaeche gesteuert
werden. Sie nutzt denselben MQTT-Helfer wie die Command-Line-Befehle.

```powershell
python -m streamlit run streamlit_app.py --server.port 8502
```

Danach im Browser oeffnen:

```text
http://localhost:8502
```

Wichtig: MQTT-Broker und Zigbee2MQTT muessen laufen. Die App kann beide ueber
die Sidebar starten. Sie liest die gekoppelten Zigbee-Geraete aus
`zigbee2mqtt/data/database.db`, zeigt sie im Dropdown an und bietet Ein/Aus,
Dimmen, Interview, Suchmodus und Farbauswahl fuer farbfaehige Hue-Lampen.

## Bildschirmfarben direkt an Hue-Lampen streamen

Fuer einen einfachen Hue-Sync-aehnlichen Modus gibt es jetzt auch einen
direkten HTTP-Pfad. Das Script liest Bildschirmzonen aus und sendet die
Farben fortlaufend an den ESP, damit die Lampen laufend aktualisiert werden.

Beispiel mit zwei Lampen fuer linke und rechte Bildschirmhaelfte:

```powershell
python screen_light_stream.py --host 192.168.178.44 --device left=23067:11 --device right=0x1234:11
```

Beispiel mit nur einer Lampe fuer den ganzen Bildschirm:

```powershell
python screen_light_stream.py --host 192.168.178.44 --device full=23067:11
```

Unterstuetzte Zonen sind:

- `full`
- `left`
- `right`
- `top`
- `bottom`
- `top_left`
- `top_right`
- `bottom_left`
- `bottom_right`
- `center`

Nutzliche Optionen:

- `--fps 4` fuer die Aktualisierungsrate
- `--smoothing 0.72` fuer ruhigere Uebergaenge
- `--off-threshold 0.035` um dunkle Szenen auszuschalten
- `--monitor 1` falls ein anderer Bildschirm genutzt werden soll

Wichtig: Der ESP muss ueber HTTP erreichbar sein. Wenn der Zugriff ploetzlich
nicht geht, pruefe zuerst, ob ein VPN lokalen `192.168.x.x`-Verkehr umleitet.

## ESP HTTP API

Die Coordinator-Firmware in `esp-coordinator-src` stellt auf dem ESP eine kleine
HTTP-API bereit. Standardmaessig laeuft sie auf Port `80`, waehrend der rohe
NCP/TCP-Transport fuer Zigbee2MQTT auf Port `17754` liegt.

Wichtige Endpunkte:

- `GET /health`: einfacher Health-Check
- `GET /status`: WLAN-, IP- und TCP-Transportstatus des ESP
- `GET /api/lights/probe?nwk=23067&endpoint=11`: prueft, ob eine Lampe lesbar ist
- `GET /api/lights/query?nwk=23067&endpoint=11&attribute=model`: liest einzelne Attribute wie `model`, `manufacturer`, `state`, `brightness`
- `POST /api/lights/command`: fuehrt ein einzelnes Lichtkommando aus
- `GET /api/system/status?devices=23067:11,4660:11&cycles=1`: Server-Sent-Events mit Status-Snapshots fuer mehrere Lampen

Beispiel fuer den ESP-Status:

```powershell
Invoke-RestMethod http://192.168.178.44/status
```

Beispiel fuer ein einzelnes Lampenkommando:

```powershell
Invoke-RestMethod -Method Post -Uri http://192.168.178.44/api/lights/command -ContentType 'text/plain; charset=utf-8' -Body '{"nwk":23067,"endpoint":11,"state":"ON","brightness":120,"color":"#ffb347","timeout_ms":5000}'
```

Wichtig: Die Nutzlast fuer `/api/lights/command` ist ein JSON-Objekt auf der
Root-Ebene. `nwk` wird also direkt auf oberster Ebene erwartet und nicht in
einem verschachtelten `device`-Objekt.

Der Python-Client in `esp_http_client.py` kapselt diese Aufrufe bereits:

- `command_light(...)` fuer ein Einzelkommando
- `stream_system_status(...)` fuer den SSE-Statusstream

### Einfache Commands

Status-Stream fuer eine Lampe:

```powershell
c:/Users/Nutzer/Ambilight/.venv/bin/python.exe -c "from esp_http_client import stream_system_status; import json; print(json.dumps(next(stream_system_status('192.168.178.44', 80, [(23067, 11)], cycles=1, timeout=20)), separators=(',',':')))"
```

Einzelnes Lampenkommando per HTTP:

```powershell
Invoke-RestMethod -Method Post -Uri 'http://192.168.178.44/api/lights/command' -ContentType 'text/plain; charset=utf-8' -Body '{"nwk":23067,"endpoint":11,"state":"ON","brightness":120,"color":"#ffb347","timeout_ms":5000}' | ConvertTo-Json -Compress
```

Lampe ausschalten:

```powershell
Invoke-RestMethod -Method Post -Uri 'http://192.168.178.44/api/lights/command' -ContentType 'text/plain; charset=utf-8' -Body '{"nwk":23067,"endpoint":11,"state":"OFF","timeout_ms":5000}' | ConvertTo-Json -Compress
```

### Palette-Testskript

Fuer schnelles Testen ohne Bildschirm-Capture gibt es ein kleines
Palette-Skript. Es haelt eine HTTP-Verbindung offen und sendet bei
Mausbewegungen laufend aktualisierte Einzelkommandos an den ESP.

Beispiel:

```powershell
c:/Users/Nutzer/Ambilight/.venv/bin/python.exe light_palette_stream_test.py --host 192.168.178.44 --nwk 23067 --endpoint 11
```

Beim Bewegen der Maus ueber die Farbpalette wird die Lampenfarbe direkt
angepasst. Mit linker Maustaste bleibt die Lampe eingeschaltet, mit rechter
Maustaste wird sie ausgeschaltet.

## Spaeter mit WLED

Dafuer brauchst du:

- LED-Strip am WLED-Controller
- PC und WLED im selben Netzwerk
- WLED mit aktivem UDP-Empfang/DDP

Dann in `config.json` auch `wled.host` setzen und starten:

```powershell
py -3.11 screen_ambilight.py --mode wled --config config.json
```

## Philips Hue Lampe mit ESP ueber ZigBee

Kurzfassung: Eine Philips-Hue-Lampe kann nicht direkt von einem normalen ESP32
oder von WLED per WLAN/DDP gesteuert werden, weil Hue-Lampen ZigBee sprechen.
Du brauchst dafuer eine ZigBee-Zentrale oder einen ESP mit ZigBee-Funk.

Moegliche Wege:

- **Hue Bridge nutzen:** Einfachster Weg. Der PC sendet Farben ueber LAN an die
  Hue Bridge, die Bridge spricht ZigBee mit der Lampe. Das passt am besten zu
  diesem Python-Tool.
- **ZigBee-Coordinator nutzen:** Zum Beispiel Sonoff/ZBDongle, ConBee oder ein
  ESP32-C6/H2 als Coordinator mit passender Firmware. Dann steuert Software wie
  Zigbee2MQTT oder Home Assistant die Hue-Lampe.
- **ESP direkt als ZigBee-Geraet:** Nur mit ESP32-C6 oder ESP32-H2 sinnvoll.
  Ein klassischer ESP8266/ESP32 ohne ZigBee-Funk kann das nicht. Dafuer brauchst
  du eigene Firmware auf Basis des ESP ZigBee SDK oder ein passendes
  Coordinator-Projekt.

Empfehlung fuer dieses Projekt:

```text
PC screen_ambilight.py -> Hue Bridge API oder Zigbee2MQTT -> ZigBee -> Hue-Lampe
```

Fuer echtes Ambilight sind Hue-Lampen traeger als adressierbare LED-Strips.
Sie eignen sich eher fuer grobe Raumfarben, nicht fuer viele einzelne
Bildschirmsegmente. Wenn du schnelle Kantenfarben willst, ist WLED mit einem
LED-Strip weiterhin die bessere Hardware.

### ESP32-C6 als Zigbee2MQTT-Coordinator

Der angeschlossene ESP32-C6 wurde auf `COM6` erkannt. Wichtig: Die zuerst
getestete vorgebaute `usb`-Firmware sprach nicht ueber den CH343-UART-Port
`COM6`. Funktioniert hat danach ein selbst gebauter UART-Build von
`esp-coordinator` fuer `COM6`.

Der funktionierende Pfad ist:

```text
Zigbee2MQTT -> COM6 / CH343 UART -> ESP32-C6 UART-Firmware -> ZigBee -> Hue-Lampe
```

Die Zigbee2MQTT-Konfiguration nutzt:

```yaml
serial:
  port: COM6
  adapter: zboss
  rtscts: false
```

Ports pruefen:

```powershell
py -3.13 -m serial.tools.list_ports -v
```

Der ESP32-C6 wurde so erkannt:

```powershell
py -3.13 -m esptool --chip esp32c6 --port COM6 chip-id
```

### ESP32-C6 ueber WLAN statt USB/COM ansprechen

Der Coordinator kann auch so gebaut werden, dass Zigbee2MQTT nicht mehr ueber
`COM6`, sondern per TCP im WLAN mit dem ESP spricht:

```text
Zigbee2MQTT -> tcp://ESP-IP:17754 -> ESP32-C6 WLAN/TCP-Firmware -> ZigBee -> Hue-Lampe
```

Wichtig zur Architektur: Die Firmware in `esp-coordinator-src` ist in diesem
Projekt ein Zigbee-NCP/Coordinator fuer einen Host. Sie stellt den Zigbee-Stack
ueber UART, USB oder WLAN/TCP bereit, enthaelt aber keine eigene
Automationslogik, keinen MQTT-Client und keine lokale Lampensteuerung ohne
Host. Wenn am Ende nur noch der ESP am Strom haengen soll und er die Lampen
autonom steuern soll, reicht diese Firmware nicht aus. Dafuer braucht es eine
separate Standalone-Anwendung auf dem ESP oder weiterhin einen Host wie
Zigbee2MQTT/Home Assistant.

Praktische Auswahl fuer dieses Repo:

- Wenn der ESP nur vom USB des Laptops abgesteckt werden soll, aber der Laptop
   die Lampen weiter per WLAN steuert, dann bleibt `esp-coordinator-src` die
   richtige Firmware.
- `esp-standalone-controller-src` ist nur fuer den Fall gedacht, dass der ESP
   spaeter ohne Zigbee2MQTT und ohne Laptop lokal selbst steuern soll.

Dafuer wurde `esp-coordinator-src` um den Transportmodus `WiFi TCP` erweitert.
Die WLAN-Daten koennen lokal in `.env` gespeichert werden. Diese Datei ist in
`.gitignore` eingetragen und sollte nicht veroeffentlicht werden.

```powershell
Copy-Item .env.example .env
notepad .env
```

Beispiel:

```text
ESP_WIFI_SSID=Dein WLAN Name
ESP_WIFI_PASSWORD=Dein WLAN Passwort
ESP_TCP_PORT=17754
```

Die SSID ist der WLAN-Name, also der Name, den du am Laptop oder Handy in der
WLAN-Liste siehst. Das Skript uebernimmt die Werte aus `.env` in die aktive
ESP-IDF-Konfiguration:

```powershell
powershell.exe -ExecutionPolicy Bypass -File .\scripts\configure_esp_wifi_from_env.ps1
```

Hinweis: Beim Bauen werden SSID und Passwort in `esp-coordinator-src/sdkconfig`
und danach in die Firmware geschrieben. Das ist noetig, damit der ESP sich ohne
USB-Verbindung selbst ins WLAN einloggen kann.

Die wichtigen Firmware-Werte sind danach:

```text
CONFIG_NCP_BUS_MODE_TCP=y
CONFIG_NCP_TCP_WIFI_SSID="DEIN_WLAN_NAME"
CONFIG_NCP_TCP_WIFI_PASSWORD="DEIN_WLAN_PASSWORT"
CONFIG_NCP_TCP_PORT=17754
```

Optional hat die Firmware jetzt auch eine kleine HTTP-Statusschnittstelle auf
dem ESP. Sie ist fuer direkte Health-/Statusabfragen gedacht, nicht fuer die
eigentliche Zigbee-Lampensteuerung. Standardmaessig laeuft sie auf Port `80`.

Beispiele:

```text
http://192.168.178.44/health
http://192.168.178.44/status
```

`/health` liefert nur einen einfachen OK-Status. `/status` liefert unter
anderem, ob WLAN verbunden ist und ob aktuell ein TCP-Client an der
NCP-Schnittstelle haengt.

Danach bauen und flashen:

```powershell
cd esp-coordinator-src
powershell.exe -ExecutionPolicy Bypass -Command ". 'C:\Users\Nutzer\Ambilight\esp-idf-v5.5\export.ps1'; idf.py build"
powershell.exe -ExecutionPolicy Bypass -Command ". 'C:\Users\Nutzer\Ambilight\esp-idf-v5.5\export.ps1'; idf.py -p COM6 flash"
cd ..
```

Nach dem Flashen muss die IP-Adresse des ESP ermittelt werden, z. B. ueber den
Router oder den seriellen Monitor:

```powershell
cd esp-coordinator-src
powershell.exe -ExecutionPolicy Bypass -Command ". 'C:\Users\Nutzer\Ambilight\esp-idf-v5.5\export.ps1'; idf.py -p COM6 monitor"
```

In unserem Aufbau hat der ESP nach dem Flashen die IP `192.168.178.44`
bekommen. Zigbee2MQTT wurde deshalb so umgestellt:

```yaml
serial:
  port: tcp://192.168.178.44:17754
  adapter: zboss
  rtscts: false
```

Dann Zigbee2MQTT neu starten:

```powershell
.\start_zigbee2mqtt.cmd
```

### Hue-Lampe koppeln und schalten

Um die Hue-Lampe ueber den ESP32-C6 zu steuern, brauchst du diese Kette:

```text
Zigbee2MQTT -> ESP32-C6 Coordinator -> ZigBee -> Philips Hue Lampe
```

1. **MQTT-Broker starten.** Zigbee2MQTT braucht einen MQTT-Broker, z. B.
   Mosquitto. Der Broker laeuft normalerweise auf `mqtt://localhost:1883`.
2. **Zigbee2MQTT installieren und konfigurieren.** In der
   `data/configuration.yaml` von Zigbee2MQTT:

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
     network_key: GENERATE
     pan_id: GENERATE
     ext_pan_id: GENERATE
   ```

3. **Zigbee2MQTT starten.** Danach im Browser oeffnen:

   ```text
   http://localhost:8080
   ```

4. **Hue-Lampe in den Kopplungsmodus bringen.** Wenn sie noch mit einer Hue
   Bridge gekoppelt ist, dort zuerst entfernen. Alternativ die Lampe per Hue
   Dimmer Switch oder Reset-Prozedur des Herstellers zuruecksetzen.
5. **Lampe in Zigbee2MQTT suchen lassen.** `permit_join` muss aktiv sein. Wenn
   die Lampe gefunden wurde, erscheint sie im Zigbee2MQTT-Frontend.
   Per Command Line kann der Suchmodus fuer 254 Sekunden so aktiviert werden:

   ```powershell
   node scripts\mqtt_publish.js permit-join 254
   ```

6. **Lampe schalten.** Im Frontend kannst du direkt Ein/Aus, Helligkeit und
   Farbe testen. Per MQTT sieht ein Farbkommando ungefaehr so aus:

   ```json
   {
     "state": "ON",
     "brightness": 180,
     "color": {
       "hex": "#ff8800"
     }
   }
   ```

   Das wird an dieses Topic gesendet:

   ```text
   zigbee2mqtt/NAME_DER_LAMPE/set
   ```

Wenn die Lampe fuer Ambilight genutzt werden soll, wird spaeter
`screen_ambilight.py` nicht direkt ZigBee sprechen, sondern MQTT-Kommandos an
Zigbee2MQTT senden.

### Reproduzierbare Befehle fuer diesen Aufbau

Diese Befehle waren entscheidend, um den ESP32-C6 als Zigbee2MQTT-Coordinator
ueber `COM6` zu verbinden.

1. Flash-Tools installieren und Port pruefen:

   ```powershell
   python -m pip install esptool pyserial
   py -3.13 -m serial.tools.list_ports -v
   py -3.13 -m esptool --chip esp32c6 --port COM6 chip-id
   ```

2. Zigbee2MQTT herunterladen und installieren:

   ```powershell
   git clone --depth 1 https://github.com/Koenkk/zigbee2mqtt.git zigbee2mqtt
   cd zigbee2mqtt
   corepack.cmd enable
   pnpm.cmd install --frozen-lockfile
   cd ..
   ```

3. Lokalen MQTT-Broker vorbereiten:

   ```powershell
   New-Item -ItemType Directory -Force -Path mqtt-broker
   cd mqtt-broker
   npm.cmd init -y
   npm.cmd install aedes
   cd ..
   ```

   Der Broker-Code liegt in `mqtt-broker/server.js`.

4. `esp-coordinator` und ESP-IDF herunterladen:

   ```powershell
   git clone --depth 1 https://github.com/diepeterpan/esp-coordinator.git esp-coordinator-src
   git clone -b v5.5 --recursive https://github.com/espressif/esp-idf.git esp-idf-v5.5
   cd esp-idf-v5.5
   git submodule update --init --recursive
   powershell.exe -ExecutionPolicy Bypass -File .\install.ps1 esp32c6
   cd ..
   ```

5. `esp-coordinator` auf UART fuer `COM6` umstellen.

   In `esp-coordinator-src/sdkconfig.defaults` wurden diese Werte gesetzt:

   ```text
   CONFIG_NCP_BUS_MODE_UART=y
   CONFIG_NCP_BUS_UART_NUM=0
   CONFIG_NCP_BUS_UART_RX_PIN=17
   CONFIG_NCP_BUS_UART_TX_PIN=16
   CONFIG_NCP_BUS_UART_RTS_PIN=-1
   CONFIG_NCP_BUS_UART_CTS_PIN=-1
   CONFIG_NCP_BUS_UART_FLOW_CONTROL=0
   ```

6. UART-Firmware bauen und auf den ESP32-C6 flashen:

   ```powershell
   cd esp-coordinator-src
   powershell.exe -ExecutionPolicy Bypass -Command ". 'C:\Users\Nutzer\Ambilight\esp-idf-v5.5\export.ps1'; idf.py set-target esp32c6; idf.py build"
   powershell.exe -ExecutionPolicy Bypass -Command ". 'C:\Users\Nutzer\Ambilight\esp-idf-v5.5\export.ps1'; idf.py -p COM6 flash"
   cd ..
   ```

7. Dienste starten:

   ```powershell
   .\start_mqtt_broker.cmd
   .\start_zigbee2mqtt.cmd
   ```

   Wenn `start_mqtt_broker.cmd` `EADDRINUSE` meldet, laeuft der Broker schon.

8. Zigbee2MQTT UI oeffnen:

   ```text
   http://localhost:8080
   ```

9. Hue-Lampe interviewen, falls sie als `Unknown` auftaucht:

   ```powershell
   node scripts\z2m_request.js interview 0x001788010b5f32e4
   ```

   Erfolgreicher Stand nach dem Interview:

   ```text
   modelId: LCA004
   manufacturerName: Signify Netherlands B.V.
   interviewState: SUCCESSFUL
   ```

10. Lampe dimmen:

   ```powershell
   node scripts\mqtt_publish.js zigbee2mqtt/0x001788010b5f32e4/set "{\"state\":\"ON\",\"brightness\":80}"
   ```

11. Lampe per Helfer dimmen, schalten oder farbig setzen:

   ```powershell
   node scripts\mqtt_publish.js set-state 0x001788010b5f32e4 ON
   node scripts\mqtt_publish.js set-light 0x001788010b5f32e4 80 ON
   node scripts\mqtt_publish.js set-color 0x001788010b5f32e4 "#ff0000" 120
   node scripts\mqtt_publish.js get-state 0x001788010b5f32e4
   ```

### Wichtiger Fehler beim Wiederfinden der Lampen

Am 09.05.2026 wurde ein Fehler gemacht: Es wurde zu lange nur mit
`permit_join` gearbeitet, obwohl die Hue-Lampen bereits in
`zigbee2mqtt/data/configuration.yaml` bekannt waren. In diesem Zustand reicht
Suchen/Koppeln allein nicht aus, weil Zigbee2MQTT die bekannten IEEE-Adressen
wieder interviewen bzw. neu ansprechen muss.

Korrektes Vorgehen, wenn Lampen in `configuration.yaml` stehen, aber in der UI
als unbekannt, entfernt oder nicht nutzbar erscheinen:

1. Bekannte IEEE-Adressen pruefen:

   ```powershell
   Get-Content zigbee2mqtt\data\configuration.yaml
   ```

2. Jede Lampe einzeln interviewen, nicht parallel:

   ```powershell
   node scripts\mqtt_publish.js interview-device 0x001788010d3ec7bd
   node scripts\mqtt_publish.js interview-device 0x001788010d3f4e16
   node scripts\mqtt_publish.js interview-device 0x001788010b6340be
   ```

   Zwischen den Interviews ein paar Sekunden warten. Mehrere Interviews direkt
   hintereinander koennen die ZBOSS/TCP-Verbindung ueber den ESP32-C6
   instabil machen.

3. Danach in `zigbee2mqtt/data/database.db`, `zigbee2mqtt/data/state.json` und
   `logs/zigbee2mqtt.log` pruefen, ob `device_announce`,
   `Successfully interviewed` oder ein MQTT-State der Lampe auftaucht.

4. Nur Zigbee2MQTT darf mit `tcp://192.168.178.44:17754` verbunden sein. Browser,
   Tests oder Streamlit duerfen diesen TCP-Port nicht direkt oeffnen, weil der
   ESP32-C6 Coordinator nur eine stabile Zigbee2MQTT-Verbindung bedienen soll.

5. Wenn `Connection not initialized` oder `connect EACCES` erscheint:

   ```powershell
   py -3.13 -m esptool --chip esp32c6 -p COM6 chip_id
   .\start_zigbee2mqtt.cmd
   ```

   `chip_id` setzt den ESP32-C6 praktisch neu auf und danach sollte
   Zigbee2MQTT wieder die TCP-Verbindung zum Coordinator aufbauen koennen.

### Reproduzierbare Befehle fuer WLAN/TCP

1. WLAN/TCP-Firmware bauen:

   ```powershell
   powershell.exe -ExecutionPolicy Bypass -File .\scripts\configure_esp_wifi_from_env.ps1
   cd esp-coordinator-src
   powershell.exe -ExecutionPolicy Bypass -Command ". 'C:\Users\Nutzer\Ambilight\esp-idf-v5.5\export.ps1'; idf.py build"
   ```

2. ESP ueber `COM6` flashen:

   ```powershell
   powershell.exe -ExecutionPolicy Bypass -Command ". 'C:\Users\Nutzer\Ambilight\esp-idf-v5.5\export.ps1'; idf.py -p COM6 flash"
   ```

3. In Zigbee2MQTT von COM auf TCP wechseln:

   ```yaml
   serial:
     port: tcp://192.168.178.44:17754
     adapter: zboss
     rtscts: false
   ```

   Falls der Router dem ESP spaeter eine andere IP gibt, muss nur die IP im
   `port`-Wert angepasst werden. Der Port kommt aus `ESP_TCP_PORT` in `.env`.

4. Zigbee2MQTT starten:

   ```powershell
   cd ..
   .\start_zigbee2mqtt.cmd
   ```

## Hinweise

- Amazon Prime, Netflix und andere Streamingdienste koennen geschuetzte Videos
  per DRM/HDCP aus der Bildschirmaufnahme entfernen. Dann sieht die UI nur
  Schwarz oder Browser-Randfarben. Das ist eine Schutzfunktion der Plattform,
  kein Fehler in der LED-Berechnung.
- WLED DDP nutzt UDP-Port `4048`.
- Wenn die UI-Farben zu hektisch wirken, erhoehe `smoothing`.
- Wenn der PC zu stark belastet wird, senke `fps`, `sample_depth` oder `resize_scale`.
- Schwarze Balken bei Filmen koennen mit `minimum_brightness` etwas abgefedert werden.
