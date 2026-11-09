// The guided search's questions for the API, so agents ask what the site asks and an answer means the same search.
// Written to api/area_api/guided_questions.json; tests/guided-questions.test.ts fails when it is stale.
// Run after changing a question: npx tsx scripts/guided-questions-json.ts
import { writeFileSync } from "node:fs";

import { guidedQuestionsJson } from "../src/lib/guided-questions";

const file = new URL("../../api/area_api/guided_questions.json", import.meta.url);
writeFileSync(file, guidedQuestionsJson());
console.log(file.pathname);
