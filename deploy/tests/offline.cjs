const { origin, artifact, verify } = require("./sandbox.cjs");
const { chromium } = require("../../src/individual/FECode/web/node_modules/playwright");
const assert = require("node:assert/strict");
(async () => {
  await verify();
  const b = await chromium.launch({
    executablePath: process.env.CHROME_BIN ||
      "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  });
  const url = origin + "/panel/";
  const p = await b.newPage({
    viewport: { width: 1350, height: 940 },
    reducedMotion: "reduce",
  });
  const other = await b.newPage();
  const results = [];
  p.on("response", (r) => {
    if (r.request().method() === "PATCH") results.push(r.status());
  });
  async function open(w, expectedId) {
    w.setDefaultTimeout(5500);
    await w.goto(url);
    await w.locator("button.demoProfile").click();
    await w.locator('input[value="product_owner"]').check({ force: true });
    await w.locator("dialog button[type=submit]").click();
    await w.locator(".bankSignIn").click();
    await w.locator('a[href="#cases"]').first().click();
    // A confirmed first reaction moves the case behind the waiting queue.
    // The conflict requires both sessions to act on the same case.
    if (expectedId) await w.getByRole("searchbox").fill(expectedId);
    const row = expectedId
      ? w.locator("a.caseRow")
      : w.locator("a.caseRow").first();
    await row.click();
    await w.locator(".work textarea").waitFor();
    const id = new URLSearchParams(new URL(w.url()).hash.split("?")[1]).get(
      "id",
    );
    assert.ok(id);
    if (expectedId) assert.equal(id, expectedId);
    return id;
  }
  try {
    const id = await open(p);
    await p.context().setOffline(true);
    await p.getByText("Взять в работу", { exact: true }).click();
    await p.getByText(/В очереди ·/).waitFor();
    await p.locator(".back").first().click();
    await p.getByText("Ожидает отправки").first().click();
    await p.getByText(/В очереди ·/).waitFor();
    assert.equal(results.length, 0);
    await p.context().setOffline(false);
    await p.locator(".badge.in_progress").waitFor();
    await open(other, id);
    await other.locator(".badge.in_progress").waitFor();
    await p.context().setOffline(true);
    await p.locator(".work textarea").fill("Нужны подробности");
    await p.getByText("На проверку", { exact: true }).click();
    await p.getByText(/В очереди ·/).waitFor();
    await other.getByText("Закрыть обращение", { exact: true }).click();
    await other.locator(".badge.closed").waitFor();
    await p.context().setOffline(false);
    await p.getByText(/Конфликт версий/).waitFor();
    assert.equal(await p.locator("textarea").inputValue(), "Нужны подробности");
    assert.deepEqual(results, [200, 409]);
    await p.screenshot({ path: artifact("conflict.png"), fullPage: true });
    console.log("web offline + conflict OK", results);
    await p.goto(url + "mobile/");
    await p
      .getByRole("button", { name: /^№ .* · Новое ·/ })
      .first()
      .click();
    await p.getByText("Взять в работу", { exact: true }).waitFor();
    await p.context().setOffline(true);
    await p.getByText("Нет подключения", { exact: true }).waitFor();
    await p.getByText("Взять в работу", { exact: true }).click();
    await p.getByText(/В очереди ·/).waitFor();
    await p.getByText("← К обращениям").click();
    await p.getByText("Изменение в очереди").click();
    assert.deepEqual(results, [200, 409]);
    await p.context().setOffline(false);
    await p
      .getByText("Статус изменён.", { exact: true })
      .filter({ visible: true })
      .waitFor();
    assert.deepEqual(results, [200, 409, 200]);
    console.log("mobile offline OK", results);
  } catch (e) {
    console.error(e.message, (await p.locator("body").innerText()).slice(-450));
    process.exitCode = 1;
  } finally {
    await b.close();
  }
})();
