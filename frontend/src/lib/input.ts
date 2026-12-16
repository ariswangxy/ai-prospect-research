// Turning pasted text or an uploaded CSV into a list of website URLs.

const URLISH = /^(https?:\/\/)?([a-z0-9-]+\.)+[a-z]{2,}(\/\S*)?$/i;

export function parseUrls(text: string): string[] {
  const seen = new Set<string>();
  return text
    .split(/[\s,;]+/)
    .map((t) => t.trim().replace(/^["']|["']$/g, ""))
    .filter((t) => URLISH.test(t))
    .filter((t) => {
      const key = t.toLowerCase().replace(/^https?:\/\//, "").replace(/^www\./, "").replace(/\/$/, "");
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
}

/** Uses a column named website/url/domain if present, otherwise the first column. */
export function parseCsv(text: string): string[] {
  const rows = text.split(/\r?\n/).filter((r) => r.trim());
  if (!rows.length) return [];
  const cells = (row: string) => row.split(",").map((c) => c.trim().replace(/^"|"$/g, ""));
  const header = cells(rows[0]).map((h) => h.toLowerCase());
  const named = header.findIndex((h) => ["website", "url", "domain", "site"].includes(h));
  const column = named >= 0 ? named : 0;
  const body = named >= 0 || !URLISH.test(cells(rows[0])[0] ?? "") ? rows.slice(1) : rows;
  return parseUrls(body.map((r) => cells(r)[column] ?? "").join("\n"));
}
