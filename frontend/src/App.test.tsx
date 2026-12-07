import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { App } from "./App";
import { api } from "./api";

vi.mock("./api", async (original) => ({
  ...(await original<typeof import("./api")>()),
  api: {
    sessions: vi.fn(),
    create: vi.fn(),
    details: vi.fn(),
    messages: vi.fn(),
    upload: vi.fn(),
    analyzePptx: vi.fn(),
    editPptx: vi.fn(),
    send: vi.fn(),
  },
}));

const session = { id: "session-a", created_at: "2026-12-06T00:00:00Z" };
const document = {
  file_id: "file-a",
  filename: "sample.docx",
  kind: "docx",
} as const;

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.resetAllMocks();
});

test("creates a session, uploads, sends two edits, and shows saved versions and citations", async () => {
  const user = userEvent.setup();
  vi.mocked(api.sessions).mockResolvedValue([]);
  vi.mocked(api.create).mockResolvedValue(session);
  vi.mocked(api.details)
    .mockResolvedValueOnce({
      ...session,
      document: null,
      active_version: null,
      images: [],
      paragraphs: [],
    })
    .mockResolvedValue({
      ...session,
      document,
      active_version: null,
      images: [],
      paragraphs: [
        { id: "p_1", text_preview: "Original text", text_length: 13, truncated: false },
      ],
    });
  vi.mocked(api.upload).mockResolvedValue(document);
  vi.mocked(api.send).mockResolvedValue({ reply: "Saved", errors: [] });
  const first = {
    id: 1,
    role: "assistant" as const,
    content: "Saved version 1",
    artifact_id: "a1",
    version: 1,
    citations: [
      {
        id: "C1",
        title: "Reference",
        url: "https://example.com",
        filename: null,
        element_id: null,
      },
    ],
  };
  vi.mocked(api.messages)
    .mockResolvedValueOnce([])
    .mockResolvedValueOnce([first])
    .mockResolvedValue([
      first,
      { ...first, id: 2, artifact_id: "a2", version: 2, citations: [] },
    ]);

  render(<App />);
  await user.click(
    await screen.findByRole("button", { name: "Create a session" }),
  );
  await screen.findByRole("button", { name: "Choose a DOCX" });
  const file = new File(["docx"], "sample.docx");
  await user.upload(screen.getByLabelText("DOCX file"), file);
  await screen.findByText("sample.docx");
  await user.click(screen.getByRole("button", { name: "Use ID" }));
  expect(
    screen.getByLabelText<HTMLTextAreaElement>("Editing instructions").value,
  ).toBe("Set p_1 to ");
  await user.type(
    screen.getByLabelText("Editing instructions"),
    "Draft",
  );
  expect(api.upload).toHaveBeenCalledWith(session.id, file, "docx");
  await user.click(screen.getByRole("button", { name: "Send instructions" }));
  expect(
    (
      await screen.findByRole("link", { name: /Download version 1/ })
    ).getAttribute("href"),
  ).toBe("/api/artifacts/a1/download");
  expect(
    screen.getByRole("link", { name: "Reference" }).getAttribute("href"),
  ).toBe("https://example.com");
  await user.type(
    screen.getByLabelText("Editing instructions"),
    'Replace "Draft" with "Final"',
  );
  await user.click(screen.getByRole("button", { name: "Send instructions" }));
  expect(
    (
      await screen.findByRole("link", { name: /Download version 2/ })
    ).getAttribute("href"),
  ).toBe("/api/artifacts/a2/download");
  expect(screen.getByRole("link", { name: /Download version 1/ })).toBeTruthy();
});

test("uses the session image upload and displays upload and persisted edit errors", async () => {
  const user = userEvent.setup();
  vi.mocked(api.sessions).mockResolvedValue([session]);
  vi.mocked(api.details).mockResolvedValue({
    ...session,
    document,
    active_version: null,
    images: [],
    paragraphs: [
      { id: "p_1", text_preview: "Original", text_length: 8, truncated: false },
    ],
  });
  vi.mocked(api.messages)
    .mockResolvedValueOnce([])
    .mockResolvedValue([
      {
        id: 1,
        role: "assistant",
        content: "The edit could not be completed.",
        artifact_id: null,
        version: null,
        citations: [],
      },
    ]);
  vi.mocked(api.upload).mockRejectedValue(new Error("The image is invalid."));
  vi.mocked(api.send).mockResolvedValue({
    reply: "The edit could not be completed.",
    errors: ["Bad target"],
  });

  render(<App />);
  await screen.findByText("sample.docx");
  const image = new File(["invalid"], "picture.png", { type: "image/png" });
  await user.upload(screen.getByLabelText("Image file"), image);
  expect((await screen.findByRole("alert")).textContent).toMatch(
    "The image is invalid.",
  );
  expect(api.upload).toHaveBeenCalledWith(session.id, image, "image");
  await user.type(
    screen.getByLabelText("Editing instructions"),
    "Set p_99 to Missing",
  );
  await user.click(screen.getByRole("button", { name: "Send instructions" }));
  await screen.findByText("The edit could not be completed.");
  await waitFor(() =>
    expect(screen.queryByRole("link", { name: /Download version/ })).toBeNull(),
  );
});

test("switches between DOCX and PPTX work modes", async () => {
  const user = userEvent.setup();
  vi.stubGlobal("URL", {
    createObjectURL: vi.fn(() => "blob:edited"),
    revokeObjectURL: vi.fn(),
  });
  vi.mocked(api.sessions).mockResolvedValue([session]);
  vi.mocked(api.details).mockResolvedValue({
    ...session,
    document: null,
    active_version: null,
    images: [],
    paragraphs: [],
  });
  vi.mocked(api.messages).mockResolvedValue([]);
  vi.mocked(api.analyzePptx).mockResolvedValue({
    filename: "deck.pptx",
    slide_count: 1,
    slides: [
      {
        slide_number: 1,
        title: "Overview",
        shapes: [
          {
            shape_id: 2,
            name: "Title 1",
            type: "PLACEHOLDER",
            text: "Overview",
            text_length: 8,
            truncated: false,
            formatting: [],
          },
        ],
      },
    ],
  });

  render(<App />);
  await screen.findByRole("button", { name: "Upload DOCX" });
  await user.click(screen.getByRole("button", { name: "PPTX" }));
  await screen.findByRole("button", { name: "Upload PPTX" });
  await user.upload(
    screen.getByLabelText("PPTX file"),
    new File(["pptx"], "deck.pptx"),
  );
  expect(await screen.findByText("deck.pptx")).toBeTruthy();
  expect(screen.getByText("Shape 2")).toBeTruthy();
  expect(screen.getByLabelText("PPTX edit instruction")).toBeTruthy();
  expect(
    screen.queryByLabelText("Editing instructions"),
  ).toBeNull();
  vi.mocked(api.editPptx).mockResolvedValue(new Blob(["edited"]));
  await user.type(
    screen.getByLabelText("PPTX edit instruction"),
    "Format title slide 1 size=28",
  );
  await user.click(
    screen.getByRole("button", { name: "Apply PPTX instruction" }),
  );
  expect(
    await screen.findByText(
      "PPTX updated successfully. The preview shows the latest version.",
    ),
  ).toBeTruthy();
  expect(
    screen.getByRole("link", { name: "Download edited PPTX" }),
  ).toBeTruthy();
  await user.click(screen.getByRole("button", { name: "DOCX" }));
  await screen.findByRole("button", { name: "Upload DOCX" });
});
