const { origin, artifact, verify, session } = require("./sandbox.cjs");
const { chromium } = require("../../src/individual/FECode/web/node_modules/playwright");
const assert = require("node:assert/strict");
(async () => {
  await verify();
  const b = await chromium.launch({
    executablePath: process.env.CHROME_BIN ||
      "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  });
  const p = await b.newPage({
    viewport: { width: 1360, height: 940 },
    reducedMotion: "reduce",
  });
  const issues = [];
  p.on("pageerror", (e) => issues.push(e.message));
  p.setDefaultTimeout(5000);
  try {
    await p.goto(origin + "/panel/");
    await p.locator(".bankSignIn").click();
    const rows = (
      await (
        await (await session(p.request)).get(origin + "/api/v1/panel/snapshot")
      ).json()
    ).filter((r) => r.status === "completed");
    const begin = rows
        .map((r) => r.date)
        .sort()
        .at(0),
      to = rows
        .map((r) => r.date)
        .sort()
        .at(-1);
    const el = (s) => p.locator(s);
    const click = (s) => el(s).click();
    const open = () => click(".filters .date");
    const preset = (label) =>
      p.getByRole("button", { name: label, exact: true }).click();
    const count = async (from, end) => {
      const expected = rows.filter((r) => r.date >= from && r.date <= end);
      await p.waitForFunction(
        (n) =>
          parseInt(document.querySelector(".summary h2")?.textContent) === n,
        expected.length,
      );
      const values = await el(".hit").evaluateAll((nodes) =>
        nodes.map((n) => parseInt(n.ariaLabel.split(", ")[1])),
      );
      assert.equal(
        values.reduce((a, v) => a + v, 0),
        expected.length,
      );
      const actual = await el("tr[data-topic]").evaluateAll((nodes) =>
        nodes.map((r) => [
          r.dataset.topic,
          ...Array.from(r.cells)
            .slice(1, -1)
            .map((td) => Number(td.innerText)),
        ]),
      );
      const pairs = expected.flatMap((r) => r.pairs);
      assert.equal(await el(".plot .chart").count(), 2);
      const totals = await el(".columns .value").allTextContents();
      assert.equal(
        totals.reduce((a, v) => a + Number(v.replace(/\s/g, "")), 0),
        pairs.length,
      );
      assert.equal(await el(".chart .trend,.chart circle").count(), 0);

      assert.equal(actual.length, new Set(pairs.map((r) => r.topic_id)).size);
      for (const [id, n, ...tones] of actual) {
        const hits = pairs.filter((r) => r.topic_id === id);
        assert.equal(n, hits.length);
        assert.deepEqual(
          tones,
          ["positive", "neutral", "negative"].map(
            (t) => hits.filter((r) => r.sentiment === t).length,
          ),
        );
      }
    };
    await el(".summary h2").waitFor();
    await open();
    await preset("Все данные");
    await count(begin, to);
    async function checkLayout(width) {
      await p.setViewportSize({ width, height: 900 });
      await p.mouse.move(1, 1);
      await p.waitForFunction(
        () =>
          Math.abs(
            document.querySelector(".chart").viewBox.baseVal.width -
              document.querySelector(".plot").clientWidth,
          ) <= 1,
      );
      const problems = await p.evaluate(() => {
        const all = [
          document.documentElement,
          ...document.querySelectorAll(
            ".filters,.rangeMenu[open] .quickRanges,.trendArea,.plot,.counts,.details,.details .scroller,.details table,.periodDialog[open],.monthGrid,.tip",
          ),
        ];
        const result = all
          .filter((n) => n.clientWidth && n.scrollWidth > n.clientWidth + 1)
          .map(
            (n) =>
              n.tagName +
              "." +
              n.className +
              " " +
              n.scrollWidth +
              "/" +
              n.clientWidth,
          );
        const plots = Array.from(document.querySelectorAll(".plot"), (n) =>
          n.getBoundingClientRect(),
        );
        if (
          plots.length !== 2 ||
          plots[0].bottom > plots[1].top ||
          plots[0].width !== plots[1].width ||
          document.querySelector(".trendHeader button")
        )
          result.push("layout");
        const centers = Array.from(
          document.querySelectorAll(".chart .axisLabel"),
          (n) => n.x.baseVal[0].value,
        );
        if (
          !centers.length ||
          centers.some(
            (x, i) =>
              i > 1 &&
              Math.abs(x - centers[i - 1] - (centers[1] - centers[0])) > 0.1,
          )
        )
          result.push("axis rhythm");
        const hits = Array.from(document.querySelectorAll(".hit"), (n) =>
          n.getBoundingClientRect(),
        );
        for (const label of document.querySelectorAll(".axisLabel")) {
          const box = label.getBoundingClientRect();
          if (
            !hits.some(
              (hit) =>
                Math.abs(hit.left + hit.width / 2 - box.left - box.width / 2) <
                1,
            )
          )
            result.push("tick not centered");
        }
        for (const chart of document.querySelectorAll(".plot .chart")) {
          for (const kind of ["axisLabel", "value"]) {
            const labels = Array.from(chart.querySelectorAll("." + kind), (n) =>
              n.getBoundingClientRect(),
            );
            if (
              labels.some(
                (r, i) =>
                  i > 0 &&
                  labels[i - 1].right > r.left + 0.01 &&
                  labels[i - 1].bottom > r.top &&
                  labels[i - 1].top < r.bottom,
              )
            )
              result.push(kind);
          }
        }
        return result;
      });
      assert.deepEqual(problems, [], "width " + width + " " + problems);
    }
    for (const width of [1360, 1024, 901, 768, 600, 480, 390, 320]) {
      await checkLayout(width);
      if ([1360, 390].includes(width)) {
        for (const name of ["counts", "details"])
          await el("." + name).screenshot({
            path: artifact(name + width + ".png"),
          });
        await open();
        await checkLayout(width);
        await el(".quickRanges").screenshot({
          path: artifact("relative" + width + ".png"),
        });
        assert.equal(
          await el(".quickRanges")
            .getByText(/20[0-9]{2} год/)
            .count(),
          0,
        );
        await preset("Свой период");
        await el(".periodDialog").screenshot({
          path: artifact("period" + width + ".png"),
        });
        await click(".cancelPeriod");
      }
    }
    await checkLayout(1360);
    if (await el(".plot:not([data-unit=day])").count()) {
      await el(".hit").first().click();
      await el(".trendZoom button").click();
      await count(begin, to);
    }
    await open();
    await preset("Последние 30 дней");
    await p.waitForURL(/period=last_30_days/);
    const getInput = (key) => el(".periodDialog input[name=" + key + "]");
    await click(".calendarToggle");
    const end = await getInput("to").inputValue();
    const start = await getInput("from").inputValue();
    assert.equal((Date.parse(end) - Date.parse(start)) / 86400000, 29);
    assert.equal(
      end,
      await p.evaluate(() => {
        const d = new Date();
        return new Date(+d - d.getTimezoneOffset() * 60000)
          .toISOString()
          .slice(0, 10);
      }),
    );
    await click(".cancelPeriod");
    if (rows.some((r) => r.date >= start && r.date <= end)) {
      await count(start, end);
      await p.mouse.move(1, 1);
      await el(".counts").screenshot({ path: artifact("daily.png") });
      assert.equal(
        await el(
          ".chart linearGradient, .chart radialGradient, .barStack rect[rx]",
        ).count(),
        0,
      );
      for (const tone of ["positive", "neutral", "negative"]) {
        const fills = await el(
          ".toneBar ." +
            tone +
            ",.counts .key ." +
            tone +
            ",.chart ." +
            tone +
            ",.details .key ." +
            tone,
        ).evaluateAll((ns) =>
          ns.map((n) =>
            n instanceof SVGElement
              ? getComputedStyle(n).fill
              : getComputedStyle(n).backgroundColor,
          ),
        );
        assert.deepEqual([...new Set(fills)], [fills[0]], tone);
      }
      const lastDate = rows
        .filter((r) => r.date >= start && r.date <= end)
        .map((r) => r.date)
        .sort()
        .at(-1);
      const slots = (Date.parse(lastDate) - Date.parse(start)) / 86400000 + 1;
      assert.equal(await el(".hit").count(), slots);
      assert.equal(await el(".areaHit").count(), slots);
      assert.doesNotMatch(
        await el(".hit").last().getAttribute("aria-label"),
        /Нет данных/,
      );
      assert.equal(await getInput("to").inputValue(), end);
      await checkLayout(1360);
      assert.equal(await el(".plot").first().locator(".axisLabel").count(), 0);
      const k = await el(".hit").evaluateAll((nodes) =>
        nodes.findIndex(
          (n) =>
            !n.ariaLabel.includes("Нет данных") &&
            !n.ariaLabel.includes(", 0 оценок"),
        ),
      );
      await el(".areaHit").nth(k).hover();
      await el(".tip").waitFor();
      assert.equal(await el(".trendCursor").count(), 2);
      assert.match(await el(".tip").innerText(), /%/);
      await el(".counts").screenshot({ path: artifact("hover.png") });
      await el(".hit").first().focus();
      await p.keyboard.press("ArrowRight");
      assert.ok(
        await el(".hit")
          .nth(1)
          .evaluate((n) => n === document.activeElement),
      );
      await p.keyboard.press("Escape");
      assert.equal(await el(".tip").count(), 0);
      await el(".hit")
        .nth(1)
        .evaluate((n) => n.blur());
      for (const width of [1360, 1024, 901, 768, 600, 480, 390, 320]) {
        await checkLayout(width);
        if ([390, 1024].includes(width))
          await el(".counts").screenshot({
            path: artifact("daily" + width + ".png"),
          });
      }
      await checkLayout(1360);
      await el(".details tr[data-topic] a").first().click();
      await p.waitForURL(/#reviews.*period=last_30_days/);
      await p.reload();
      await el(".search h2").waitFor();
      assert.equal(
        await el(".rangeMenu summary span").innerText(),
        "Последние 30 дней",
      );
      await el("a.back").first().click();
      await count(start, end);
    }
    await click(".calendarToggle");
    await getInput("from").fill("2026-03-10");
    await getInput("to").fill("2026-03-01");
    assert.ok(await el(".periodActions .primary").isDisabled());
    await click(".cancelPeriod");
    await open();
    await preset("Все данные");
    await count(begin, to);
    await click(".calendarToggle");
    await el(".monthGrid button").nth(12).click();
    await el(".monthGrid button").nth(9).click();
    assert.equal((await getInput("from").inputValue()).slice(-2), "10");
    assert.equal((await getInput("to").inputValue()).slice(-2), "13");
    await p.keyboard.press("Escape");
    await count(begin, to);
    await require("./registry.cjs")(p, rows);
    assert.deepEqual(issues, []);
    console.log(
      "OK · periods, totals, calendar, resize, 8 widths",
      rows.length,
      begin,
      to,
    );
  } catch (e) {
    await p.screenshot({ path: artifact("period-failed.png") });
    throw e;
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
