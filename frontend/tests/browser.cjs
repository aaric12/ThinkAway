// Run with an isolated test database and Chrome installed.
const { chromium } = require("playwright-core");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const assert = require("node:assert/strict");
const database = process.env.DATABASE_URL || process.env.TEST_DATABASE_URL;
function isolated() {
  try {
    const uri = new URL(database);
    const host = uri.searchParams.get("host") || uri.hostname;
    return /test/i.test(uri.pathname) &&
      (host.startsWith("/") || ["127.0.0.1", "localhost", "[::1]"].includes(host)) &&
      !["hostaddr", "service", "dbname"].some((key) => uri.searchParams.has(key)) &&
      uri.searchParams.getAll("host").length <= 1;
  } catch {
    return false;
  }
}
if ((process.env.THINKAWAY_DB || "default") !== "default" || !isolated()) {
  throw new Error("Set DATABASE_URL to a local test database in a fresh shell");
}
const base = "http://127.0.0.1:18761";
let server;

async function start() {
  server = spawn(
    "python",
    ["-m", "uvicorn", "app.main:app", "--no-access-log", "--port", "18761"],
    {
      stdio: "inherit",
      env: {
        ...process.env,
        DATABASE_URL: database,
        PYTHON_DOTENV_DISABLED: "1",
        GROQ_API_KEY: "",
        LANGSMITH_API_KEY: "",
        USE_MOCK_DATA: "true",
        LLM_PROVIDER: "openai",
        MCP_TRANSPORT: "stdio",
        SERPAPI_KEY: "",
        OPENAI_API_KEY: "",
        LANGSMITH_TRACING: "false",
      },
    },
  );
  for (let i = 0; i < 100; i++) {
    await new Promise((resolve) => setTimeout(resolve, 200));
    assert.equal(server.exitCode, null);
    if (
      await fetch(base + "/health")
        .then((r) => r.ok)
        .catch(() => false)
    )
      return;
  }
  throw Error("Startup failed");
}
async function stop() {
  if (server && server.exitCode === null && server.kill("SIGTERM"))
    await once(server, "exit");
}
async function test() {
  await start();
  const browser = await chromium.launch({ channel: "chrome" });
  try {
    const p = await browser.newPage({ viewport: { width: 360, height: 780 } });
    p.setDefaultTimeout(8000);
    p.on("pageerror", (e) => console.error(e.message));
    p.on("console", (msg) => {
      if (msg.type() === "error") console.error(msg.text().slice(0, 160));
    });
    await p.goto(base);
    assert.equal(
      await p.title(),
      "ThinkAway · Multi-Agent AI Travel Planning Platform",
    );
    assert.equal(await p.innerText(".wordmark"), "ThinkAway");
    assert.equal(await p.textContent("h1"), "Think smart. Get away.");
    assert.equal(
      await p
        .locator("header .wordmark")
        .evaluate((el) => getComputedStyle(el).color),
      "rgb(255, 255, 255)",
    );
    assert.equal(
      await p
        .locator("header .wordmark span")
        .evaluate((el) => getComputedStyle(el).color),
      "rgb(120, 184, 255)",
    );
    assert.equal(
      await p
        .locator("body")
        .evaluate((el) => getComputedStyle(el).backgroundColor),
      "rgb(234, 241, 250)",
    );
    const review = async (name) => {
      for (const width of [1440, 1180, 820, 360]) {
        await p.setViewportSize({ width, height: 850 });
        await p.evaluate(() => document.fonts.ready);
        await p.evaluate(
          () =>
            new Promise((resolve) =>
              requestAnimationFrame(() =>
                requestAnimationFrame(() => resolve(true)),
              ),
            ),
        );
        assert(
          await p.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          name + " overflow " + width,
        );
        if (process.env.REVIEW_DIR)
          await p.screenshot({
            path: process.env.REVIEW_DIR + "/" + name + width + ".png",
          });
      }
    };
    await review("home");
    const email = crypto.randomUUID() + "@example.org";
    let password = crypto.randomUUID().slice(0, 12);
    async function boundaries(name) {
      const field = p.locator("input[name=" + name + "]");
      for (const size of [5, 6, 12, 13]) {
        await field.fill(crypto.randomUUID().slice(0, size));
        assert.equal(await field.evaluate(el => el.checkValidity()), size === 6 || size === 12);
      }
    }
    async function submit(text) {
      await p.fill("#query", text);
      await p.press("#query", "Control+Enter");
    }
    async function credentials() {
      await p.fill("input[name=email]", email);
      await p.fill("input[name=password]", password);
      await p.click("form .primary");
    }
    await submit("Plan a trip");
    await p.waitForURL("**/login");
    await p.click(".text-link");
    await p.fill("[name=name]", "Ari");
    await boundaries("password");
    await credentials();
    await p.getByText("Where would you like to go?", { exact: true }).waitFor();
    assert.equal(await p.evaluate(() => sessionStorage.getItem("thinkaway.prompt")), null);
    await submit("Goa");
    await p.getByText(/Which city/).waitFor();
    await submit("Delhi");
    await p.waitForSelector("#draft");
    assert.equal(await p.locator("#draft dl dt").count(), 6);
    await p.waitForSelector(".recharts-bar-rectangle");
    await p.evaluate(() => window.scrollTo(0, 0));
    await review("planner");
    await stop();
    await start();
    await p.reload();
    await p.waitForSelector("#draft");
    await p.goto(base + "/dashboard");
    await p.getByText("Continue Planning").click();
    await p.waitForSelector("#draft");
    await p.fill(
      "#feedback",
      "more beaches, fewer temples <img src=x onerror=alert(1)>",
    );
    await p.click("#revise");
    await p.getByText("Revision 1 of 3").waitFor();
    await p.getByText("Jump to daily itinerary").click();
    await p.waitForSelector("#days");
    assert.equal(await p.locator(".markdown img").count(), 0);
    await p.click("#approve");
    await p.waitForSelector("#result");
    assert(await p.evaluate(() => document.documentElement.scrollWidth <= 360));
    for (const label of ["Simulated flight prices", "Simulated hotel prices", "Simulated weather", "local cost estimates"]) {
      assert((await p.innerText("#result")).includes(label));
      assert((await p.textContent("#print-plan")).includes(label));
    }
    const download = p.waitForEvent("download");
    await p.click("#pdf");
    const pdf = await download;
    assert.match(
      pdf.suggestedFilename(),
      /^ThinkAway_Goa_\d{4}-\d\d-\d\d.pdf$/,
    );
    const bytes = require("node:fs").readFileSync(await pdf.path());
    assert.equal(bytes.subarray(0, 5).toString(), "%PDF-");
    if (process.env.REVIEW_DIR)
      require("node:fs").writeFileSync(
        process.env.REVIEW_DIR + "/plan.pdf",
        bytes,
      );
    assert(bytes.length > 20000);
    assert(bytes.includes("/Title (ThinkAway travel plan)"));
    assert(bytes.includes("/Author (ThinkAway)"));
    assert.match(
      bytes.toString("latin1"),
      /MediaBox\s*\[0(?:\.0*)? 0(?:\.0*)? 595\.\d+ 841\.\d+/,
    );
    console.log("PDF bytes", bytes.length);
    await p.click("#reset");
    await p.waitForSelector("#query");
    await submit("Write a Python sorting function");
    await p.getByText(/I can only help/).waitFor();
    await p.getByText("Goa getaway").click();
    await p.click(".prompt .primary");
    await p.waitForSelector("#draft");
    assert.equal(await p.locator("#draft .day h2").count(), 4);
    await p.click("#approve");
    await p.waitForSelector("#result");
    const full = p.waitForEvent("download");
    await p.click("#pdf");
    assert(await (await full).path());
    await p.click("#reset");
    await p.waitForSelector("#query");
    await submit("Find a flight from Dehradun to Mumbai.");
    await p.waitForSelector("#result");
    for (const selector of ["#result", "#print-plan"]) {
      const content = await p.textContent(selector);
      assert.match(content, /Dehradun \(DED\) → Mumbai/);
      assert.match(content, /DED → BOM/);
      assert.doesNotMatch(content, /DEL → BOM/);
    }
    await p.click("#reset");
    await p.waitForSelector("#query");
    await submit("Find flights from Bhilai to Bengaluru.");
    await p.getByText(/Which departure airport/).waitFor();
    await p.reload();
    await p.getByText(/Which departure airport/).waitFor();
    await submit("Raipur");
    await p.waitForSelector("#result");
    assert.equal(await p.innerText('[role="status"]'), "Your flight options are ready.");
    for (const selector of ["#result", "#print-plan"]) {
      const content = await p.textContent(selector);
      assert.match(content, /Bhilai/);
      assert.match(content, /RPR → BLR/);
      assert.doesNotMatch(content, /Practical tips|Daily itinerary|mid style/);
    }
    await p.click("#reset");
    await p.waitForSelector("#query");
    await p.route("**/api/plan", (route) => route.abort(), { times: 1 });
    await submit("Weather in Manali next week");
    await p.getByText("Retry").click();
    await p.waitForSelector("#result");
    assert.match(await p.innerText("#result"), /Weather/);
    assert.equal(await p.locator("#result .chart").count(), 0);
    assert(!/Accommodation|Flights/.test(await p.innerText("#result")));
    await p.goto(base + "/dashboard");
    await p.waitForSelector(".stats");
    await review("dashboard");
    await p.getByText("View all").click();
    await p.getByLabel("Filter trips").waitFor();
    await p.waitForSelector(".trip");
    const count = await p.locator(".trip").count();
    assert(count >= 5);
    await p.getByText("View Trip").first().click();
    await p.waitForSelector("#result");
    await p.goBack();
    p.once("dialog", (dialog) => dialog.accept());
    await p.locator(".trash").first().click();
    await p.waitForFunction(
      (n) => document.querySelectorAll(".trip").length === n - 1,
      count,
    );
    await p.click(".toggle");
    await p.getByText("Account settings").click();
    await p.fill("[name=name]", "Ari Test");
    await p.click("form .primary");
    await p.getByText("Your name has been updated.").waitFor();
    await boundaries("new_password");
    await p.fill("[name=current_password]", password);
    password = crypto.randomUUID().slice(0, 6);
    await p.fill("[name=new_password]", password);
    await p.getByRole("button", { name: "Change password" }).click();
    await p.getByText("Password updated.").waitFor();
    await p.click(".toggle");
    await p.getByText("Log out").click();
    await p.waitForURL(base + "/");
    await p.goto(base + "/trips");
    await p.waitForURL("**/login");
    await credentials();
    await p.waitForSelector(".trip");
    assert.equal(await p.locator(".trip").count(), count - 1);
    console.log("Browser flow passed");
  } finally {
    await browser.close();
  }
}
test()
  .finally(stop)
  .catch((e) => {
    console.error(e.message);
    process.exitCode = 1;
  });
