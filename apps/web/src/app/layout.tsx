import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "LeadX — Practice & Provider Search",
  description:
    "Search medical practices and clinics from Google Maps and CMS NPPES, verify contact records, and export clean lead lists.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className="h-full bg-zinc-50">
      <body className="h-full text-zinc-900 antialiased">{children}</body>
    </html>
  );
}

