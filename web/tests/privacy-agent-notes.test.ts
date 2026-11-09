import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const source = readFileSync(new URL("../src/app/privacy/page.tsx", import.meta.url), "utf8").replace(/\s+/g, " ");

function paragraph(testId: string): string {
  const match = new RegExp(`data-testid="${testId}">(.*?)</p>`).exec(source);
  assert.ok(match, testId);
  return match[1];
}

test("/privacy says plainly what agents send with a call, what is stored and for how long", () => {
  const notes = paragraph("privacy-agent-notes");
  for (const text of [
    "<code>intent</code>", "a 1 to 5 rating", "what was good, what was bad or missing", "without asking you first",
    "e-mail addresses, phone numbers and full postcodes", "the tool called, whether it worked",
    "not your IP address or user agent", "for 90 days",
  ]) assert.ok(notes.includes(text), text);
});

test("/privacy says feedback gets no reply and where a fix shows", () => {
  const feedback = paragraph("privacy-agent-feedback");
  for (const text of ["no way to reply", '<Link href="/changelog">changelog</Link>', "for 12 months"]) {
    assert.ok(feedback.includes(text), text);
  }
});
