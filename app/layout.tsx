import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "UBS | Billing",
  description: "Unified customer, invoicing, and payment operations.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
