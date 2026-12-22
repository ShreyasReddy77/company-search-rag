import { connection } from "next/server";
import { Demo } from "./demo";

export default async function Page() {
  // Drawn for each view, because each view has its own nonce (proxy.ts).
  await connection();
  return (
    <main>
      <h1>Company Search</h1>
      <p>
        Sign in as two employees of a made-up company and open documents. Each one opens only what they may read.
      </p>
      <Demo />
    </main>
  );
}
