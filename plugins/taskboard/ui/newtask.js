// newtask.js - New Task (docs/36 "In the UI"): a draft the server keeps, opened on the same page as any task, so making
// a task and changing one are the same thing. The draft goes on the board with Create; closing its tab with nothing in
// it deletes it, and one with something in it is kept as a draft (index.js `followDrafts`).

import { TaskActions } from "./actions.js";
import { storeOf } from "./model.js";

const STARTED = ["title", "description", "due", "priority", "labels", "links", "checklist", "mode", "model", "effort"];

// `start`: what the draft begins with - {title, description, column, due, priority, labels, links, ...}. `from`: the view
// tab it is started from (the page opens beside it). Resolves to the draft's id, or null.
export async function startTask(ied, start = {}, from = "") {
	const store = storeOf(ied, ied.workspace.wsId);
	const set = {};
	for (const key of STARTED) {
		const value = start[key];
		if (value !== undefined && value !== "" && !(Array.isArray(value) && !value.length)) set[key] = value;
	}
	const answer = await store.attempt("create", { draft: true, set, column: start.column || "" });
	if (!answer) return null;
	await new TaskActions(ied, store).open(answer.id, { from });
	return answer.id;
}
