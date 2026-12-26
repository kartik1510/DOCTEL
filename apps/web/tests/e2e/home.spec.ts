import { test, expect } from "@playwright/test";

test("home page renders", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveTitle(/DocIntel/);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
});

test("API health endpoint returns ok", async ({ request }) => {
  const res = await request.get("/api/health");
  expect(res.status()).toBe(200);
  const body = await res.json();
  expect(body.status).toBe("ok");
  expect(body.service).toBe("docintel-web");
});

test("landing page shows primary call to action", async ({ page }) => {
  await page.goto("/");
  const signIn = page.getByRole("link", { name: /sign in/i }).first();
  await expect(signIn).toBeVisible();
});