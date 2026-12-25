import localFont from "next/font/local";

// From our own address: the policy in proxy.ts lets nothing else in. Their licences lie beside them.
export const marcellus = localFont({
  src: "./marcellus-400-latin.woff2",
  weight: "400",
  variable: "--serif",
  display: "swap",
});
export const albertSans = localFont({
  src: "./albert-sans-latin.woff2",
  weight: "300 700",
  variable: "--sans",
  display: "swap",
});
