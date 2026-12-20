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
  const url = origin + "/panel/";
  const demo = JSON.parse(fs.readFileSync(artifact("import.json")));
  const ticket = demo.tickets.find(
    (t) => t.direction === "mortgage" && t.review_id === demo.result[0].id,
  );
  const errors = [];
  p.on("pageerror", (e) => errors.push(e.message));
  p.setDefaultTimeout(7500);
  async function enter(role) {
    await p.goto(url);
    if (role) {
      await p.locator("button.demoProfile").click();
      await p.locator('input[value="' + role + '"]').check({ force: true });
      if (role !== "admin")
        await p.locator("dialog select").selectOption("mortgage");
      await p.locator("dialog button[type=submit]").click();
    }
    await p.locator(".bankSignIn").click();
  }
  const shot = async (name) => {
    await p.waitForTimeout(300);
    await p.screenshot({ path: artifact(name + ".png"), fullPage: true });
  };
  async function open() {
    await p.locator('a[href="#cases"]').first().click();
    await p.locator('a.caseRow[href*="' + ticket.case_id + '"]').click();
    await p.getByText("История обращения").waitFor();
  }
  try {
    await enter("product_owner");
    await open();
    const doStep = async (name, expected) => {
      const button = p.getByRole("button", { name, exact: true });
      {
        await button.waitFor();
        const resp = p.waitForResponse((r) => r.request().method() === "PATCH");
        await button.click();
        const r = await resp;
        assert.equal(r.status(), 200);
        const card = await r.json();
        assert.equal(card.status, expected);
        await p
          .locator(".badge." + expected)
          .first()
          .waitFor();
      }
    };
    await doStep("Взять в работу", "in_progress");
    await doStep("На проверку", "on_review");

    await p
      .locator(".work textarea")
      .fill("Проверили погашение ипотеки. Платёж зачислен.");
    await doStep("Закрыть обращение", "closed");
    await p.locator(".badge.closed").waitFor();
    await shot("owner");
    await p.setViewportSize({ width: 1100, height: 1200 });
    await p
      .locator(".caseDetail")
      .screenshot({ path: artifact("owner-detail.png") });
    await p.setViewportSize({ width: 1440, height: 1000 });
    const card = await (
      await (
        await session(p.request, "product_owner", ticket.direction)
      ).get(origin + "/api/v1/cases/" + ticket.case_id)
    ).json();
    assert.equal(card.review_id, demo.result[0].id);
    assert.equal(card.status, "closed");
    for (const entry of demo.presentationCases) {
      const current = await (
        await (
          await session(p.request, "product_owner", entry.direction)
        ).get(origin + "/api/v1/cases/" + entry.case_id)
      ).json();
      assert.equal(current.version, entry.version);
      assert.equal(current.status, "new");
    }
    console.log("OK · оба обращения из файла показа остались новыми");
    await enter("head_of_direction");
    await open();
    assert.equal(await p.locator(".work textarea").count(), 0);
    await p.locator(".badge.closed").waitFor();
    assert.equal(await p.locator(".work button").count(), 0);
    assert.equal(
      await p.getByText(/Руководителю доступен просмотр/).count(),
      0,
    );
    await shot("head");
    await enter("admin");
    await p.locator('a[href="#settings"]').first().click();
    await p.locator("input").first().waitFor();
    await shot("routes");
    await enter();
    await p.evaluate(() => (location.hash = "reports"));
    const day = card.closed_at.slice(0, 10);
    await p.locator(".calendarToggle").click();
    await p.locator(".dates input[name=from]").fill(day);
    await p.locator(".dates input[name=to]").fill(day);
    await p.locator(".periodActions .primary").click();
    await p.locator(".caseMetrics").waitFor();
    assert.ok(
      Number(await p.locator(".caseMetrics strong").nth(1).innerText()) >= 1,
    );
    const download = p.waitForEvent("download");
    await p.locator("a[download]").click();
    await (await download).saveAs(artifact("report.csv"));
    assert.match(fs.readFileSync(artifact("report.csv"), "utf8"), /Ипотека;1;/);
    await shot("report");
    assert.deepEqual(
      card.history.map((h) => h.to_status),
      ["new", "new", "in_progress", "on_review", "closed"],
    );
    assert.equal(
      Date.parse(card.first_reaction_at),
      Date.parse(card.history[2].at),
    );
    fs.writeFileSync(artifact("case.json"), JSON.stringify(card, null, 2));
    await p.setViewportSize({ width: 390, height: 844 });
    await p.goto(url + "mobile/");
    await p.getByText(/№/).first().click();
    await p.getByText("История обращения").waitFor();
    await shot("mobile");
    assert.deepEqual(errors, []);
    console.log(
      "OK · владелец, руководитель, администратор, аналитик, CSV, мобильная карточка",
      card.status,
      card.history.length,
    );
  } catch (e) {
    console.error(
      e.message,
      errors,
      (await p.locator("body").innerText()).slice(-450),
    );
    process.exitCode = 1;
  } finally {
    await b.close();
  }
})();
