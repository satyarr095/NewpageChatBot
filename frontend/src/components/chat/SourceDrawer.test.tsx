// @vitest-environment jsdom
import { describe, expect, it, vi, beforeEach } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";
import type { ChunkDetail } from "../../types/api";

const chunkMock = vi.fn();
vi.mock("../../lib/apiClient", () => ({
  api: { chat: { chunk: (...args: unknown[]) => chunkMock(...args) } },
}));

const { SourceDrawer } = await import("./SourceDrawer");

const HUSK = "<table><thead><tr><th>Revenue</th></tr></thead><tbody></tbody></table>";
const MARKDOWN = "| Region | Revenue |\n| --- | --- |\n| APAC | 7.8 |";

function detail(extra: Partial<ChunkDetail>): ChunkDetail {
  return {
    chunk_id: "c1",
    filename: "q4.pdf",
    page_numbers: [2],
    content: "Table 2 shows revenue.",
    tables_html: [],
    ...extra,
  };
}

async function render(chunk: ChunkDetail): Promise<string> {
  chunkMock.mockResolvedValue(chunk);
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => {
    root.render(<SourceDrawer projectId="p1" chunkId="c1" label="Source 1" onClose={vi.fn()} />);
  });
  const html = host.innerHTML;
  await act(async () => {
    root.unmount();
  });
  host.remove();
  return html;
}

beforeEach(() => {
  chunkMock.mockReset();
});

describe("source drawer tables", () => {
  it("shows the transcribed rows rather than the parser's empty husk", async () => {
    // The husk renders as a header with no rows, which is what made the
    // drawer look broken for every table.
    const html = await render(detail({ tables_html: [HUSK], tables_markdown: [MARKDOWN] }));
    expect(html).toContain("APAC");
    expect(html).toContain("7.8");
  });

  it("falls back to the parsed html when there is no transcription", async () => {
    // Chunks ingested before transcription existed still have to render.
    const html = await render(
      detail({ tables_html: ["<table><tr><td>EMEA</td></tr></table>"], tables_markdown: [] }),
    );
    expect(html).toContain("EMEA");
  });

  it("ignores a blank transcription instead of hiding the fallback", async () => {
    const html = await render(
      detail({ tables_html: ["<table><tr><td>EMEA</td></tr></table>"], tables_markdown: ["  "] }),
    );
    expect(html).toContain("EMEA");
  });

  it("still renders when the field is absent entirely", async () => {
    const html = await render(detail({ tables_html: [HUSK] }));
    expect(html).toContain("Table 2 shows revenue.");
  });
});
