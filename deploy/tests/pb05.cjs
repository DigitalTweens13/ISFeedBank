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
  try {
    const p = await b.newPage({
      viewport: { width: 1440, height: 950 },
      reducedMotion: "reduce",
    });
    p.setDefaultTimeout(5000);
    await p.goto(origin + "/panel/");
    await p.locator(".bankSignIn").click();
    const data = await (
      await (await session(p.request)).get(origin + "/api/v1/panel/snapshot")
    ).json();
    const log = [];
    for (const [a, from, to, topic, want] of [
      [
        "A",
        "09",
        "10",
        "101",
        [
          [1, 0],
          [1, 0],
        ],
      ],
      [
        "A",
        "09",
        "10",
        "104",
        [
          [0, 0],
          [0, 1],
        ],
      ],
      [
        "B",
        "11",
        "12",
        "101",
        [
          [1, 0],
          [0, 1],
        ],
      ],
    ]) {
      await p.evaluate(
        (hash) => (location.hash = hash),
        "overview?from=2026-12-" +
          from +
          "&to=2026-12-" +
          to +
          "&topic=" +
          topic,
      );
      await p.waitForFunction(
        () => document.querySelectorAll("button.hit").length === 2,
      );
      await p.waitForTimeout(300);
      const visible = await p
        .locator("button.hit")
        .evaluateAll((nodes) => nodes.map((el) => el.ariaLabel));
      const counts = visible.map((label) => [
        +label.match(/Позитивные (\d+)/)[1],
        +label.match(/Негативные (\d+)/)[1],
      ]);
      const api = [from, to].map((day) =>
        ["positive", "negative"].map(
          (tone) =>
            data.filter(
              (r) =>
                r.date === "2026-12-" + day &&
                r.pairs.some(
                  (x) => x.topic_id === topic && x.sentiment === tone,
                ),
            ).length,
        ),
      );
      console.log(a, topic, counts, api);
      assert.deepEqual(api, want);
      assert.deepEqual(counts, want);
      log.push({ a, topic, api, visible });
      await p.screenshot({
        path: artifact("PB05-" + a + "-" + topic + ".png"),
        fullPage: true,
      });
    }
    await p.evaluate(() => (location.hash = "overview?from=2026-12-09&to=2026-12-10"));
    const link = p.locator('a[download="reviews-2026-12-09-2026-12-10.csv"]');
    await link.waitFor();
    await p.waitForFunction(() => {
      const href = document.querySelector("a[download]")?.href;
      return href && decodeURIComponent(href).includes("Оценки по темам;;2;0;1");
    });
    const csv = decodeURIComponent(await link.getAttribute("href"));
    assert.match(csv, /Всего уникальных отзывов;2;;;\r\nОценки по темам;;2;0;1$/);
    console.log("CSV W03 · 2 уникальных отзыва, 3 оценки");
    fs.writeFileSync(
      artifact("PB05.json"),
      JSON.stringify({ data, log }, null, 2),
    );
  } finally {
    await b.close();
  }
})();
