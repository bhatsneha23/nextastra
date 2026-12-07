import {
  ArrowDownToLine,
  ArrowUp,
  ChevronRight,
  FileText,
  ImagePlus,
  MessageSquare,
  Plus,
  Upload as UploadIcon,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { ChangeEvent, FormEvent, KeyboardEvent } from "react";
import { api, downloadUrl } from "./api";
import type { Message, PptxAnalysis, Session, SessionDetails, Upload } from "./api";

function errorMessage(error: unknown) {
  return error instanceof Error
    ? error.message
    : "Something went wrong. Try again.";
}

function webLink(url: string | null) {
  return url && /^https?:\/\//i.test(url) ? url : null;
}

function ConversationMessage({ message }: { message: Message }) {
  const assistant = message.role === "assistant";
  return (
    <article className={`message ${assistant ? "assistant" : "user"}`}>
      <div className="avatar" aria-hidden="true">
        {assistant ? "N" : "Y"}
      </div>
      <div className="message-body">
        <h3>{assistant ? "Nextastra" : "You"}</h3>
        <p>{message.content}</p>
        {message.artifact_id && (
          <a
            className="artifact"
            href={downloadUrl(message.artifact_id)}
            download
          >
            <FileText size={18} /> Download version {message.version ?? ""}
            <ArrowDownToLine size={17} className="download-icon" />
          </a>
        )}
        {message.citations.length > 0 && (
          <ol className="citations" aria-label="Sources">
            {message.citations.map((source) => {
              const url = webLink(source.url);
              return (
                <li key={source.id}>
                  <span>{source.id}</span>
                  {url ? (
                    <a href={url} target="_blank" rel="noreferrer">
                      {source.title}
                    </a>
                  ) : (
                    <span>
                      {source.title}
                      {source.element_id ? ` · ${source.element_id}` : ""}
                    </span>
                  )}
                </li>
              );
            })}
          </ol>
        )}
      </div>
    </article>
  );
}

export function App() {
  const [mode, setMode] = useState<"docx" | "pptx">("docx");
  const [sessions, setSessions] = useState<Session[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [details, setDetails] = useState<SessionDetails | null>(null);
  const [pptxAnalysis, setPptxAnalysis] = useState<PptxAnalysis | null>(null);
  const [pptxFile, setPptxFile] = useState<File | null>(null);
  const [pptxCommand, setPptxCommand] = useState("");
  const [pptxDownloadUrl, setPptxDownloadUrl] = useState<string | null>(null);
  const [pptxStatus, setPptxStatus] = useState("");
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);
  const end = useRef<HTMLDivElement>(null);
  const documentInput = useRef<HTMLInputElement>(null);
  const pptxInput = useRef<HTMLInputElement>(null);
  const imageInput = useRef<HTMLInputElement>(null);
  const form = useRef<HTMLFormElement>(null);

  useEffect(() => {
    let current = true;
    setLoading(true);
    api
      .sessions()
      .then((items) => {
        if (!current) return;
        const newest = [...items].reverse();
        setSessions(newest);
        setSelected((previous) =>
          newest.some((item) => item.id === previous)
            ? previous
            : (newest[0]?.id ?? null),
        );
      })
      .catch((reason) => {
        if (current) setError(errorMessage(reason));
      })
      .finally(() => {
        if (current) setLoading(false);
      });
    return () => {
      current = false;
    };
  }, [reload]);

  useEffect(() => {
    if (!selected) return;
    const controller = new AbortController();
    setLoading(true);
    Promise.all([
      api.details(selected, controller.signal),
      api.messages(selected, controller.signal),
    ])
      .then(([session, history]) => {
        if (!controller.signal.aborted) {
          setDetails(session);
          setMessages(history);
        }
      })
      .catch((reason) => {
        if (!controller.signal.aborted) setError(errorMessage(reason));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [selected, reload]);

  useEffect(() => {
    if (messages.length) end.current?.scrollIntoView?.({ block: "nearest" });
  }, [messages]);

  useEffect(
    () => () => {
      // Revoke the old in-memory download when a new PPTX version replaces it.
      if (pptxDownloadUrl) URL.revokeObjectURL(pptxDownloadUrl);
    },
    [pptxDownloadUrl],
  );

  function select(id: string) {
    if (selected === id) return;
    setDetails(null);
    setPptxAnalysis(null);
    setPptxFile(null);
    setPptxCommand("");
    setPptxDownloadUrl(null);
    setPptxStatus("");
    setMessages([]);
    setDraft("");
    setError("");
    setSelected(id);
  }

  async function create() {
    setError("");
    setPending("Creating session…");
    try {
      const session = await api.create();
      setSessions((current) => [session, ...current]);
      select(session.id);
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setPending("");
    }
  }

  async function upload(
    event: ChangeEvent<HTMLInputElement>,
    kind: Upload["kind"],
  ) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file || !selected) return;
    setError("");
    setPending(kind === "docx" ? "Uploading document…" : "Uploading image…");
    try {
      await api.upload(selected, file, kind);
      setDetails(await api.details(selected));
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setPending("");
    }
  }

  async function analyzePptx(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file || !selected) return;
    setError("");
    setPptxAnalysis(null);
    setPptxFile(null);
    setPptxDownloadUrl(null);
    setPptxStatus("");
    setPending("Analyzing PowerPoint…");
    try {
      setPptxAnalysis(await api.analyzePptx(selected, file));
      setPptxFile(file);
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setPending("");
    }
  }

  async function editPptx(event: FormEvent) {
    event.preventDefault();
    if (!selected || !pptxFile || !pptxCommand.trim() || pending) return;
    setError("");
    setPptxStatus("");
    setPending("Applying PowerPoint edit…");
    try {
      const blob = await api.editPptx(selected, pptxFile, pptxCommand.trim());
      const editedFile = new File([blob], "edited.pptx", {
        type: "application/vnd.openxmlformats-officedocument.presentationml.presentation",
      });
      setPptxFile(editedFile);
      setPptxDownloadUrl(URL.createObjectURL(blob));
      setPptxAnalysis(await api.analyzePptx(selected, editedFile));
      setPptxCommand("");
      setPptxStatus("PPTX updated successfully. The preview shows the latest version.");
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setPending("");
    }
  }

  async function send(event: FormEvent) {
    event.preventDefault();
    if (!selected || !details?.document || !draft.trim() || pending) return;
    setError("");
    setPending("Editing your document…");
    try {
      await api.send(selected, draft.trim());
      setDraft("");
      const [session, history] = await Promise.all([
        api.details(selected),
        api.messages(selected),
      ]);
      setDetails(session);
      setMessages(history);
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setPending("");
    }
  }

  function shortcuts(event: KeyboardEvent<HTMLTextAreaElement>) {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
      event.preventDefault();
      form.current?.requestSubmit();
    }
  }

  const locked = Boolean(pending || loading);
  const docxMode = mode === "docx";
  const version = details?.active_version;

  return (
    <div className="workspace">
      <aside className="sidebar" aria-label="Workspace">
        <div className="brand">
          <div className="brand-mark">
            <FileText size={20} />
          </div>
          <span>Nextastra</span>
        </div>
        <button className="new-session" onClick={create} disabled={locked}>
          <Plus size={18} /> New session
        </button>
        <h2>Work mode</h2>
        <div className="mode-switch" role="group" aria-label="Document mode">
          <button
            type="button"
            className={docxMode ? "active" : ""}
            aria-pressed={docxMode}
            onClick={() => setMode("docx")}
          >
            DOCX
          </button>
          <button
            type="button"
            className={!docxMode ? "active" : ""}
            aria-pressed={!docxMode}
            onClick={() => setMode("pptx")}
          >
            PPTX
          </button>
        </div>
        <h2>Sessions</h2>
        <nav aria-label="Editing sessions">
          {sessions.map((session, index) => (
            <button
              key={session.id}
              disabled={Boolean(pending)}
              aria-current={selected === session.id ? "page" : undefined}
              className={`session ${selected === session.id ? "selected" : ""}`}
              onClick={() => select(session.id)}
            >
              <MessageSquare size={16} />
              <span>
                Session {sessions.length - index}
                <small>
                  {new Date(session.created_at).toLocaleDateString(undefined, {
                    month: "short",
                    day: "numeric",
                  })}
                </small>
              </span>
              {selected === session.id && (
                <ChevronRight size={16} className="session-chevron" />
              )}
            </button>
          ))}
          {!sessions.length && !loading && (
            <p className="no-sessions">No sessions yet</p>
          )}
        </nav>
        <div className="sidebar-footer">
          <span className="format-dot" /> {docxMode ? "DOCX editing" : "PPTX tools"}
        </div>
      </aside>

      <main className="studio">
        <header className="topbar">
          <h1>Document Studio</h1>
          {selected && (
            <div className="topbar-actions">
              {docxMode ? (
                <button
                  className="outline"
                  disabled={locked}
                  onClick={() => documentInput.current?.click()}
                >
                  <UploadIcon size={16} />{" "}
                  {details?.document ? "Replace DOCX" : "Upload DOCX"}
                </button>
              ) : (
                <button
                  className="outline"
                  disabled={locked}
                  onClick={() => pptxInput.current?.click()}
                >
                  <UploadIcon size={16} />{" "}
                  {pptxAnalysis ? "Replace PPTX" : "Upload PPTX"}
                </button>
              )}
            </div>
          )}
        </header>

        <div className="content-area">
          {!docxMode && pptxAnalysis && (
            <section className="pptx-analysis" aria-label="PPTX analysis">
              <div className="pptx-analysis-heading">
                <div>
                  <strong>{pptxAnalysis.filename}</strong>
                  <small>{pptxAnalysis.slide_count} slides analyzed</small>
                </div>
                <button
                  className="outline"
                  disabled={locked}
                  onClick={() => setPptxAnalysis(null)}
                >
                  Close
                </button>
              </div>
              {pptxAnalysis.slides.map((slide) => (
                <details key={slide.slide_number} className="pptx-slide">
                  <summary>
                    Slide {slide.slide_number}
                    {slide.title ? ` · ${slide.title}` : " · Untitled"}
                  </summary>
                  <ul>
                    {slide.shapes.map((shape) => (
                      <li key={`${slide.slide_number}-${shape.shape_id}`}>
                        <div>
                          <code>Shape {shape.shape_id}</code> · {shape.name} ·{" "}
                          {shape.type}
                        </div>
                        <p>
                          {shape.text || "(no text)"}
                          {shape.truncated ? "…" : ""}
                        </p>
                        {shape.formatting.length > 0 && (
                          <small>
                            Formatting:{" "}
                            {shape.formatting
                              .map((style) =>
                                [
                                  style.font ?? "theme font",
                                  style.size_pt ? `${style.size_pt} pt` : "inherited size",
                                  style.color ?? "theme color",
                                  style.bold ? "bold" : "",
                                  style.italic ? "italic" : "",
                                ]
                                  .filter(Boolean)
                                  .join(" "),
                              )
                              .join(" · ")}
                          </small>
                        )}
                      </li>
                    ))}
                  </ul>
                </details>
              ))}
            </section>
          )}
          {docxMode && details?.document && (
            <section className="document-strip" aria-label="Current document">
              <div className="file-icon">
                <FileText size={20} />
              </div>
              <div>
                <strong>{details.document.filename}</strong>
                <small>
                  {version
                    ? `Latest saved version: ${version}`
                    : "Original document"}
                </small>
              </div>
              <button
                className="outline image-button"
                disabled={locked}
                onClick={() => imageInput.current?.click()}
              >
                <ImagePlus size={16} /> Upload image
              </button>
            </section>
          )}
          {docxMode && details?.document && details.paragraphs.length > 0 && (
            <details className="paragraph-list">
              <summary>Paragraph IDs ({details.paragraphs.length})</summary>
              <p>Choose an ID to start a targeted edit. Replace the text after “to” with your new paragraph.</p>
              <ul>
                {details.paragraphs.map((paragraph) => (
                  <li key={paragraph.id}>
                    <div className="paragraph-preview">
                      <code>{paragraph.id}</code>
                      <span>
                        {paragraph.text_preview || "(empty paragraph)"}
                        {paragraph.truncated ? "…" : ""}
                      </span>
                      <small>{paragraph.text_length} characters</small>
                    </div>
                    <button
                      className="outline"
                      disabled={locked}
                      onClick={() => setDraft(`Set ${paragraph.id} to `)}
                    >
                      Use ID
                    </button>
                  </li>
                ))}
              </ul>
            </details>
          )}
          {docxMode && Boolean(details?.images.length) && (
            <details className="image-list">
              <summary>Uploaded images ({details?.images.length})</summary>
              <ul>
                {details?.images.map((image) => (
                  <li key={image.file_id}>
                    {image.filename} <code>{image.file_id}</code>
                  </li>
                ))}
              </ul>
            </details>
          )}
          <div className="scroll-area">
            {loading && (
              <p className="status" role="status">
                Loading workspace…
              </p>
            )}
            {!loading &&
              (docxMode ? !messages.length : !pptxAnalysis) && (
              <section className="welcome">
                <div className="welcome-icon">
                  <FileText size={45} strokeWidth={1.35} />
                </div>
                <h2>
                  {docxMode
                    ? details?.document
                      ? "What would you like to change?"
                      : "Start with a Word document"
                    : "Start with a PowerPoint"}
                </h2>
                <p>
                  {docxMode
                    ? details?.document
                      ? "Describe an edit below. Each result is saved as a separate version."
                      : "Upload a Word document to edit it and keep a copy of every version."
                    : "Upload a PowerPoint to inspect slide titles, text, shapes, and apply basic text formatting."}
                </p>
                {(docxMode ? !details?.document : !pptxAnalysis) && (
                  <button
                    className="primary"
                    disabled={locked}
                    onClick={() => {
                      if (!selected) {
                        void create();
                      } else if (docxMode) {
                        documentInput.current?.click();
                      } else {
                        pptxInput.current?.click();
                      }
                    }}
                  >
                    {selected ? <UploadIcon size={17} /> : <Plus size={17} />}
                    {selected
                      ? docxMode
                        ? "Choose a DOCX"
                        : "Choose a PPTX"
                      : "Create a session"}
                  </button>
                )}
              </section>
            )}
            {docxMode && messages.length > 0 && (
              <section
                className="conversation"
                aria-label="Conversation"
                aria-live="polite"
              >
                {messages.map((message) => (
                  <ConversationMessage key={message.id} message={message} />
                ))}
                <div ref={end} />
              </section>
            )}
          </div>
          {error && (
            <div role="alert" className="error-bar">
              {error}
              {!details && !loading && (
                <button
                  onClick={() => {
                    setError("");
                    setReload((value) => value + 1);
                  }}
                >
                  Retry
                </button>
              )}
            </div>
          )}
          {pending && (
            <div className="status" role="status">
              {pending}
            </div>
          )}
        </div>

<<<<<<< HEAD
        {docxMode && (
          <footer className="composer-area">
            <form className="composer" onSubmit={send} ref={form}>
              <label htmlFor="edit-instructions">Editing instructions</label>
              <div className="composer-input">
                <textarea
                  id="edit-instructions"
                  value={draft}
                  aria-describedby={details?.document ? "edit-command-help" : undefined}
                  maxLength={12000}
                  rows={2}
                  onChange={(event) => setDraft(event.target.value)}
                  onKeyDown={shortcuts}
                  placeholder={
                    details?.document
                      ? 'Example: Replace "draft" with "final" in p_1'
                      : "Upload a DOCX to begin"
                  }
                  disabled={!details?.document || locked}
                />
                <button
                  className="send"
                  aria-label="Send instructions"
                  disabled={!details?.document || !draft.trim() || locked}
                >
                  <ArrowUp size={21} />
                </button>
              </div>
              {details?.document && (
                <p className="command-help" id="edit-command-help">
                  Format p_1 size=14 · Format headings 1,2 bold=true
                </p>
              )}
            </form>
          </footer>
        )}
        {!docxMode && (
          <footer className="composer-area">
            <form className="composer pptx-edit-form" onSubmit={editPptx}>
              <label htmlFor="pptx-edit-command">PPTX edit instruction</label>
              <div className="composer-input">
                <input
                  id="pptx-edit-command"
                  value={pptxCommand}
                  onChange={(event) => setPptxCommand(event.target.value)}
                  placeholder={
                    pptxFile
                      ? "Format title slide 1 size=28 color=#254678 bold=true"
                      : "Upload a PPTX to enable editing"
                  }
                  disabled={!pptxFile || locked}
                />
                <button
                  className="send"
                  aria-label="Apply PPTX instruction"
                  disabled={!pptxFile || !pptxCommand.trim() || locked}
                >
                  <ArrowUp size={21} />
                </button>
              </div>
              <p className="pptx-command-help">
                Examples: Delete slide 3 · Set slide 1 shape 2 to New title ·
                Format slide 1 shape 2 font="Aptos Display" size=18
              </p>
              {pptxStatus && (
                <p className="pptx-success" role="status">
                  {pptxStatus}
                </p>
              )}
              {pptxDownloadUrl && (
                <a
                  className="artifact"
                  href={pptxDownloadUrl}
                  download="edited.pptx"
                >
                  Download edited PPTX
                </a>
              )}
            </form>
          </footer>
        )}
=======
        <footer className="composer-area">
          <form className="composer" onSubmit={send} ref={form}>
            <label htmlFor="edit-instructions">Editing instructions</label>
            <div className="composer-input">
              <textarea
                id="edit-instructions"
                value={draft}
                aria-describedby={details?.document ? "edit-command-help" : undefined}
                maxLength={12000}
                rows={2}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={shortcuts}
                placeholder={
                  details?.document
                    ? 'Example: Replace "draft" with "final" in p_1'
                    : "Upload a DOCX to begin"
                }
                disabled={!details?.document || locked}
              />
              <button
                className="send"
                aria-label="Send instructions"
                disabled={!details?.document || !draft.trim() || locked}
              >
                <ArrowUp size={21} />
              </button>
            </div>
            {details?.document && (
              <p className="command-help" id="edit-command-help">
                Format p_1 size=14 · Format headings 1,2 bold=true
              </p>
            )}
          </form>
        </footer>
>>>>>>> origin/main
        <input
          hidden
          type="file"
          accept=".docx"
          aria-label="DOCX file"
          ref={documentInput}
          onChange={(event) => upload(event, "docx")}
        />
        <input
          hidden
          type="file"
          accept=".pptx"
          aria-label="PPTX file"
          ref={pptxInput}
          onChange={analyzePptx}
        />
        <input
          hidden
          type="file"
          accept=".png,.jpg,.jpeg"
          aria-label="Image file"
          ref={imageInput}
          onChange={(event) => upload(event, "image")}
        />
      </main>
    </div>
  );
}
