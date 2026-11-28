import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { notesMcp } from "./server.mjs";

try {
  const server = notesMcp({
    origin: process.env.GUNBASE_ORIGIN,
    credential: process.env.GUNBASE_HERMES_NOTES_SECRET,
  });
  await server.connect(new StdioServerTransport());
} catch {
  // stdout belongs exclusively to MCP; never print exceptions, configuration or payloads.
  process.stderr.write("GunBase connection unavailable.\n");
  process.exitCode = 1;
}
