import type { CastMember } from "./api";
import type { StarterQuestion } from "./columns";

/** The starter questions to choose from, each with the two employees it opens with. */
export function OtherQuestions({
  questions,
  shownId,
  cast,
  onChoose,
}: {
  questions: StarterQuestion[];
  shownId: string;
  cast: CastMember[];
  onChoose: (question: StarterQuestion) => void;
}) {
  const nameOf = (role: string) => cast.find((one) => one.role === role)?.name;
  return (
    // Its buttons also close the panel.
    <form method="dialog">
      <ul className="questions">
        {questions.map((one) => (
          <li key={one.id}>
            <button aria-current={one.id === shownId || undefined} onClick={() => onChoose(one)}>
              {one.question}
            </button>
            {cast.length > 0 && <p>{one.opens_with.map(nameOf).join(" and ")}</p>}
          </li>
        ))}
      </ul>
    </form>
  );
}
