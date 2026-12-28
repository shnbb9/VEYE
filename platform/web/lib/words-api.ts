import { apiJson, postJson } from "@/lib/api";
import type { SharingTerms, SproutTerms } from "@/lib/member-api";
import type { RichDoc } from "@/components/admin/rich-text-editor";

/* Settings -> Safety and permission words (api/app/words). One text at a time:
   a draft, a preview with whatever stands in the way of publishing, the
   published versions, and the words Veye was built with. */

export type PhoneNumber = { country: string; number: string; checked_on: string };
export type ReplyValue = { doc: RichDoc; numbers: PhoneNumber[] };
export type SproutValue = {
  title: string; purpose: string; recipient: string; information: Record<string, string>;
  never: RichDoc; separate: RichDoc; outside_ai: RichDoc; withdrawal: RichDoc; without: RichDoc; expiry_rule: string;
};
export type SharingValue = {
  summary: RichDoc; details: RichDoc; purpose: string; recipient: string;
  fixed: { base: number; categories: Record<string, string>; companion_use: RichDoc; expiry_rule: string; withdrawal: RichDoc; not_covered: RichDoc; decline_effect: RichDoc };
};
export type SignupValue = { doc: RichDoc };
export type WordsValue = ReplyValue | SproutValue | SharingValue | SignupValue;

export type WordsKind = "reply" | "sprout" | "sharing" | "signup";
export type WordsAbout = {
  key: string; title: string; when: string; who: string; kind: WordsKind; group: string; section: string; text: string;
  source: "built_in" | "published";
  /** A published version that could not be used: the built-in words are said. */
  broken: boolean;
  changed_at: string | null; changed_by: string | null;
};
export type WordsRow = WordsAbout & { has_draft: boolean };
export type WordsGroup = { key: string; title: string; about: string; entries: WordsRow[] };
export type WordsVersion = { number: number; at: string | null; by: string; built_in: boolean; value: WordsValue | null; mark: string | null };
export type WordsDetail = WordsAbout & {
  value: WordsValue; built_in: WordsValue; rules: string[]; lines: { key: string; name: string }[];
  draft: { value: WordsValue; saved_at: string | null; saved_by: string } | null;
  history: WordsVersion[];
  /** Members who said yes and would be asked to read new words. */
  members_asked: number | null; asked_again: string | null;
};
export type WordsProblem = { field: string; why: string; sentence: string };
export type WordsPreview = {
  problems: WordsProblem[];
  shown: { reply?: { before: string; mine: string; after: string }; terms?: SproutTerms | SharingTerms; html?: string } | null;
};

const BASE = "/api/v1/admin/words";
export const listWords = () => apiJson<{ groups: WordsGroup[] }>(BASE);
export const getWords = (key: string) => apiJson<WordsDetail>(`${BASE}/${encodeURIComponent(key)}`);
export const previewWords = (key: string, value: WordsValue) => postJson<WordsPreview>(`${BASE}/${key}/preview`, { value });
export const saveWordsDraft = (key: string, value: WordsValue) => postJson<WordsDetail>(`${BASE}/${key}/draft`, { value }, "PUT");
export const discardWordsDraft = (key: string) => apiJson<WordsDetail>(`${BASE}/${key}/draft`, { method: "DELETE" });
export const publishWords = (key: string) => postJson<WordsDetail>(`${BASE}/${key}/publish`, {});
export const backToBuiltInWords = (key: string) => postJson<WordsDetail>(`${BASE}/${key}/built-in`, {});
