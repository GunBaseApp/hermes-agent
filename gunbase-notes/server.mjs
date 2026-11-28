import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import { notesClient } from "./client.mjs";

export function notesMcp(config) {
  const call = notesClient(config);
  const server = new McpServer({ name: "gunbase-historical-notes", version: "1.0.0" });
  const id = z.string().uuid();
  const payload = {
    id,
    date: z.string().regex(/^\d{4}-\d{2}-\d{2}$/),
    location: z.string().min(1).max(200),
    notes: z.string().max(4000),
  };
  const definitions = {
    list: { after: id.nullable(), limit: z.number().int().min(1).max(100) },
    get: { id },
    create: { operation_id: id, ...payload },
    update: {
      operation_id: id,
      ...payload,
      expected_revision: z.number().int().min(1).max(2147483646),
    },
  };
  for (const [action, inputSchema] of Object.entries(definitions)) {
    server.registerTool(
      `gunbase_notes_${action}`,
      {
        description: `${action} account-private historical administrative notes (date, location, supplied text only). Reuse exact operation IDs and payloads after uncertain writes; finalized notes cannot be changed.`,
        inputSchema: z.object(inputSchema).strict(),
        annotations: {
          readOnlyHint: ["list", "get"].includes(action),
          destructiveHint: false,
          idempotentHint: true,
          openWorldHint: true,
        },
      },
      async (input) => {
        try {
          const result = await call(action, input);
          return {
            content: [{ type: "text", text: JSON.stringify(result) }],
            structuredContent: result,
          };
        } catch {
          return {
            isError: true,
            content: [
              {
                type: "text",
                text: "GunBase operation not verified. Retain the exact operation ID and input for retry.",
              },
            ],
          };
        }
      },
    );
  }
  return server;
}
