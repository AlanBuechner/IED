// Drafts (docs/10 "Drafts", docs/15 "Never lose input"): what the owner typed in a box and has not used yet - a search,
// an answer to a chat's question, a review's requested changes, a commit message - kept by the server under the box's
// key, so closing the box, going elsewhere, another device and a restart of the page or of IED all find it again. A
// workspace's drafts are in drafts.json in its local state (.ied/local/drafts.json for a solution), on the topic
// drafts:<wsId>; the master keeps those typed with no workspace shown in <data>/drafts.json, on the topic drafts.
// draft.set keeps one (empty text: forgets it) and tells the topic's other viewers (draft.changed). Members of Drafts
// run with the server lock held.

include "web/Rpc.ch"
include "Workspaces.ch"

namespace Ied { class Server; }

namespace Ied
{
	const int64 c_DraftKeyMostBytes = 256;
	const int64 c_DraftMostBytes = 256 * 1024;
	// A set keeps at most this many drafts, and this many bytes of them: past either, the oldest are forgotten.
	const int64 c_DraftsKept = 500;
	const int64 c_DraftsMostBytes = 4 * 1024 * 1024;

	struct StoredDraft
	{
		public Core::String m_Key;
		public Core::String m_Text;
		public int64 m_Ms;   // unix ms of its last change
	}

	// One file's drafts, the newest first.
	class DraftSet
	{
		[operator("create")] public void Init() {}

		// The drafts in `file`; a missing file is none, an unreadable one too (and says so in `error`).
		public void Load(Core::StringView file, Core::String& error);
		// `key`'s text from `now` on, the draft first in the set; an empty text forgets it. Past c_DraftsKept or
		// c_DraftsMostBytes the oldest go. False when the file could not be written.
		public bool Set(Core::StringView key, Core::StringView text, int64 now);
		// `key`'s text, empty when none is kept.
		public Core::String Text(Core::StringView key) const;
		public const Core::Array<StoredDraft>& All() const { return m_Items; }
		// {"<key>": "<text>", ...}, the newest first.
		public Core::String Json() const;

		private int64 IndexOf(Core::StringView key) const;
		private bool Save() const;

		private Core::String m_File;
		private Core::Array<StoredDraft> m_Items;
	}

	class WorkspaceDrafts
	{
		public Workspace* m_Ws;
		public DraftSet m_Set;
	}

	class Drafts
	{
		[operator("create")] public void Init() {}
		[operator("create")] public void Init(Server* server);

		// A workspace opened: its drafts, and its topic.
		public void Opened(Workspace* ws);

	private:
		private DraftSet* SetOf(const Params& params, Core::String& topic);
		private Core::String SetMethod(Call& call, const Params& params);

		private Server* m_Server;
		private DraftSet* m_App;   // the master's: drafts typed with no workspace shown
		private Core::Array<WorkspaceDrafts*> m_Workspaces;
	}

	// "drafts:<wsId>"; the master's own topic is "drafts" (Presence routes it to the master).
	Core::String DraftsTopic(const Workspace* ws);
	// The file a workspace's drafts are kept in: drafts.json in its local state (LocalState.ch).
	FS::Path DraftsFile(const Workspace* ws);
	// {"drafts": {...}} as the topic's snapshot gives them.
	Core::String DraftsSnapshot(const DraftSet* set);
}
