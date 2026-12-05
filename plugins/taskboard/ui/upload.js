// upload.js - files added to a task or the scratch pad (docs/36 "Files"): sent to the server in parts, as a video is larger
// than one upload, and gathered there. A video's stills are taken here, since a model sees pictures and no video: a few
// frames across its length, attached with it.

export const PART_BYTES = 32 * 1024 * 1024;
const STILLS = 6;
const STILL_EDGE = 1280;
const STILL_QUALITY = 0.82;
const VIDEO_STEP_MS = 8000;

// The parts a file of `bytes` is sent in: [{offset, end, done}] (an empty file is one empty part). Pure, for the tests.
export function partsOf(bytes, partBytes = PART_BYTES) {
	const parts = [];
	for (let offset = 0; offset < bytes || !parts.length; offset += partBytes) {
		const end = Math.min(bytes, offset + partBytes);
		parts.push({ offset, end, done: end >= bytes });
	}
	return parts;
}

// Where a video of `seconds` is looked at: `count` moments across it, none at its very start or end. Pure, for the tests.
export function stillTimes(seconds, count = STILLS) {
	if (!(seconds > 0) || !Number.isFinite(seconds)) return [0];
	const most = Math.max(1, Math.min(count, Math.ceil(seconds)));
	return Array.from({ length: most }, (_, i) => Math.round(seconds * (i + 0.5) / most * 100) / 100);
}

function uploadName() {
	const bytes = crypto.getRandomValues(new Uint8Array(12));
	return "u" + [...bytes].map((b) => b.toString(16).padStart(2, "0")).join("");
}

// A pasted picture has no name worth keeping.
export function nameOf(file) {
	if (file.name && !/^image\.(png|jpe?g)$/i.test(file.name)) return file.name;
	const now = new Date();
	const two = (n) => String(n).padStart(2, "0");
	const type = (file.type || "image/png").split("/")[1] || "png";
	return "pasted-" + now.getFullYear() + two(now.getMonth() + 1) + two(now.getDate()) + "-" + two(now.getHours()) + two(now.getMinutes()) + two(now.getSeconds()) + "." + type.replace("jpeg", "jpg");
}

async function sendPart(wsId, blob, type, signal) {
	const reply = await fetch("/w/" + encodeURIComponent(wsId) + "/api/upload", { method: "PUT", body: blob, headers: { "Content-Type": type }, credentials: "same-origin", signal });
	if (reply.status !== 201) throw new Error((await reply.text()).trim() || "the server answered " + reply.status);
	return (await reply.json()).blobId;
}

// Sends `file` to `target` ({id} of a task, or {scratch: true}; {frameOf} for a video's still): {path, fileId?, local}.
// `progress(share)` as it goes. A file a draft keeps (KeptFile, /ui-kit/drafts.js) goes from the server's copy: its
// parts are blobs there already.
export async function sendFile(store, target, file, { progress = () => {}, signal } = {}) {
	const upload = uploadName();
	const type = file.type || "application/octet-stream";
	let answer = null;
	for (const part of partsOf(file.size)) {
		const blobId = file.kept ? await file.blobOf(part.offset, part.end) : await sendPart(store.wsId, file.slice(part.offset, part.end, type), type, signal);
		answer = await store.call("attach", Object.assign({}, target, { upload, name: file.attachAs || nameOf(file), mime: type, blobId, offset: part.offset, done: part.done }));
		progress(file.size ? part.end / file.size : 1);
	}
	return answer;
}

// Stills of a video file, as JPEG blobs; none when this browser cannot play it. A file a draft keeps is played from
// the server.
export async function stillsOf(file) {
	const url = file.kept ? file.url : URL.createObjectURL(file);
	const video = document.createElement("video");
	video.muted = true;
	video.preload = "auto";
	video.playsInline = true;
	const reached = (event) => new Promise((resolve, reject) => {
		const timer = setTimeout(() => reject(new Error("the video took too long")), VIDEO_STEP_MS);
		video.addEventListener(event, () => {
			clearTimeout(timer);
			resolve();
		}, { once: true });
		video.addEventListener("error", () => {
			clearTimeout(timer);
			reject(new Error("the video cannot be played here"));
		}, { once: true });
	});
	const stills = [];
	try {
		const loaded = reached("loadeddata");
		video.src = url;
		await loaded;
		const scale = Math.min(1, STILL_EDGE / Math.max(video.videoWidth, video.videoHeight, 1));
		const canvas = document.createElement("canvas");
		canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
		canvas.height = Math.max(1, Math.round(video.videoHeight * scale));
		for (const time of stillTimes(video.duration)) {
			const sought = reached("seeked");
			video.currentTime = time;
			await sought;
			canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
			const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", STILL_QUALITY));
			if (blob) stills.push({ time, blob });
		}
	}
	catch {
		// the stills so far; the video itself is attached either way
	}
	finally {
		video.removeAttribute("src");
		video.load();
		if (!file.kept) URL.revokeObjectURL(url);
	}
	return stills;
}

// Attaches files to a task one after the other: `changed(list)` with what is on its way ([{name, share, failed}]) each
// time that changes. A video's stills follow it. Resolves to the answers of those that arrived.
export class Uploads {
	constructor(store, changed, failed) {
		this.store = store;
		this.changed = changed;
		this.failed = failed;
		this.items = [];
		this.last = Promise.resolve();
	}

	add(target, files) {
		const jobs = [...files].map((file) => {
			const item = { name: nameOf(file), share: 0, note: "" };
			this.items.push(item);
			return { file, item };
		});
		this.changed(this.items);
		const answers = [];
		this.last = this.last.then(async () => {
			for (const { file, item } of jobs) {
				try {
					const answer = await sendFile(this.store, target, file, { progress: (share) => this.step(item, share) });
					answers.push(answer);
					if (file.type.startsWith("video/") && answer.fileId) await this.stills(target, file, item, answer.fileId);
				}
				catch (e) {
					this.failed(item.name + " was not added: " + e.message);
				}
				this.items = this.items.filter((each) => each !== item);
				this.changed(this.items);
			}
		});
		return this.last.then(() => answers);
	}

	step(item, share) {
		item.share = share;
		this.changed(this.items);
	}

	async stills(target, file, item, fileId) {
		item.note = "taking stills for the AI";
		this.changed(this.items);
		const base = nameOf(file).replace(/\.[^.]*$/, "");
		let number = 0;
		for (const still of await stillsOf(file)) {
			number++;
			const picture = new File([still.blob], base + "-still-" + number + ".jpg", { type: "image/jpeg" });
			await sendFile(this.store, Object.assign({}, target, { frameOf: fileId }), picture);
		}
	}
}

// The files of a paste or a drop, none when it carries text or links only.
export function filesIn(transfer) {
	if (!transfer) return [];
	if (transfer.files && transfer.files.length) return [...transfer.files];
	return [...(transfer.items || [])].filter((item) => item.kind === "file").map((item) => item.getAsFile()).filter(Boolean);
}

export const carriesFiles = (transfer) => !!transfer && [...(transfer.types || [])].includes("Files");
