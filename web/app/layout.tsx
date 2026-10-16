import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Repository Intelligence",
  referrer: "no-referrer",
  description: "Code graph workbench for repository analysis"
};

export default function RootLayout({
  children
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
