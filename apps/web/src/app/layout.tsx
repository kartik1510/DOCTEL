import type { Metadata } from "next";
import { ThemeProvider } from "@/components/theme-provider";
import { Providers } from "./providers";

import "./globals.css";

// The DocIntel web app is fully dynamic — every route depends on the
// authenticated principal (bearer token), the current org/workspace
// (from cookies), and the React Query client. None of those have
// meaningful static-render output, so we force dynamic rendering on
// the root layout to suppress `Cannot read properties of null
// (reading 'useContext')` failures during `next build` for /404, /500,
// and the route-group error pages. Without this, production-mode
// prerender attempts to invoke useContext() with no Provider and the
// build aborts.
export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "DocIntel — Engineering Knowledge OS",
  description:
    "DocIntel is the AI knowledge layer for software engineering teams. Connect GitHub, Drive, Jira, Slack, Confluence and ask questions with citations.",
  applicationName: "DocIntel",
  keywords: ["RAG", "AI", "Engineering", "Knowledge", "Citations"],
  authors: [{ name: "DocIntel" }],
};

export const viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "white" },
    { media: "(prefers-color-scheme: dark)", color: "black" },
  ],
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="min-h-screen bg-background font-sans antialiased">
        <ThemeProvider
          attribute="class"
          defaultTheme="system"
          enableSystem
          disableTransitionOnChange
        >
          <Providers>{children}</Providers>
        </ThemeProvider>
      </body>
    </html>
  );
}