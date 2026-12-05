// transcript.js - a chat's turns as the activity shows them (docs/15 "Chat", mockup 02): the owner's message, then the
// agent's segments - thinking (collapsed), Markdown text, tool cards (expandable to their result), approval cards with
// the change's diff, the ask_user question, harness notes as grey lines, a message sent while it ran where the model got
// it - and the turn's footer: how it stopped, what the harness recovered, tokens and speed. Segments update in place as
// their events arrive.

import { h, icon, replace } from "/ui-kit/dom.js";
import { renderMarkdown } from "/ui-kit/markdown.js";
import { showImage } from "/ui-kit/imageview.js";
import { answerLinks } from "/ui-kit/linkclicks.js";
import { WAIT_TOOLS, argsLine, compact, diffRows, duration, tokensPerSecond, turnEndHeld, turnStartHeld } from "./chatmodel.js";
import { userChips } from "./userchips.js";

// The streaming thinking's preview (owner, 2026-10-26: "just show the last few lines with a fixed size block"): the last
// whole lines as written, never cut inside one, in a box as tall as THINK_TAIL_LINES lines whose text wraps and sits at
// its bottom (chat.css). Text already shown never moves sideways; it only moves up as lines are added. Each line takes
// one row of the box at least, so these lines always fill it.
export const THINK_TAIL_LINES = 4;
export function thinkingTail(text) {
	return String(text || "").split("\n").slice(-THINK_TAIL_LINES).join("\n");
}

const QUIET_STOPS = new Set(["finished", "user_cancelled", "suspended"]);
const STOP_LABELS = { finished: "Finished", suspended: "Suspended", user_cancelled: "Stopped", interrupted: "Interrupted by a restart", no_model: "No model", harness_error: "Stopped by an error in IED" };
// What a message from another chat is in a reply one chat required of the other (docs/04 "Chats waiting on each other"):
// [label, tooltip].
const REPLY_CHIPS = {
	required: ["reply required", "That chat requires a reply: this one cannot finish before it messages it back"],
	answer: ["reply", "The reply this chat required of that one"],
	notice: ["no reply", "IED, for that chat: its turn ended without the reply it owes this one"],
};

function clock(ms) {
	if (!ms) return "";
	const at = new Date(ms);
	return String(at.getHours()).padStart(2, "0") + ":" + String(at.getMinutes()).padStart(2, "0");
}

// actions: {approve(approval, decision, message), allowAlways(approval), answer(question, text), keepDraft(field, what,
// options) (a card's box kept until used, /ui-kit/drafts.js), openFile(path, line?),
// openAddress({kind, href}) (a web or mail address), openChat(chatId), codeBlock(code, fence, closed) (a fenced block's
// colored <code>), colorDiff(path, spans)}
export class TranscriptView {
	constructor(model, actions) {
		this.model = model;
		this.actions = actions;
		this.el = h("div.chat-col");
		this.turnEls = new Map();
		this.segmentEls = new Map();
		this.dirty = new Set();
		this.expanded = new Set();
		this.thinkParts = new WeakMap();   // a thinking segment's element -> its parts (fillThinking)
		this.frame = 0;
		this.prefillTimer = 0;
		answerLinks(this.el, (target) => this.followLink(target));
	}

	// A link in a reply, clicked or middle-clicked (linkclicks.js, docs/15 "Links"): a path of this workspace opens as a
	// tab of this window, a web address in a Browser tab, a mail address in the system's own program; the page itself
	// never follows one, which would leave the IDE.
	followLink(target) {
		if (target.kind === "path") this.actions.openFile(decodeURIComponent(target.href.split("#")[0]));
		else this.actions.openAddress(target);
	}

	// A card's box kept (actions.keepDraft), or one that keeps nothing where no one keeps them (the tests).
	keepDraft(field, what, options) {
		if (this.actions.keepDraft) return this.actions.keepDraft(field, what, options);
		return { clear: () => {}, changed: () => {}, flush: () => {}, text: "" };
	}

