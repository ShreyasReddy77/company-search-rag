import type { Metadata } from "next";
import type { ReactNode } from "react";
import { albertSans, marcellus } from "./fonts";
import "./globals.css";

export const metadata: Metadata = {
  title: "Waterline",
  description:
    "Ask a company's email, chat and documents anything. Every person gets an answer only from what they are allowed to read.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    // The attribute is Next.js's own: a link to another page then starts at its top, and does not scroll there smoothly.
    <html lang="en" data-scroll-behavior="smooth" className={`${marcellus.variable} ${albertSans.variable}`}>
      <body>{children}</body>
    </html>
  );
}
