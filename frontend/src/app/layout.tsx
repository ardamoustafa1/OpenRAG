import type { Metadata } from "next";
import { Inter, Outfit } from "next/font/google";
import "./globals.css";
import { ThemeProvider } from "@/components/layout/ThemeProvider";
import { NextAuthProvider } from "@/components/layout/NextAuthProvider";
import { ReactQueryProvider } from "@/components/layout/ReactQueryProvider";
import { Toaster } from "@/components/ui/sonner";

const inter = Inter({ subsets: ["latin"], variable: "--font-sans" });
const outfit = Outfit({ subsets: ["latin"], variable: "--font-display" });

export const metadata: Metadata = {
  title: {
    default: "OpenRAG | Enterprise AI Platform",
    template: "%s | OpenRAG",
  },
  description: "100% on-premise, multi-tenant RAG platform built for enterprises that cannot compromise on data privacy. Deploy in minutes, scale to millions.",
  metadataBase: new URL('https://openrag.com'),
  keywords: ["RAG", "enterprise AI", "on-premise", "LLM", "vector database", "multi-tenant", "self-hosted AI", "private AI"],
  authors: [{ name: "OpenRAG Contributors" }],
  creator: "OpenRAG",
  openGraph: {
    title: "OpenRAG | Enterprise AI Platform",
    description: "100% on-premise, multi-tenant RAG platform. Absolute data privacy, hybrid retrieval, and enterprise-grade security.",
    type: "website",
    url: "https://openrag.com",
    siteName: "OpenRAG",
    images: [
      {
        url: '/og-image.png',
        width: 1200,
        height: 630,
        alt: 'OpenRAG — Enterprise AI Platform. 100% On-Premise RAG.',
      }
    ],
  },
  twitter: {
    card: "summary_large_image",
    title: "OpenRAG | Enterprise AI Platform",
    description: "100% on-premise, multi-tenant RAG. Private AI, enterprise-grade.",
    creator: "@openrag",
    images: ['/og-image.png'],
  },
  alternates: {
    canonical: "https://openrag.com",
  },
  robots: {
    index: true,
    follow: true,
    googleBot: {
      index: true,
      follow: true,
      'max-video-preview': -1,
      'max-image-preview': 'large',
      'max-snippet': -1,
    },
  },
};

// Mock function to simulate fetching tenant configuration
async function getTenantConfig() {
  // In a real app, you'd extract subdomain or hostname from headers
  // and fetch the white-label config from the backend.
  return {
    primaryColor: "oklch(0.49 0.19 252)",
  };
}

export default async function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  const tenantConfig = await getTenantConfig();

  return (
    <html lang="en" suppressHydrationWarning className={`${inter.variable} ${outfit.variable} font-sans`}>
      <head>
        <style
          dangerouslySetInnerHTML={{
            __html: `
            :root {
              --primary: ${tenantConfig.primaryColor};
            }
          `,
          }}
        />
      </head>
      <body>
        <ThemeProvider
          attribute="class"
          defaultTheme="system"
          enableSystem={true}
          disableTransitionOnChange
        >
          <NextAuthProvider>
            <ReactQueryProvider>
              <a href="#main-content" className="sr-only focus:not-sr-only focus:absolute focus:top-4 focus:left-4 focus:z-50 focus:rounded-md focus:bg-primary focus:p-4 focus:text-primary-foreground">
                Skip to content
              </a>
              {children}
              <Toaster />
            </ReactQueryProvider>
          </NextAuthProvider>
        </ThemeProvider>
      </body>
    </html>
  );
}