	// The window of the chat the model holds (chatmodel.js): a row before it while there is more before, which scrolling
	// up to it loads, and one after it while the chat's end is not held, which goes back to the end.
	render() {
		this.turnEls.clear();
		this.segmentEls.clear();
		const earlier = this.model.hasMore ? h("div.chat-harness.chat-more", { dataset: { more: "earlier" } }, icon("history"), h("span", null, "Earlier in this chat"),
			h("button.btn.flat", { on: { click: () => this.actions.loadEarlier() } }, "Load")) : null;
		const newer = this.model.hasNewer ? h("div.chat-harness.chat-more", { dataset: { more: "newer" } }, icon("arrow-down"), h("span", null, "Later in this chat"),
			h("button.btn.flat", { on: { click: () => this.actions.loadNewer() } }, "Load"), h("button.btn.flat", { on: { click: () => this.actions.toLatest() } }, "Go to the latest")) : null;
		const turns = this.model.turns.map((turn) => this.turnEl(turn));
		replace(this.el, earlier, ...turns, newer, this.model.turns.length ? null : this.emptyEl());
	}

	emptyEl() {
		return h("div.chat-empty", null, icon("comment-discussion"), h("p", null, "Ask a question or describe a change. The turn runs on the server: close the browser and it keeps going."));
	}

	// Applies one change from ChatModel.event.
	update(change) {
		if (change.all) return this.render();
		if (change.segment) this.segmentChanged(change.segment, change.turn);
		else if (change.turn) this.turnChanged(change.turn);
		return null;
	}

	turnChanged(turn) {
		const existing = this.turnEls.get(turn.turnId);
		if (!existing) {
			const empty = this.el.querySelector(".chat-empty");
			if (empty) empty.remove();
			this.el.append(this.turnEl(turn));
			return;
		}
		replace(existing.agentHead, ...this.agentHeadParts(turn));
		this.showPrefill(existing.prefill, turn);
		replace(existing.foot, ...this.footParts(turn));
		existing.foot.hidden = !turn.stop || !turnEndHeld(turn);
	}

	segmentChanged(segment, turn) {
		const holder = this.turnEls.get(turn.turnId);
		if (!holder) return;
		let el = this.segmentEls.get(segment.segId);
		if (!el) {
			el = h("div.chat-seg", { dataset: { seg: segment.segId, type: segment.type } });
			this.segmentEls.set(segment.segId, el);
			holder.body.append(el);
			this.fill(el, segment);
			return;
		}
		this.dirty.add(segment.segId);
		if (!this.frame) this.frame = requestAnimationFrame(() => this.flush());
	}

	flush() {
		this.frame = 0;
		for (const segId of this.dirty) {
			const found = this.model.segment(segId);
			const el = this.segmentEls.get(segId);
			if (found && el) this.fill(el, found.segment);
		}
		this.dirty.clear();
	}

	// --- Turns -------------------------------------------------------------------------------------------------------

	turnEl(turn) {
		const user = h("div.chat-user", null, turn.user ? turn.user.text : "", this.model.summary ? userChips(turn.user, this.model.summary.wsId, this.actions) : null);
		const agentHead = h("div.chat-head.agent");
		replace(agentHead, ...this.agentHeadParts(turn));
		const body = h("div.chat-body");
		for (const segment of turn.segments) {
			const el = h("div.chat-seg", { dataset: { seg: segment.segId, type: segment.type } });
			this.segmentEls.set(segment.segId, el);
			this.fill(el, segment);
			body.append(el);
		}
		const prefill = h("div.chat-prefill");
		this.showPrefill(prefill, turn);
		const foot = h("div.chat-foot");
		replace(foot, ...this.footParts(turn));
		foot.hidden = !turn.stop || !turnEndHeld(turn);
		// A turn whose start is before the window shows from its first segment held: its message is not this window's.
		const start = turnStartHeld(turn) ? [this.userHead(turn), user, agentHead] : [];
		const el = h("section.chat-turn", { dataset: { turn: turn.turnId } }, ...start, body, prefill, foot);
		this.turnEls.set(turn.turnId, { el, agentHead, body, prefill, foot });
		return el;
	}

