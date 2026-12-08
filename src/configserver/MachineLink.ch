// MachineLink (docs/37 "Joining"): the master's place among the owner's machines. While machines.enabled is on and a
// config server is followed (the mirror's URL, token and certificate), it puts this machine's card on the config server
// and follows its inbox with a waiting request on a thread of its own; each call another machine makes arrives there
// and is answered on a thread of its own by what serves its method - the host's or a plugin's (api/Machines.ch) - and
// the reply goes back to the config server, which hands it to the waiting caller. The inbox answer says the version of
// the machine list: when it changes, the list is asked again and the `server` topic's `machines` field follows it
// (`machines.changed`). Outgoing calls (Call) are one request each that waits for the reply. A workspace server reaches
// all of it through its master's pipe (master.machines.*). Its own lock; the server lock only around settings and topics.

include "ConfigMachines.ch"
include "SharedMirror.ch"
include "api/Bindings.ch"

namespace Ied { class Server; }

namespace Ied
{
	// Answers a method another machine calls: the caller's name and the call's params; a result or a refusal.
	alias MachineHandler = func<IED::Result(Core::StringView from, const Serialization::DomNode& params)>;

	class ServedMachineMethod
	{
		public Core::String m_Method;
		public Core::String m_Plugin;   // empty: the host's own
		public MachineHandler m_Handler;
	}

	// One inbox request on a thread of its own: its answer once `m_Done`, under the link's lock.
	class MachineAsk
	{
		public Http::FetchResult m_Got;
		public bool m_Done;
	}

	class MachineLink
	{
		[operator("create")] public void Init() {}
		[operator("create")] public void Init(Server* server);

		// Starts the link's thread (the master, once it listens).
		public void Start();
		// The settings, the secret store or the card changed: the thread looks again now. The server lock may be held.
		public void Wake();
		// {enabled, state, name?, error?, version?, machines: [{name, online, lastSeenMs, card}]}: state off, connecting,
		// online, unreachable or refused. Its own lock only, so the server lock may be held (the `server` topic's snapshot).
		public Core::String StateJson();

		// Calls `method` on the machine `machine` with `paramsJson`, waiting at most `timeoutMs` for its reply: true with
		// the result as JSON; false with `problem` (not joined, the machine offline, no reply, its refusal). Any thread.
		public bool Call(Core::StringView machine, Core::StringView method, Core::StringView paramsJson, int64 timeoutMs, Core::String& resultJson, Core::String& problem);
		// `method` answered by `handler` (of `plugin`; empty for the host's); false with `problem` when it is served already.
		public bool Serve(Core::StringView method, Core::StringView plugin, MachineHandler handler, Core::String& problem);
		// The plugin unloads: its methods and its part of the card go.
		public void DropPlugin(Core::StringView plugin);
		// `plugin`'s part of the card (a JSON value; "null" takes it out).
		public bool SetCardPart(Core::StringView plugin, Core::StringView json, Core::String& problem);

		// The file at `path` into the config server's blobs (at most 16 MiB): true with its SHA-256.
		public bool PutFile(Core::StringView path, Core::String& hash, Core::String& problem);
		// The blob `hash` written to `path` (checked against its hash).
		public bool GetFile(Core::StringView hash, Core::StringView path, Core::String& problem);
		// `hashesJson` ([hash]): `missingJson` the array of those the config server does not hold.
		public bool Missing(Core::StringView hashesJson, Core::String& missingJson, Core::String& problem);

		// This machine's card as it would be put now (Public for the tests).
		public Core::String CardJson();

	private:
		private void Run();
		private bool Enabled();
		private bool Turn(const MirrorTarget& target);
		private bool PutCard(const MirrorTarget& target, Core::StringView card);
		private bool AskInbox(const MirrorTarget& target, Core::StringView path, Http::FetchResult& got);
		private void TakeInbox(const MirrorTarget& target, const Serialization::DomNode& inbox);
		private void FetchList(const MirrorTarget& target);
		private void Dispatch(const MirrorTarget& target, Core::String id, Core::String from, Core::String method, Core::String params);
		private void Leave(const MirrorTarget& target);
		private void SetStatus(Core::StringView state, Core::StringView error);
		private void Sleep(int64 ms);
		private bool Ready(MirrorTarget& target, Core::String& problem);

		private Server* m_Server;
		private Threading::Mutex m_Lock;
		private Threading::ConditionVariable m_Wake;
		private bool m_Woken;
		private bool m_Enabled;               // machines.enabled as the thread last read it
		private Core::String m_State;
		private Core::String m_Error;
		private Core::String m_Name;          // this machine's, as the config server calls it
		private Core::String m_ListJson;      // the machine list's last answer
		private Core::String m_ListVersion;
		private Core::String m_CardSent;      // the card the config server has; empty: put it
		private Core::String m_JoinedUrl;     // the config server it joined; empty: none
		private int64 m_After;                // the last call taken from the inbox
		private Core::HashMap<Core::String, int64> m_Taken;              // a call's id: when it was taken (Unix ms)
		private Core::Array<ServedMachineMethod*> m_Served;
		private Core::HashMap<Core::String, Core::String> m_CardParts;   // a plugin's id: its part of the card
	}

	// How long an inbox request waits on the config server, and how long the link waits past that for its answer.
	const int64 c_MachineInboxWaitS = 25;
	const int32 c_MachineSlackMs = 15000;
	const int64 c_MachineMostBackoffMs = 30000;
	// How long a call's id is remembered, so a call taken twice (an inbox answer lost) runs once.
	const int64 c_MachineTakenMs = 600000;

	// The host name, system and processor of this machine as the card says them.
	Core::String MachineHostName();
	const char* MachineOs();
	const char* MachineArch();
	// The kind of install a home folder holds (docs/37 "Joining"): "source" (the checkout itself), "checkout" (an install
	// whose install.json names a source), "dist" (a release, install.json with `dist`), or "unknown"; `commit` from
	// install.json when it says one.
	Core::String MachineInstall(Core::StringView home, Core::String& commit);
	// machines.projects' entries ([{path, name?}]) as the card lists them: [{name, path}], a name from the folder's when
	// none is given.
	Core::String MachineProjectsJson(Core::StringView settingJson);
}
