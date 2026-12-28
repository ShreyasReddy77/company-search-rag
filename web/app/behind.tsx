import { SOURCE_NAMES } from "./answer-text";
import type { Behind, Citation } from "./api";

/** What stands behind one employee's answer. */
export type Found = {
  name: string;
  behind: Behind;
  citations: Citation[];
  /** How many documents the employee may read, if that is still the number from the time of the answer. */
  documents: number | null;
};

const countOf = (documents: number) => `${documents.toLocaleString("en")} document${documents === 1 ? "" : "s"}`;
const placeOf = (place: number | null) => (place === null ? "not found" : `place ${place}`);

/** The demo-only panel "Behind the answer": the steps of the search, what the model was given for each employee, and for starter
 * questions what was held back. */
export function BehindTheAnswer({ found }: { found: Found[] }) {
  const counted = found.filter(({ documents }) => documents !== null);
  const heldBack = found.filter(({ behind }) => behind.held_back !== null);
  return (
    <div className="behind">
      <ol>
        <li>
          Two searches, one by words and one by meaning, look only at what the employee may read
          {counted.length > 0 && `: ${counted.map(({ name, documents }) => `${countOf(documents!)} for ${name}`).join(", ")}`}.
        </li>
        <li>A second model puts the best finds in order.</li>
        <li>The best documents go to the model that answers. It never sees any other.</li>
      </ol>
      {found.map(({ name, behind: { given }, citations }) => (
        <section key={name}>
          <h3>{given.length === 0 ? `${name}: the search found nothing` : `${name}: ${countOf(given.length)} went to the model`}</h3>
          <ul>
            {given.map((one) => (
              <li key={one.document_id}>
                <span className="tool">{SOURCE_NAMES[one.source]}:</span> {one.title}{" "}
                {citations.some((cited) => cited.document_id === one.document_id) && <span className="cited">cited</span>}
                <p>
                  By words: {placeOf(one.by_words)}. By meaning: {placeOf(one.by_meaning)}.
                </p>
              </li>
            ))}
          </ul>
        </section>
      ))}
      {heldBack.length > 0 && (
        <div className="held-back">
          <p>
            The same search without access rules also finds the documents below. That was saved in advance, only for the
            questions we prepared. The live search never sees them.
          </p>
          {heldBack.map(({ name, behind }) => (
            <section key={name}>
              <h3>{behind.held_back!.length === 0 ? `Nothing was held back from ${name}` : `Held back from ${name}`}</h3>
              <ul>
                {behind.held_back!.map(({ title, source }, place) => (
                  <li key={place}>
                    <span className="tool">{SOURCE_NAMES[source]}:</span> {title}
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      )}
    </div>
  );
}