	// Who sent the turn's message: the owner, another chat, or IED itself, going on after a restart (docs/12 "Restart
	// behavior"). The owner's message has Copy, Edit and Resend (docs/15 "Message buttons").
	userHead(turn) {
		const resumed = turn.user && turn.user.resumed;
		if (turn.user && turn.user.origin === "background") return h("div.chat-head.from", { title: "IED started this turn to tell the AI that background tasks it started have ended" },
			icon("history"), h("b", null, "Background tasks"), h("span.muted", null, "ended"), h("span.muted", null, clock(turn.startedMs)));
		if (resumed) return h("div.chat-head.from", { title: resumed === "relaunch" ? "IED relaunched onto a new build and continued this chat" : "IED restarted while this chat ran and continued it" },
			icon("debug-restart"), h("b", null, "IED"), h("span.muted", null, resumed === "relaunch" ? "after relaunching" : "after a restart"), h("span.muted", null, clock(turn.startedMs)));
		const from = turn.user && turn.user.from;
		const text = turn.user ? turn.user.text : "";
		const tools = from ? null : messageTools(
			toolButton("copy", "Copy the message", () => this.actions.copy(text, "message")),
			toolButton("edit", "Edit: the message back in the box; sending it reverts the chat to before it", () => this.actions.editMessage(turn)),
			toolButton("debug-restart", "Resend: revert the chat to before this message and send it again", () => this.actions.resend(turn)));
		return this.senderHead(from, turn.startedMs, tools);
	}

	// The owner, or another chat (docs/04 "Chats talk to each other"), which a click opens; `tools` the message's buttons.
	senderHead(from, ms, tools) {
		if (!from) return h("div.chat-head", null, icon("person"), h("b", null, "You"), h("span.muted", null, clock(ms)), tools || null);
		const reply = REPLY_CHIPS[from.reply];
		return h("div.chat-head.from", null, icon("comment-discussion"), h("b", null, "From chat"),
			h("button.chat-from-link", { title: "Open " + from.title, on: { click: () => this.actions.openChat(from.chatId) } }, from.title || from.chatId),
			reply ? h("span.chat-reply-chip", { title: reply[1], dataset: { reply: from.reply } }, reply[0]) : null,
			h("span.muted", null, clock(ms)), tools || null);
	}

	// Whether the model's server reads the prompt (docs/12 "Watchdogs"): from llama.cpp's progress how much, of how many
	// tokens (the cached ones were not read again), and for how long; from another server only the estimate, its bar
	// moving with the clock; and when that estimate is out and the server says the work is still in its engine, that and
	// how long it has taken so far - the answer to "is it stuck or thinking?", told afresh every time IED asks.
	showPrefill(el, turn) {
		const progress = !turn.stop && turn.prefill;
		el.hidden = !progress;
		if (!progress) return;
		if (progress.working) {
			replace(el, icon("loading", "spin"), h("span", null, "Still reading the prompt"),
				h("span.meta", null, compact(progress.total) + " tokens \u00b7 " + duration(progress.waitedMs) + " so far: the server says it is still working"));
			return;
		}
		if (progress.estimated) {
			this.tickPrefill();
			const elapsed = Math.max(0, Date.now() - progress.startedMs);
			const share = progress.estimatedMs > 0 ? Math.min(99, Math.floor(elapsed * 100 / progress.estimatedMs)) : 0;
			const read = progress.read >= 0 && progress.read < progress.total
				? compact(progress.read) + " new tokens of " + compact(progress.total) + ", the rest cached"
				: compact(progress.total) + " tokens";
			replace(el, icon("loading", "spin"), h("span", null, "Reading the prompt"), h("span.chat-bar", null, h("i", { style: { width: share + "%" } })),
				h("span.meta", null, "about " + duration(progress.estimatedMs) + " for " + read + " (estimated) \u00b7 " + duration(elapsed)));
			return;
		}
		const percent = progress.total > 0 ? Math.min(100, Math.floor(progress.processed * 100 / progress.total)) : 0;
		replace(el, icon("loading", "spin"), h("span", null, "Reading the prompt"), h("span.chat-bar", null, h("i", { style: { width: percent + "%" } })), h("b", null, percent + "%"),
			h("span.meta", null, compact(progress.processed) + " of " + compact(progress.total) + " tokens" + (progress.cache ? " (" + compact(progress.cache) + " cached)" : "") + " \u00b7 " + duration(progress.time_ms || 0)));
	}

