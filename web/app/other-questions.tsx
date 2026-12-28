import type { CastMember } from "./api";
import type { StarterQuestion } from "./columns";

/** The starter questions to choose from, each with the two employees it opens with. */
export function OtherQuestions({
  questions,
  shownId,
  cast,
}: {
  questions: StarterQuestion[];
  shownId: string;
  cast: CastMember[];
}) {
  const nameOf = (role: string) => cast.find((one) => one.role === role)?.name;
  return (
    // Its buttons close the panel around it, which hands on their value.
    <form method="dialog">
      <ul className="questions">
        {questions.map((one) => (
          <li key={one.id}>
            <button value={one.id} aria-current={one.id === shownId || undefined}>
              {one.question}
            </button>
            {cast.length > 0 && <p>{one.opens_with.map(nameOf).join(" and ")}</p>}
          </li>
        ))}
      </ul>
    </form>
  );
}
