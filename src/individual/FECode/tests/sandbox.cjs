const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const origin = process.env.ISFEED_TEST_ORIGIN;
const nonce = process.env.ISFEED_TEST_NONCE;
const out = process.env.ISFEED_TEST_RESULTS;
if (!origin || !nonce || !out)
  throw Error("Запускайте через npm run test:e2e из web");
const url = new URL(origin);
assert.equal(url.hostname, "127.0.0.1");
assert.notEqual(url.port, "4180");
assert.equal(url.origin, origin);
assert.equal(fs.realpathSync(path.dirname(out)), fs.realpathSync(".run"));
assert.ok(path.basename(out).startsWith("e2e-"));
const artifact = (name) => path.join(out, name);
async function verify() {
  const response = await fetch(origin + "/__test_instance", {
    redirect: "error",
  });
  assert.equal(response.status, 200);
  assert.equal(await response.json(), nonce);
}
// Direct test probes use the same session endpoint as the interactive clients.
async function session(request, role = "cx_analyst", direction) {
  const grant = await request.post(origin + "/api/v1/demo/session", {
    data: { role, direction },
  });
  assert.equal(grant.status(), 200);
  const headers = {
    Authorization: "Bearer " + (await grant.json()).access_token,
  };
  return {
    get: (url) => request.get(url, { headers }),
    put: (url, options) => request.put(url, { ...options, headers }),
    patch: (url, options) => request.patch(url, { ...options, headers }),
  };
}
module.exports = { origin, artifact, verify, session };