	// While an estimated read shows, its bar moves with the clock; the timer stops when none shows.
	tickPrefill() {
		if (this.prefillTimer) return;
		this.prefillTimer = setInterval(() => {
			let shown = false;
			for (const [turnId, holder] of this.turnEls) {
				const turn = this.model.turn(turnId);
				if (!turn || turn.stop || !turn.prefill || !turn.prefill.estimated) continue;
				shown = true;
				this.showPrefill(holder.prefill, turn);
			}
			if (shown && this.el.isConnected) return;
			clearInterval(this.prefillTimer);
			this.prefillTimer = 0;
		}, 1000);
	}

	agentHeadParts(turn) {
		const running = !turn.stop;
		const took = turn.endedMs && turn.startedMs ? duration(turn.endedMs - turn.startedMs) : "";
		return [icon("sparkle", "c-ai"), h("b", null, turn.mode === "agent" ? "Agent" : turn.mode === "plan" ? "Planner" : "Assistant"),
			h("span.muted", null, [turn.model, turn.group].filter(Boolean).join(" \u00b7 ")),
			h("span.meta", null, running ? h("span.chat-live", null, icon("loading", "spin"), "running") : took)];
	}

	footParts(turn) {
		if (!turn.stop) return [];
		const quiet = QUIET_STOPS.has(turn.stop);
		const parts = [h("span.chat-stop" + (quiet ? "" : ".attn"), { title: "The stop reason (docs/12)" }, STOP_LABELS[turn.stop] || "Paused: " + turn.stop.replace(/_/g, " "))];
		if (turn.recoveries && turn.recoveries.length) parts.push(h("span.chat-recoveries", { title: "What the harness did to keep the run going" }, "harness: " + turn.recoveries.join("; ")));
		const speed = tokensPerSecond(turn);
		parts.push(h("span.meta", null, compact(turn.tokensIn) + " in / " + compact(turn.tokensOut) + " out" + (turn.ttftMs ? " \u00b7 TTFT " + duration(turn.ttftMs) : "") + (speed ? " \u00b7 " + speed + " tok/s" : "")));
		const reply = turnStartHeld(turn) ? replyText(turn) : "";
		if (reply) parts.push(messageTools(toolButton("copy", "Copy the reply (Markdown)", () => this.actions.copy(reply, "reply"))));
		return parts;
	}

	// --- Segments ----------------------------------------------------------------------------------------------------

	fill(el, segment) {
		if (segment.type === "text") replace(el, ...this.textParts(segment));
		else if (segment.type === "thinking") this.fillThinking(el, segment);
		else if (segment.type === "tool") replace(el, this.toolCard(segment));
		else if (segment.type === "harness") replace(el, this.harnessLine(segment));
		else if (segment.type === "message" || segment.type === "steering") replace(el, ...this.messageParts(segment));
	}

	// A message sent while the turn ran, as any message of the owner's, where the model got it ("steering": an older
	// chat's).
	messageParts(segment) {
		const chips = this.model.summary ? userChips(segment, this.model.summary.wsId, this.actions) : null;
		const tools = segment.from ? null : messageTools(toolButton("copy", "Copy the message", () => this.actions.copy(segment.text || "", "message")));
		return [this.senderHead(segment.from, segment.atMs, tools), h("div.chat-user", null, segment.text || "", chips)];
	}

	textParts(segment) {
		const body = h("div.chat-text");
		body.append(...this.markdown(segment.text || ""));
		if (!segment.done) return [body];
		const meta = [segment.model, segment.ms ? duration(segment.ms) : "", segment.tokens ? segment.tokens + " tok" : ""].filter(Boolean).join(" \u00b7 ");
		return [body, meta ? h("div.chat-segmeta", null, meta) : null];
	}

	markdown(text) {
		return renderMarkdown(text, { code: (code, fence, closed) => this.actions.codeBlock(code, fence, closed) });
	}

