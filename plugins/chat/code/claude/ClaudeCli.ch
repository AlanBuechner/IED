// The owner's Claude Code CLI as a child process (docs/04 "The Claude Code provider"): where it is, and a running one spoken
// to in stream-json, a JSON object a line each way. A reader thread splits what it prints into lines (its standard error
// with its output; a line that is not JSON is kept as a note); whoever drives the process takes them in order with Next,
// and a control request IED sends waits for its answer while the lines before it stay for Next. The CLI may run on
// another of the owner's machines instead (docs/37 "Chats across machines"): its lines then go through the config
// server's relay both ways (ClaudeRelay.ch serves them there), and the process here is the same to whoever drives it.

include "api/Plugin.ch"

namespace Ai
{
	const int64 c_ClaudeNotesKept = 20;
	const int32 c_ClaudeRequestMs = 30000;
	const int32 c_ClaudeCommandMs = 15000;   // `claude --version`, `claude auth status`

	// The official installer (docs/04 "Setting it up"), run in a PowerShell window of its own.
	const char* c_ClaudeInstallScript = "irm https://claude.ai/install.ps1 | iex";

	// The CLI's program and leading arguments: `configured` (the ai.claude.command setting) when it names one, else
	// claude.exe on PATH, the native installer's (%USERPROFILE%\.local\bin), WinGet's link
	// (%LOCALAPPDATA%\Microsoft\WinGet\Links), then the newest the Claude desktop app keeps (DesktopAppCliFolders).
	// Empty when there is none.
	Core::Array<Core::String> FindClaude(const Core::Array<Core::String>& configured);
	// Where the Claude desktop app keeps its CLI (<folder>\<version>\<build>\claude.exe): %APPDATA%\Claude\claude-code for
	// the app from Anthropic's installer, and for the Store (MSIX) app each
	// %LOCALAPPDATA%\Packages\Claude_<publisher>\LocalCache\Roaming\Claude\claude-code - Windows keeps a packaged app's
	// %APPDATA% there, and a program outside the package (IED) does not see it at %APPDATA%.
	Core::Array<FS::Path> DesktopAppCliFolders(Core::StringView appData, Core::StringView localAppData);
	// The newest claude.exe in `folders` (<folder>\<version>\<build>\claude.exe); empty when there is none.
	Core::String NewestDesktopCli(const Core::Array<FS::Path>& folders);
	// Opens a console window of its own titled `title` running `command` (the program, then its arguments) with
	// ClaudeEnvironment's changes - the CLI's login, the installer: IED never reads or writes what happens in it. False with
	// `problem`.
	bool OpenClaudeWindow(Core::StringView title, const Core::Array<Core::String>& command, Core::String& problem);
	// The command line the window's shell runs: `start "<title>" "<program>" <arguments>`, each quoted.
	Core::String ClaudeWindowCommand(Core::StringView title, const Core::Array<Core::String>& command);
	// The settings value of ai.claude.command (a JSON array of strings) as a list; empty when it names nothing.
	Core::Array<Core::String> ClaudeCommandSetting(Core::StringView json);
	// Whether `a` is a later version than `b` ("2.1.304" > "2.1.299").
	bool LaterVersion(Core::StringView a, Core::StringView b);
	// The changes to the environment IED's CLI processes run with: every way to bill an API key or another provider
	// instead of the owner's subscription taken out (ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN, ANTHROPIC_BASE_URL,
	// CLAUDE_CODE_USE_BEDROCK / _VERTEX / _FOUNDRY), what a Claude Code session the server was started from hands on
	// (CLAUDE_CODE_SIMPLE, CLAUDECODE, its session's ids and sockets) taken out too, and the CLI's own CLAUDE.md and AGENTS.md
	// reading, memory, bundled skills, background tasks, cron, workflows, the advisor tool and file checkpoints off (docs/04).
	Core::Array<Core::String> ClaudeEnvironment();
	// How `claude auth status` says the CLI signs in - its authMethod: claude.ai, oauth_token, api_key, api_key_helper,
	// third_party, none - and whether it is signed in; empty when it did not answer. It never reads a credential.
	Core::String ClaudeAuthMethod(const Core::Array<Core::String>& command, Core::StringView folder, bool& signedIn);
	// Whether `method` runs on the owner's Claude subscription: a claude.ai sign-in, or its long-lived token
	// (`claude setup-token`). An API key, a key helper or another provider never does (docs/04 "Subscription only").
	bool IsSubscriptionAuth(Core::StringView method);
	// The first word of `claude --version` ("2.1.304"); empty when it did not answer.
	Core::String ClaudeVersion(const Core::Array<Core::String>& command, Core::StringView folder);
	// Why a session does not start when the CLI signs in with `method` (not the subscription).
	Core::String NotSubscription(Core::StringView method);
	// The arguments after the program every IED CLI process takes: print mode spoken in stream-json, no built-in tools,
	// no MCP servers but IED's, no settings files or slash commands.
	Core::Array<Core::String> ClaudeBaseArguments();

