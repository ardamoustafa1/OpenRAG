import { test, expect } from './fixtures/auth.fixture';

test.describe('Chat Interface', () => {
  test.beforeEach(async ({ authenticatedPage: page }) => {
    await page.goto('/chat');
  });

  test('should display chat interface elements', async ({ authenticatedPage: page }) => {
    await expect(page.getByText('AI Assistant')).toBeVisible();
    await expect(page.getByPlaceholder('Message Enterprise AI...')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Send message' })).toBeVisible();
  });

  test('should handle message submission', async ({ authenticatedPage: page }) => {
    const input = page.getByPlaceholder('Message Enterprise AI...');
    await input.fill('What is our remote work policy?');
    await input.press('Enter');

    await expect(page.getByText('What is our remote work policy?')).toBeVisible();
    await expect(page.getByText('Our remote work policy allows working from home up to 3 days a week.')).toBeVisible({ timeout: 10000 });
  });

  test('should display citations in response', async ({ authenticatedPage: page }) => {
    const input = page.getByPlaceholder('Message Enterprise AI...');
    await input.fill('Test citation query');
    await input.press('Enter');

    await expect(page.getByText('HR Handbook 2026.pdf')).toBeVisible({ timeout: 10000 });
  });
});
