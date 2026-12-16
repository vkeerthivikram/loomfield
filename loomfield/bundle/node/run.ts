import { readFile } from "node:fs/promises";
import { parseArgs } from "node:util";
import { stdin } from "node:process";
import { run } from "./native.ts";

async function main() {
  const { values } = parseArgs({
    options: {
      input: { type: "string", default: "sample.json" },
      allow: { type: "string", multiple: true, default: [] },
      help: { type: "boolean" },
    },
  });
  if (values.help) {
    console.log(
      "node run.ts [--input sample.json|-] [--allow exact-operation]",
    );
    return;
  }
  const chunks: Buffer[] = [];
  if (values.input === "-") for await (const chunk of stdin) chunks.push(chunk);
  const data =
    values.input === "-"
      ? Buffer.concat(chunks).toString("utf8")
      : await readFile(values.input!, "utf8");
  const result = await run(JSON.parse(data), values.allow);
  console.log("LOOMFIELD_RESULT " + JSON.stringify(result));
}
try {
  await main();
} catch (error) {
  console.error(error instanceof Error ? error.message : String(error));
  process.exitCode = 1;
}
