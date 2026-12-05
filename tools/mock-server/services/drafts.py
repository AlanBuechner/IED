"""Drafts: what is typed in a box and not used yet, by key (docs/10 "Drafts", docs/15 "Never lose input").

'drafts:<wsId>' per workspace and 'drafts' for those typed with no workspace shown; draft.set keeps one (an empty text
forgets it) and tells the topic's viewers (draft.changed). The mock keeps them in memory only.
"""

from rpc import RpcError

KEY_MOST_BYTES = 256
TEXT_MOST_BYTES = 256 * 1024


class Drafts:
	def __init__(self, server):
		self.server = server
		self.sets = {"drafts": {}}
		server.hub.add("drafts", lambda: {"drafts": dict(self.sets["drafts"])})
		for ws in server.workspace.items:
			self.opened(ws)
		server.rpc.register("draft.set", self.m_draft_set)

	def opened(self, ws_id):
		key = "drafts:" + ws_id
		self.sets[key] = {}
		self.server.hub.add(key, lambda: {"drafts": dict(self.sets[key])})

	async def m_draft_set(self, call, p):
		ws_id = p.raw.get("wsId")
		if ws_id and ws_id not in self.server.workspace.items:
			raise RpcError("not_found", "no workspace '%s'" % ws_id)
		topic = "drafts:" + ws_id if ws_id else "drafts"
		key = p.str("key")
		if not key or len(key.encode("utf-8")) > KEY_MOST_BYTES:
			raise RpcError("bad_request", "a draft's key is 1 to 256 bytes")
		if "text" not in p.raw:
			raise RpcError("bad_request", "missing param 'text'")
		text = p.str("text")
		if len(text.encode("utf-8")) > TEXT_MOST_BYTES:
			raise RpcError("bad_request", "a draft is at most 256 KiB")
		kept = self.sets[topic]
		if kept.get(key, "") == text:
			return {}
		kept.pop(key, None)
		if text:
			# The newest first, as the server keeps them.
			self.sets[topic] = {key: text, **kept}
		self.server.hub.publish(topic, "draft.changed", {"key": key, "text": text, "by": call.client_id})
		return {}
