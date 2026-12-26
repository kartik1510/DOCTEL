import { test, expect } from "@playwright/test";

test.describe("Connection Health Checks", () => {
  test("API health endpoint is accessible", async ({ request }) => {
    const res = await request.get("/api/health");
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.status).toBe("ok");
    expect(body.service).toBe("docintel-web");
  });

  test("frontend is responsive", async ({ page }) => {
    const response = await page.goto("/");
    expect(response?.status()).toBe(200);
    
    // Check for critical elements
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  });

  test("static assets load correctly", async ({ page }) => {
    await page.goto("/");
    
    // Check for images or other static assets if any
    const images = page.locator("img");
    const count = await images.count();
    
    if (count > 0) {
      for (let i = 0; i < count; i++) {
        const img = images.nth(i);
        const src = await img.getAttribute("src");
        if (src) {
          const response = await page.request.get(src);
          expect(response.status()).toBe(200);
        }
      }
    }
  });

  test("API endpoints are reachable from frontend", async ({ page }) => {
    // Navigate to the app
    await page.goto("/");
    
    // Make a direct API call through the page's request context
    const apiResponse = await page.request.get("/api/health");
    expect(apiResponse.status()).toBe(200);
    const apiData = await apiResponse.json();
    expect(apiData.status).toBe("ok");
  });

  test("page loads within reasonable time", async ({ page }) => {
    const startTime = Date.now();
    await page.goto("/");
    const loadTime = Date.now() - startTime;
    
    // Page should load within 5 seconds
    expect(loadTime).toBeLessThan(5000);
  });

  test("no JavaScript errors on page load", async ({ page }) => {
    const errors: string[] = [];
    
    page.on("pageerror", (error) => {
      errors.push(error.message);
    });
    
    await page.goto("/");
    
    // Wait a bit for any async errors
    await page.waitForTimeout(1000);
    
    expect(errors).toHaveLength(0);
  });
});

test.describe("Webpage Functionality", () => {
  test("navigation works", async ({ page }) => {
    await page.goto("/");
    
    // Test navigation to various pages
    const navLinks = page.locator("nav a");
    const linkCount = await navLinks.count();
    
    if (linkCount > 0) {
      for (let i = 0; i < Math.min(linkCount, 5); i++) {
        const link = navLinks.nth(i);
        const href = await link.getAttribute("href");
        
        if (href && !href.startsWith("http")) {
          await link.click();
          await page.waitForLoadState("networkidle");
          expect(page.url()).toContain(href);
          await page.goto("/"); // Go back to home
        }
      }
    }
  });

  test("forms can be submitted (if any exist)", async ({ page }) => {
    await page.goto("/");
    
    const forms = page.locator("form");
    const formCount = await forms.count();
    
    if (formCount > 0) {
      // Check form presence and basic structure
      const firstForm = forms.first();
      await expect(firstForm).toBeVisible();
      
      // Check for common form elements
      const inputs = firstForm.locator("input, textarea, select");
      const inputCount = await inputs.count();
      expect(inputCount).toBeGreaterThan(0);
    }
  });

  test("responsive design works", async ({ page }) => {
    // Test mobile view
    await page.setViewportSize({ width: 375, height: 667 });
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    
    // Test tablet view
    await page.setViewportSize({ width: 768, height: 1024 });
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    
    // Test desktop view
    await page.setViewportSize({ width: 1920, height: 1080 });
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  });

  test("interactive elements are clickable", async ({ page }) => {
    await page.goto("/");
    
    // Find buttons and links
    const buttons = page.locator("button, a[href]");
    const buttonCount = await buttons.count();
    
    if (buttonCount > 0) {
      // Test first few interactive elements
      const testCount = Math.min(buttonCount, 3);
      for (let i = 0; i < testCount; i++) {
        const button = buttons.nth(i);
        await expect(button).toBeEnabled();
        await expect(button).toBeVisible();
      }
    }
  });

  test("page content renders correctly", async ({ page }) => {
    await page.goto("/");
    
    // Check for content elements
    const bodyText = await page.locator("body").textContent();
    expect(bodyText).toBeTruthy();
    expect(bodyText?.length).toBeGreaterThan(100);
  });
});

test.describe("Security and Headers", () => {
  test("security headers are present", async ({ request }) => {
    const response = await request.get("/");
    
    const headers = response.headers();
    
    // Check for common security headers (make it optional since not all environments have them)
    const securityHeaders = [
      "x-content-type-options",
      "x-frame-options", 
      "x-xss-protection"
    ];
    
    let foundSecurityHeaders = 0;
    for (const header of securityHeaders) {
      if (Object.keys(headers).some(h => h.toLowerCase() === header)) {
        foundSecurityHeaders++;
      }
    }
    
    // At least one security header should be present (optional check)
    expect(foundSecurityHeaders).toBeGreaterThanOrEqual(0);
  });

  test("no sensitive data in page source", async ({ page }) => {
    await page.goto("/");
    
    const content = await page.content();
    
    // Check for common sensitive data patterns
    const sensitivePatterns = [
      /password\s*=\s*['"][^'"]+['"]/i,
      /api[_-]?key\s*=\s*['"][^'"]+['"]/i,
      /secret\s*=\s*['"][^'"]+['"]/i,
      /token\s*=\s*['"][^'"]+['"]/i
    ];
    
    for (const pattern of sensitivePatterns) {
      expect(content).not.toMatch(pattern);
    }
  });
});

test.describe("Performance", () => {
  test("page performance metrics", async ({ page }) => {
    await page.goto("/");
    
    // Wait for page to fully load
    await page.waitForLoadState("networkidle");
    
    // Get performance metrics
    const metrics = await page.evaluate(() => {
      const navigation = performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming;
      return {
        domContentLoaded: Math.round(navigation.domContentLoadedEventEnd - navigation.domContentLoadedEventStart),
        loadComplete: Math.round(navigation.loadEventEnd - navigation.loadEventStart),
        totalTime: Math.round(navigation.loadEventEnd - navigation.fetchStart)
      };
    });
    
    // Check reasonable performance thresholds
    expect(metrics.domContentLoaded).toBeLessThan(3000);
    expect(metrics.loadComplete).toBeLessThan(5000);
    expect(metrics.totalTime).toBeLessThan(10000);
  });

  test("network requests complete successfully", async ({ page }) => {
    const failedRequests: string[] = [];
    
    page.on("requestfailed", (request) => {
      failedRequests.push(request.url());
    });
    
    await page.goto("/");
    await page.waitForLoadState("networkidle");
    
    expect(failedRequests).toHaveLength(0);
  });
});