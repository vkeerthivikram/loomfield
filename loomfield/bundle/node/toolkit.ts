import { spawn } from "node:child_process";
import {
  mkdtemp,
  readFile,
  realpath,
  rename,
  rm,
  stat,
  writeFile,
} from "node:fs/promises";
import { tmpdir } from "node:os";
import { isAbsolute, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { parse } from "csv-parse/sync";
import { Decimal } from "decimal.js";
import { getQuickJS } from "quickjs-emscripten";
import type { Json, Tool } from "./types.ts";

function credential(key: string): string {
  const value = process.env[key];
  if (!value)
    throw new Error(
      "Set " + key + " on this machine or in Studio Connections.",
    );
  return value;
}

export async function jsTool(source: string, value: Json): Promise<Json> {
  const quickjs = await getQuickJS();
  const sandbox = quickjs.newContext();
  try {
    sandbox.runtime.setMemoryLimit(32_000_000);
    sandbox.runtime.setMaxStackSize(256_000);
    const deadline = Date.now() + 5000;
    sandbox.runtime.setInterruptHandler(() => Date.now() > deadline);
    const bound = sandbox.newString(JSON.stringify(value));
    sandbox.setProp(sandbox.global, "loomfieldInput", bound);
    bound.dispose();
    const result = sandbox.unwrapResult(
      sandbox.evalCode(
        source + "\nJSON.stringify(run(JSON.parse(loomfieldInput)));",
      ),
    );
    try {
      const serialized = sandbox.dump(result);
      if (typeof serialized !== "string")
        throw new Error("JavaScript tool must return a JSON value.");
      return JSON.parse(serialized);
    } finally {
      result.dispose();
    }
  } finally {
    sandbox.dispose();
  }
}

function expenseTotals(value: Json): Json {
  if (
    !value ||
    typeof value !== "object" ||
    Array.isArray(value) ||
    typeof value.csv !== "string"
  ) {
    throw new Error("Provide an object with a CSV string.");
  }
  const rows: string[][] = parse(value.csv, {
    bom: true,
    skip_empty_lines: true,
  });
  const headers = rows.shift() ?? [];
  const columns = ["category", "amount", "currency"].map((name) =>
    headers.indexOf(name),
  );
  if (columns.includes(-1))
    throw new Error("CSV needs category, amount and currency columns");
  const totals = new Map<
    string,
    Map<string, { value: Decimal; places: number }>
  >();
  for (const [index, row] of rows.entries()) {
    const [category, raw, currency] = columns.map((column) =>
      row[column]?.trim(),
    );
    if (
      !category ||
      !currency ||
      !raw ||
      !/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(raw)
    ) {
      throw new Error("Invalid expense on row " + (index + 2));
    }
    const amount = new Decimal(raw);
    const places = Math.max(
      0,
      (raw.split(/[eE]/)[0].split(".")[1]?.length ?? 0) -
        Number(raw.split(/[eE]/)[1] || 0),
    );
    if (!amount.isFinite() || places > 1000 || Math.abs(amount.e) > 1000)
      throw new Error("Invalid expense on row " + (index + 2));
    const currencyCode = currency.toUpperCase();
    let items = totals.get(currencyCode);
    if (!items) {
      items = new Map();
      totals.set(currencyCode, items);
    }
    const previous = items.get(category);
    items.set(category, {
      value: previous ? previous.value.plus(amount) : amount,
      places: Math.max(previous?.places ?? 0, places),
    });
  }
  return Object.fromEntries(
    [...totals.keys()].sort().map((currency) => [
      currency,
      Object.fromEntries(
        [...totals.get(currency)!.keys()].sort().map((name) => {
          const total = totals.get(currency)!.get(name)!;
          return [name, total.value.toFixed(total.places)];
        }),
      ),
    ]),
  );
}

function formattedTotals(value: Json): string {
  if (!value || typeof value !== "object")
    throw new Error("Provide calculated totals.");
  return Object.entries(value)
    .flatMap(([currency, categories]) =>
      Object.entries(categories as Record<string, string>).map(
        ([name, amount]) => `${currency} · ${name}: ${amount}`,
      ),
    )
    .join("\n");
}

async function http(tool: Tool, input: Json): Promise<Json> {
  const method = tool.method ?? "GET";
  const fields =
    input && typeof input === "object" && !Array.isArray(input)
      ? { ...input }
      : {};
  const endpoint = new URL(
    tool.url!.replace(/\{([a-zA-Z_]\w*)\}/g, (_, parameter) => {
      if (!Object.hasOwn(fields, parameter))
        throw new Error("Missing URL path parameter: " + parameter);
      const result = encodeURIComponent(String(fields[parameter]));
      delete fields[parameter];
      return result.replace(
        /[!'()*]/g,
        (character) => "%" + character.charCodeAt(0).toString(16).toUpperCase(),
      );
    }),
  );
  if (method === "GET")
    for (const [key, value] of Object.entries(fields)) {
      for (const item of Array.isArray(value) ? value : [value])
        endpoint.searchParams.append(key, String(item));
    }
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };
  if (tool.secret)
    headers.Authorization = "Bearer " + credential(tool.secret.toUpperCase());
  const response = await fetch(endpoint, {
    method,
    headers,
    redirect: "error",
    signal: AbortSignal.timeout(90_000),
    body:
      method === "GET"
        ? undefined
        : JSON.stringify(
            input && typeof input === "object" && !Array.isArray(input)
              ? fields
              : input,
          ),
  });
  if (!response.ok)
    throw new Error("Operation returned HTTP " + response.status);
  const reader = response.body?.getReader();
  if (!reader) return null;
  const chunks: Uint8Array[] = [];
  let total = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > 4_000_000) throw new Error("Response exceeded 4 MB");
      chunks.push(value);
    }
  } finally {
    await reader.cancel();
  }
  const body = Buffer.concat(chunks).toString("utf8");
  return body ? JSON.parse(body) : null;
}
async function fileTool(
  path: string,
  write: boolean,
  value: Json,
): Promise<Json> {
  if (!isAbsolute(path))
    throw new Error("Choose an absolute local file path for this binding");
  if (!write) {
    if ((await stat(path)).size > 4_000_000)
      throw new Error("File exceeds 4 MB");
    return readFile(path, "utf8");
  }
  const directory = await mkdtemp(join(path, "..", ".loomfield-"));
  try {
    const target = join(directory, "output");
    const text =
      typeof value === "string" ? value : JSON.stringify(value, null, 2);
    await writeFile(target, text, { mode: 0o600 });
    await rename(target, path);
    return { written: Buffer.byteLength(text) };
  } finally {
    await rm(directory, { recursive: true, force: true });
  }
}

