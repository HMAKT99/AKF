import { App, TFile } from "obsidian";
import type { AKFUnit } from "akf-format";
import { toJSON } from "akf-format";

/** Drop an `akf:`/`_akf:` entry from frontmatter lines, including the indented
 * child lines of a native-YAML block (as the Python SDK writes it). */
function withoutAkf(lines: string[]): string[] {
  const out: string[] = [];
  let skipping = false;
  for (const line of lines) {
    if (line.startsWith("akf:") || line.startsWith("_akf:")) {
      skipping = true;
      continue;
    }
    if (skipping && (line.startsWith(" ") || line.startsWith("\t") || line.startsWith("- "))) {
      continue;
    }
    skipping = false;
    out.push(line);
  }
  return out;
}

/** YAML single-quoted scalar: the only escape is doubling the quote. */
function yamlQuote(s: string): string {
  return `'${s.replace(/'/g, "''")}'`;
}

/**
 * Write AKF metadata into a markdown file's YAML frontmatter.
 */
export async function writeAKFToFile(
  app: App,
  file: TFile,
  unit: AKFUnit,
  frontmatterKey: string
): Promise<void> {
  const compactJson = toJSON(unit);

  await app.vault.process(file, (content) => {
    // Check if frontmatter exists
    if (content.startsWith("---\n")) {
      const endIdx = content.indexOf("\n---", 4);
      if (endIdx > 0) {
        const frontmatter = content.slice(4, endIdx);
        const rest = content.slice(endIdx + 4);
        // Remove any existing akf/_akf entry (one line or a nested block)
        const lines = withoutAkf(frontmatter.split("\n"));
        lines.push(`${frontmatterKey}: ${yamlQuote(compactJson)}`);
        return `---\n${lines.join("\n")}\n---${rest}`;
      }
    }
    // No frontmatter — prepend it
    return `---\n${frontmatterKey}: ${yamlQuote(compactJson)}\n---\n${content}`;
  });
}

/**
 * Remove AKF metadata from a markdown file's frontmatter.
 */
export async function removeAKFFromFile(
  app: App,
  file: TFile
): Promise<boolean> {
  let removed = false;

  await app.vault.process(file, (content) => {
    if (!content.startsWith("---\n")) return content;

    const endIdx = content.indexOf("\n---", 4);
    if (endIdx <= 0) return content;

    const frontmatter = content.slice(4, endIdx);
    const rest = content.slice(endIdx + 4);
    const lines = frontmatter.split("\n");
    const filtered = withoutAkf(lines);

    if (filtered.length < lines.length) {
      removed = true;
      if (filtered.every((l) => l.trim() === "")) {
        // Frontmatter is now empty — remove it entirely
        return rest.startsWith("\n") ? rest.slice(1) : rest;
      }
      return `---\n${filtered.join("\n")}\n---${rest}`;
    }
    return content;
  });

  return removed;
}
