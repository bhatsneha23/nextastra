export type Citation = {
  id: string;
  title: string;
  url: string | null;
  filename: string | null;
  element_id: string | null;
};
export type Session = { id: string; created_at: string };
export type Upload = {
  file_id: string;
  filename: string;
  kind: "docx" | "image";
};
export type ParagraphReference = {
  id: string;
  text_preview: string;
  text_length: number;
  truncated: boolean;
};
export type SessionDetails = Session & {
  document: Upload | null;
  active_version: number | null;
  images: Upload[];
  paragraphs: ParagraphReference[];
};
export type Message = {
  id: number;
  role: "user" | "assistant";
  content: string;
  artifact_id: string | null;
  version: number | null;
  citations: Citation[];
};
type Turn = { reply: string; errors: string[] };

export function downloadUrl(id: string) {
  return `/api/artifacts/${encodeURIComponent(id)}/download`;
}

async function request<T>(
  path: string,
  init?: RequestInit,
  persistedError = false,
): Promise<T> {
  const response = await fetch(`/api${path}`, init);
  const data = await response.json().catch(() => null);
  if (
    !response.ok &&
    !(
      persistedError &&
      response.status === 422 &&
      typeof data?.reply === "string"
    )
  ) {
    const message =
      typeof data?.detail === "string"
        ? data.detail
        : `Request failed (${response.status}).`;
    throw new Error(message);
  }
  if (data === null)
    throw new Error("The server returned an unreadable response.");
  return data as T;
}

export const api = {
  sessions: () => request<Session[]>("/sessions"),
  create: () => request<Session>("/sessions", { method: "POST" }),
  details: (id: string, signal?: AbortSignal) =>
    request<SessionDetails>(`/sessions/${id}`, { signal }),
  messages: (id: string, signal?: AbortSignal) =>
    request<Message[]>(`/sessions/${id}/messages`, { signal }),
  upload: (id: string, file: File, kind: Upload["kind"]) => {
    const body = new FormData();
    body.append("file", file);
    body.append("kind", kind);
    return request<Upload>(`/sessions/${id}/upload`, { method: "POST", body });
  },
  send: (id: string, content: string) =>
    request<Turn>(
      `/sessions/${id}/messages`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content }),
      },
      true,
    ),
};
