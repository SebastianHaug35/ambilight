const mqtt = require("../zigbee2mqtt/node_modules/mqtt");

const command = process.argv[2];
const id = process.argv[3];

const commands = {
  interview: {
    request: "zigbee2mqtt/bridge/request/device/interview",
    response: "zigbee2mqtt/bridge/response/device/interview",
    payload: (deviceId) => ({ id: deviceId }),
  },
  permitJoin: {
    request: "zigbee2mqtt/bridge/request/permit_join",
    response: "zigbee2mqtt/bridge/response/permit_join",
    payload: () => ({ value: true, time: 254 }),
  },
};

if (!commands[command] || (command === "interview" && !id)) {
  console.error("Usage: node scripts/z2m_request.js interview <ieee-address>");
  console.error("   or: node scripts/z2m_request.js permitJoin");
  process.exit(1);
}

const spec = commands[command];
const payload = JSON.stringify(spec.payload(id));
const client = mqtt.connect("mqtt://localhost:1883");

const timeout = setTimeout(() => {
  console.error(`No response on ${spec.response} after 15s`);
  client.end();
  process.exit(2);
}, 15000);

client.on("connect", () => {
  client.subscribe(spec.response, (error) => {
    if (error) {
      console.error(error);
      process.exit(1);
    }

    client.publish(spec.request, payload, { qos: 0, retain: false }, (publishError) => {
      if (publishError) {
        console.error(publishError);
        process.exit(1);
      }
      console.log(`Published ${spec.request}: ${payload}`);
    });
  });
});

client.on("message", (topic, message) => {
  clearTimeout(timeout);
  console.log(`${topic}: ${message.toString()}`);
  client.end();
});

client.on("error", (error) => {
  clearTimeout(timeout);
  console.error(error);
  process.exit(1);
});
