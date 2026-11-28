import { z } from "zod";

export const actions = ["list", "get", "create", "update"];
const id = z.string().uuid();
const note = z
  .object({
    id,
    date: z.string().regex(/^\d{4}-\d{2}-\d{2}$/),
    location: z.string().min(1).max(200),
    notes: z.string().max(4000),
    revision: z.number().int().min(1),
    status: z.enum(["draft", "finalized"]),
  })
  .strict();
const responses = {
  list: z.object({ notes: z.array(note).max(100), next: id.nullable() }).strict(),
  get: z.object({ note }).strict(),
  write: z.object({ status: z.literal("saved"), operation_id: id, note }).strict(),
};
export function notesClient({ origin, credential, transport = fetch }) {
  const target = new URL(origin);
  if (
    target.protocol !== "https:" ||
    target.username ||
    target.password ||
    target.pathname !== "/" ||
    target.search ||
    target.hash ||
    !credential
  )
    throw new Error("GunBase connection unavailable.");
  return async (action, input) => {
    if (!actions.includes(action)) throw new Error("Unsupported operation.");
    const headers = { "Content-Type": "application/json", Authorization: `Bearer ${credential}` };
    if (action === "create" || action === "update") headers["Idempotency-Key"] = input.operation_id;
    // Never auto-generate retry IDs, follow redirects or log payloads/credentials.
    const response = await transport(new URL(`/api/public/hermes-notes/${action}`, target), {
      method: "POST",
      headers,
      body: JSON.stringify(input),
      redirect: "manual",
      signal: AbortSignal.timeout(15000),
    });
    if (!response.ok)
      throw new Error(
        `GunBase operation unavailable (${response.status}). Retain the original operation ID and input.`,
      );
    const schema =
      action === "list" ? responses.list : action === "get" ? responses.get : responses.write;
    const parsed = schema.safeParse(await response.json());
    if (!parsed.success) throw new Error("GunBase readback unavailable.");
    const data = parsed.data;
    if (action === "get" && data.note.id !== input.id)
      throw new Error("GunBase readback unavailable.");
    if (action === "create" || action === "update") {
      if (
        data.operation_id !== input.operation_id ||
        data.note.id !== input.id ||
        data.note.date !== input.date ||
        data.note.location !== input.location ||
        data.note.notes !== input.notes ||
        data.note.status !== "draft" ||
        data.note.revision !== (action === "create" ? 1 : input.expected_revision + 1)
      )
        throw new Error("GunBase readback unavailable.");
    }
    return data;
  };
}
