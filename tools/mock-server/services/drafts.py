"""Drafts: what the owner put in a box and has not used yet, by key (docs/10 "Drafts", docs/15 "Never lose input").

'drafts:<wsId>' per workspace and 'drafts' for those of boxes shown with no workspace; draft.set keeps a draft's text
(empty: none), drops files or forgets it; draft.file takes a file part by part (or a workspace file); draft.blob gives
one back as a blob; GET /w/<wsId>/drafts/<id> serves one. Each change tells the topic's viewers (draft.changed). The
mock keeps them in memory only.
"""

import re
import secrets

from rpc import RpcError

KEY_MOST_BYTES = 256
TEXT_MOST_BYTES = 256 * 1024
FILES_EACH = 32
BLOB_MOST_BYTES = 64 * 1024 * 1024
EXTENSION = re.compile(r"^[a-z0-9]{1,10}$")
FILE_ID = re.compile(r"^f[0-9a-f]{16}(\.[a-z0-9]{1,10})?$")


def new_file_id(name):
	ext = name.rpartition(".")[2].lower() if "." in name else ""
	return "f" + secrets.token_hex(8) + ("." + ext if EXTENSION.match(ext) else "")


class Drafts:
	def __init__(self, server):
		self.server = server
		self.sets = {"drafts": {}}    # topic -> {key: {"text", "files": [{id, name, mime, bytes}]}}, the newest first
		self.bytes = {}               # file id -> its bytes
		self.uploads = {}             # upload id -> {key, topic, name, mime, data}
		server.hub.add("drafts", lambda: self.snapshot("drafts"))
		for ws in server.workspace.items:
			self.opened(ws)
		server.rpc.register("draft.set", self.m_draft_set)
		server.rpc.register("draft.file", self.m_draft_file)
		server.rpc.register("draft.blob", self.m_draft_blob)

	def opened(self, ws_id):
		key = "drafts:" + ws_id
		self.sets[key] = {}
		self.server.hub.add(key, lambda: self.snapshot(key))

	def snapshot(self, topic):
		kept = self.sets[topic]
		return {"drafts": {k: d["text"] for k, d in kept.items() if d["text"]}, "files": {k: list(d["files"]) for k, d in kept.items() if d["files"]}}

	def file_of(self, ws_id, file_id):
		"""A kept file's bytes and type for GET /w/<wsId>/drafts/<id>; None when no draft has it."""
		topic = "drafts:" + ws_id if ws_id else "drafts"
		for draft in self.sets.get(topic, {}).values():
			for f in draft["files"]:
				if f["id"] == file_id and FILE_ID.match(file_id):
					return self.bytes.get(file_id), f["mime"]
		return None

	def topic_of(self, p):
		ws_id = p.raw.get("wsId")
		if ws_id and ws_id not in self.server.workspace.items:
			raise RpcError("not_found", "no workspace '%s'" % ws_id)
		key = p.str("key")
		if not key or len(key.encode("utf-8")) > KEY_MOST_BYTES:
			raise RpcError("bad_request", "a draft's key is 1 to 256 bytes")
		return ("drafts:" + ws_id if ws_id else "drafts"), key

	def put_first(self, topic, key, draft):
		kept = self.sets[topic]
		kept.pop(key, None)
		if draft["text"] or draft["files"]:
			self.sets[topic] = {key: draft, **kept}

	def changed(self, call, topic, key):
		draft = self.sets[topic].get(key, {"text": "", "files": []})
		self.server.hub.publish(topic, "draft.changed", {"key": key, "text": draft["text"], "files": list(draft["files"]), "by": call.client_id})

	async def m_draft_set(self, call, p):
		topic, key = self.topic_of(p)
		forget = bool(p.raw.get("forget"))
		if not forget and "text" not in p.raw and "drop" not in p.raw:
			raise RpcError("bad_request", "missing param 'text'")
		kept = self.sets[topic]
		draft = kept.get(key)
		if forget:
			if draft is None:
				return {}
			for f in draft["files"]:
				self.bytes.pop(f["id"], None)
			kept.pop(key)
			self.changed(call, topic, key)
			return {}
		draft = dict(draft) if draft else {"text": "", "files": []}
		changed = False
		if "drop" in p.raw:
			drop = set(p.raw.get("drop") or [])
			left = [f for f in draft["files"] if f["id"] not in drop]
			for f in draft["files"]:
				if f["id"] in drop:
					self.bytes.pop(f["id"], None)
			changed = len(left) != len(draft["files"])
			draft["files"] = left
		if "text" in p.raw:
			text = p.str("text")
			if len(text.encode("utf-8")) > TEXT_MOST_BYTES:
				raise RpcError("bad_request", "a draft is at most 256 KiB")
			changed = changed or text != draft["text"]
			draft["text"] = text
		if not changed:
			return {}
		self.put_first(topic, key, draft)
		self.changed(call, topic, key)
		return {}

	async def m_draft_file(self, call, p):
		topic, key = self.topic_of(p)
		if "path" in p.raw:
			raise RpcError("bad_request", "the mock keeps no workspace files")
		blob = self.server.blobs.get(p.raw.get("blobId"))
		if blob is None:
			raise RpcError("not_found", "no such blob: send the part again")
		offset = int(p.raw.get("offset", 0))
		upload_id = p.raw.get("upload") or ""
		if offset == 0 and not upload_id:
			name = p.raw.get("name") or "file"
			upload_id = new_file_id(name)
			self.uploads[upload_id] = {"key": key, "topic": topic, "name": name, "mime": p.raw.get("mime") or blob[0], "data": b""}
		upload = self.uploads.get(upload_id)
		if upload is None or upload["key"] != key or len(upload["data"]) != offset:
			raise RpcError("conflict", "that upload is not on its way here: start it again")
		upload["data"] += blob[1]
		answer = {"upload": upload_id, "bytes": len(upload["data"])}
		if not p.raw.get("done", True):
			return answer
		del self.uploads[upload_id]
		draft = dict(self.sets[topic].get(key) or {"text": "", "files": []})
		if len(draft["files"]) >= FILES_EACH:
			raise RpcError("bad_request", "a draft keeps at most 32 files")
		kept = {"id": upload_id, "name": upload["name"], "mime": upload["mime"], "bytes": len(upload["data"])}
		self.bytes[upload_id] = upload["data"]
		draft["files"] = draft["files"] + [kept]
		self.put_first(topic, key, draft)
		self.changed(call, topic, key)
		answer["file"] = kept
		return answer

	async def m_draft_blob(self, call, p):
		topic, key = self.topic_of(p)
		file_id = p.str("id")
		draft = self.sets[topic].get(key)
		kept = next((f for f in (draft or {}).get("files", []) if f["id"] == file_id), None)
		if kept is None:
			raise RpcError("not_found", "the draft keeps no such file")
		data = self.bytes.get(file_id, b"")
		offset = int(p.raw.get("offset", 0))
		count = min(int(p.raw.get("bytes", len(data) - offset)), len(data) - offset)
		if count > BLOB_MOST_BYTES:
			raise RpcError("bad_request", "a blob of a draft's file is at most 64 MiB: ask for it in parts")
		blob_id = self.server.blobs.put(kept["mime"], data[offset:offset + count])
		return {"blobId": blob_id, "size": count, "bytes": len(data)}
