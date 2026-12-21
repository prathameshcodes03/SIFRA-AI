const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");

const app = require("../src/app.js");

let server;
let basePort;

test.before(async () => {
  server = app.listen(0);
  await new Promise((resolve) => server.once("listening", resolve));
  basePort = server.address().port;
});

test.after(() => {
  server.close();
});

const request = (method, path) =>
  new Promise((resolve, reject) => {
    const req = http.request(
      { port: basePort, path, method },
      (res) => {
        let data = "";
        res.on("data", (chunk) => (data += chunk));
        res.on("end", () => {
          let parsed = null;
          try {
            parsed = JSON.parse(data);
          } catch {
            parsed = null;
          }
          resolve({ status: res.statusCode, body: parsed, raw: data });
        });
      },
    );
    req.on("error", reject);
    req.end();
  });

test("voice token endpoint requires authentication", async () => {
  const res = await request("POST", "/api/voice/token");
  assert.equal(res.status, 401);
  assert.equal(res.body.success, false);
  assert.equal(res.raw.includes("api_secret"), false);
  assert.equal(res.raw.includes("LIVEKIT_API_SECRET"), false);
});

test("single workout endpoint requires authentication", async () => {
  const res = await request("GET", "/api/workouts/some-id");
  assert.equal(res.status, 401);
});