	// The most of a CLI's input or output one relay call carries (a call and its answer are at most 1 MiB as JSON).
	const int64 c_ClaudeRelayBytes = 262144;
	const int64 c_ClaudeRelayReadMs = 20000;     // how long a read of the relay waits for output
	const int64 c_ClaudeRelaySlackMs = 15000;    // how long past that the call waits for the relay's answer
	const int64 c_ClaudeRelayLostMs = 60000;     // a relay that does not answer for this long is lost: the process ended
	const int64 c_ClaudeRelayRetryNs = 1000000000;
	// What the other machine's refusal of a channel it no longer has says (ClaudeRelay.cf).
	const char* c_ClaudeNoChannel = "no Claude channel";

	// Where a Claude Code CLI runs (docs/37 "Chats across machines"): this machine's - `m_Command`, FindClaude's - or
	// another machine's, through the config server's relay (`m_Machine`), spoken to on threads of `m_Context`'s plugin.
	class ClaudeHost
	{
		public Core::Array<Core::String> m_Command;
		public Core::String m_Machine;
		public IED::PluginContext* m_Context;

		public bool Remote() const { return !m_Machine.IsEmpty(); }
	}

	// The length of `text`'s first `most` bytes or fewer, ending where a character starts.
	int64 Utf8Cut(Core::StringView text, int64 most);

	class ClaudeLine
	{
		public Serialization::DomDoc* m_Doc;
		public Serialization::DomNode m_Root;   // invalid for a line that is not JSON
		public Core::String m_Text;

		public Core::StringView Type() const { return m_Root.Member("type").AsView(); }
	}

	alias ClaudeServe = func<void(ClaudeLine* line)>;

	class ClaudeProcess
	{
		[operator("create")] public void Init() {}

		// Starts `command` (the program, then its arguments) in `folder`, with `environment` ("NAME=value") added to the
		// server's; false with `error`.
		public bool Start(const Core::Array<Core::String>& command, Core::StringView folder, const Core::Array<Core::String>& environment, Core::String& error);
		// Starts the CLI where `host` says with `arguments` after ClaudeBaseArguments: this machine's in `folder` with
		// ClaudeEnvironment, or another machine's (StartOn). False with `error`.
		public bool Launch(const ClaudeHost& host, const Core::Array<Core::String>& arguments, Core::StringView folder, Core::String& error);
		// Starts the CLI of the machine `machine` through the relay (ied.chat/claude.start) with `arguments` - the file
		// --system-prompt-file names goes with them - and relays its lines both ways on a thread of `context`'s. False with
		// `error`, the other machine's refusal (no Claude there, not signed in).
		public bool StartOn(IED::PluginContext* context, Core::StringView machine, const Core::Array<Core::String>& arguments, Core::String& error);
		public bool Running() const;
		// The machine its CLI runs on; empty for this one's.
		public Core::StringView Machine() const { return m_Machine.View(); }
		// One line to the CLI (a JSON object; the line break is added).
		public bool Send(Core::StringView line);
		// `text` to the CLI's input as it is (the relay's writes: lines and parts of lines).
		public bool Write(Core::StringView text);
		// The next line, waiting at most `waitMs`: null on a timeout, and once the process has ended and every line was
		// taken (Ended() tells the two apart).
		public ClaudeLine* Next(int32 waitMs);
		// `kept` (taken with Next, in order) back before the lines not taken yet.
		public void PutBack(const Core::Array<ClaudeLine*>& kept);
		public bool Ended();
		// Sends the control request `request` (the request object's JSON) and waits at most `waitMs` for its answer: the
		// answer's `response` node (an empty object's when it has none), or an invalid node with `error`. A control
		// request of the CLI's that comes meanwhile (an MCP message) goes to `serve`; other lines stay for Next.
		public Serialization::DomNode Request(Core::StringView request, int32 waitMs, Core::String& error, ClaudeServe serve);
		// The last lines it printed that are not JSON (kClaudeNotesKept), one per line.
		public Core::String Notes();
		// Ends the CLI and what it started.
		public void Stop();

		private void ReadLoop(Process::Child* process);
		private void Take(Core::StringView text);
		// What arrives - lines and parts of lines - taken line by line, `pending` keeping a line's start until its end comes.
		private void TakeText(Core::String& pending, Core::StringView text);
		// The relay's side: the CLI's output read until it ends, the relay is lost or the process stops.
		private void RelayLoop();
		private bool RelayWrite(Core::StringView text);
		private void RelayStop();

		private Process::Child* m_Child;
		private Core::String m_Machine;             // the other machine its CLI runs on; empty: this one
		private Core::String m_Channel;             // the relay's channel there
		private IED::PluginContext* m_Context;      // whose threads speak to the relay
		private int64 m_Sent;                       // the relay's writes, numbered (under m_Writing)
		private bool m_Stopping;                    // Stop was asked (m_Mutex)
		private Threading::Mutex m_Writing;         // one line at a time to its input
		private Threading::Mutex m_Mutex;
		private Threading::ConditionVariable m_Arrived;
		private Core::Array<ClaudeLine*> m_Lines;   // read, not taken yet
		private Core::Array<Core::String> m_Notes;
		private bool m_Ended;
		private int64 m_Requests;
	}
}
