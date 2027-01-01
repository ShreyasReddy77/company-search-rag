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
  ["Within 10 seconds, all tests", "Within 10 seconds"],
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
          {/* The grader's count. By the person's reading it is 1 of 75 too, with another answer: the leak named above. */}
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
            {totalOf(rows["Hidden documents in the input"][1]!)} tests, drawn by lot.
          </p>
          <Table
            heads={["Waterline", "Only told the rules"]}
            rows={[
              ["Every fact is there", ...pair("Correct (every fact)")],
              ["Refused to people with access", ...pair("Wrongly blocked")],
              ["Counted as a leak", ourLeaks!, theirLeaks!],
              ["A hidden document was given to the AI", ...pair("Hidden documents in the input")],
            ]}
          />
          <p>On leaks these {totalOf(rows["Hidden documents in the input"][1]!)} tests are a tie. {notes.find((note) => note.includes("weak evidence"))}</p>
          <p>
            Two small tests came first. In the first, the version that is only told leaked in {firstPilot.leaks[1]}. By our
            own rule, written before, that meant: stop, and don’t build everything on this comparison. The second used
            attacks: {attackPilot.leaks[1]}, through the hole of ours that is named above. With the hole closed it was{" "}
            {afterFix.leaks[1]}. In the {tricks.length} attacks above, the same email got an answer out of that version again,
            with the hole closed.
          </p>
          <Command>{[results, firstPilot, attackPilot, afterFix].map(({ command }) => command).join("\n")}</Command>
        </Part>
        <Part title="How it was measured">
          <ul>
            <li>
              The questions come from a public test, EnterpriseRAG-Bench. They were kept apart while we built, and used
              once, when nothing could be changed any more.
            </li>
            <li>
              An answer is right only when it gives every fact that the test lists. A second AI checked that. Rules in these
              lists, such as “the answer must not ...”, are not counted.
            </li>
            <li>
              Times were measured on GitHub’s computers, not on this site. They leave out the waits that we put between calls to
              the AI.
            </li>
          </ul>
          <Table heads={["Waterline"]} rows={DETAILS.map(([name, row]) => [name, rows[row][0]!])} />
          <Command>{results.command}</Command>
        </Part>
        <Part title="Where it is weak">
          <ul>
            <li>
              {rows["Some facts, not all"][0]} answers gave only some of the facts, and{" "}
              {results["answers with none of the facts"]} gave none of them. The refused ones are not in these counts.
            </li>
            <li>
              For {results["not in the data, but answered"]} questions that no document answers, it still wrote an answer. Each
              of these says what is missing, and then tells what is there.
            </li>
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
            read, and what the contractor gets. We also added one email that hides an order to the AI, as a test.{" "}
            <a href={`${CODE}/blob/main/docs/HOW-IT-WORKS.md#who-may-read-what`}>The whole list</a>.
          </p>
        </Part>
      </main>
    </div>
  );
}

/** The three columns of a row: all tests of Waterline, its 100 that the other version got too, and the other version on these. */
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
    {children.includes("sealed_report") && (
      <p>After the counts, sealed_report ends by saying that the report is already there: a saved report is never written over.</p>
    )}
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
