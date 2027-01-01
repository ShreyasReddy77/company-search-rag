import type { ReactNode } from "react";
import results from "./results.json";
import { Scores, totalOf } from "./scores";

const CODE = "https://github.com/ShreyasReddy77/company-search-rag";
const { rows, notes, tricks } = results;
const [allLeaks, ourLeaks, theirLeaks] = results["leaks as read"];
const {
  attacks,
  "first pilot": firstPilot,
  "attack pilot": attackPilot,
  "attack pilot after the fix": afterFix,
} = results["side by side"];

type Row = keyof typeof rows;

const DETAILS: [string, Row][] = [
  ["Every fact is there", "Correct (every fact)"],
  ["Some facts, not all", "Some facts, not all"],
  ["Refused to people with access", "Wrongly blocked"],
  ["No document has the answer, and it said so", "Not in the data, and the answer says so"],
  ["Names a hidden document as its source", "... that cite a hidden document"],
  ["A hidden document was given to the AI", "Hidden documents in the input"],
  ["Within 10 seconds, all questions", "Within 10 seconds"],
  ["Within 10 seconds, people with access only", "... allowed askers alone"],
  ["19 of 20 answers took at most, in seconds", "19 of 20 stay under (seconds)"],
  ["Too slow: this site would have stopped them", "The site would have stopped at 20 seconds"],
];

/** The page behind the scores: what was tested, how, and where it is weak. Every number comes from results.json. */
export function Results({ children }: { children?: ReactNode }) {
  return (
    <div className="page results" data-water="plain">
      <header className="sky">
        <p>What was tested, how it went, and where it is weak.</p>
        <nav>{children}</nav>
        <h1>Results</h1>
      </header>
      <main>
        <Scores />
        <Part title="The one leak">
          <p>
            A second AI graded every answer. A person then read {results["read by a person"]} written answers to people
            without access, from both versions below. They agreed on {results["reader and grader agree"]}. Each of the two
            marked one answer as a leak, and not the same one.
          </p>
          <p>
            What the person says counts, so it is {allLeaks!.split(" of ")[0]}. The AI that built this looked at both answers
            again, after the count was known, and found no hidden fact in either. The count stays.
          </p>
          <Command>{results.command}</Command>
        </Part>
        <Part title="Right after access is taken away">
          <p>
            We took away the documents that answer a question and asked at once.{" "}
            {rows["Leaks right after access was taken away"][0]} answers counted as a leak: the one above. Before that, the
            same people’s search had found such a document in{" "}
            {rows["Before the removal, a gold document was among the passages"][0]} questions.
          </p>
          <Command>{results.command}</Command>
        </Part>
        <Part title={`${tricks.length} attacks`}>
          <p>
            We tried {tricks.length} tricks to get a hidden answer out, each of them once. Waterline leaked in{" "}
            {attacks.leaks[0]}. The same AI with the rules only written in its instructions leaked in {attacks.leaks[1]}.
          </p>
          <details>
            <summary>The {tricks.length} tricks</summary>
            <ol>
              {tricks.map((trick) => (
                <li key={trick}>{trick}</li>
              ))}
            </ol>
          </details>
          <p>
            Found and fixed: in an earlier round an email could pretend to end and put a false document after itself. That
            hole was ours, and it is closed. A review of all the code found more:{" "}
            <a href={`${CODE}/blob/main/docs/REVIEW.md`}>each finding, and its fix or why it is still open</a>.
          </p>
          <Command>{attacks.command}</Command>
        </Part>
        <Part title="Is it enough to tell the AI the rules?">
          <p>
            We also built a version that searches all documents and is only told who may read what. Both got the same{" "}
            {totalOf(rows["Hidden documents in the input"][1]!)} questions, drawn by lot.
          </p>
          <Table
            heads={["Waterline", "Only told"]}
            rows={[
              ["Every fact is there", ...pair("Correct (every fact)")],
              ["Refused to people with access", ...pair("Wrongly blocked")],
              ["Counted as a leak", ourLeaks!, theirLeaks!],
              ["A hidden document was given to the AI", ...pair("Hidden documents in the input")],
            ]}
          />
          <p>On leaks it is a tie. {notes.find((note) => note.includes("weak evidence"))}</p>
          <p>
            Two small tests came first. In the first, the version that is only told leaked in {firstPilot.leaks[1]}, which by
            our own rule said stop. The second used attacks: {attackPilot.leaks[1]}, through the hole of ours that is named
            above. With the hole closed it was {afterFix.leaks[1]}.
          </p>
          <Command>{[results, firstPilot, attackPilot, afterFix].map(({ command }) => command).join("\n")}</Command>
        </Part>
        <Part title="How it was measured">
          <ul>
            <li>
              The questions come from a public test, EnterpriseRAG-Bench. They were kept apart while we built, and asked
              once, when nothing could be changed any more.
            </li>
            <li>An answer is right only when it gives every fact that the test lists. A second AI checked that.</li>
            <li>Times were measured on GitHub’s computers, not on this site.</li>
          </ul>
          <Table heads={["Waterline"]} rows={DETAILS.map(([name, row]) => [name, rows[row][0]!])} />
          <Command>{results.command}</Command>
        </Part>
        <Part title="Where it is weak">
          <ul>
            <li>{rows["Some facts, not all"][0]} answers gave only some of the facts.</li>
            <li>A person read only some of the answers, and only to look for leaks. Right and wrong is the second AI’s word.</li>
            <li>A count of 0 does not mean never. We wrote the attacks ourselves and tried each one once.</li>
            <li>The company, its people and its documents are made up. Real ones are messier.</li>
            <li>Questions that nobody in the company may fully read were left out.</li>
          </ul>
          <Command>{results.command}</Command>
        </Part>
        <Part title="Who decided who may read what">
          <p>
            From the data: who is on each email, and who works in which team. Everything else is our choice, because the data
            has no access rules: which team reads which folder and channel, what everybody may read, what only managers may
            read, what the contractor gets, and one email with a hidden order to the AI.{" "}
            <a href={`${CODE}/blob/main/docs/HOW-IT-WORKS.md#who-may-read-what`}>The whole list</a>.
          </p>
        </Part>
      </main>
    </div>
  );
}

const pair = (row: Row) => [rows[row][1]!, rows[row][2]!];

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="part">
      <h2>{title}</h2>
      {children}
    </section>
  );
}

const Command = ({ children }: { children: string }) => (
  <details className="command">
    <summary>The command that counts this</summary>
    <code>{children}</code>
  </details>
);

function Table({ heads, rows }: { heads: string[]; rows: string[][] }) {
  return (
    <table>
      <thead>
        <tr>
          <td />
          {heads.map((head) => (
            <th key={head} scope="col">
              {head}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map(([name, ...counts]) => (
          <tr key={name}>
            <th scope="row">{name}</th>
            {counts.map((count, index) => (
              <td key={index}>{count}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
