const net = require("net");

const port = Number(process.env.MQTT_PORT || 1883);

(async () => {
  const { Aedes } = await import("aedes");
  const aedes = await Aedes.createBroker();
  const server = net.createServer(aedes.handle);

  server.listen(port, () => {
    console.log(`MQTT broker listening on mqtt://localhost:${port}`);
  });

  aedes.on("client", (client) => {
    console.log(`MQTT client connected: ${client?.id || "unknown"}`);
  });

  aedes.on("clientDisconnect", (client) => {
    console.log(`MQTT client disconnected: ${client?.id || "unknown"}`);
  });
})();
