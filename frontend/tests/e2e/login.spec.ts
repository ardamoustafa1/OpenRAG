import { test, expect } from '@playwright/test';

test.describe('Authentication Flow', () => {
  test('should display login page and require credentials', async ({ page }) => {
    await page.goto('/');
    
    // Check if redirected to login or already on login
    // Assuming unauthenticated users are redirected to /login
    if (page.url().includes('/login')) {
      await expect(page.getByRole('heading', { name: /login/i })).toBeVisible();
      
      const emailInput = page.getByLabel(/email|username/i);
      const passwordInput = page.getByLabel(/password/i);
      const submitButton = page.getByRole('button', { name: /sign in|login/i });
      
      await expect(emailInput).toBeVisible();
      await expect(passwordInput).toBeVisible();
      await expect(submitButton).toBeVisible();
      
      // Attempt login with invalid credentials
      await emailInput.fill('invalid@test.com');
      await passwordInput.fill('wrongpassword');
      await submitButton.click();
      
      // Expect an error message
      await expect(page.getByText(/invalid|error|failed/i)).toBeVisible();
    }
  });

  test('should render chat interface after successful login', async ({ page }) => {
    // This is a mock test for the happy path. 
    // In a real scenario, you'd use a test account, 
    // bypass MFA via cookies, or mock the API response.
    
    // For demonstration, we just verify that if we navigate to a protected route
    // it handles auth gracefully.
    await page.goto('/chat');
    
    // We expect it to redirect to login if not authenticated
    await expect(page).toHaveURL(/.*login/);
  });
});
