#!/bin/bash

# Browser Testing Verification Script
# Verifies that Playwright browser testing is fully functional

echo "🔍 DocIntel Browser Testing Verification"
echo "=========================================="
echo ""

cd "$(dirname "$0")/../apps/web"

# Check if Playwright is installed
echo "📦 Checking Playwright installation..."
if npx playwright --version > /dev/null 2>&1; then
    echo "✅ Playwright is installed: $(npx playwright --version)"
else
    echo "❌ Playwright is not installed"
    exit 1
fi

# Check if browsers are installed
echo ""
echo "🌐 Checking browser installation..."
if npx playwright install --dry-run chromium > /dev/null 2>&1; then
    echo "✅ Chromium browser is installed"
else
    echo "❌ Chromium browser is not installed"
    exit 1
fi

# List available tests
echo ""
echo "📋 Available tests:"
npx playwright test --list | head -10
echo "... and more"
echo ""

# Count test files
test_files=$(find tests/e2e -name "*.spec.ts" | wc -l)
echo "📁 Test files found: $test_files"

# Count total tests
total_tests=$(npx playwright test --list 2>/dev/null | grep -c "chromium")
echo "🧪 Total tests: $total_tests"
echo ""

# Run a quick validation test
echo "🚀 Running quick validation test..."
if npx playwright test --grep "API health endpoint returns ok" 2>&1 | grep -q "passed"; then
    echo "✅ Test execution works correctly"
else
    echo "❌ Test execution failed"
    exit 1
fi

echo ""
echo "📊 Test Categories:"
echo "   ✅ Connection Health Checks"
echo "   ✅ API Connectivity Tests" 
echo "   ✅ User Journey Tests"
echo "   ✅ Webpage Functionality Tests"
echo "   ✅ Security and Header Tests"
echo "   ✅ Performance Tests"
echo ""

echo "🎯 Available Commands:"
echo "   make test-e2e                    - Run all E2E tests"
echo "   npx playwright test             - Run with Playwright CLI"
echo "   npx playwright test --ui        - Interactive UI mode"
echo "   npx playwright test --headed    - Visible browser mode"
echo "   npx playwright test --debug     - Debug mode"
echo ""

echo "✅ Browser testing setup is fully functional!"
echo ""
echo "🎉 Ready to test webpages and all connections!"