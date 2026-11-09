import assert from "node:assert/strict";
import test from "node:test";

import { pickOnSubmit } from "../src/lib/search-submit";
import type { SearchResult } from "../src/lib/fixtures";

const row = (label: string) => ({ label }) as unknown as SearchResult;
const ncl = row("Clifton South");
const ec2a = row("Clifton Street");

test("Enter waits while the list belongs to an older query", () => {
  assert.equal(pickOnSubmit([ncl], "clifton", "clifton street", 0), "wait");
});

test("Enter takes the first row of the current query's list", () => {
  assert.equal(pickOnSubmit([ec2a], "clifton street", "clifton street", 0), ec2a);
});

test("Enter takes the highlighted row", () => {
  const rows = [row("a"), row("b"), row("c")];
  assert.equal(pickOnSubmit(rows, "x", "x", 2), rows[2]);
});

test("Enter on an empty current list waits", () => {
  assert.equal(pickOnSubmit([], "x", "x", -1), "wait");
});
