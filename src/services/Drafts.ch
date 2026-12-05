// Drafts (docs/10 "Drafts", docs/15 "Never lose input"): what the owner put in a box and has not used yet - a search,
// an answer to a chat's question, a review's requested changes and the files attached to them, a commit message, a
// choice in a form - kept by the server under the box's key, so closing the box, going elsewhere, another device and a
// restart of the page or of IED all find it again. A workspace's drafts are in drafts.json in its local state
// (.ied/local/drafts.json for a solution), their files beside it in draft-files/, on the topic drafts:<wsId>; the
// master keeps those of boxes shown with no workspace in <data>/drafts.json, on the topic drafts. draft.set keeps a
// draft's text (empty: none), drops files or forgets it; draft.file takes a file part by part (or a workspace file);
// draft.blob gives one back as a blob; GET /w/<wsId>/drafts/<id> (/drafts/<id> on the master) serves one. Each change
// tells the topic's other viewers (draft.changed). Members of Drafts run with the server lock held.

include "web/Rpc.ch"
include "Workspaces.ch"

namespace Ied { class Server; }

namespace Ied
{
	const int64 c_DraftKeyMostBytes = 256;
	const int64 c_DraftMostBytes = 256 * 1024;
	// A set keeps at most this many drafts, this many bytes of their text and this many bytes of their files: past any,
	// the oldest are forgotten.
	const int64 c_DraftsKept = 500;
	const int64 c_DraftsMostBytes = 4 * 1024 * 1024;
	const int64 c_DraftFilesMostBytes = (int64)2048 * 1024 * 1024;
	// A draft keeps at most this many files; draft.blob gives at most this many bytes at a time.
	const int64 c_DraftFilesEach = 32;
	const int64 c_DraftBlobMostBytes = 64 * 1024 * 1024;

	struct DraftFile
	{
		public Core::String m_Id;     // its file's name in draft-files: "f", 16 hex digits and the name's extension
		public Core::String m_Name;   // as the owner's file was named
		public Core::String m_Mime;
		public int64 m_Bytes;
	}

	struct StoredDraft
	{
		public Core::String m_Key;
		public Core::String m_Text;
		public Core::Array<DraftFile> m_Files;
		public int64 m_Ms;   // unix ms of its last change
	}

	// A file on its way to a draft, part by part.
	struct DraftUpload
	{
		public Core::String m_Id;
		public Core::String m_Key;
		public Core::String m_Name;   // as its first part named it
		public Core::String m_Mime;
		public int64 m_Bytes;
	}

	// One file's drafts, the newest first.
	class DraftSet
	{
		[operator("create")] public void Init() {}

		// The drafts in `file`; a missing file is none, an unreadable one too (and says so in `error`). Files in
		// draft-files that no draft names are removed.
		public void Load(Core::StringView file, Core::String& error);
		// `key`'s text from `now` on, the draft first in the set; its files stay. A draft with neither text nor files is
		// forgotten. Past the limits the oldest go. False when the file could not be written.
		public bool Set(Core::StringView key, Core::StringView text, int64 now);
		// `key` forgotten, its text and its files.
		public bool Forget(Core::StringView key);
		// `key`'s files of these ids removed.
		public bool Drop(Core::StringView key, const Core::Array<Core::String>& ids);
		// A part of a file on its way to `key`: `bytes` at `offset` of upload `id` ("" at offset 0: a new one, its id made
		// here from `name`'s extension). With `done` the file joins the draft, first in the set, as `kept`. Answers the
		// upload's id; throws bad_request past the limits and conflict for an upload that is not where `offset` says.
		public Core::String Receive(Core::StringView key, Core::StringView id, Core::StringView name, Core::StringView mime, int64 offset, const Core::Array<uint8>& bytes, bool done, int64 now, DraftFile& kept);
		// `source` copied as a file of `key`'s draft, first in the set.
		public DraftFile Copy(Core::StringView key, const FS::Path& source, Core::StringView name, Core::StringView mime, int64 now);
		// `key`'s text, empty when none is kept; its files.
		public Core::String Text(Core::StringView key) const;
		public Core::Array<DraftFile> Files(Core::StringView key) const;
		// The file `id` on disk when `key`'s draft has it ("" key: any draft); empty when none has.
		public FS::Path FileOf(Core::StringView key, Core::StringView id) const;
		public DraftFile FileInfo(Core::StringView key, Core::StringView id) const;
		public const Core::Array<StoredDraft>& All() const { return m_Items; }
		// Where the files are: draft-files beside the drafts' file.
		public FS::Path Folder() const;
		// {"<key>": "<text>", ...} of the drafts with a text, the newest first; {"<key>": [file, ...], ...} of those with
		// files.
		public Core::String Json() const;
		public Core::String FilesJson() const;

		private int64 IndexOf(Core::StringView key) const;
		private void Join(Core::StringView key, const DraftFile& file, int64 now);
		private void Trim();
		private void RemoveFiles(const StoredDraft& draft) const;
		private bool Save() const;

		private Core::String m_File;
		private Core::Array<StoredDraft> m_Items;
		private Core::Array<DraftUpload> m_Uploads;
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
		// A draft file for GET /w/<wsId>/drafts/<id> ("" wsId: the master's own); empty when there is none.
		public FS::Path FileOf(Core::StringView wsId, Core::StringView id) const;

	private:
		private DraftSet* SetOf(const Params& params, Core::String& topic, Workspace*& ws) const;
		private Core::String SetMethod(Call& call, const Params& params);
		private Core::String FileMethod(Call& call, const Params& params);
		private Core::String BlobMethod(const Params& params);
		private void Changed(Call& call, Core::StringView topic, const DraftSet* set, Core::StringView key);

		private Server* m_Server;
		private DraftSet* m_App;   // the master's: drafts of boxes shown with no workspace
		private Core::Array<WorkspaceDrafts*> m_Workspaces;
	}

	// "drafts:<wsId>"; the master's own topic is "drafts" (Presence routes it to the master).
	Core::String DraftsTopic(const Workspace* ws);
	// The file a workspace's drafts are kept in: drafts.json in its local state (LocalState.ch).
	FS::Path DraftsFile(const Workspace* ws);
	// {"drafts": {...}, "files": {...}} as the topic's snapshot gives them.
	Core::String DraftsSnapshot(const DraftSet* set);
	// A draft's files as JSON: [{"id", "name", "mime", "bytes"}, ...].
	void WriteDraftFiles(JsonWriter& json, const Core::Array<DraftFile>& files);
	// Whether `id` names a draft file: "f", 16 hex digits, and maybe "." and 1 to 10 of a-z and 0-9.
	bool IsDraftFileId(Core::StringView id);
	// A new draft file's id for a file named `name`: "f", 16 random hex digits, and the name's extension when it is 1 to
	// 10 letters and digits (lowercase), so the file is served as its type.
	Core::String NewDraftFileId(Core::StringView name);
}
