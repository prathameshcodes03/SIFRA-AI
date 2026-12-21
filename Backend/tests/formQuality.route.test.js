const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");

const app = require("../src/app.js");

/**
 * form_quality_v1 retirement.
 *
 * The original predictor and model artifact were unrecoverable, and no active
 * frontend workflow called the endpoint. The dependency was retired instead of
 * leaving a permanent 503 or fabricating a replacement model.
 */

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

const post = (payload) =>
  new Promise((resolve, reject) => {
    const body = JSON.stringify(payload);
    const req = http.request(
      {
        port: basePort,
        path: "/api/workout/predict_form_quality",
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Content-Length": Buffer.byteLength(body),
        },
      },
      (res) => {
        let data = "";
        res.on("data", (chunk) => (data += chunk));
        res.on("end", () => resolve({ status: res.statusCode, body: data }));
      },
    );
    req.on("error", reject);
    req.end(body);
  });

test("the retired form-quality endpoint is no longer routed", async () => {
  const res = await post({ exercise: "squat", features: { knee_angle: 90 } });
  assert.equal(res.status, 404);
});

test("no frontend source depends on form-quality prediction", () => {
  const root = path.resolve(__dirname, "../../Frontend/src");
  const hits = [];
  const walk = (dir) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) walk(full);
      else if (/\.(js|jsx)$/.test(entry.name)) {
        const text = fs.readFileSync(full, "utf8");
        if (/predict_form_quality|form_quality|formQuality/.test(text)) {
          hits.push(path.relative(root, full));
        }
      }
    }
  };
  walk(root);
  assert.deepEqual(hits, []);
});
