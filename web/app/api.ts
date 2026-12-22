/** Calls our API. Every failure becomes an `ApiError` with a message to show. */

export type CastMember = { role: string; name: string; title: string; sign_in_address: string };
export type OpenedDocument = { id: string; source: string; title: string; content: string };

export class ApiError extends Error {
  constructor(
    message: string,
    /** 0 when no reply came. */
    readonly status: number,
  ) {
    super(message);
  }
}

async function call<Reply>(path: string, init?: RequestInit): Promise<Reply> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, init);
  } catch {
    throw new ApiError("The site can't be reached. Try again.", 0);
  }
  // Not JSON when the server in front of the API replies instead of it.
  const body: unknown = await response.json().catch(() => null);
  if (response.ok && body !== null) return body as Reply;
  const message = (body as { error?: string } | null)?.error ?? "Something went wrong. Try again.";
  throw new ApiError(message, response.status);
}

export const listCast = () => call<CastMember[]>("/cast");

export const signInWithOneClick = (role: string) => call<{ token: string }>(`/sign-in/${role}`, { method: "POST" });

export const signInWithPassword = (email: string, password: string) =>
  call<{ token: string }>("/sign-in", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });

export const openDocument = (token: string, documentId: string) =>
  call<OpenedDocument>(`/documents/${encodeURIComponent(documentId)}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
