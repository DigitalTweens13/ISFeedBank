const { origin, artifact, verify, session } = require("./sandbox.cjs");
const { chromium } = require("../../src/individual/FECode/web/node_modules/playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const panel = origin + "/panel/";
const text = (p, name) => p.getByText(name, { exact: true }).first();
const click = (p, name) => text(p, name).click();

async function mobile(p) {
  await p.setViewportSize({ width: 390, height: 844 });
  await p.goto(panel + "mobile/");
  // The preceding offline scenario took the only new card into work.
  await p.getByRole("button", { name: "В работе, 1", exact: true }).click();
  const first = p.getByRole("button", { name: /^№ .* · В работе ·/ });
  await first.waitFor();
  await p.context().setOffline(true);
  await text(p, "Нет подключения").waitFor();
  await first.click();
  await p.getByText(/Карточка ещё не загружена/).waitFor();
  assert.equal(await text(p, "Взять в работу").count(), 0);
  assert.equal(await text(p, "Изменить статус").count(), 0);
  await p.screenshot({ path: artifact("unread.png"), fullPage: true });
  await click(p, "← К обращениям");
  await p.context().setOffline(false);
  const profile = p.getByRole("button", { name: "Профиль" });
  await profile.click();
  await click(p, "Демо · отключить связь");
  await click(p, "Ипотека");
  await click(p, "Готово");
  await text(p, "Нет сохранённых данных").waitFor();
  assert.equal(
    await text(p, "По выбранным условиям обращений нет.").count(),
    0,
  );
  await profile.click();
  await click(p, "Руководитель");
  await click(p, "Демо · восстановить связь");
  await click(p, "Владелец");
  await click(p, "Готово");
  await text(p, "Открыть обращение").waitFor();
  assert.equal(await p.getByRole("button", { name: /^№ / }).count(), 1);
  await p.getByRole("tab", { name: "Все обращения" }).click();
  await text(p, "2").waitFor();
  await p
    .getByRole("button", { name: /^№ .* · Закрыто ·/ })
    .first()
    .waitFor();
  await p
    .getByRole("button", { name: /^№ .* · Новое ·/ })
    .first()
    .waitFor();
  const tickets = p.getByRole("button", { name: /^№ / });
  assert.equal(await tickets.count(), 2);
  await p.getByRole("button", { name: "Фильтры", exact: true }).click();
  const sheet = p.getByRole("dialog");
  await sheet.getByRole("button", { name: "Новое", exact: true }).click();
  await sheet.getByText("Показать · 1").click();
  assert.equal(await tickets.count(), 1);
  await p.getByRole("button", { name: "Убрать фильтр Новое" }).click();
  await tickets.nth(1).waitFor();
  await p.screenshot({ path: artifact("reconnected.png"), fullPage: true });
  console.log(
    "OK · нет действий без деталей, смена роли и автоматическая загрузка ипотеки 2 из 2",
  );
}
async function owner(p) {
  await p.goto(panel);
  await p.locator("button.demoProfile").click();
  await p.locator('input[value="product_owner"]').check({ force: true });
  await p.locator("dialog select").selectOption("branches");
  await p.locator("dialog button[type=submit]").click();
  await p.locator(".bankSignIn").click();
  await p.locator('a[href="#cases"]').first().click();
  await p.locator("a.caseRow .badge.new").waitFor();
}
async function desk(p, other) {
  await p.setViewportSize({ width: 1350, height: 940 });
  await Promise.all([owner(p), owner(other)]);
  const row = p.locator("a.caseRow");
  await other.locator("a.caseRow").click();
  await click(other, "Взять в работу");
  await other.locator(".badge.in_progress").waitFor();
  await row.click();
  await p.locator(".badge.in_progress").waitFor();
  await p.locator(".back").first().click();
  await row.locator(".badge.in_progress").waitFor();
  const refreshed = p.waitForResponse((r) =>
    r.url().includes("/api/v1/cases?direction=branches"),
  );
  await p.locator('[aria-label="Обновить данные API"]').click();
  await refreshed;
  await row.locator(".badge.in_progress").waitFor();
  await row.screenshot({ path: artifact("updated-row.png") });
  await p.context().setOffline(true);
  await row.click();
  await text(p, "История обращения").waitFor();
  await p.locator(".badge.in_progress").waitFor();
  assert.ok((await p.locator(".quoteText").innerText()).includes("отделении"));
  await p.context().setOffline(false);
  console.log(
    "OK · после второй сессии обновились реестр и сохранённая карточка",
  );
}
async function upload(p) {
  await p.goto(panel);
  await p.locator(".bankSignIn").click();
  await p.evaluate(() => (location.hash = "upload"));
  const rows = JSON.parse(fs.readFileSync("../src/individual/FECode/web/public/example.json")).reviews;
  const send = (reviews) =>
    p.locator("input[type=file]").setInputFiles({
      name: "review.json",
      mimeType: "application/json",
      buffer: Buffer.from(JSON.stringify({ reviews })),
    });
  const attempts = [];
  p.on("response", (r) => {
    if (r.url() === origin + "/api/v1/feedback/batches")
      attempts.push([r.request().postDataJSON().reviews.map((v) => v.text), r.status()]);
  });
  const conflict = { ...rows[1], text: "Другая запись с таким же номером." };
  await send([rows[0], conflict, rows[2]]);
  await click(p, "Отправить на разметку");
  await text(p, "Выбрать исправленный файл").waitFor();
  assert.equal(await text(p, "Продолжить загрузку").count(), 0);
  await p.screenshot({ path: artifact("conflict-choice.png"), fullPage: true });
  await click(p, "Пропустить строку 2 и продолжить");
  await p.getByText(/Готово 2 из 2/).waitFor();
  assert.deepEqual(attempts, [
    [[rows[0].text, conflict.text, rows[2].text], 422],
    [[rows[0].text, rows[2].text], 202],
  ]);
  const auto = {
    ...rows[2],
    external_id: undefined,
    rating: 5,
    text: "Спасибо за удобное приложение!",
  };
  const before = await (
    await (await session(p.request)).get(origin + "/api/v1/panel/snapshot")
  ).json();
  const priorIds = new Set(before.map((r) => r.id));
  assert.equal(priorIds.size, 18);
  const autoIds = [];
  p.on("request", (r) => {
    if (
      r.url() === origin + "/api/v1/feedback/batches" &&
      r.postDataJSON().reviews[0].text === auto.text
    )
      autoIds.push(r.postDataJSON().reviews[0].external_id);
  });
  await send([auto, conflict]);
  await click(p, "Отправить на разметку");
  p.once("dialog", (d) => d.accept());
  const chooser = p.waitForEvent("filechooser");
  await click(p, "Выбрать исправленный файл");
  await (
    await chooser
  ).setFiles({
    name: "fixed.json",
    mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify({ reviews: [auto, rows[1]] })),
  });
  await p.route("**/feedback/batches", (r) => r.abort("failed"), { times: 1 });
  await click(p, "Отправить на разметку");
  await click(p, "Продолжить загрузку");
  await p.getByText(/Готово 2 из 2/).waitFor();
  assert.equal(attempts.at(-1)[1], 202);
  await p.reload();
  await send([auto, rows[1]]);
  await click(p, "Отправить на разметку");
  await p.getByText(/Готово 2 из 2/).waitFor();
  const snapshot = await (
    await (await session(p.request)).get(origin + "/api/v1/panel/snapshot")
  ).json();
  const { prepareBatch } = await import("../../src/individual/FECode/web/src/batch.ts");
  const autoKey = (await prepareBatch({ reviews: [auto, rows[1]] }, false)).entries[0].id;
  assert.equal(snapshot.length, 19);
  assert.deepEqual(
    snapshot.filter((r) => !priorIds.has(r.id)).map((r) => r.id),
    [autoKey],
  );
  assert.ok(snapshot.some((r) => r.id === autoKey && r.text === auto.text));
  assert.ok(autoIds.length >= 3 && autoIds[0]);
  assert.notEqual(autoIds[0], autoIds[1]);
  assert.equal(new Set(autoIds.slice(1)).size, 1);
  assert.ok(snapshot.some((r) => r.text === rows[1].text));
  assert.ok(!snapshot.some((r) => r.text === conflict.text));
  console.log(
    "OK · конфликт строки 422, пропуск, замена файла, повтор при разрыве связи, без дублей",
  );
}
(async () => {
  await verify();
  const browser = await chromium.launch({
    executablePath: process.env.CHROME_BIN ||
      "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  });
  const p = await browser.newPage({ reducedMotion: "reduce" }),
    other = await browser.newPage({ reducedMotion: "reduce" });
  const errors = [];
  for (const win of [p, other]) {
    win.setDefaultTimeout(7500);
    win.on("pageerror", (e) => errors.push(e.message));
  }
  try {
    await mobile(p);
    await desk(p, other);
    await upload(p);
    assert.deepEqual(errors, []);
  } catch (e) {
    console.error(
      e.stack,
      errors,
      (await p.locator("body").innerText()).slice(-650),
    );
    await p.screenshot({ path: artifact("failure.png") });
    process.exitCode = 1;
  } finally {
    await browser.close();
  }
})();
