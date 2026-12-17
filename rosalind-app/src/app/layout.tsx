import type { Metadata } from "next";

import "./globals.css";

export const metadata: Metadata = {
  title: "Rosalind — Your private data space",
  description: "Rosalind mailbox, email ingestion, and AI connector workspace.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="dark">
      <body>{children}</body>
    </html>
  );
}
