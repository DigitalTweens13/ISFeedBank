const assert = require("node:assert/strict");

// Invoked from periods.cjs on the isolated dataset after selecting all dates.
module.exports = async function verifyRegistry(p, rows) {
  const el = (s) => p.locator(s);
  const head = el(".sortHeader");
  const sortState = () => el("th[aria-sort]").getAttribute("aria-sort");
  const values = (col) =>
    el("tr[data-topic]").evaluateAll(
      (rs, i) =>
        rs.map((r) =>
          i
            ? Number(r.cells[i].innerText.replace(/\s/g, ""))
            : r.cells[i].innerText,
        ),
      col,
    );
  const count = async (n) =>
    p.waitForFunction(
      (n) =>
        parseInt(
          document.querySelector(".search h2")?.innerText.replace(/\s/g, ""),
        ) === n,
      n,
    );
  const choose = (key, value) =>
    el('.registryFilters select[name="' + key + '"]').selectOption(value);
  const original = await values(0);
  const checkReset = async () => {
    assert.equal(await el("th[aria-sort]").count(), 0);
    assert.deepEqual(await values(0), original);
    assert.equal(await el(".mobileSort select").inputValue(), "");
  };
  await checkReset();
  const choices = (key) =>
    el('select[name="' + key + '"] option').evaluateAll((opts) =>
      opts
        .map((o) => o.value)
        .filter(Boolean)
        .sort(),
    );
  const unique = (values) => [...new Set(values)].sort();
  for (const i of [0, 1, 2, 3, 4]) {
    for (let j = 0; j < 2; j++) {
      await head.nth(i).click();
      const result = await values(i);
      const asc = j === 0;
      assert.equal(await sortState(), asc ? "ascending" : "descending");
      const expected = [...result].sort((a, b) =>
        i
          ? a - b
          : a.localeCompare(b, "ru", { numeric: true, sensitivity: "base" }),
      );
      assert.deepEqual(result, asc ? expected : expected.reverse());
    }
    await head.nth(i).click();
    await checkReset();
  }
  await p.setViewportSize({ width: 390, height: 900 });
  await el(".mobileSort select").selectOption("positive");
  assert.equal(await sortState(), "ascending");
  await el(".mobileSort button").click();
  assert.equal(await sortState(), "descending");
  await el(".mobileSort button").click();
  await checkReset();
  await p.reload();
  await el("tr[data-topic]").first().waitFor();
  await checkReset();
  await p.setViewportSize({ width: 1360, height: 940 });
  await head.first().click();
  await head.nth(4).click();
  assert.equal(await sortState(), "ascending");
  await head.nth(4).click();
  const link = el('.toneLink[href*="tone=negative"]').first();
  const topic = new URLSearchParams(
    (await link.getAttribute("href")).split("?")[1],
  ).get("topic");
  const negatives = rows.filter((r) =>
    r.pairs.some((t) => t.topic_id === topic && t.sentiment === "negative"),
  );
  assert.equal(
    Number((await link.innerText()).replace(/\s/g, "")),
    negatives.length,
  );
  await link.click();
  await count(negatives.length);
  assert.equal(await el("[name=tone]").inputValue(), "negative");
  if (negatives.length > 8) {
    await el(".tips a").last().click();
    await p.waitForURL(/&p=2/);
    assert.equal(await el("[name=tone]").inputValue(), "negative");
  }
  assert.deepEqual(
    await choices("source"),
    unique(negatives.map((r) => r.source || "unknown")),
  );
  assert.deepEqual(
    await choices("rating"),
    unique(negatives.map((r) => String(r.rating ?? "none"))),
  );
  assert.deepEqual(
    await choices("topic"),
    unique(
      rows.flatMap((r) =>
        r.pairs
          .filter((t) => t.sentiment === "negative")
          .map((t) => t.topic_id),
      ),
    ),
  );
  const sample = negatives[0];
  await choose("source", sample.source || "unknown");
  await count(negatives.filter((r) => r.source === sample.source).length);
  assert.ok(!p.url().includes("&p="));
  await choose("rating", String(sample.rating ?? "none"));
  const selected = negatives.filter(
    (r) => r.source === sample.source && r.rating === sample.rating,
  );
  await count(selected.length);
  const text = sample.text.trim().slice(0, 6);
  await el("[name=search]").fill(text);
  await count(
    selected.filter((r) =>
      r.text.toLowerCase().includes(text.toLowerCase().trim()),
    ).length,
  );
  assert.ok(!p.url().includes(encodeURIComponent(text)));
  await el("[name=topic]").selectOption("");
  assert.equal(await el("[name=search]").inputValue(), text);
  assert.equal(await el("[name=tone]").inputValue(), "negative");
  await el("[name=topic]").selectOption(topic);
  await el("[name=search]").fill("");
  await count(selected.length);
  await p.reload();
  await count(selected.length);
  assert.equal(
    await el("[name=rating]").inputValue(),
    String(sample.rating ?? "none"),
  );
  const availableReasons = unique(
    selected.flatMap((r) =>
      r.decisions.filter((d) => d.topic_id === topic).map((d) => d.reason),
    ),
  );
  assert.deepEqual(await choices("outcome"), availableReasons);
  if (availableReasons.length) {
    const reason = availableReasons[0];
    await choose("outcome", reason);
    await count(
      selected.filter((r) =>
        r.decisions.some((d) => d.topic_id === topic && d.reason === reason),
      ).length,
    );
    assert.deepEqual(await choices("tone"), ["negative"]);
  } else {
    assert(await el("[name=outcome]").isDisabled());
  }
  await el(".registryFilters button").click();
  await count(
    rows.filter((r) => r.pairs.some((t) => t.topic_id === topic)).length,
  );
  await el(".back").click();
  await head.first().waitFor();
  assert.equal(await sortState(), "descending");
  assert.equal(
    await el("th[aria-sort] button").getAttribute("aria-label"),
    "Негативные",
  );
  console.log(
    "OK · topic sorting, tone drilldown, source, rating, outcome, paging, reload and reset",
  );
};
