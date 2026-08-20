/** @type {import('next').NextConfig} */
const nextConfig = {
    output: "standalone",
    reactStrictMode: true,

    async headers() {
        return [
            {
                source: "/(.*)",
                headers: [
                    {
                        key: "X-DNS-Prefetch-Control",
                        value: "on",
                    },
                    {
                        key: "Strict-Transport-Security",
                        value: "max-age=63072000; includeSubDomains; preload",
                    },
                    {
                        key: "X-Frame-Options",
                        value: "SAMEORIGIN",
                    },
                    {
                        key: "X-Content-Type-Options",
                        value: "nosniff",
                    },
                    {
                        key: "Referrer-Policy",
                        value: "strict-origin-when-cross-origin",
                    },
                    {
                        key: "Permissions-Policy",
                        value: "camera=(), microphone=(), geolocation=()",
                    },
                    {
                        key: "Content-Security-Policy",
                        value: [
                            "default-src 'self'",
                            "script-src 'self' 'unsafe-eval' 'unsafe-inline'",
                            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
                            "img-src 'self' data: blob:",
                            "font-src 'self' https://fonts.gstatic.com",
                            "connect-src 'self' ws: wss:",
                            "frame-ancestors 'self'",
                        ].join("; "),
                    },
                ],
            },
        ];
    },

    async rewrites() {
        return [
            {
                source: "/api/v1/:path*",
                // In production, this is handled by Traefik. In dev, we proxy to localhost:8000
                destination: process.env.NODE_ENV === "production"
                    ? "http://backend:8000/api/v1/:path*"
                    : "http://127.0.0.1:8000/api/v1/:path*",
            },
        ];
    },
};

export default nextConfig;

