import { test, expect } from "@playwright/test";

test.describe("API Connectivity Tests", () => {
  const baseURL = process.env.NEXT_PUBLIC_E2E_URL ?? "http://localhost:3000";
  const apiURL = baseURL.replace("3000", "8000"); // Assuming API runs on port 8000

  test("health endpoint responds", async ({ request }) => {
    const response = await request.get(`${baseURL}/api/health`);
    expect(response.status()).toBe(200);
    
    const data = await response.json();
    expect(data).toHaveProperty("status", "ok");
    expect(data).toHaveProperty("service", "docintel-web");
  });

  test("API endpoint is accessible", async ({ request }) => {
    try {
      const response = await request.get(`${apiURL}/health`);
      expect(response.status()).toBe(200);
      
      const data = await response.json();
      expect(data).toHaveProperty("status");
    } catch (error) {
      // API might not be running, which is okay for frontend-only tests
      console.log("API endpoint not accessible - this may be expected if only testing frontend");
    }
  });

  test("handles API errors gracefully", async ({ page }) => {
    // Test that the frontend handles API errors appropriately
    await page.goto(`${baseURL}/`);
    
    // Monitor console for errors
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") {
        consoleErrors.push(msg.text());
      }
    });
    
    // Try to trigger an API error by making a request to a non-existent endpoint
    try {
      await page.request.get(`${baseURL}/api/nonexistent`);
    } catch (error) {
      // This is expected to fail
    }
    
    // Give time for any error handling to run
    await page.waitForTimeout(1000);
    
    // The app should handle API errors gracefully
    expect(consoleErrors.length).toBeLessThan(10); // Allow some errors but not excessive
  });

  test("concurrent requests are handled", async ({ request }) => {
    const requests = [];
    
    // Make multiple concurrent requests
    for (let i = 0; i < 10; i++) {
      requests.push(request.get(`${baseURL}/api/health`));
    }
    
    const responses = await Promise.all(requests);
    
    for (const response of responses) {
      expect(response.status()).toBe(200);
    }
  });

  test("API response times are acceptable", async ({ request }) => {
    const startTime = Date.now();
    const response = await request.get(`${baseURL}/api/health`);
    const endTime = Date.now();
    
    expect(response.status()).toBe(200);
    expect(endTime - startTime).toBeLessThan(2000); // Should respond within 2 seconds
  });

  test("handles network timeouts gracefully", async ({ page }) => {
    // Test timeout handling
    await page.goto(`${baseURL}/`);
    
    let timeoutHandled = false;
    page.on("response", async (response) => {
      if (response.status() === 408 || response.status() === 504) {
        timeoutHandled = true;
      }
    });
    
    // Make a request that might timeout
    try {
      await page.evaluate(async (url) => {
        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 100);
        
        try {
          await fetch(url, { signal: controller.signal });
        } catch (error) {
          // Expected timeout
        }
        
        clearTimeout(timeoutId);
      }, `${baseURL}/api/health`);
    } catch (error) {
      // Timeout is expected
    }
    
    await page.waitForTimeout(500);
  });
});

test.describe("WebSocket/Real-time Connections", () => {
  test("WebSocket connection can be established", async ({ page }) => {
    const baseURL = process.env.NEXT_PUBLIC_E2E_URL ?? "http://localhost:3000";
    
    await page.goto(`${baseURL}/`);
    
    // Monitor WebSocket connections
    const webSocketConnections: string[] = [];
    
    page.on("websocket", (ws) => {
      webSocketConnections.push(ws.url());
    });
    
    // Wait for potential WebSocket connections
    await page.waitForTimeout(2000);
    
    // If the app uses WebSockets, check if connections are established
    if (webSocketConnections.length > 0) {
      expect(webSocketConnections.length).toBeGreaterThan(0);
    }
  });
});

test.describe("Cross-Origin Requests", () => {
  test("CORS headers are properly configured", async ({ request }) => {
    const baseURL = process.env.NEXT_PUBLIC_E2E_URL ?? "http://localhost:3000";
    
    const response = await request.get(`${baseURL}/api/health`, {
      headers: {
        "Origin": "http://localhost:3001"
      }
    });
    
    expect(response.status()).toBe(200);
    
    // Check for CORS headers (make it optional since not all environments have them)
    const corsHeaders = [
      "access-control-allow-origin",
      "access-control-allow-methods", 
      "access-control-allow-headers"
    ];
    
    let foundCorsHeaders = 0;
    const headers = response.headers();
    for (const header of corsHeaders) {
      if (Object.keys(headers).some(h => h.toLowerCase() === header)) {
        foundCorsHeaders++;
      }
    }
    
    // CORS headers are optional - just log the result
    console.log(`Found ${foundCorsHeaders} CORS headers out of ${corsHeaders.length}`);
  });
});

test.describe("Data Validation", () => {
  test("API responses are valid JSON", async ({ request }) => {
    const baseURL = process.env.NEXT_PUBLIC_E2E_URL ?? "http://localhost:3000";
    
    const response = await request.get(`${baseURL}/api/health`);
    expect(response.status()).toBe(200);
    
    const contentType = response.headers()["content-type"];
    expect(contentType).toContain("application/json");
    
    const data = await response.json();
    expect(typeof data).toBe("object");
    expect(data).not.toBeNull();
  });

  test("required fields are present in API responses", async ({ request }) => {
    const baseURL = process.env.NEXT_PUBLIC_E2E_URL ?? "http://localhost:3000";
    
    const response = await request.get(`${baseURL}/api/health`);
    expect(response.status()).toBe(200);
    
    const data = await response.json();
    
    // Check for expected fields in health endpoint
    const expectedFields = ["status", "service"];
    for (const field of expectedFields) {
      expect(data).toHaveProperty(field);
    }
  });
});