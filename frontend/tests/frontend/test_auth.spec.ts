import { test, expect } from '@playwright/test';

test.describe('Authentication Flows', () => {

  test('Successful local login redirects to chat', async ({ page }) => {
    // Navigate to login page
    await page.goto('/login');

    // Fill in credentials
    await page.fill('input[name="email"]', 'admin@tenant.com');
    await page.fill('input[name="password"]', 'SuperSecret123!');

    // Submit form
    await page.click('button[type="submit"]');

    // Wait for redirect to the chat app
    await page.waitForURL('/chat');

    // Assert we landed on the chat composer, not still on /login
    const composer = page.getByPlaceholder(/Message Enterprise AI|Select a knowledge space/);
    await expect(composer).toBeVisible();
  });

  test('Failed login shows error message', async ({ page }) => {
    await page.goto('/login');

    await page.fill('input[name="email"]', 'admin@tenant.com');
    await page.fill('input[name="password"]', 'wrongpassword');
    await page.click('button[type="submit"]');

    const errorMessage = page.locator('text=Invalid credentials');
    await expect(errorMessage).toBeVisible();
  });

  test('SSO button redirects to the backend OIDC login route', async ({ page }) => {
    await page.goto('/login');

    // The login page navigates the whole tab via window.location.href to
    // /api/v1/auth/oidc/{provider}/login — assert on the resulting navigation
    // rather than an intercepted fetch/XHR request.
    const [request] = await Promise.all([
      page.waitForRequest((req) => req.url().includes('/auth/oidc/azure/login')),
      page.click('button:has-text("Azure AD")'),
    ]);

    expect(request.url()).toContain('/auth/oidc/azure/login');
  });

});
