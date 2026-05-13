const mqtt = require("../zigbee2mqtt/node_modules/mqtt");

let topic = process.argv[2];
let payload = process.argv.slice(3).join(" ");

if (topic === "remove-device") {
  const id = process.argv[3];
  if (!id) {
    console.error("Usage: node scripts/mqtt_publish.js remove-device <ieee-address>");
    process.exit(1);
  }
  topic = "zigbee2mqtt/bridge/request/device/remove";
  payload = JSON.stringify({ id, force: true });
}

if (topic === "interview-device") {
  const id = process.argv[3];
  if (!id) {
    console.error("Usage: node scripts/mqtt_publish.js interview-device <ieee-address>");
    process.exit(1);
  }
  topic = "zigbee2mqtt/bridge/request/device/interview";
  payload = JSON.stringify({ id });
}

if (topic === "set-light") {
  const id = process.argv[3];
  const brightness = Number(process.argv[4]);
  const state = process.argv[5] || "ON";
  if (!id || !Number.isFinite(brightness)) {
    console.error("Usage: node scripts/mqtt_publish.js set-light <ieee-address> <brightness> [state]");
    process.exit(1);
  }
  topic = `zigbee2mqtt/${id}/set`;
  payload = JSON.stringify({ state, brightness });
}

if (topic === "set-color") {
  const id = process.argv[3];
  const color = process.argv[4];
  const brightness = process.argv[5] ? Number(process.argv[5]) : undefined;
  if (!id || !/^#[0-9a-fA-F]{6}$/.test(color || "")) {
    console.error("Usage: node scripts/mqtt_publish.js set-color <ieee-address> <#rrggbb> [brightness]");
    process.exit(1);
  }
  topic = `zigbee2mqtt/${id}/set`;
  payload = JSON.stringify({
    state: "ON",
    color: { hex: color },
    ...(Number.isFinite(brightness) ? { brightness } : {}),
  });
}

if (topic === "set-state") {
  const id = process.argv[3];
  const state = process.argv[4];
  if (!id || !state) {
    console.error("Usage: node scripts/mqtt_publish.js set-state <ieee-address> <ON|OFF>");
    process.exit(1);
  }
  topic = `zigbee2mqtt/${id}/set`;
  payload = JSON.stringify({ state });
}

if (topic === "get-state") {
  const id = process.argv[3];
  if (!id) {
    console.error("Usage: node scripts/mqtt_publish.js get-state <ieee-address>");
    process.exit(1);
  }
  topic = `zigbee2mqtt/${id}/get`;
  payload = JSON.stringify({ state: "" });
}

if (topic === "permit-join") {
  const time = process.argv[3] || "254";
  topic = "zigbee2mqtt/bridge/request/permit_join";
  payload = JSON.stringify({ time: Number.parseInt(time, 10) });
}

if (!topic || !payload) {
  console.error("Usage: node scripts/mqtt_publish.js <topic> <json-payload>");
  process.exit(1);
}

const client = mqtt.connect("mqtt://localhost:1883");

client.on("connect", () => {
  client.publish(topic, payload, { qos: 0, retain: false }, (error) => {
    if (error) {
      console.error(error);
      process.exitCode = 1;
    } else {
      console.log(`Published to ${topic}: ${payload}`);
    }
    client.end();
  });
});

client.on("error", (error) => {
  console.error(error);
  process.exit(1);
});
