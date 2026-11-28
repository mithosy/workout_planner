import type { Metadata, Viewport } from "next";
import { Inter } from "next/font/google";
import { AppHeader } from "@/components/app-header";
import { AuthProvider } from "@/components/auth-context";
import { BottomNav } from "@/components/bottom-nav";
import { RequireSignIn } from "@/components/require-sign-in";
import "./globals.css";

const inter = Inter({ subsets: ["latin"], variable: "--font-sans", display: "swap" });

export const metadata: Metadata = {
  title: "Workout Plan Anywhere",
  description: "AI Workout Planner — a rule-compliant workout for wherever you are",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#f3f4f7" },
    { media: "(prefers-color-scheme: dark)", color: "#12151c" },
  ],
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={inter.variable}>
      <body>
        <AuthProvider>
          <RequireSignIn>
            <AppHeader />
            {children}
            <BottomNav />
          </RequireSignIn>
        </AuthProvider>
      </body>
    </html>
  );
}
