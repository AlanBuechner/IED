// drafts.test.js - what is put in a box and not used, against a fake protocol client (docs/15 "Never lose input"):
// kept after typing rests, given back to a box made again, never over a box in use, forgotten once used, and another
// viewer's change shown in a box at rest; a checkbox's or a select's choice, a view's own state, and a draft's files.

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
	assertEqual(client.sent[client.sent.length - 1].params, { wsId: "w1", key: "chat.answer:c1:q2", forget: true }, "sent at once");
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

test("drafts: a checkbox's and a select's choice is kept while it is not the one they were made with", async () => {
	const { client, timers, store } = made();
	client.handlers.get("drafts:w1").snap({ drafts: {} });
	const amend = document.createElement("input");
	amend.type = "checkbox";
	const kind = document.createElement("select");
	for (const value of ["command", "url"]) kind.append(new Option(value, value));
	store.keep(amend, "git.amend");
	store.keep(kind, "mcp.add.kind");
	amend.checked = true;
	amend.dispatchEvent(new Event("change"));
	kind.value = "url";
	kind.dispatchEvent(new Event("change"));
	timers.run();
	assertEqual(client.sent.map((s) => [s.params.key, s.params.text]), [["git.amend", "on"], ["mcp.add.kind", "url"]]);
	const again = document.createElement("input");
	again.type = "checkbox";
	const heard = [];
	again.addEventListener("change", () => heard.push(again.checked));
	store.keep(again, "git.amend");
	const kindAgain = document.createElement("select");
	for (const value of ["command", "url"]) kindAgain.append(new Option(value, value));
	store.keep(kindAgain, "mcp.add.kind");
	await settled();
	assertTrue(again.checked && kindAgain.value === "url", "made again: ticked, and the choice back");
	assertEqual(heard, [true], "its own change handler ran");
	again.checked = false;
	again.dispatchEvent(new Event("change"));
	timers.run();
	assertEqual(client.sent[client.sent.length - 1].params, { wsId: "w1", key: "git.amend", text: "" }, "back as it was made: nothing to keep");
});

test("drafts: a view's own state is put back when the drafts come, and set or forgotten by the view", async () => {
	const { client, timers, store } = made();
	const seen = [];
	const state = store.keepState("chat.newSettings", { put: (text) => seen.push(text) });
	client.handlers.get("drafts:w1").snap({ drafts: { "chat.newSettings": "{\"mode\":\"plan\"}" } });
	assertEqual(seen, ["{\"mode\":\"plan\"}"], "given back");
	assertEqual(state.text, "{\"mode\":\"plan\"}");
	state.set("{\"mode\":\"agent\"}");
	timers.run();
	assertEqual(client.sent[0].params, { wsId: "w1", key: "chat.newSettings", text: "{\"mode\":\"agent\"}" });
	state.clear();
	assertEqual(client.sent[1].params, { wsId: "w1", key: "chat.newSettings", forget: true }, "used: forgotten");
	client.handlers.get("drafts:w1").evt("draft.changed", { key: "chat.newSettings", text: "{\"mode\":\"ask\"}", by: "c2" });
	assertEqual(seen[seen.length - 1], "{\"mode\":\"ask\"}", "another viewer's");
});

test("drafts: a field kept again under another key keeps only for that one", async () => {
	const { client, timers, store } = made();
	client.handlers.get("drafts:w1").snap({ drafts: {} });
	const path = document.createElement("input");
	store.keep(path, "gpu.editPath:c1:a");
	store.keep(path, "gpu.editPath:c1:b");
	typeInto(path, "shaders/b.hlsl");
	timers.run();
	assertEqual(client.sent.map((s) => s.params.key), ["gpu.editPath:c1:b"], "the old key gets nothing");
});

