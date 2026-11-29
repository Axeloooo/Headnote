import { createHttpClient } from "./http";

const json = (body: unknown, status = 200) =>
  Promise.resolve(new Response(JSON.stringify(body), { status }));

afterEach(() => vi.unstubAllGlobals());

describe("http client", () => {
  it("turns /chat into prose followed by source pills", async () => {
    const fetchMock = vi.fn(() =>
      json({
        conversation_id: "3f2c9a4e-8b1d-4c6e-9f0a-1b2c3d4e5f60",
        reply: "Sixty days.",
        sources: [
          { id: "s1", label: "Contract, part 1", document: "Contract", excerpt: "60 days" },
        ],
        elapsed_ms: 1200,
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const answer = await createHttpClient().ask(
      "Notice period?",
      "3f2c9a4e-8b1d-4c6e-9f0a-1b2c3d4e5f60",
    );
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/chat",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          message: "Notice period?",
          conversation_id: "3f2c9a4e-8b1d-4c6e-9f0a-1b2c3d4e5f60",
        }),
      }),
    );
    expect(answer.segments).toEqual([
      { type: "text", text: "Sixty days." },
      { type: "source", sourceId: "s1" },
    ]);
    expect(answer.conversationId).toBe("3f2c9a4e-8b1d-4c6e-9f0a-1b2c3d4e5f60");
    expect(answer.elapsedMs).toBe(1200);
  });

  it("builds collections from the document list", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) =>
        url.endsWith("/documents")
          ? json([
              {
                id: 2,
                title: "B",
                collection: "Legal",
                kind: "pdf",
                chunks: 3,
                created_at: "2026-10-02T10:00:00Z",
              },
              {
                id: 1,
                title: "A",
                collection: "Legal",
                kind: "note",
                chunks: 1,
                created_at: "2026-10-01T10:00:00Z",
              },
            ])
          : json([
              {
                id: "3f2c9a4e-8b1d-4c6e-9f0a-1b2c3d4e5f60",
                title: "first chat",
                created_at: "2026-10-01T10:00:00Z",
              },
            ]),
      ),
    );
    const workspace = await createHttpClient().getWorkspace();
    expect(workspace.collections).toEqual([{ id: "Legal", name: "Legal", count: 2 }]);
    expect(workspace.documents[0]).toMatchObject({ id: "2", addedAt: "2026-10-02", chunks: 3 });
    expect(workspace.recent).toEqual([
      { id: "3f2c9a4e-8b1d-4c6e-9f0a-1b2c3d4e5f60", title: "first chat" },
    ]);
  });

  it("pairs saved messages into turns", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        json([
          { id: 1, role: "user", content: "Hi" },
          { id: 2, role: "assistant", content: "Hello" },
        ]),
      ),
    );
    const turns = await createHttpClient().getConversation("1");
    expect(turns).toHaveLength(1);
    expect(turns[0].question).toBe("Hi");
    expect(turns[0].answer.segments).toEqual([{ type: "text", text: "Hello" }]);
  });

  it("surfaces the API's detail and network failures", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => json({ detail: "conversation not found" }, 404)),
    );
    await expect(createHttpClient().getConversation("9")).rejects.toThrow(
      "The API answered 404. conversation not found.",
    );
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.reject(new TypeError("offline"))),
    );
    await expect(createHttpClient().getWorkspace()).rejects.toThrow("could not be reached");
  });
});

describe("anonymous session", () => {
  beforeEach(() => window.localStorage.clear());

  const sentSession = (fetchMock: ReturnType<typeof vi.fn>, call: number) =>
    (fetchMock.mock.calls[call][1] as RequestInit & { headers: Record<string, string> }).headers[
      "X-Headnote-Session"
    ];

  it("sends the same random token with every request from this browser", async () => {
    const fetchMock = vi.fn(() => json([]));
    vi.stubGlobal("fetch", fetchMock);
    const http = createHttpClient();
    await http.getWorkspace();
    await http.getConversation("abc");
    const token = sentSession(fetchMock, 0);
    expect(token).toMatch(/^[0-9a-f]{64}$/);
    expect(sentSession(fetchMock, 1)).toBe(token);
    expect(sentSession(fetchMock, 2)).toBe(token);
    expect(window.localStorage.getItem("headnote.session")).toBe(token);
  });

  it("starts a new session when none is saved", async () => {
    const fetchMock = vi.fn(() => json([]));
    vi.stubGlobal("fetch", fetchMock);
    await createHttpClient().getConversation("abc");
    const first = sentSession(fetchMock, 0);
    window.localStorage.clear();
    await createHttpClient().getConversation("abc");
    expect(sentSession(fetchMock, 1)).not.toBe(first);
  });
});

describe("API_BASE", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.resetModules();
  });

  it("falls back to /api when VITE_API_URL is empty", async () => {
    vi.stubEnv("VITE_API_URL", "");
    const { API_BASE } = await import("./http");
    expect(API_BASE).toBe("/api");
  });

  it("uses VITE_API_URL without a trailing slash", async () => {
    vi.stubEnv("VITE_API_URL", "https://api.example.com/");
    const { API_BASE } = await import("./http");
    expect(API_BASE).toBe("https://api.example.com");
  });
});
