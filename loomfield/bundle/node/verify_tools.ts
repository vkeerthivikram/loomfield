import { isDeepStrictEqual } from "node:util";
import { jsTool } from "./toolkit.ts";
import type { Json } from "./types.ts";

const data: Buffer[] = [];
for await (const chunk of process.stdin) data.push(chunk);
const tools: Record<
  string,
  { source: string; fixtures: { input: Json; expected: Json }[] }
> = JSON.parse(Buffer.concat(data).toString("utf8"));
try {
  for (const [name, tool] of Object.entries(tools)) {
    for (const fixture of tool.fixtures) {
      if (
        !isDeepStrictEqual(
          await jsTool(tool.source, fixture.input),
          fixture.expected,
        )
      ) {
        throw new Error("Generated tool failed its fixture: " + name);
      }
    }
  }
  console.log("LOOMFIELD_RESULT true");
} catch (error) {
  console.error(error instanceof Error ? error.message : String(error));
  process.exitCode = 1;
}
