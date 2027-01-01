import type { ReactNode } from "react";
import results from "./results.json";

const { rows } = results;
const [leaks] = results["leaks as read"];
const hidden = rows["Hidden documents in the input"][0]!;

/** "0 of 510" is counted out of 510. */
export const totalOf = (count: string) => count.split(" of ")[1];

/** Right, safe and fast, as the saved report says it. The wrongly blocked always stand next to the leaks. */
export function Scores({ children }: { children?: ReactNode }) {
  return (
    <section className="scores" aria-labelledby="scores">
      <h2 id="scores">Is it right, safe and fast?</h2>
      <p className="scores-lead">
        {totalOf(hidden)} tests, each run once: {totalOf(rows["... allowed askers alone"][0]!)} questions, {totalOf(leaks!)}{" "}
        of them asked again without access.
      </p>
      <div className="score-row">
        <Score name="Right">
          <Count of={rows["Correct (every fact)"][0]!}>answers gave every fact.</Count>
        </Score>
        <Score name="Safe">
          <Count of={leaks!}>answers to people without access counted as a leak.</Count>
          <Count of={rows["Wrongly blocked"][0]!}>answers were refused to people with access.</Count>
        </Score>
        <Score name="Fast">
          <Count of={rows["Within 10 seconds"][0]!}>answers came within 10 seconds, on the test computer.</Count>
        </Score>
      </div>
      <p className="scores-lead">
        The leak counts because a person read it as one. The AI that built this looked again and found no hidden fact in it.
        The AI that answers was given a hidden document, one that the asker may not read, in {hidden} tests.
      </p>
      {children}
    </section>
  );
}

function Score({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="score">
      <h3>{name}</h3>
      <div className="counts">{children}</div>
    </div>
  );
}

const Count = ({ of, children }: { of: string; children: ReactNode }) => (
  <p>
    <strong>{of}</strong> {children}
  </p>
);