test("drafts: a draft's files - given by the snapshot, kept part by part as they come, dropped, forgotten with it", async () => {
	const client = fakeClient();
	const timers = fakeTimers();
	const puts = [];
	timers.fetch = (url, init) => {
		puts.push({ url, size: init.body.size, type: init.headers["Content-Type"] });
		return Promise.resolve({ status: 201, json: () => Promise.resolve({ blobId: "b-" + puts.length }) });
	};
	const store = new DraftStore(timers);
	store.connect(client, "w1");
	client.request = (method, params) => {
		client.sent.push({ method, params });
		if (method === "draft.file") return Promise.resolve(params.done ? { upload: "f00000000000000aa.png", file: { id: "f00000000000000aa.png", name: params.name, mime: params.mime, bytes: 3 } } : { upload: "f00000000000000aa.png" });
		if (method === "draft.blob") return Promise.resolve({ blobId: "b-back", size: params.bytes });
		return Promise.resolve({});
	};
	const lists = [];
	store.watchFiles("taskboard.changes:T-1", (files) => lists.push(files.map((f) => f.id)));
	client.handlers.get("drafts:w1").snap({ drafts: {}, files: { "taskboard.changes:T-1": [{ id: "f0000000000000001.mp4", name: "run.mp4", mime: "video/mp4", bytes: 9 }] } });
	assertEqual(lists, [["f0000000000000001.mp4"]], "the watchers are told");
	const shown = store.files("taskboard.changes:T-1")[0];
	assertEqual([shown.name, shown.type, shown.size, shown.url], ["run.mp4", "video/mp4", 9, "/w/w1/drafts/f0000000000000001.mp4"], "File-like, with its URL");
	assertEqual(await shown.blobOf(0, 4), "b-back", "a part of it as a blob");
	assertEqual(client.sent[client.sent.length - 1].params, { wsId: "w1", key: "taskboard.changes:T-1", id: "f0000000000000001.mp4", offset: 0, bytes: 4 });
	const told = [];
	const kept = await store.keepFile("taskboard.changes:T-1", new File(["abc"], "image.png", { type: "image/png" }), { name: "pasted-1.png", kept: (file) => told.push(["kept", file.id]) });
	assertEqual(puts, [{ url: "/w/w1/api/upload", size: 3, type: "image/png" }], "uploaded");
	const sentFile = client.sent.find((s) => s.method === "draft.file").params;
	assertEqual(sentFile, { wsId: "w1", key: "taskboard.changes:T-1", blobId: "b-1", name: "pasted-1.png", mime: "image/png", offset: 0, done: true, upload: "" });
	assertEqual(told, [["kept", "f00000000000000aa.png"]], "the one that kept it is told");
	assertEqual(lists[lists.length - 1], ["f0000000000000001.mp4", "f00000000000000aa.png"], "then the watchers");
	assertTrue(kept.kept && kept.id === "f00000000000000aa.png", "a KeptFile");
	store.dropFile("taskboard.changes:T-1", "f0000000000000001.mp4");
	assertEqual(client.sent[client.sent.length - 1].params, { wsId: "w1", key: "taskboard.changes:T-1", drop: ["f0000000000000001.mp4"] });
	assertEqual(lists[lists.length - 1], ["f00000000000000aa.png"]);
	client.handlers.get("drafts:w1").evt("draft.changed", { key: "taskboard.changes:T-1", text: "", files: [], by: "c2" });
	assertEqual(lists[lists.length - 1], [], "sent from another device: gone here too");
	// A file still on its way when the draft is used goes again once it is kept.
	let finish;
	client.request = (method, params) => {
		client.sent.push({ method, params });
		if (method === "draft.file") return new Promise((resolve) => { finish = () => resolve({ upload: "f00000000000000bb", file: { id: "f00000000000000bb", name: "log.txt", mime: "text/plain", bytes: 2 } }); });
		return Promise.resolve({});
	};
	const late = store.keepFile("taskboard.changes:T-1", new File(["hi"], "log.txt", { type: "text/plain" }));
	await settled();
	store.forget("taskboard.changes:T-1");
	assertEqual(client.sent[client.sent.length - 1].params, { wsId: "w1", key: "taskboard.changes:T-1", forget: true });
	finish();
	let refused = false;
	await late.catch(() => { refused = true; });
	assertTrue(refused, "it was not kept");
	assertEqual(client.sent[client.sent.length - 1].params, { wsId: "w1", key: "taskboard.changes:T-1", drop: ["f00000000000000bb"] }, "and goes again");
});
