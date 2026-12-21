import { expect, test } from "@playwright/test";

test("authenticated dashboard renders the interactive 3D city", async ({ page }) => {
  await page.route("http://127.0.0.1:8000/**", async route => {
    const url = new URL(route.request().url());
    const path = url.pathname;
    if (path === "/api/v1/auth/login") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          access_token: "browser-e2e-token",
          token_type: "bearer",
          user: {
            id: "00000000-0000-4000-8000-000000000001",
            email: "browser-e2e@example.test",
            created_at: new Date().toISOString(),
            email_verified: true,
          },
        }),
      });
      return;
    }
    if (path === "/api/v1/agents") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([
          {
            id: "00000000-0000-4000-8000-000000000101",
            name: "Researcher",
            role: "researcher",
            model_provider: "ollama",
            model_name: "tinyllama",
            permissions: {},
            status: "running",
            created_at: new Date().toISOString(),
          },
          {
            id: "00000000-0000-4000-8000-000000000102",
            name: "Analyst",
            role: "analyst",
            model_provider: "ollama",
            model_name: "tinyllama",
            permissions: {},
            status: "running",
            created_at: new Date().toISOString(),
          },
        ]),
      });
      return;
    }
    if (path === "/api/v1/model-providers") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([{
          provider_id: "ollama",
          display_name: "Ollama",
          connection_type: "local",
          supports_model_discovery: true,
          requires_user_credentials: false,
        }]),
      });
      return;
    }
    if (path === "/api/local-devices" && route.request().method() === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([]),
      });
      return;
    }
    if (path === "/api/v1/provider-connections" && route.request().method() === "POST") {
      await route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({
          id: "00000000-0000-4000-8000-000000000301",
          name: "Browser test API",
          provider_id: "openai-compatible",
          endpoint_url: "https://models.provider.example/v1",
          configured: true,
          masked_suffix: "••••1234",
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
        }),
      });
      return;
    }
    if (path === "/api/v1/provider-connections") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([]),
      });
      return;
    }
    if (path === "/api/v1/provider-connections/00000000-0000-4000-8000-000000000301/models") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          connection_id: "00000000-0000-4000-8000-000000000301",
          connected: true,
          models: [{ name: "vendor/large-model", parameter_size: "405B", context_length: 262144 }],
        }),
      });
      return;
    }
    if (path === "/api/v1/agents/00000000-0000-4000-8000-000000000101/model" && route.request().method() === "PUT") {
      const body = route.request().postDataJSON() as { model_name: string; provider_connection_id: string };
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          id: "00000000-0000-4000-8000-000000000101",
          name: "Researcher",
          role: "researcher",
          model_provider: "openai-compatible",
          model_name: body.model_name,
          provider_connection_id: body.provider_connection_id,
          permissions: {},
          status: "running",
          created_at: new Date().toISOString(),
        }),
      });
      return;
    }
    if (path === "/api/v1/model-providers/ollama/models") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ connected: false, models: [] }),
      });
      return;
    }
    if (path === "/api/v1/activity") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([
          {
            id: "00000000-0000-4000-8000-000000000201",
            agent_id: "00000000-0000-4000-8000-000000000101",
            event_type: "task.failed",
            title: "Research task failed",
            detail: "The research provider returned an error.",
            created_at: new Date().toISOString(),
          },
          {
            id: "00000000-0000-4000-8000-000000000202",
            agent_id: "00000000-0000-4000-8000-000000000102",
            event_type: "task.completed",
            title: "Analysis task completed",
            detail: "The analysis was saved successfully.",
            created_at: new Date().toISOString(),
          },
        ]),
      });
      return;
    }
    if (path === "/api/v1/usage") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          usage_date_utc: "2026-12-21",
          run_units_used: 3,
          run_units_limit: 100,
          run_units_remaining: 97,
          active_tasks: 0,
          active_task_limit: 5,
        }),
      });
      return;
    }
    if (path === "/api/v1/usage/analytics") {
      const days = Number(new URL(route.request().url()).searchParams.get("days") || "30");
      const today = new Date("2026-12-21T00:00:00Z");
      const daily = Array.from({ length: days }, (_, index) => {
        const date = new Date(today);
        date.setUTCDate(today.getUTCDate() - (days - index - 1));
        return {
          date: date.toISOString().slice(0, 10),
          tasks: 0,
          reported_tasks: 0,
          prompt_tokens: 0,
          completion_tokens: 0,
          total_tokens: 0,
          by_model: {},
          cost_estimate_usd: 0,
          cost_estimate_status: "estimated_from_configured_provider_rates",
        };
      });
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ days, from: daily[0].date, to: daily[daily.length - 1].date, daily, agents: [] }),
      });
      return;
    }
    if (path === "/api/v1/activity/stream") {
      await route.fulfill({ status: 200, contentType: "text/event-stream", body: "event: ping\ndata: {}\n\n" });
      return;
    }
    await route.fulfill({
      status: 404,
      contentType: "application/json",
      body: JSON.stringify({ detail: "Not available in the isolated browser smoke test" }),
    });
  });

  await page.goto("/");
  await page.getByLabel("EMAIL ADDRESS").fill("browser-e2e@example.test");
  await page.getByLabel("PASSWORD").fill("browser-e2e-password");
  await page.getByRole("button", { name: /sign in/i }).click();

  await expect(page.getByText("Interactive city")).toBeVisible();
  await expect(page.getByText("Choose how you want to connect.")).toBeVisible();
  await page.getByRole("button", { name: /Other API/ }).click();
  await expect(page.getByText("Local setup and advanced API options")).toBeVisible();
  await page.getByLabel("Connection name").fill("Browser test API");
  await page.getByLabel("HTTPS API endpoint").fill("https://models.provider.example/v1");
  await page.getByLabel("Custom API key").fill("browser-test-key");
  await page.getByRole("button", { name: "Connect and discover models" }).click();
  await expect(page.getByText("Browser test API", { exact: true })).toBeVisible();
  const researcherModel = page.getByLabel("Model for Researcher");
  await expect(researcherModel).toBeVisible();
  await researcherModel.selectOption("vendor/large-model");
  await expect(page.getByText("Model vendor/large-model connected to Researcher.")).toBeVisible();
  await expect(page.getByText("Needs attention", { exact: true }).first()).toBeVisible();
  const canvas = page.locator("canvas").first();
  await expect(canvas).toBeVisible({ timeout: 30_000 });
  await page.screenshot({ path: "test-results/agent-city-dashboard.png", fullPage: true });
});
