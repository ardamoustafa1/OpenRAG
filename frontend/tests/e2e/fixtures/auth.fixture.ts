import { test as baseTest, expect, Page } from '@playwright/test';

type AuthFixtures = {
  authenticatedPage: Page;
  adminPage: Page;
};

export const test = baseTest.extend<AuthFixtures>({
  authenticatedPage: async ({ page }, use) => {
    // Set standard cookies (avoid __Secure- prefix on http localhost to prevent CDP protocol error)
    await page.context().addCookies([
      {
        name: 'access_token',
        value: 'mock-jwt-access-token',
        domain: 'localhost',
        path: '/',
      },
      {
        name: 'next-auth.session-token',
        value: 'mock-nextauth-session-token',
        domain: 'localhost',
        path: '/',
      },
    ]);

    // Intercept NextAuth session endpoint
    await page.route('**/api/auth/session', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          user: {
            name: 'Test User',
            email: 'user@openrag.com',
            image: null,
            role: 'user',
          },
          expires: new Date(Date.now() + 86400 * 1000).toISOString(),
          accessToken: 'mock-jwt-access-token',
        }),
      });
    });

    // Intercept chat SSE endpoint for chat tests
    await page.route('**/api/v1/chat/quick', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'text/event-stream',
        body: `data: ${JSON.stringify({ type: 'token', content: 'Our remote work policy allows working from home up to 3 days a week.' })}\n\ndata: ${JSON.stringify({ type: 'sources', sources: [{ document_name: 'HR Handbook 2026.pdf', score: 0.95 }] })}\n\ndata: [DONE]\n\n`,
      });
    });

    await use(page);
  },

  adminPage: async ({ page }, use) => {
    // Set admin cookies
    await page.context().addCookies([
      {
        name: 'access_token',
        value: 'mock-admin-jwt-token',
        domain: 'localhost',
        path: '/',
      },
      {
        name: 'next-auth.session-token',
        value: 'mock-admin-nextauth-session-token',
        domain: 'localhost',
        path: '/',
      },
    ]);

    await page.route('**/api/auth/session', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          user: {
            name: 'Admin User',
            email: 'admin@openrag.com',
            image: null,
            role: 'admin',
          },
          expires: new Date(Date.now() + 86400 * 1000).toISOString(),
          accessToken: 'mock-admin-jwt-token',
        }),
      });
    });

    // Intercept admin metrics API
    await page.route('**/api/v1/admin/metrics', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          totalUsers: 142,
          documentsIndexed: 1250,
          tokensUsed: '1.2M',
          latency: '690ms',
        }),
      });
    });

    // Intercept chat SSE endpoint
    await page.route('**/api/v1/chat/quick', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'text/event-stream',
        body: `data: ${JSON.stringify({ type: 'token', content: 'Our remote work policy allows working from home up to 3 days a week.' })}\n\ndata: ${JSON.stringify({ type: 'sources', sources: [{ document_name: 'HR Handbook 2026.pdf', score: 0.95 }] })}\n\ndata: [DONE]\n\n`,
      });
    });

    await use(page);
  },
});

export { expect } from '@playwright/test';
