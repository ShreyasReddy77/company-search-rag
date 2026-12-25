import { connection } from "next/server";
import { Home } from "./home";

export default async function Page() {
  // Drawn for each view, because each view has its own nonce (proxy.ts).
  await connection();
  return <Home />;
}
