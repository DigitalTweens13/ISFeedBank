const { origin, artifact, verify, session } = require("./sandbox.cjs");
const { chromium } = require("../../src/individual/FECode/web/node_modules/playwright");
const assert = require("node:assert/strict");
const url = origin + "/panel/";
const button = (p, name) =>
  p.getByRole("button", { name, exact: true }).first();
(async () => {
  await verify();
  const b = await chromium.launch({
    executablePath: process.env.CHROME_BIN ||
      "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  });
  async function enter(role) {
    const p = await b.newPage({
      viewport: { width: 1360, height: 940 },
      reducedMotion: "reduce",
    });
    p.setDefaultTimeout(7500);
    await p.route("**/*", (r) =>
      new URL(r.request().url()).origin === origin ? r.continue() : r.abort(),
    );
    await p.goto(url);
    await p.locator("button.demoProfile").click();
    await p.locator('input[value="' + role + '"]').check({ force: true });
    await p.locator("dialog button[type=submit]").click();
    await p.locator(".bankSignIn").click();
    if (role === "admin") {
      await p.locator('a[href="#settings"]').first().click();
      await p.locator("[name=reaction_hours]").waitFor();
    } else await p.locator(".events a").first().waitFor();
    return p;
  }
  try {
    const p = await enter("product_owner");
    const ownerApi = await session(p.request, "product_owner", "cards");
    const cases = origin + "/api/v1/cases";
    const rows = await (await ownerApi.get(cases)).json();
    const change = async (row, v, to_status) => {
      const r = await ownerApi.patch(cases + "/" + row.case_id + "/status", {
        data: {
          owner: row.owner_id,
          role: "product_owner",
          direction: "cards",
          expected_version: v,
          to_status,
          reason: "Проверка",
        },
      });
      assert.equal(r.status(), 200);
    };
    await change(rows[0], 2, "in_progress");
    await change(rows[0], 3, "rejected");
    const head = await enter("head_of_direction");
    const last = head.locator(".events a").first();
    assert.match(await last.innerText(), /Отклонено/);
    await last.press("Enter");
    await head.locator(".caseHistory").waitFor();
    await head.locator(".back").first().press("Enter");
    await last.waitFor();
    assert.ok(await last.evaluate((n) => document.activeElement === n));
    await p.locator('a[href="#cases"]').first().click();
    const open = async (row) =>
      p
        .locator('a.caseRow[href*="' + row.case_id + '"]')
        .first()
        .click();
    await open(rows[1]);
    await p.locator(".caseHistory").waitFor();
    await change(rows[1], 2, "in_progress");
    await p.evaluate(() =>
      document.dispatchEvent(new Event("visibilitychange")),
    );
    await p.locator(".badge.in_progress").waitFor();
    await p.locator(".caseHistory").waitFor();
    await p.locator(".back").first().click();
    console.log(
      "OK · свежая лента, возврат фокуса, новая версия открытой карточки",
    );
    await open(rows[2]);
    await p.locator(".work textarea").waitFor();
    let attempts = 0;
    await p.route("**/status", async (r) => {
      attempts++;
      console.log(
        "attempt",
        attempts,
        r.request().method(),
        r.request().postDataJSON().to_status,
        r.request().postDataJSON().expected_version,
      );
      if (attempts === 1) return r.fulfill({ status: 503, body: "{}" });
      if (attempts === 3) {
        const real = await r.fetch();
        assert.equal(real.status(), 200);
        return r.abort("failed");
      }
      return r.continue();
    });
    p.on("requestfailed", (r) =>
      console.log("failure", r.method(), r.failure()?.errorText),
    );
    p.on("response", (r) => {
      if (r.request().method() === "PATCH") console.log("PATCH", r.status());
    });
    await p.context().setOffline(true);
    await button(p, "Взять в работу").click();
    await p.getByText(/В очереди ·/).waitFor();
    await p.locator(".back").first().click();
    await p.getByText("Ожидает отправки").first().waitFor();
    await p.context().setOffline(false);
    await p
      .locator("[role=alert]")
      .getByText(/Проверить обращение/)
      .first()
      .click();
    const retry = button(p, "Проверить и повторить");
    await retry.click();
    await p.locator(".badge.in_progress").waitFor();
    await p.locator("textarea").fill("Нужны подробности");
    await button(p, "На проверку").click();
    await retry.waitFor().catch(async (err) => {
      console.log("last state", await p.locator(".work").innerText(), attempts);
      throw err;
    });
    await retry.click();
    await p.getByText(/Повтор не отправлен/).waitFor();
    assert.equal(attempts, 3);
    const committed = await (
      await ownerApi.get(cases + "/" + rows[2].case_id)
    ).json();
    assert.equal(committed.status, "on_review");
    assert.equal(committed.version, 4);
    assert.equal(committed.history.at(-1).reason, "Нужны подробности");
    console.log(
      "OK · 503, ручной повтор, обрыв после записи без дублирования PATCH",
    );
    const mobile = await b.newPage({
      viewport: { width: 390, height: 844 },
      reducedMotion: "reduce",
    });
    mobile.setDefaultTimeout(7500);
    await mobile.goto(url + "mobile/");
    await mobile
      .getByRole("button", { name: /^№ .* · Новое ·/ })
      .first()
      .click();
    await mobile.route(
      "**/status",
      (r) => r.fulfill({ status: 503, body: "{}" }),
      { times: 1 },
    );
    await mobile.getByText("Взять в работу", { exact: true }).click();
    await mobile.getByText("Проверить и повторить", { exact: true }).waitFor();
    await mobile.getByText("← К обращениям").click();
    await mobile.getByText("Отправка не подтверждена", { exact: true }).click();
    await mobile.getByText("Проверить и повторить", { exact: true }).click();
    await mobile
      .getByText("Статус изменён.", { exact: true })
      .filter({ visible: true })
      .waitFor();
    console.log("OK · повтор отправки в мобильном веб-клиенте");
    const a = await enter("admin"),
      other = await enter("admin");
    const config = async () =>
      (
        await (
          await (
            await session(a.request, "admin")
          ).get(origin + "/api/v1/routing/topics")
        ).json()
      ).find((r) => r.topic_id === "102");
    const save = async (page) => {
      await page.locator(".settings .primary").click();
      const result = page.waitForResponse(
        (r) => r.request().method() === "PUT",
      );
      await button(page, "Подтвердить").click();
      return (await result).status();
    };
    await a.locator("[name=reaction_hours]").fill("6");
    assert.equal(await save(a), 200);
    await other.locator("[name=owner_id]").fill("demo-second");
    assert.equal(await save(other), 409);
    await other.getByText(/Маршрут уже изменён/).waitFor();
    const current = await config();
    assert.equal(current.reaction_hours, 6);
    assert.equal(current.owner_id, "demo-cards");
    await other.screenshot({ path: artifact("conflict-route.png") });
    await a.setViewportSize({ width: 390, height: 844 });
    await a.locator(".topicPicker select").selectOption("108");
    await a.getByText("Тема № 108", { exact: true }).waitFor();
    assert.equal(
      // A stable scrollbar gutter can reserve 15px on Linux even at zero overflow.
      await a.evaluate(() => {
        const root = document.scrollingElement;
        root.scrollLeft = root.scrollWidth;
        return root.scrollLeft;
      }),
      0,
    );
    await a.screenshot({ path: artifact("topics.png") });
    console.log(
      "OK · сохранение одним запросом, 409 второй вкладке, выбор темы на 390 px",
    );
  } finally {
    await b.close();
  }
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
