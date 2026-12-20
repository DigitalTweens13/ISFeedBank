const { origin, verify, session } = require("./sandbox.cjs");
const { chromium } = require("../../src/individual/FECode/web/node_modules/playwright");
const assert = require("node:assert/strict");
(async () => {
  await verify();
  const b = await chromium.launch({
    executablePath: process.env.CHROME_BIN ||
      "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  });
  try {
    const mobile = await b.newPage({
      viewport: { width: 390, height: 844 },
      reducedMotion: "reduce",
    });
    const p = await b.newPage({
      viewport: { width: 1280, height: 840 },
      reducedMotion: "reduce",
    });
    const btn = (name) => mobile.getByRole("button", { name, exact: true });
    p.setDefaultTimeout(7500);
    mobile.setDefaultTimeout(7500);
    await mobile.goto(
      origin + "/panel/mobile/?role=head_of_direction&direction=cards",
    );
    await btn("Эскалации, Ждут реакции, 1").waitFor();
    await p.goto(origin + "/panel/");
    await p.locator("button.demoProfile").click();
    await p.locator('input[value="head_of_direction"]').check({ force: true });
    await p.locator("dialog select").selectOption("cards");
    await p.locator("dialog button[type=submit]").click();
    await p.locator(".bankSignIn").click();
    await p.locator(".priority").first().waitFor();
    const stats = () => p.locator(".deskStats strong").allTextContents();
    assert.deepEqual(await stats(), ["1", "1", "1", "1"]);
    assert.match(
      await p.locator(".priority").first().innerText(),
      /audit-owner/,
    );
    // Existing employees retain their assigned cases when the directory changes.
    const agent = await b.newPage({
      viewport: { width: 390, height: 844 },
      reducedMotion: "reduce",
    });
    agent.setDefaultTimeout(7500);
    await agent.goto(
      origin + "/panel/mobile/?role=product_owner&direction=cards",
    );
    await agent.getByRole("button", { name: /^№ / }).first().waitFor();
    const owner = await session(p.request, "product_owner", "cards");
    const [ticket] = await (await owner.get(origin + "/api/v1/cases")).json();
    const path = origin + "/api/v1/cases/" + ticket.case_id + "/status";
    const cmd = {
      direction: "cards",
      owner: ticket.owner_id,
      role: "product_owner",
      to_status: "in_progress",
      expected_version: ticket.version,
    };
    const admin = await session(p.request, "admin");
    const changed = await admin.put(
      origin + "/api/v1/routing/directions/cards/owner",
      { data: { owner_id: "next-owner" } },
    );
    assert.equal(changed.status(), 200);
    const refreshed = agent.waitForResponse((r) =>
      r.url().endsWith("/routing/topics"),
    );
    await agent.getByRole("button", { name: "Обновить", exact: true }).click();
    await refreshed;
    const ok = await owner.patch(path, { data: cmd });
    assert.equal(ok.status(), 200);
    const saved = await ok.json();
    assert.ok(saved.first_reaction_at && saved.escalated_at);
    await agent.getByRole("button", { name: /^№ / }).first().click();
    await agent
      .getByRole("button", { name: "Изменить статус", exact: true })
      .click();
    const draft = agent.getByPlaceholder("Причина изменения");
    await draft.fill("Проверить срок");
    await agent.route(
      origin + "/api/v1/cases/" + ticket.case_id,
      (r) => r.fulfill({ status: 503 }),
      { times: 1 },
    );
    await Promise.all([
      p.waitForFunction(
        () => document.querySelector(".deskStats strong")?.innerText === "0",
        null,
        { timeout: 45000 },
      ),
      btn("Эскалации, Есть реакция, 1").waitFor({ timeout: 45000 }),
      agent
        .getByText(/Показаны сохранённые значения/)
        .waitFor({ timeout: 45000 }),
    ]);
    assert.equal(await draft.inputValue(), "Проверить срок");
    assert.equal(await draft.isVisible(), true);
    await agent.close();
    assert.deepEqual(await stats(), ["0", "0", "0", "1"]);
    await btn("Эскалации, Ждут реакции, 0").waitFor();
    await btn("Эскалации, Есть реакция, 1").click();
    await mobile.getByRole("button", { name: /^№ / }).first().click();
    await mobile.getByText("История обращения").waitFor();
    assert.match(await mobile.locator("body").innerText(), /audit-owner/);
    await p.locator('.siteNav a[href="#escalations"]').click();
    await p.getByRole("button", { name: "Есть реакция", exact: true }).click();
    await p.locator(".caseRow").click();
    await p.locator(".caseHistory").waitFor();
    assert.equal(await p.locator(".work button").count(), 0);
    assert.match(await p.locator(".caseHistory").innerText(), /Эскалировано/);
    const next = await owner.patch(path, {
      data: { ...cmd, expected_version: saved.version, to_status: "on_review" },
    });
    assert.equal(next.status(), 200);
    await Promise.all([
      mobile
        .getByText("На проверке", { exact: true })
        .filter({ visible: true })
        .first()
        .waitFor({ timeout: 45000 }),
      p
        .locator(".caseHistory")
        .getByText("На проверке", { exact: true })
        .waitFor({ timeout: 45000 }),
    ]);
    assert.equal(
      await mobile.getByRole("button", { name: "Изменить статус" }).count(),
      0,
    );
    await mobile.getByText("← К обращениям").click();
    await mobile.getByRole("button", { name: /^№ .*На проверке/ }).waitFor();
    assert.match(await mobile.locator("body").innerText(), /Есть реакция/);
    console.log(
      "OK · автообновление списков, эскалаций и открытых карточек руководителя на двух клиентах",
    );
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
