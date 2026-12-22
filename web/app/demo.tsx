"use client";

import { useEffect, useState } from "react";
import { ApiError, type CastMember, listCast } from "./api";
import { Column } from "./column";

/** Loads the cast first: that one reply also sets the visitor cookie, so both columns share one sandbox. */
export function Demo() {
  const [cast, setCast] = useState<CastMember[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let current = true;
    listCast().then(
      (members) => current && setCast(members),
      (error: ApiError) => current && setProblem(error.message),
    );
    return () => {
      current = false;
    };
  }, [attempt]);

  if (problem !== null) {
    const retry = () => {
      setProblem(null);
      setAttempt(attempt + 1);
    };
    return (
      <p role="alert">
        {problem}{" "}
        <button type="button" onClick={retry}>
          Try again
        </button>
      </p>
    );
  }
  if (cast === null) return <p role="status">Loading…</p>;
  if (cast.length === 0) return <p>There is nobody to sign in as yet.</p>;
  return (
    <div className="columns">
      <Column title="First employee" cast={cast} />
      <Column title="Second employee" cast={cast} />
    </div>
  );
}
