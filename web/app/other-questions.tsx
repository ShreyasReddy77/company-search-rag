import type { StarterQuestion } from "./columns";

/** The starter questions that are not on the page, for a visitor who does not know what to ask. */
export function OtherQuestions({
  questions,
  shownId,
  onOpen,
}: {
  questions: StarterQuestion[];
  shownId: string;
  onOpen: (chosen: StarterQuestion) => void;
}) {
  return (
    <section className="others" aria-labelledby="other-questions">
      <h2 id="other-questions">Try one of these</h2>
      <ul>
        {questions
          .filter(({ id }) => id !== shownId)
          .map((one) => (
            <li key={one.id}>
              <button type="button" onClick={() => onOpen(one)}>
                {one.question}
              </button>
            </li>
          ))}
      </ul>
    </section>
  );
}
