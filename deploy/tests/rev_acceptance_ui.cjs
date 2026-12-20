const { origin, verify, session } = require("./sandbox.cjs");
const {
  chromium,
} = require("../../src/individual/FECode/web/node_modules/playwright");
const assert = require("node:assert/strict");

(async () => {
  await verify();
  const browser = await chromium.launch({
    executablePath: process.env.CHROME_BIN,
  });
  try {
    const p = await browser.newPage({ reducedMotion: "reduce" });
    p.setDefaultTimeout(10000);
    await p.goto(origin + "/panel/");
    await p.locator(".bankSignIn").click();
    await p.evaluate(() => (location.hash = "upload"));
    const api = origin + "/api/v1/";
    const row = {
      text: "Приложение зависло.",
      published_at: "2026-12-01T10:00:00Z",
      rating: 2,
    };
    async function upload(reviews = [row]) {
      await p.locator("input[type=file]").setInputFiles({
        name: "test.json",
        mimeType: "application/json",
        buffer: Buffer.from(JSON.stringify({ reviews })),
      });
      const response = p.waitForResponse(api + "feedback/batches");
      await p.getByText("Отправить на разметку", { exact: true }).click();
      return response;
    }
    async function checkStatus(label, progress) {
      await p.getByRole("status").filter({ hasText: label }).waitFor();
      await p.getByText("Обработано " + progress + "%").waitFor();
    }
    const saved = await upload();
    assert.equal(saved.status(), 202);
    const batch = (await saved.json()).batch_id;
    const original = saved.request().postDataJSON().reviews[0];
    assert.ok(original.external_id);
    assert.deepEqual(original, {
      ...row,
      source: "file_import",
      external_id: original.external_id,
    });
    await checkStatus("В очереди", 0);
    assert.equal(
      await p.evaluate(() => sessionStorage.getItem("isfeed.batch")),
      batch,
    );
    const analyst = await session(p.request);
    const rows = await (await analyst.get(api + "panel/snapshot")).json();
    assert.equal(rows.length, 1);
    // The test runner simulates a worker on the private API, never through the gateway.
    const failure = await p.request.put(
      api + "jobs/" + rows[0].id + "/failure",
      { data: { error: "synthetic failure" } },
    );
    assert.equal(failure.status(), 200);
    await p.reload();
    await p.getByText("Пакет " + batch).waitFor();
    await checkStatus("Ошибка обработки", 100);
    assert.equal(await p.getByText(/Обработка завершена/).count(), 0);
    // A partial failure must keep polling until all remaining rows finish.
    await p.route(
      api + "review-batches/" + batch,
      (route) =>
        route.fulfill({
          json: { batch_id: batch, state: "failed", progress: 80 },
        }),
      { times: 1 },
    );
    await p.getByRole("button", { name: "Обновить статус" }).click();
    await checkStatus("Ошибка обработки", 80);
    await checkStatus("Ошибка обработки", 100);
    const repeated = await upload();
    assert.deepEqual(repeated.request().postDataJSON(), { reviews: [original] });
    assert.equal((await repeated.json()).batch_id, batch);
    await checkStatus("Ошибка обработки", 100);
    const conflict = await upload([{ ...original, rating: 1 }, original]);
    // The local parser rejects duplicate IDs, retaining the first line for server validation.
    assert.equal(conflict.status(), 422);
    await p.getByText(/Запись 1.*external_id/).waitFor();
    await p.getByText("Пропустить строку 1", { exact: true }).click();
    await p.getByText("Нет записей для отправки.").waitFor();
    assert.equal((await (await upload()).json()).batch_id, batch);
    await checkStatus("Ошибка обработки", 100);
    await p.locator("summary.account").click();
    await p.locator("button.signOut").click();
    await p.locator(".bankSignIn").waitFor();
    assert.equal(
      await p.evaluate(() => sessionStorage.getItem("isfeed.batch")),
      null,
    );
    console.log(
      "OK · 202 → queued → reload → failed 100%, повтор без дублей и выход",
    );
  } finally {
    await browser.close();
  }
})();
