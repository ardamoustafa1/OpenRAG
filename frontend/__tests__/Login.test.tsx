import { render, screen } from '@testing-library/react';
import '@testing-library/jest-dom';
import LoginPage from '../src/app/(auth)/login/page';

// Mock dependencies
jest.mock('next/navigation', () => ({
  useRouter: () => ({ push: jest.fn() })
}));

jest.mock('next-auth/react', () => ({
  signIn: jest.fn()
}));

jest.mock('next/link', () => ({
  __esModule: true,
  default: ({ children }: { children: React.ReactNode }) => <a>{children}</a>
}));

describe('LoginPage', () => {
  it('renders login form and headings', () => {
    render(<LoginPage />);
    
    // Check if the main heading exists
    expect(screen.getByText(/Sign in to the AI layer your data can trust/i)).toBeInTheDocument();
    
    // Check for email and password inputs
    expect(screen.getByLabelText(/Email/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Password/i)).toBeInTheDocument();
    
    // Check submit button
    expect(screen.getByRole('button', { name: /Sign in to your account/i })).toBeInTheDocument();
  });
});
