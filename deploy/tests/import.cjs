const { origin, artifact, verify, session } = require("./sandbox.cjs");
const { chromium } = require("../../src/individual/FECode/web/node_modules/playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
(async () => {
  await verify();
  const b = await chromium.launch({
    executablePath: process.env.CHROME_BIN ||
      "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  });
  const p = await b.newPage({
    viewport: { width: 1440, height: 1000 },
    reducedMotion: "reduce",
  });
  p.setDefaultTimeout(7500);
  let tasks = [];
  const errors = [];
  p.on("response", (r) => {
    if (r.url() === origin + "/api/v1/feedback/batches") {
      tasks.push(
        r.json().then((body) => {
          assert.equal(r.status(), 202);
          const { reviews } = r.request().postDataJSON();
          assert.equal(body.accepted, reviews.length);
          assert.equal(body.rejected, 0);
          return { reviews, id: body.batch_id };
        }),
      );
    }
  });
  p.on("pageerror", (e) => errors.push(e.message));
  try {
    await p.goto(origin + "/panel/");
    await p.locator(".bankSignIn").click();
    await p.evaluate(() => (location.hash = "upload"));
    const analystApi = await session(p.request);
    const get = async (path) =>
      (await analystApi.get(origin + "/api/v1/" + path)).json();
    async function upload(example, count) {
      tasks = [];
      if (example) await p.getByText("Выбрать пример", { exact: true }).click();
      else
        await p
          .locator("input[type=file]")
          .setInputFiles("Пример_для_показа.json");
      await p.getByText("Отправить на разметку", { exact: true }).click();
      await p
        .getByText(new RegExp("Готово " + count + " из " + count + "$"))
        .waitFor({ timeout: 110000 });
      assert.equal(tasks.length, 1);
      const { reviews, id } = await tasks[0];
      assert.deepEqual(await get("review-batches/" + id),
        { batch_id: id, state: "done", progress: 100 });
      const ids = reviews.map(({ source, external_id }) => {
        const bytes = require("node:crypto").createHash("sha256")
          .update(JSON.stringify(["ISFeedBank", source, external_id])).digest();
        bytes[6] = 128 | (bytes[6] & 15);
        bytes[8] = 128 | (bytes[8] & 63);
        return bytes.subarray(0, 16).toString("hex")
          .replace(/(.{8})(.{4})(.{4})(.{4})(.{12})/, "$1-$2-$3-$4-$5");
      });
      assert.equal(new Set(ids).size, count);
      return ids;
    }
    const presentation = await upload(false, 2);
    const ids = await upload(true, 16);
    assert.deepEqual(await upload(true, 16), ids);
    assert.equal(new Set([...presentation, ...ids]).size, 18);
    await p.screenshot({ path: artifact("upload.png"), fullPage: true });
    let cases = [];
    for (let i = 0; i < 30; i++) {
      cases = await get("cases");
      if (cases.length === 8 && cases.every((row) => row.owner_id)) break;
      await p.waitForTimeout(500);
    }
    assert.equal(cases.length, 8);
    const rows = await get("panel/snapshot");
    assert.equal(rows.length, 18);
    const byId = new Map(rows.map((r) => [r.id, r]));
    const result = ids.map((id) => byId.get(id));
    assert.equal(result[0].text, byId.get(presentation[1]).text);
    const presentationCases = cases.filter((x) =>
      presentation.includes(x.review_id),
    );
    assert.equal(presentationCases.length, 2);
    assert.ok(presentationCases.every((t) => t.status === "new" && t.owner_id));
    const pairs = result.flatMap((r) => r.pairs);
    const tickets = cases.filter((c) =>
      result.some((r) => r.id === c.review_id),
    );
    const stats = {
      reviews: result.length,
      pairs: pairs.length,
      negative: pairs.filter((x) => x.sentiment === "negative").length,
      tickets: tickets.length,
      directions: [...new Set(tickets.map((c) => c.direction))].sort(),
      errors,
    };
    console.log(stats);
    assert.equal(stats.tickets, 6);
    assert.equal(stats.pairs, 21);
    assert.equal(stats.negative, 16);
    assert.ok(tickets.every((c) => c.owner_id && c.due_at));
    assert.deepEqual(result[5].pairs, [
      { topic_id: "101", sentiment: "positive" },
      { topic_id: "104", sentiment: "negative" },
    ]);
    assert.equal(tickets.filter((c) => c.review_id === result[5].id).length, 0);
    assert.equal(tickets.filter((c) => c.review_id === result[0].id).length, 2);
    assert.equal(result[2].pairs[0].sentiment, "negative");
    const fragments = (await get("panel/evidence/" + result[2].id)).fragments;
    assert.deepEqual(fragments.map((f) => f.sentiment).sort(), [
      "negative",
      "positive",
    ]);
    assert.deepEqual(errors, []);
    fs.writeFileSync(
      artifact("import.json"),
      JSON.stringify(
        { stats, fragments, result, tickets, presentationCases },
        null,
        2,
      ),
    );
    await p.getByText(/Открыть реестр за/).click();
    await p.getByRole("searchbox").fill("Комиссию списали дважды");
    await p.locator("article .explain").click();
    await p.locator(".w05-topics summary").click();
    const evidence = await p.locator(".w05-topics").innerText();
    assert.match(evidence, /Перевод прошёл быстро/);
    assert.match(evidence, /Комиссию списали дважды/);
    assert.match(evidence, /Есть похвала и жалоба/);
    await p.setViewportSize({ width: 1120, height: 940 });
    await p.locator("article").screenshot({ path: artifact("phrases.png") });
    await p.setViewportSize({ width: 1440, height: 1000 });
    await p.evaluate(() => (location.hash = "overview"));
    await p.locator(".counts").first().waitFor();
    await p.waitForTimeout(350);
    await p.screenshot({ path: artifact("overview.png"), fullPage: true });
  } catch (e) {
    console.error(e.message, (await p.locator("body").innerText()).slice(-650));
    process.exitCode = 1;
  } finally {
    await b.close();
  }
})();
