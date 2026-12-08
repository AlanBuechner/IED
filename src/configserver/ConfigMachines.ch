// ConfigMachines (docs/37 "The config server's side"): the owner's machines meet on the config server. Each master that
// joined puts its card (what it is, what it exposes) under its token's name and follows its inbox with a waiting
// request, which is its presence; a call from another machine goes into that inbox and the caller's request waits for
// the callee's reply. Files on their way between machines wait in a store of blobs named by their SHA-256, in the
// config server's data folder (never the served folder, whose watcher would rescan for each). Cards and last-seen times
// are kept in <data>/machines.json; inboxes and calls live in memory only. Its own lock only, never the server's.

include "ConfigPackages.ch"
include "web/Json.ch"

namespace Ied
{
	// A call on its way: in its callee's inbox until the callee takes it, then waited for until its reply.
	class MachineCall
	{
		public int64 m_Seq;
		public Core::String m_Id;
		public Core::String m_From;
		public Core::String m_To;
		public Core::String m_Method;
		public Core::String m_Params;   // JSON
		public bool m_Done;
		public Core::String m_Reply;    // {result} or {error}, as the callee sent it
	}

	// A machine the config server knows.
	class KnownMachine
	{
		public Core::String m_Name;
		public Core::String m_Card;     // a JSON object
		public int64 m_LastSeenMs;
		public int32 m_Waiting;         // inbox requests open now
		public bool m_Online;           // as the list says it now
		public int64 m_Seq;             // the last call put in its inbox
		public Core::Array<MachineCall*> m_Inbox;
	}

	// Lines for the server's log and events for its security log, given by the config server.
	alias MachineLog = func<void(Core::StringView line)>;
	alias MachineRecord = func<void(const char* event, Core::StringView fields)>;

	class ConfigMachines
	{
		[operator("create")] public void Init() {}
		[operator("create")] public void Init(const FS::Path& dataFolder, MachineLog log, MachineRecord record);

		// Reads machines.json, clears blobs past their day, starts the sweep.
		public void Start();
		// Requests waiting here answer now.
		public void Stop();

		// {version, you, machines: [{name, online, lastSeenMs, card}]}; with `since` equal to the version, it waits at
		// most `waitMs` for another.
		public Core::String ListJson(Core::StringView you, Core::StringView since, int64 waitMs);
		public Core::String Version();
		// The caller's card: a JSON object of at most c_MostCardBytes.
		public ConfigOutcome PutCard(Core::StringView name, Core::StringView cardJson);
		// The caller leaves the list.
		public ConfigOutcome Leave(Core::StringView name);
		// {seq, machines, messages: [{seq, id, from, method, params}]}: the calls after `after`, waiting at most `waitMs`
		// for one, or for a list version other than `machines`. 409 for a machine that put no card.
		public ConfigOutcome Inbox(Core::StringView name, int64 after, Core::StringView machines, int64 waitMs);
		// The callee `name`'s reply to call `id`: {result} or {error: {code, message}}.
		public ConfigOutcome Reply(Core::StringView name, Core::StringView id, Core::StringView replyJson);
		// `from` calls `to`: {method, params, timeoutMs}; waits for the reply - 200 with it, 409 for a machine not online,
		// 504 when none came in time.
		public ConfigOutcome Call(Core::StringView from, Core::StringView to, Core::StringView bodyJson);

		// Blobs: bytes named by their SHA-256.
		public ConfigOutcome PutBlob(Core::StringView hash, Core::StringView bytes);
		public bool GetBlob(Core::StringView hash, Core::String& bytes);
		// [hash] -> {missing: [hash]}
		public ConfigOutcome Missing(Core::StringView listJson);

		// One sweep at `nowMs`: machines whose presence timed out go offline (a new version). Public for the tests.
		public void Sweep(int64 nowMs);
		// Blobs put more than c_BlobLifeMs before `nowMs` are removed.
		public void ExpireBlobs(int64 nowMs);

	private:
		private KnownMachine* Find(Core::StringView name) const;
		private void Changed();
		private void Save();
		private void Load();
		private void SweepLoop();
		private void DropCall(MachineCall* call);
		private FS::Path BlobFile(Core::StringView hash) const;

		private FS::Path m_Data;
		private MachineLog m_Log;
		private MachineRecord m_Record;
		private Threading::Mutex m_Lock;
		private Threading::ConditionVariable m_Changed;
		private bool m_Stopping;
		private Core::String m_Epoch;
		private int64 m_Counter;
		private Core::Array<KnownMachine*> m_Machines;
		private Core::HashMap<Core::String, MachineCall*> m_Calls;   // by id, from the call to its reply
		private Threading::Mutex m_BlobLock;
	}

	// A machine is online while it has an inbox request open, or ended one less than this long ago.
	const int64 c_MachineOnlineMs = 40000;
	const int64 c_MachineSweepMs = 5000;
	const int64 c_LongestMachineWaitMs = 60000;
	const int64 c_LongestMachineCallMs = 120000;
	const int64 c_DefaultMachineCallMs = 60000;
	const int64 c_MostCardBytes = 65536;
	const int64 c_MostCallBytes = 1048576;
	const int64 c_MostInboxCalls = 256;
	const int64 c_MostBlobBytes = 16777216;
	const int64 c_BlobLifeMs = 86400000;

	// Whether a machine with `waiting` inbox requests open, last heard at `lastSeenMs`, is online at `nowMs`.
	bool MachineOnline(int32 waiting, int64 lastSeenMs, int64 nowMs);
	// A method's name as a call may give it: 1 to 200 bytes of letters, digits and . _ - /.
	bool IsMachineMethod(Core::StringView method);
	// A SHA-256 in hex: 64 lowercase hex digits.
	bool IsBlobHash(Core::StringView hash);
}
