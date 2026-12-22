"use client";

import { type FormEvent, useId, useState } from "react";
import {
  ApiError,
  type CastMember,
  type OpenedDocument,
  openDocument,
  signInWithOneClick,
  signInWithPassword,
} from "./api";

/** One employee's side of the page. Its token lives only here, in memory: a reload signs out. */
export function Column({ title, cast }: { title: string; cast: CastMember[] }) {
  const id = useId();
  const [signedIn, setSignedIn] = useState<{ member: CastMember; token: string } | null>(null);
  const [document, setDocument] = useState<OpenedDocument | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function signOut() {
    setSignedIn(null);
    setDocument(null);
    setProblem(null);
  }

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setProblem(null);
    setDocument(null);
    try {
      await action();
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      // The token is over, or the account is gone.
      if (error.status === 401) setSignedIn(null);
      setProblem(error.message);
    } finally {
      setBusy(false);
    }
  }

  const signInAs = (member: CastMember) =>
    run(async () => setSignedIn({ member, ...(await signInWithOneClick(member.role)) }));

  function submitPassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const email = String(form.get("email")).trim();
    void run(async () => {
      const { token } = await signInWithPassword(email, String(form.get("password")));
      const member = cast.find((candidate) => candidate.sign_in_address === email);
      if (!member) throw new ApiError("This page is out of date. Reload it and sign in again.", 0);
      setSignedIn({ member, token });
    });
  }

  function submitDocument(event: FormEvent<HTMLFormElement>, token: string) {
    event.preventDefault();
    const documentId = String(new FormData(event.currentTarget).get("document")).trim();
    void run(async () => setDocument(await openDocument(token, documentId)));
  }

  return (
    <section aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`}>{title}</h2>
      {signedIn === null ? (
        <>
          <ul>
            {cast.map((member) => (
              <li key={member.role}>
                <button type="button" disabled={busy} onClick={() => signInAs(member)}>
                  Sign in as {member.name}
                </button>{" "}
                {member.title}
              </li>
            ))}
          </ul>
          <form onSubmit={submitPassword}>
            <label htmlFor={`${id}-email`}>Email</label>
            <input id={`${id}-email`} name="email" type="email" autoComplete="off" required />
            <label htmlFor={`${id}-password`}>Password</label>
            <input id={`${id}-password`} name="password" type="password" autoComplete="off" required />
            <button disabled={busy}>Sign in</button>
          </form>
        </>
      ) : (
        <>
          <p>
            Signed in as <strong>{signedIn.member.name}</strong>, {signedIn.member.title}.{" "}
            <button type="button" disabled={busy} onClick={signOut}>
              Sign out
            </button>
          </p>
          <form onSubmit={(event) => submitDocument(event, signedIn.token)}>
            <label htmlFor={`${id}-document`}>Document ID</label>
            <input id={`${id}-document`} name="document" autoComplete="off" required />
            <button disabled={busy}>Open</button>
          </form>
        </>
      )}
      <p role="status">{busy ? "Loading…" : ""}</p>
      {problem !== null && <p role="alert">{problem}</p>}
      {document !== null && (
        <article>
          <h3>{document.title}</h3>
          <p>{document.source}</p>
          <p className="content">{document.content}</p>
        </article>
      )}
    </section>
  );
}
