import Link from "next/link";
import { connection } from "next/server";
import { Home } from "./home";
import { Scores } from "./scores";

export default async function Page() {
  // Drawn for each view, because each view has its own nonce (proxy.ts).
  await connection();
  return (
    <Home>
      <Scores>
        <Link className="link" href="/results">
          See the details, and where it is weak
        </Link>
      </Scores>
    </Home>
  );
}
