import type { Metadata } from "next";
import Link from "next/link";
import { connection } from "next/server";
import { Results } from "../results";

export const metadata: Metadata = { title: "Waterline: results" };

export default async function Page() {
  // Drawn for each view, because each view has its own nonce (proxy.ts).
  await connection();
  return (
    <Results>
      <Link className="link" href="/">
        Back to Waterline
      </Link>
    </Results>
  );
}
