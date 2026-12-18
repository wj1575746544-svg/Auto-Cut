// Keep Auto-Cut's materials in a job-local Reference and reuse My Wiki's evidence gates.
import { promises as fs } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const [project, file, vault] = process.argv.slice(2);
const load = (name) => import(pathToFileURL(path.join(project, "scripts", "core", `${name}.mjs`)));
const { extractLocalDocument, sourceTypeForLocalFile } = await load("document-extractor");
const { captureSource } = await load("capture-service");
const filename = path.basename(file);
const snapshotReference = `references/originals/source${path.extname(filename)}`;
const snapshot = path.join(vault, snapshotReference);
const cacheRoot = path.join(vault, ".my-wiki", "cache");
await fs.mkdir(path.dirname(snapshot), { recursive: true });
await fs.mkdir(cacheRoot, { recursive: true });
await fs.copyFile(file, snapshot);

const extracted = await extractLocalDocument({
  file: snapshot,
  filename,
  dependencyRoot: path.join(project, "assets", "dashboard"),
  cacheRoot,
});
const reference = await captureSource({
  vault,
  title: "Source",
  sourceType: sourceTypeForLocalFile(filename),
  snapshotReference,
  originalFilename: filename,
  content: extracted.content,
  extractionStatus: extracted.status,
  extractionMethod: extracted.method,
  extractionQuality: extracted.quality,
  extractionWarnings: extracted.warnings,
  extractionReport: extracted.extractionReport,
  extractionDocument: extracted.document,
  embeddedAssets: extracted.assets,
  requireLocalAttachments: true,
  requireSnapshot: true,
  shouldMirrorImages: false,
});
const report = reference.extractionReport && JSON.parse(await fs.readFile(path.join(vault, reference.extractionReport), "utf8"));
if (reference.status !== "inbox" || !report?.acceptance?.accepted) {
  throw new Error(`${filename}: ${[
    ...new Set([...reference.followupReasons, ...(report?.acceptance?.hard_failures || []), extracted.message].filter(Boolean)),
  ].join(" / ") || "未通过提取核验"}`);
}
const note = await fs.readFile(reference.path, "utf8");
const start = note.indexOf("\n## Capture\n");
const end = note.lastIndexOf("\n## Images\n");
if (start < 0 || end <= start) throw new Error("My Wiki Reference 缺少 Capture 正文");
// Parsers may print progress on stdout. The result file is the bridge response.
await fs.writeFile(path.join(vault, "capture.json"), JSON.stringify({
  filename,
  sha256: report.source.sha256,
  method: report.selected_method,
  warnings: report.acceptance.warnings,
  content: note.slice(start + "\n## Capture\n".length, end).trim(),
}), { encoding: "utf8", flag: "wx" });
