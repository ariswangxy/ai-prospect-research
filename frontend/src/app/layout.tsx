import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";

const geist = Geist({ variable: "--font-geist", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "AI Prospect Research",
  description: "Research, qualify, and prioritize companies with AI.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${geist.variable} ${geistMono.variable} h-full antialiased md:overflow-y-hidden md:overscroll-y-none`}>
      <body className="app min-h-full bg-app-ground font-app text-[13px] leading-5 text-app-ink">{children}</body>
    </html>
  );
}
