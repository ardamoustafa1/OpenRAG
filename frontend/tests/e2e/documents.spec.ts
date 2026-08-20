import { test, expect } from './fixtures/auth.fixture';

test.describe('Admin Panel - Documents', () => {
  test.beforeEach(async ({ adminPage: page }) => {
    await page.goto('/admin');
  });

  test('should render document upload zone', async ({ adminPage: page }) => {
    await expect(page.getByText('Ingest documents')).toBeVisible();
    await expect(page.getByText('Upload knowledge')).toBeVisible();
  });

  test('should display tenant settings section', async ({ adminPage: page }) => {
    await expect(page.getByText('Tenant settings')).toBeVisible();
    await expect(page.getByText('System prompt')).toBeVisible();
  });
});
