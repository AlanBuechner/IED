// boardcamera.test.js - a board's viewport opens framed on the content and stays where the owner left it (T-3):
// BoardCanvas.showWhenReady waits for a real size (a board's canvas is laid out at 0 until its tab is shown, plugins/
// board/ui/canvas.js), and BoardView.watchCamera saves the camera a short while after it stops changing (board.js), so
// restoreLocal's first-time fit becomes what the board opens to next time.

import { test, assertEqual, assertTrue } from "./harness.js";
import { BoardCanvas } from "/plugins/ied.board/ui/canvas.js";
import { BoardView } from "/plugins/ied.board/ui/board.js";

function fakeModel(elements, layers) {
	return {
		drawn: () => elements,
		all: () => elements,
		layers: layers || [{ id: "l1", visible: true }],
		boundsOf: (el) => ({ x0: el.x, y0: el.y, x1: el.x + el.w, y1: el.y + el.h }),
	};
}

test("board.canvas.showWhenReady_waits_for_a_real_size", () => {
	const el = document.createElement("div");
	const model = fakeModel([{ id: "e1", layer: "l1", x: 100, y: 100, w: 40, h: 40 }]);
	const canvas = new BoardCanvas(el, model, () => null);
	try {
		assertTrue(!canvas.hasSize(), "not attached to the document yet: no real size");
		canvas.showWhenReady(() => canvas.contentBox(), 1);
		assertEqual([canvas.camera.x, canvas.camera.y, canvas.camera.zoom], [-40, -40, 1], "deferred: the startup camera is untouched");
		document.body.append(el);
		canvas.canvas.style.cssText = "display:block;width:400px;height:300px";
		canvas.fit();
		assertTrue(canvas.hasSize(), "sized now");
		assertTrue(canvas.camera.x !== -40 || canvas.camera.zoom !== 1, "the deferred show() ran once fit() had a real size");
		// The content's box ([100,100]-[140,140], center 120,120) lands centered in the canvas (400x300).
		const [sx, sy] = canvas.toScreen(120, 120);
		assertTrue(Math.abs(sx - 200) < 1 && Math.abs(sy - 150) < 1, "centered on the content: " + sx + "," + sy);
	}
	finally {
		canvas.dispose();
		el.remove();
	}
});

test("board.view.watchCamera_saves_after_it_settles", async () => {
	let saved = null;
	const fake = {
		localApplied: true,
		local: {},
		canvas: { camera: { x: 10, y: 20, zoom: 2 } },
		cameraSaveTimer: null,
		watchCamera: BoardView.prototype.watchCamera,
		flushCamera: BoardView.prototype.flushCamera,
		saveLocal(fields) { Object.assign(this.local, fields); saved = fields.camera; },
	};
	fake.watchCamera();
	assertTrue(fake.cameraSaveTimer !== null, "a save is scheduled");
	assertEqual(saved, null, "not yet: it waits for the camera to settle");
	await new Promise((resolve) => setTimeout(resolve, 700));
	assertEqual(saved, { x: 10, y: 20, zoom: 2 }, "saved once it settled");
	// Watching again with the same camera (nothing moved since) schedules nothing more.
	fake.watchCamera();
	assertEqual(fake.cameraSaveTimer, null, "already in step with what was saved: no new save");
});

test("board.view.watchCamera_waits_for_local_state_to_load", () => {
	// Before restoreLocal's request answers, a draw must never overwrite a saved viewport with the camera's default.
	let called = false;
	const fake = {
		localApplied: false,
		local: {},
		canvas: { camera: { x: -40, y: -40, zoom: 1 } },
		cameraSaveTimer: null,
		watchCamera: BoardView.prototype.watchCamera,
		saveLocal() { called = true; },
	};
	fake.watchCamera();
	assertTrue(!called && fake.cameraSaveTimer === null, "nothing saved before the board's local state is loaded");
});
