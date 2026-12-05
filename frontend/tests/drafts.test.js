// drafts.test.js - what is typed in a box and not used, against a fake protocol client (docs/15 "Never lose input"):
// kept after typing rests, given back to a box made again, never over a box in use, forgotten once used, and another
// viewer's change shown in a box at rest.

import { test, assertEqual, assertTrue } from "./harness.js";
import { DraftStore } from "/ui-kit/drafts.js";

function fakeClient() {
	const client = { clientId: "c1", handlers: new Map(), sent: [] };
	client.subscribe = (topic, handler) => {
		client.handlers.set(topic, handler);
		return () => client.handlers.delete(topic);
	};
	client.request = (method, params) => {
		client.sent.push({ method, params });
		return Promise.resolve({});
	};
	return client;
}

// Timers run by hand: what waits half a second is sent by run().
function fakeTimers() {
	const timers = { next: 1, waiting: new Map() };
	timers.setTimeout = (fn) => {
		const id = timers.next++;
		timers.waiting.set(id, fn);
		return id;
	};
	timers.clearTimeout = (id) => timers.waiting.delete(id);
	timers.run = () => {
		const due = [...timers.waiting.values()];
		timers.waiting.clear();
		due.forEach((fn) => fn());
	};
	return timers;
}

function settled() {
	return new Promise((resolve) => setTimeout(resolve, 0));
}

function typeInto(field, text) {
	field.value = text;
	field.dispatchEvent(new Event("input", { bubbles: true }));
}

function made() {
	const client = fakeClient();
	const timers = fakeTimers();
	const store = new DraftStore(timers);
	store.connect(client, "w1");
	return { client, timers, store };
}

test("drafts: what is typed is kept once typing rests, and a box made again gets it back", async () => {
	const { client, timers, store } = made();
	client.handlers.get("drafts:w1").snap({ drafts: {} });
	const field = document.createElement("textarea");
	store.keep(field, "taskboard.changes:T-1");
	typeInto(field, "Use the second");
	assertEqual(client.sent.length, 0, "not at every key");
	timers.run();
	assertEqual(client.sent[0], { method: "draft.set", params: { wsId: "w1", key: "taskboard.changes:T-1", text: "Use the second" } });
	const again = document.createElement("textarea");
	const heard = [];
	again.addEventListener("input", () => heard.push(again.value));
	store.keep(again, "taskboard.changes:T-1");
	await settled();
	assertEqual(again.value, "Use the second", "the dialog asked again has it");
	assertEqual(heard, ["Use the second"], "its own input handlers ran, as for typing");
	assertEqual(client.sent.length, 1, "putting it back keeps nothing again");
});

test("drafts: a box made before the drafts come gets its own when they do; one being typed in keeps what it holds", async () => {
	const { client } = made();
	const store = new DraftStore(fakeTimers());
	store.connect(client, "w1");
	const resting = document.createElement("input");
	resting.value = "Default1";
	const typing = document.createElement("input");
	document.body.append(typing);
	const seen = [];
	store.keep(resting, "newProject.name", { loaded: (text) => seen.push(text) });
	store.keep(typing, "chats.filter");
	typing.focus();
	typeInto(typing, "bo");
	client.handlers.get("drafts:w1").snap({ drafts: { "newProject.name": "Packer", "chats.filter": "old" } });
	assertEqual(resting.value, "Packer", "the kept name over the default");
	assertEqual(typing.value, "bo", "never over the box in use");
	assertEqual(seen, ["Packer"], "told once they are known");
	typing.remove();
});

test("drafts: clear forgets it at once, and the box made again keeps its own value", async () => {
	const { client, timers, store } = made();
	client.handlers.get("drafts:w1").snap({ drafts: { "chat.answer:c1:q2": "Yes, both" } });
	const field = document.createElement("input");
	const draft = store.keep(field, "chat.answer:c1:q2");
	await settled();
	assertEqual(field.value, "Yes, both");
	draft.clear();
	assertEqual(client.sent[client.sent.length - 1].params, { wsId: "w1", key: "chat.answer:c1:q2", text: "" }, "sent at once");
	timers.run();
	const again = document.createElement("input");
	store.keep(again, "chat.answer:c1:q2");
	await settled();
	assertEqual(again.value, "", "nothing comes back");
});

test("drafts: another viewer's change shows in a box at rest, not in one in use; this page's own echo is ignored", async () => {
	const { client, store } = made();
	const handler = () => client.handlers.get("drafts:w1");
	handler().snap({ drafts: {} });
	const resting = document.createElement("textarea");
	const busy = document.createElement("textarea");
	document.body.append(busy);
	store.keep(resting, "git.commit");
	store.keep(busy, "errorlist.search");
	busy.focus();
	handler().evt("draft.changed", { key: "git.commit", text: "Fix the build", by: "c2" });
	handler().evt("draft.changed", { key: "errorlist.search", text: "warning", by: "c2" });
	assertEqual(resting.value, "Fix the build", "shown");
	assertEqual(busy.value, "", "not over the box in use");
	handler().evt("draft.changed", { key: "git.commit", text: "", by: "c2" });
	assertEqual(resting.value, "", "cleared elsewhere: cleared here");
	typeInto(resting, "Mine");
	handler().evt("draft.changed", { key: "git.commit", text: "Mine", by: "c1" });
	assertEqual(store.text("git.commit"), "Mine", "its own echo changes nothing");
	busy.remove();
});

test("drafts: what is typed and not sent survives a reconnect's snapshot; a lost send is tried again", async () => {
	const { client, timers, store } = made();
	const handler = () => client.handlers.get("drafts:w1");
	handler().snap({ drafts: { a: "server" } });
	const field = document.createElement("input");
	store.keep(field, "a");
	await settled();
	typeInto(field, "typed here");
	handler().snap({ drafts: { a: "server" } });
	assertEqual(field.value, "typed here", "the reconnect does not take it back");
	let fail = true;
	client.request = (method, params) => {
		client.sent.push({ method, params });
		if (fail) {
			fail = false;
			return Promise.reject(Object.assign(new Error("the connection to the server was lost"), { code: "unavailable" }));
		}
		return Promise.resolve({});
	};
	timers.run();
	await settled();
	timers.run();
	const sent = client.sent.filter((s) => s.params.key === "a");
	assertEqual(sent.length, 2, "sent again");
	assertEqual(sent[1].params.text, "typed here");
});

test("drafts: with no workspace shown they are the master's; another workspace's are its own", () => {
	const client = fakeClient();
	const timers = fakeTimers();
	const store = new DraftStore(timers);
	store.connect(client, null);
	assertTrue(client.handlers.has("drafts"), "the master's topic");
	const field = document.createElement("input");
	store.keep(field, "newProject.location");
	typeInto(field, "C:/Work");
	store.connect(client, "w2");
	assertEqual(client.sent[0].params, { key: "newProject.location", text: "C:/Work" }, "sent before the switch, with no wsId");
	assertTrue(!client.handlers.has("drafts") && client.handlers.has("drafts:w2"), "now the workspace's");
	assertEqual(store.text("newProject.location"), "", "nothing of the other set");
});
