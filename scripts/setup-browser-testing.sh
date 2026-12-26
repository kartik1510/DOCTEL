#!/bin/bash

# DocIntel - Browser Testing Setup Script
# Sets up and runs Playwright browser tests

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WEB_DIR="$SCRIPT_DIR/../apps/web"

cd "$WEB_DIR"

echo "🔧 DocIntel Browser Testing Setup"
echo "=================================="
echo ""

# Check if Playwright is installed
if ! pnpm list @playwright/test > /dev/null 2>&1; then
    echo "❌ Playwright is not installed. Installing..."
    pnpm add -D @playwright/test
fi

# Install Playwright browsers
echo "📦 Installing Playwright browsers..."
npx playwright install chromium

echo ""
echo "✅ Browser testing setup complete!"
echo ""
echo "📝 Available test commands:"
echo "   make test-e2e              - Run all E2E tests"
echo "   cd apps/web && pnpm test:e2e  - Run E2E tests directly"
echo "   cd apps/web && npx playwright test  - Run with Playwright CLI"
echo ""
echo "🔍 Test files:"
echo "   - tests/e2e/home.spec.ts (Basic homepage tests)"
echo "   - tests/e2e/connection.spec.ts (Connection & performance tests)"
echo "   - tests/e2e/api-connectivity.spec.ts (API connectivity tests)"
echo "   - tests/e2e/user-journeys.spec.ts (User journey tests)"
echo ""
echo "🚀 To run tests:"
echo "   make test-e2e"
echo ""
echo "📊 To run tests with UI (interactive mode):"
echo "   cd apps/web && npx playwright test --ui"
echo ""
echo "📺 To run tests with headed mode (visible browser):"
echo "   cd apps/web && npx playwright test --headed"
echo ""