	// A thinking segment changes in place: its header stays the same element as the text streams, so a click or a key on
	// it opens it mid-stream (a header drawn anew each frame lost the click between its mousedown and mouseup), and the
	// open body goes on streaming.
	fillThinking(el, segment) {
		let parts = this.thinkParts.get(el);
		if (!parts) {
			parts = this.thinkingParts(segment);
			this.thinkParts.set(el, parts);
			replace(el, parts.head, parts.tail, parts.body);
		}
		const open = this.expanded.has(segment.segId);
		if (parts.open !== open) {
			parts.open = open;
			parts.head.setAttribute("aria-expanded", open ? "true" : "false");
			replace(parts.chevron, icon(open ? "chevron-down" : "chevron-right"));
		}
		const facts = segment.done ? [segment.ms ? duration(segment.ms) : "", segment.tokens ? compact(segment.tokens) + " tok" : ""].filter(Boolean).join(" \u00b7 ") : "thinking\u2026";
		if (parts.facts.textContent !== facts) parts.facts.textContent = facts;
		const tailShown = !segment.done && !open;
		parts.tail.hidden = !tailShown;
		if (tailShown) setText(parts.tailText, thinkingTail(segment.text));
		parts.body.hidden = !open;
		if (open) setText(parts.body, segment.text || "");
	}

	thinkingParts(segment) {
		const segId = segment.segId;
		const toggle = () => {
			if (this.expanded.has(segId)) this.expanded.delete(segId);
			else this.expanded.add(segId);
			const found = this.model.segment(segId);
			const el = this.segmentEls.get(segId);
			if (el) this.fillThinking(el, found ? found.segment : segment);
		};
		const chevron = h("span.chev");
		const facts = h("span.facts");
		const head = h("button.chat-think", { on: { click: toggle } }, chevron, h("span.lbl", null, "Thinking"), facts);
		const tailText = h("div.chat-think-lines");
		return { head, chevron, facts, tail: h("div.chat-think-tail", { hidden: true }, tailText), tailText, body: h("div.chat-think-body", { hidden: true }), open: null };
	}

	harnessLine(segment) {
		const warns = segment.kind === "no_model" || segment.kind === "harness_error";
		const level = segment.kind === "paused" || warns ? ".attn" : "";
		const glyph = segment.kind === "paused" ? "debug-pause" : segment.kind === "routing" ? "arrow-right" : warns ? "warning" : "sync";
		const text = segment.text || "";
		const cut = segment.kind === "context_compacted" ? text.indexOf("\n\n") : -1;
		if (cut >= 0) return this.compactedNote(segment, text.slice(0, cut), text.slice(cut + 2));
		return h("div.chat-harness" + level, { title: "A note from IED's harness" + (segment.kind ? " (" + segment.kind + ")" : "") }, icon(glyph), h("span", null, (level ? "" : "harness: ") + text));
	}

	// A compaction's note (docs/04 "Context management"): its first line, opening on the summary the model was given in
	// place of what was cut.
	compactedNote(segment, line, summary) {
		const segId = segment.segId;
		const open = this.expanded.has(segId);
		const toggle = () => {
			if (open) this.expanded.delete(segId);
			else this.expanded.add(segId);
			const found = this.model.segment(segId);
			const el = this.segmentEls.get(segId);
			if (el) this.fill(el, found ? found.segment : segment);
		};
		const head = h("button.chat-harness.chat-compacted", { "aria-expanded": open ? "true" : "false", title: open ? "Hide the summary" : "Show the summary the model was given", on: { click: toggle } },
			icon(open ? "chevron-down" : "chevron-right"), h("span", null, "harness: " + line));
		if (!open) return head;
		const body = h("div.chat-think-body.chat-compacted-body");
		body.append(...this.markdown(summary));
		return h("div", null, head, body);
	}

	// --- Tool cards --------------------------------------------------------------------------------------------------

