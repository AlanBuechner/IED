// Control (docs/10 "Local control channel"): the pipe the `ied` CLI and second launches talk to - newline-delimited
// JSON-RPC 2.0 over Net::LocalListener, so only this user's processes on this machine reach it. Its name is the
// single-instance lock: a server that cannot claim it does not start.
//     {"jsonrpc":"2.0","id":1,"method":"open","params":{"path":"C:/game/src/main.cf","line":42}}

include "bedrock.ch"
include "Server.ch"

namespace Ied
{
	const int64 c_ControlLineBytes = 1048576;
	const int32 c_AcceptSliceMs = 250;   // how soon the pipe closes once the server stops
	const int32 c_RevealMs = 5000;       // how long `open` waits for a workspace server to say a window shows the file
	const int32 c_RevealConnectMs = 2000;

	alias StopServer = func<void()>;

	// A response line, and whether the request was to stop the server.
	struct ControlAnswer
	{
		public Core::String m_Line;
		public bool m_Stop;
	}

	class Control
	{
		[operator("create")] public void Init() {}
		[operator("create")] public void Init(Server* server, StopServer stop) { this.m_Server = server; this.m_Stop = stop; }

		// Claims `name`; false with `error` when another server holds it.
		public bool Listen(Core::StringView name, Core::String& error);
		// Serves clients on a thread of its own, each connection on another.
		public void Start();

		// One request line to its response.
		public ControlAnswer Answer(Core::StringView line);
		// The server stops, as `stop` stops it, saying `why` in its log.
		public void StopFor(Core::StringView why) { Stop(why); }

	private:
		private void AcceptLoop();
		private void Serve(Net::LocalStream* stream);
		private Core::String Call(Core::StringView method, const Serialization::DomNode& params);
		// A workspace server's pipe: status and stop, for its master's supervisor; a binding a master plugin calls here.
		private Core::String WorkspaceCall(Core::StringView method, const Serialization::DomNode& params);
		private Core::String WorkspaceBinding(const Serialization::DomNode& params);
		// The master's methods for its workspace servers (docs/10 "Local control channel").
		private Core::String MasterCall(Core::StringView method, const Serialization::DomNode& params);
		private Core::String MachinesCall(Core::StringView verb, const Serialization::DomNode& params);
		private Core::String Launch(Core::StringView fragment);
		private Core::String Status();
		private Core::String WorkspaceStatus();
		private Core::String Open(const Serialization::DomNode& params);
		private bool RevealIn(Core::StringView wsId, const FS::Path& file, int64 line, int64 col);
		private Core::String ClaimRelaunch();
		// A relaunch no desktop app took (Relaunch.ch): the server stops, and main starts it again.
		private bool RelaunchDue();
		private void Stop(Core::StringView why);

		private Server* m_Server;
		private StopServer m_Stop;
		private Net::LocalListener m_Listener;
		private Threading::Thread m_Acceptor;
		private Threading::Atomic<bool> m_Stopping;
	}

	// A JSON-RPC 2.0 response line: `result` JSON text, or an error with `code` and `message` when `code` is not 0.
	Core::String RpcResponse(Core::StringView id, Core::StringView result, int32 code, Core::StringView message);
}
