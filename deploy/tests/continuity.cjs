const { origin, artifact, verify, session } = require("./sandbox.cjs");
const { chromium } = require("../../src/individual/FECode/web/node_modules/playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
async function run() {
  await verify();
  const browser = await chromium.launch({
    executablePath: process.env.CHROME_BIN ||
      "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  });
  const p = await browser.newPage({
    viewport: { width: 1360, height: 940 },
    reducedMotion: "reduce",
  });
  const issues = [];
  p.on("pageerror", (e) => issues.push(e.message));
  p.on("request", (r) => {
    if (
      r.url() === origin + "/api/v1/demo/session" &&
      ["POST", "DELETE"].includes(r.method())
    )
      return;
    if (r.method() !== "GET") issues.push(r.method());
  });
  p.setDefaultTimeout(5800);
  const el = (s) => p.locator(s);
  const click = async (s) => el(s).first().click();
  const profile = async () => {
    await click(".account");
    await p.getByRole("button", { name: "Сменить роль", exact: true }).click();
  };
  const role = async (name) => {
    await profile();
    await el('input[value="' + name + '"]').check({ force: true });
    if (name === "product_owner" || name === "head_of_direction")
      await el(".demoDialog select").selectOption("mortgage");
    await click(".demoDialog button[type=submit]");
  };
  const shot = async (n) =>
    p.screenshot({ path: artifact(n + ".png"), fullPage: true });
  try {
    await p.goto(origin + "/panel/");
    await click(".bankSignIn");
    const rows = await (
      await (await session(p.request)).get(origin + "/api/v1/panel/snapshot")
    ).json();
    const card = JSON.parse(fs.readFileSync(artifact("case.json")));
    const active = rows.filter((r) =>
      r.decisions.some((d) => d.reason === "registered"),
    );
    for (const reason of ["no_route", "outside_scope", "registered"]) {
      const count = rows
        .flatMap((r) => r.decisions)
        .filter((d) => d.reason === reason).length;
      const a = el('.outcomes a[href*="outcome=' + reason + '"]');
      assert.equal(await a.locator("strong").innerText(), String(count));
      await a.click();
      assert.equal(
        parseInt(await el(".outcomeFilter strong").innerText()),
        count,
      );
      if (reason !== "registered") await click(".back");
    }
    assert.equal(parseInt(await el(".search h2").innerText()), active.length);
    await p.getByRole("searchbox").fill("№ " + card.case_id.slice(0, 8) + "…");
    await click("article .explain");
    await el(".outcomeDetails").waitFor();
    assert.equal(await el("article").count(), 1);
    assert.equal(await el(".outcomeDetails .caseState").count(), 2);
    await el(".w05-topics").waitFor();
    await shot("review-destinations");
    await click(".back");
    await click('.analyticsTabs a[href^="#reports"]');
    await click(".calendarToggle");
    const date = card.closed_at.slice(0, 10);
    await el("input[name=from]").fill(date);
    await el("input[name=to]").fill(date);
    await click(".periodActions .primary");
    await p.reload();
    await click(".calendarToggle");
    assert.equal(await el("input[name=from]").inputValue(), date);
    await p.keyboard.press("Escape");
    await click(".reportCases summary");
    assert.ok(
      (await el(".reportCases").innerText()).includes(card.case_id.slice(0, 8)),
    );
    await role("product_owner");
    await el(".deskStats").waitFor();
    await click(".priority");
    await el(".caseHistory").waitFor();
    await p.reload();
    await el(".caseHistory").waitFor();
    await click(".account");
    const popup = p.waitForEvent("popup");
    await click(".mobileLink");
    const mobile = await popup;
    mobile.setDefaultTimeout(5000);
    await mobile.getByText("Ипотека", { exact: true }).waitFor();
    await mobile.getByRole("button", { name: "Профиль" }).click();
    await mobile
      .getByText("Владелец продукта · Ипотека", { exact: true })
      .waitFor();
    await mobile.getByRole("button", { name: "Готово", exact: true }).click();
    await mobile.getByRole("tab", { name: "Все обращения" }).click();
    await mobile
      .getByText(new RegExp(card.case_id.slice(0, 8)))
      .first()
      .waitFor();
    await mobile.close();
    await click('a[href="#cases"]');
    await p.getByRole("searchbox").fill("№ " + card.case_id.slice(0, 8) + "…");
    assert.equal(await el("a.caseRow").count(), 1);
    await click("a.caseRow");
    await el(".caseHistory").waitFor();
    await click(".back");
    assert.ok(
      (await p.getByRole("searchbox").inputValue()).includes(
        card.case_id.slice(0, 8),
      ),
    );
    await role("head_of_direction");
    await click(".priority");
    await el(".caseHistory").waitFor();
    assert.equal(await el(".work textarea").count(), 0);
    await role("admin");
    await el(".routeTable tbody a").first().waitFor();
    assert.deepEqual(await el(".siteNav a, .siteNav summary").allTextContents(), [
      "Направления",
      "Реестр тем",
    ]);
    await click('.siteNav a[href="#settings"]');
    await el(".topicList").waitFor();
    await click('.siteNav a[href="#routes"]');
    const route = el(".routeTable tbody a").last();
    const target = await route.getAttribute("href");
    await route.click();
    await p.waitForURL((url) => url.hash === target);
    assert.equal(await el(".settings select").count(), 0);
    const input = el("input[name=reaction_hours]");
    await input.fill("16");
    await click('.siteNav a[href="#settings"]');
    assert.equal(new URL(p.url()).hash, target);
    assert.equal(await input.inputValue(), "16");
    await profile();
    await p.keyboard.press("Escape");
    await el(".demoDialog").waitFor({ state: "detached" });
    let protectedDraft = false;
    p.once("dialog", async (d) => {
      protectedDraft = true;
      await d.dismiss();
    });
    await click(".back");
    await p.waitForURL(/#settings/);
    assert.equal(await input.inputValue(), "16");
    assert.ok(protectedDraft);
    assert.deepEqual(issues, []);
    console.log(
      "OK · решения и отзывы, поиск по номеру, отчёт, перезагрузка, четыре роли и отмена смены профиля",
    );
  } catch (e) {
    console.error(e.stack, (await el("body").innerText()).slice(-400), issues);
    await shot("continuity-failure");
    process.exitCode = 1;
  } finally {
    await browser.close();
  }
}
run();
