import { test, expect } from './fixtures/auth.fixture';

test.describe('Admin Panel - Dashboard Metrics', () => {
  test.beforeEach(async ({ adminPage: page }) => {
    // Navigate to admin page using adminPage fixture
    await page.goto('/admin');
  });

  test('should verify access control for admin page', async ({ adminPage: page }) => {
    await expect(page.getByText('Admin control center')).toBeVisible();
  });

  test('should render dynamic metrics correctly', async ({ adminPage: page }) => {
    await expect(page.getByText('Total users')).toBeVisible();
    await expect(page.getByText('Documents indexed')).toBeVisible();
    await expect(page.getByText('Tokens this month')).toBeVisible();
    await expect(page.getByText('Median latency')).toBeVisible();

    await expect(page.getByText('142')).toBeVisible({ timeout: 10000 });
  });

  test('should render recent activity logs', async ({ adminPage: page }) => {
    await expect(page.getByText('Recent Activity')).toBeVisible();
  });
});