	toolCard(segment) {
		const approval = this.model.approvalFor(segment.callId);
		if (approval) return this.approvalCard(segment, approval);
		if (segment.tool === "ask_user" && this.model.question && this.model.question.callId === segment.callId) return this.questionCard(segment, this.model.question);
		if (segment.tool === "finish" && segment.state === "ok") return this.finishCard(segment);
		const open = this.expanded.has(segment.segId);
		const result = segment.result;
		const toggle = () => {
			if (open) this.expanded.delete(segment.segId);
			else this.expanded.add(segment.segId);
			this.fill(this.segmentEls.get(segment.segId), segment);
		};
		const head = h("button.chat-tool-head", { "aria-expanded": open ? "true" : "false", on: { click: toggle } },
			statusIcon(segment.state), h("span.tname", null, segment.tool),
			// a question's Markdown marks are noise on one line; opened, the card shows it rendered
			h("span.targs", null, segment.tool === "ask_user" ? argsLine(segment.tool, segment.argsText).replace(/\*\*|__|`/g, "") : argsLine(segment.tool, segment.argsText)),
			h("span.tstat", null,
				segment.plus ? h("span.plus", null, "+" + segment.plus) : null, segment.minus ? h("span.minus", null, "-" + segment.minus) : null,
				segment.source ? h("span.src", null, segment.source) : null,
				segment.state === "running" && WAIT_TOOLS.has(segment.tool) ? h("span.chat-wait-hint", { title: "Send a message (Enter) and the AI stops waiting and reads it; what it waits on goes on" }, "a message stops the wait") : null,
				segment.ms !== undefined && segment.state !== "running" && segment.state !== "streaming" ? h("span", null, duration(segment.ms)) : null,
				icon(open ? "chevron-down" : "chevron-right")));
		const answer = segment.tool === "ask_user" ? answerOf(segment) : "";
		const out = !open ? null : segment.tool === "ask_user" ? this.askedResult(segment, answer) : this.toolResult(segment, result);
		return h("div.chat-tool" + (segment.state === "error" ? ".failed" : ""), { dataset: { call: segment.callId, state: segment.state || "" } }, head,
			answer ? h("div.chat-tool-answer", { title: "The answer the model got" }, icon("reply"), h("span", null, answer)) : null, this.toolImages(result), out);
	}

	// The images the result showed the model (docs/13 "Images in tool results"), from the workspace; open or closed. A
	// click shows one at its size over the page; a middle click opens it in a browser tab.
	toolImages(result) {
		if (!result || !result.images || !result.images.length || !this.model.summary) return null;
		const base = "/w/" + encodeURIComponent(this.model.summary.wsId) + "/files/";
		return h("div.chat-tool-images", null, ...result.images.map((image) => {
			const url = base + image.path.split("/").map(encodeURIComponent).join("/");
			const show = (event) => {
				event.preventDefault();
				showImage({ src: url, title: image.path });
			};
			return h("a", { href: url, target: "_blank", rel: "noopener", title: image.path, on: { click: show } }, h("img", { src: url, alt: image.path, loading: "lazy" }));
		}));
	}

	toolResult(segment, result) {
		const preview = result ? result.preview : "";
		if (preview && /^@@ -\d/.test(preview)) return this.diffBlock(preview, pathOf(segment.argsText));
		return h("div.chat-tool-out", null,
			h("div.chat-tool-args", null, segment.argsText || ""),
			preview ? h("div" + (result.isError ? ".c-error" : ""), null, preview) : h("div.muted", null, segment.state === "running" ? "Running\u2026" : "No result yet."));
	}

	// A change's diff, its code in the colors of its file's language: `path`'s, or each file's of a diff of several.
	diffBlock(unified, path) {
		const block = h("div.chat-diff");
		let file = path;
		let spans = [];
		const color = () => spans.length && this.actions.colorDiff(file, spans);
		for (const row of diffRows(unified)) {
			if (row.kind === "f") {
				color();
				file = row.path || path;
				spans = [];
				block.append(diffFileRow(row));
				continue;
			}
			const line = row.kind === "@"
				? h("div.dl.hunk", null, h("span.no"), h("span.no"), h("span.code", null, row.text))
				: h("div.dl" + (row.kind === "+" ? ".add" : row.kind === "-" ? ".del" : ""), null,
					h("span.no", null, row.old === null ? "" : String(row.old)), h("span.no", null, row.new === null ? "" : String(row.new)),
					h("span.sign", null, row.kind === " " ? "" : row.kind), h("span.code", null, row.text));
			if (row.kind !== "@") spans.push(line.lastChild);
			block.append(line);
		}
		color();
		return block;
	}

	approvalCard(segment, approval) {
		const deny = h("div.chat-deny", { hidden: true });
		const field = h("input.input-field", { placeholder: "Why not? (the model reads it)", "aria-label": "Reason for denying" });
		// The reason typed and not sent is kept, its section open again when the card is made anew.
		const draft = this.keepDraft(field, "deny:" + approval.approvalId, { restored: (text) => { deny.hidden = !text; } });
		// Any answer to the approval uses the reason (or makes it moot): it is forgotten once the server has the answer.
		const decide = (decision, message) => Promise.resolve(this.actions.approve(approval, decision, message)).then((ok) => ok && draft.clear());
		const sendDeny = () => decide("deny", field.value.trim());
		field.addEventListener("keydown", (event) => {
			event.stopPropagation();
			if (event.key === "Enter") sendDeny();
		});
		replace(deny, field, h("button.btn", { on: { click: sendDeny } }, "Deny"));
		return h("div.chat-approval", { dataset: { call: segment.callId, approval: approval.approvalId } },
			h("div.chat-tool-head", null, icon("shield", "c-warn"), h("span.tname", null, approval.tool), h("span.targs", null, argsLine(approval.tool, approval.args ? JSON.stringify(approval.args) : segment.argsText)),
				h("span.tstat", null, approval.plus ? h("span.plus", null, "+" + approval.plus) : null, approval.minus ? h("span.minus", null, "-" + approval.minus) : null, h("span", null, "awaiting approval"))),
			approval.summary ? h("div.chat-approval-what", null, approval.summary) : null,
			approval.diff ? this.diffBlock(approval.diff, (approval.args && approval.args.path) || pathOf(segment.argsText)) : null,
			h("div.why", null, approval.why),
			h("div.actions", null,
				h("button.btn.primary", { title: "Alt+A", on: { click: () => decide("allow") } }, icon("check"), "Allow once"),
				h("button.btn", { title: "Allow calls that match " + approval.subject + " for the rest of this chat", on: { click: () => decide("chat") } }, "Allow for this chat", h("span.muted.desk", null, ": " + approval.subject)),
				h("button.btn", { title: "Add " + approval.subject + " to ai.permissions' allow rules", on: { click: () => this.actions.allowAlways(approval) } }, "Always allow\u2026"),
				h("button.btn", { title: "Alt+D", on: { click: () => {
					deny.hidden = false;
					field.focus();
				} } }, "Deny with message\u2026"),
				h("span.kbd", null, "Alt+A allow \u00b7 Alt+D deny")),
			deny);
	}

	// The question waiting: its text as Markdown, each option a row as wide as the card whose text wraps (an option can
	// be a sentence or two), and the field for an answer of the owner's own words.
	questionCard(segment, question) {
		const field = h("input.input-field", { placeholder: "Your answer", "aria-label": "Your answer" });
		// The answer typed and not sent is kept until the question is answered (an option chosen answers it too).
		const draft = this.keepDraft(field, "answer:" + question.questionId);
		const send = (text) => text && Promise.resolve(this.actions.answer(question, text)).then((ok) => ok && draft.clear());
		field.addEventListener("keydown", (event) => {
			event.stopPropagation();
			if (event.key === "Enter") send(field.value.trim());
		});
		const options = question.options || [];
		return h("div.chat-question", { dataset: { call: segment.callId, question: question.questionId } },
			h("div.chat-tool-head", null, icon("question", "c-info"), h("span.tname", null, "ask_user"), h("span.tstat", null, "waiting for your answer")),
			h("div.chat-question-text.chat-text", null, ...this.markdown(question.question || "")),
			options.length ? h("div.chat-question-options", null, ...options.map((option) => h("button.chat-question-option", { on: { click: () => send(option) } }, icon("chevron-right"), h("span", null, option)))) : null,
			question.allowText ? h("div.chat-deny", null, field, h("button.btn.primary", { on: { click: () => send(field.value.trim()) } }, "Answer")) : null);
	}

	// An asked question, opened: the question in full and the options it offered, the one chosen ticked.
	askedResult(segment, answer) {
		const args = parsedArgs(segment.argsText);
		const options = Array.isArray(args.options) ? args.options.map(String) : [];
		return h("div.chat-asked", null,
			h("div.chat-question-text.chat-text", null, ...this.markdown(String(args.question || ""))),
			options.length ? h("div.chat-asked-options", null, ...options.map((option) => h("div.opt" + (option === answer ? ".chosen" : ""), null,
				icon(option === answer ? "check" : "blank", option === answer ? "c-saved" : ""), h("span", null, option)))) : null);
	}

	finishCard(segment) {
		let args = {};
		try {
			args = JSON.parse(segment.argsText || "{}");
		}
		catch {
			args = {};
		}
		return h("div.chat-finish", { dataset: { call: segment.callId } },
			h("div.chat-tool-head", null, icon("pass", "c-saved"), h("span.tname", null, "Finished")),
			h("div.chat-finish-body.chat-text", null, ...this.markdown(args.summary || ""),
				args.verification ? h("div.chat-finish-verify", null, h("b", null, "Verified: "), args.verification) : null));
	}
}

// A message's buttons at the end of its row: shown while the pointer is on the message (always on a phone).
function messageTools(...buttons) {
	return h("span.chat-msg-tools", null, ...buttons);
}

function toolButton(glyph, title, run) {
	return h("button.ib", { title, "aria-label": title.split(":")[0], on: { click: run } }, icon(glyph));
}

// What a turn's reply says, as written (Markdown): its text segments, and the summary its finish gave.
export function replyText(turn) {
	const parts = [];
	for (const segment of turn.segments || []) {
		if (segment.type === "text" && segment.text && segment.text.trim()) parts.push(segment.text.trim());
		if (segment.type === "tool" && segment.tool === "finish" && segment.state === "ok") {
			try {
				const args = JSON.parse(segment.argsText || "{}");
				if (args.summary) parts.push(String(args.summary).trim());
			}
			catch {
				// a finish whose arguments did not parse says nothing to copy
			}
		}
	}
	return parts.join("\n\n");
}

// `el`'s text, written only when it changed: the node stays, and so do a selection and a scroll in it.
function setText(el, text) {
	if (el.textContent !== text) el.textContent = text;
}

// A file of a diff of several: its path, what became of it, its counts.
function diffFileRow(row) {
	const state = row.status === "renamed" ? "renamed from " + row.oldPath : row.status;
	return h("div.dl.file", { title: row.path }, h("span.fpath", null, row.path), state ? h("span.fstate", null, state) : null,
		h("span.fcount", null, row.plus ? h("span.plus", null, "+" + row.plus) : null, row.minus ? h("span.minus", null, "-" + row.minus) : null));
}

// A call's arguments as an object ({} when they do not parse to one).
function parsedArgs(argsText) {
	try {
		const args = JSON.parse(argsText || "{}");
		return args && typeof args === "object" ? args : {};
	}
	catch {
		return {};
	}
}

// What an ask_user call was answered: the answer as chat.answer gave it, then the result the call returned ("" while
// it waits, or when the turn stopped before an answer).
function answerOf(segment) {
	if (segment.answer) return segment.answer;
	const result = segment.result;
	return segment.state === "ok" && result && !result.isError ? result.preview || "" : "";
}

// The file a call's arguments name ("" when none does).
function pathOf(argsText) {
	try {
		const args = JSON.parse(argsText || "{}");
		return typeof args.path === "string" ? args.path : "";
	}
	catch {
		return "";
	}
}

function statusIcon(state) {
	if (state === "ok") return icon("pass", "c-saved");
	if (state === "error") return icon("error", "c-error");
	if (state === "denied") return icon("circle-slash", "c-warn");
	if (state === "interrupted") return icon("debug-pause", "c-warn");
	if (state === "awaiting_approval") return icon("shield", "c-warn");
	if (state === "awaiting_answer") return icon("question", "c-info");
	return icon("loading", "spin c-info");
}
