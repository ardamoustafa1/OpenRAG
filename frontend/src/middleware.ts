import { NextResponse } from 'next/server'
import type { NextRequest } from 'next/server'

export function middleware(request: NextRequest) {
  // Check for custom backend token or Next-Auth standard tokens (both standard and secure)
  const hasAccessToken = request.cookies.has('access_token');
  const hasNextAuthSession = request.cookies.has('next-auth.session-token');
  const hasSecureNextAuthSession = request.cookies.has('__Secure-next-auth.session-token');
  
  const isAuthenticated = hasAccessToken || hasNextAuthSession || hasSecureNextAuthSession;
  
  const path = request.nextUrl.pathname;
  
  // Protect authenticated routes
  const isProtectedRoute = path.startsWith('/chat') || path.startsWith('/admin') || path.startsWith('/settings');
  
  if (isProtectedRoute && !isAuthenticated) {
    // Redirect to login with callback URL
    const loginUrl = new URL('/login', request.url);
    loginUrl.searchParams.set('callbackUrl', path);
    return NextResponse.redirect(loginUrl);
  }

  // Prevent authenticated users from accessing auth pages
  const isAuthRoute = path.startsWith('/login') || path.startsWith('/register') || path === '/';
  
  if (isAuthRoute && isAuthenticated) {
    // Redirect authenticated users to the main app dashboard
    return NextResponse.redirect(new URL('/chat', request.url));
  }

  // Add security headers to all responses
  const response = NextResponse.next();
  response.headers.set('X-Frame-Options', 'DENY');
  response.headers.set('X-Content-Type-Options', 'nosniff');
  response.headers.set('Referrer-Policy', 'strict-origin-when-cross-origin');
  
  return response;
}

export const config = {
  // Apply middleware to all routes except static assets, API routes, and public files
  matcher: [
    '/((?!api|_next/static|_next/image|favicon.ico|og-image.png).*)',
  ],
}

