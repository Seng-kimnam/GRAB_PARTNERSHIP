import { buildApiUrl } from "./api-proxy";
import { supabase } from "./supabase";

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
  ) {
    super(code);
  }
}

async function send(path: string, method: string, body?: unknown): Promise<Response> {
  const { data } = await supabase().auth.getSession();
  const res = await fetch(buildApiUrl(path), {
    method,
    headers: {
      Authorization: `Bearer ${data.session?.access_token ?? ""}`,
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    const detail = (await res.json().catch(() => ({}))).detail;
    throw new ApiError(res.status, typeof detail === "string" ? detail : "error");
  }
  return res;
}

/** The only way to call the backend. It adds the sign-in to every call. */
export async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const res = await send(path, method, body);
  if (res.status === 204) return undefined as T;
  return res.json();
}

/** The proposal PDF, as a link that works only in this browser. There is no public link. */
export const proposalPdf = async (id: string) =>
  URL.createObjectURL(new Blob([await (await send(`/requests/${id}/file`, "GET")).arrayBuffer()], { type: "application/pdf" }));

/** Send the chosen package, or nothing. Never an amount. */
export const approve = (id: string, packageId?: number) =>
  api<{ amount: number }>(`/requests/${id}/approve`, "POST", packageId === undefined ? {} : { package_id: packageId });

/** Approve what the organizer confirmed. Send the offer you are looking at, never an amount. */
export const approveCounter = (id: string, offerId: string) =>
  api<{ amount: number }>(`/requests/${id}/approve-counter`, "POST", { offer_id: offerId });

export const counterOffer = (id: string, amount: number, includes: string) =>
  api<{ offer_id: string }>(`/requests/${id}/offers`, "POST", { amount, includes });

/** Send the last offer again. */
export const keepOffer = (id: string) => api<{ offer_id: string }>(`/requests/${id}/offers/keep`, "POST");

export const askInfo = (id: string, question: string) => api<{ info_id: number }>(`/requests/${id}/ask`, "POST", { question });

export const decline = (id: string, reason: string) => api<{ ok: true }>(`/requests/${id}/decline`, "POST", { reason });

/** A chat reply. The backend sends it on the organizer's own channel. replyTo is the message it answers. */
export const sendReply = (organizerId: string, body: string, replyTo?: number) =>
  api<{ id: number }>(`/conversations/${encodeURIComponent(organizerId)}/messages`, "POST", replyTo === undefined ? { body } : { body, reply_to: replyTo });

/** Gemini writes the words for Ask for info or a counter offer. null means "Please write it yourself". Nothing is sent. */
export const writeDraft = (id: string, kind: "info" | "counter") =>
  api<{ text: string | null }>(`/requests/${id}/draft`, "POST", { for: kind });