async function command(argv: string[], value: Json): Promise<Json> {
  const directory = await mkdtemp(join(tmpdir(), "loomfield-command-"));
  try {
    const stdout = await new Promise<string>((resolve, reject) => {
      const env = Object.fromEntries(
        Object.entries(process.env).filter(([key]) =>
          ["PATH", "SYSTEMROOT", "WINDIR", "LANG", "TMP", "TEMP"].includes(
            key.toUpperCase(),
          ),
        ),
      );
      const child = spawn(argv[0], argv.slice(1), {
        cwd: directory,
        env,
        timeout: 30_000,
        stdio: ["pipe", "pipe", "ignore"],
        windowsHide: true,
      });
      const data: Buffer[] = [];
      let total = 0;
      child.on("error", reject);
      child.stdin.on("error", reject);
      child.stdout.on("data", (chunk) => {
        total += chunk.byteLength;
        if (total > 4_000_000) {
          child.kill();
          reject(new Error("Command output exceeded 4 MB"));
        } else data.push(chunk);
      });
      child.on("close", (code) =>
        code === 0
          ? resolve(Buffer.concat(data).toString("utf8").trim())
          : reject(new Error("Program failed or timed out")),
      );
      child.stdin.end(JSON.stringify(value));
    });
    try {
      return JSON.parse(stdout);
    } catch {
      return stdout;
    }
  } finally {
    await rm(directory, { recursive: true, force: true });
  }
}

function commandArguments(argv: string[]): string {
  const args = argv.map((arg) =>
    JSON.stringify(arg).replace(
      /[^\x20-\x7e]/g,
      (ch) => "\\u" + ch.charCodeAt(0).toString(16).padStart(4, "0"),
    ),
  );
  return "[" + args.join(", ") + "]";
}

export async function invoke(
  tool: Tool,
  value: Json,
  allowed: Set<string>,
): Promise<Json> {
  switch (tool.kind) {
    case "expenses":
      return expenseTotals(value);
    case "format_totals":
      return formattedTotals(value);
    case "javascript": {
      const root = await realpath(
        fileURLToPath(new URL("./tools/", import.meta.url)),
      );
      const file = await realpath(
        fileURLToPath(new URL(tool.file!, import.meta.url)),
      );
      const inside = relative(root, file);
      if (
        inside === ".." ||
        inside.startsWith("../") ||
        inside.startsWith("..\\") ||
        isAbsolute(inside)
      )
        throw new Error("Invalid tool path");
      return jsTool(await readFile(file, "utf8"), value);
    }
    case "http": {
      if (
        tool.method &&
        tool.method !== "GET" &&
        !allowed.has(tool.method + " " + tool.url)
      )
        throw new Error("Review permission for this API write");
      return http(tool, value);
    }
    case "file": {
      const path = credential("LOOMFIELD_FILE_" + tool.binding!.toUpperCase());
      if (tool.mode === "write" && !allowed.has("Write file " + path))
        throw new Error("Review permission for this file write");
      return fileTool(path, tool.mode === "write", value);
    }
    case "command":
      if (!allowed.has("Run program " + commandArguments(tool.argv!)))
        throw new Error("Review permission for this command");
      return command(tool.argv!, value);
    default:
      throw new Error("Unsupported tool type: " + tool.kind);
  }
}
