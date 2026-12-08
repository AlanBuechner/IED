// The plan's Claude usage (docs/04 "Usage"): one record for the server - the windows from the CLI's get_usage answers,
// asked through a chat's session when its turn ends or through a short CLI process of IED's own, and from the
// rate_limit_events sessions stream - with the CLI found, its version and whether it is signed in (`claude auth status`);
// the app-wide topic aiusage and the method ai.usage (docs/10). And setting Claude up (docs/04 "Setting it up"): the CLI's
// own install and sign-in windows opened and watched (ai.claude.install, ai.claude.signIn), and the Claude models added to
// the app settings once the CLI is signed in to a subscription (ai.claude.setup, and by itself once).

include "api/Plugin.ch"
include "ClaudeWire.ch"
include "ClaudeCli.ch"
include "chats/Models.ch"
include "ClaudeModels.ch"

namespace Ai
{
	const char* c_UsageTopic = "aiusage";
	const int64 c_UsageFreshMs = 20000;        // a refresh asked this soon after an answer is answered from it
	const int32 c_UsageProcessMs = 45000;
	const int64 c_ClaudeWindowWatchMs = 15 * 60 * 1000;   // how long a sign-in or install window is watched
	const int64 c_ClaudeWindowPollNs = 2000000000;
	const int64 c_AccountFreshMs = 2000;       // how old a workspace server's copy of the account may be when a turn starts

	class ClaudeAccount
	{
		[operator("create")] public void Init() {}
		[operator("create")] public void Init(IED::PluginContext* context);

		// Asks the CLI now - its version, whether it is signed in, the plan's usage - by a process of its own, unless an
		// answer is fresher than kUsageFreshMs and `force` is false; a CLI signed in to a subscription with no Claude model
		// set up gets one (Setup). This machine's card says what its own CLI answered (docs/37); where ai.claude.machine
		// runs the chats' CLI on another machine, the account is that machine's, asked of it (RefreshHere there). Any
		// thread, without the host lock.
		public void Refresh(bool force);
		// The same, of this machine's own CLI whatever ai.claude.machine says: what another machine asks (ClaudeRelay.ch).
		public void RefreshHere(bool force);
		// Adds the Claude profiles and the claude group to the app settings (WithClaudeModels): once - a mark in the plugin's
		// state folder - unless `force` (Add Claude models, a sign-in). True when it wrote them; false with `problem` when it
		// could not, and with none when there was nothing to do. Any thread, without the host lock.
		public bool Setup(bool force, Core::String& problem);
		// The first pacing design's `model: "auto"` profiles in the app settings rewritten into ai.groups (WithoutAutoProfiles).
		// Any thread, without the host lock.
		public void MigrateAuto();
		// Model groups are gone (owner, 2026-11-11): once, the app settings' ai.groups give their sub-agents to ai.agents and
		// a default group that was not Claude's its primary model to ai.defaultModel, then are emptied with ai.defaultGroup.
		// Any thread, without the host lock.
		public void MigrateGroups();
		// The models the CLI's initialize answer offers (`models`) kept as the process's catalog and in the plugin's state
		// (claude-models.json), and ai.models kept with it (TidyClaudeModels), while Claude is set up; no catalog while it is
		// not. Any thread, without the host lock.
		public void SyncCatalog(const Serialization::DomNode& models, const Serialization::DomNode& defaultEfforts, Core::StringView key);
		// The master's, as it starts: the catalog the CLI gave last (claude-models.json), while Claude is set up.
		public void LoadCatalog();
		// Inside the host lock: a session's get_usage answer, a rate_limit_event's rate_limit_info.
		public void TookUsage(const Serialization::DomNode& response);
		public void TookRateLimit(const Serialization::DomNode& info);
		// Inside the host lock: what `claude auth status` said as a session started.
		public void TookAuth(bool signedIn, Core::StringView method);
		// The time a weekly window's pace counts (ai.claude.paceDays, ai.claude.workDays): every day, or the work days; every
		// day without a plugin context.
		public PaceDays Days() const;
		// {claude: {offered, configured, cli: {asked, path, version, signIn, authMethod, subscription, signingIn, installing},
		// refreshing, nowMs, chains: WriteChains, usage: WriteUsage}}
		public Core::String SnapshotJson();
		// Whether ai.models names a claude-code profile.
		public bool Configured() const;
		// What the ai.claude.account binding answers and a workspace server's copy takes: every field below, the usage
		// windows whole. Inside the host lock.
		public Core::String StateJson();
		// A workspace server's copy: the master's state taken whole. Inside the host lock.
		public void TakeState(const Serialization::DomNode& state);
		// A workspace server's copy: the master's account asked for (ai.claude.account), with what this server's sessions
		// learned since, and the CLI asked first when `refresh` (`force` as Refresh's). Any thread of the plugin's,
		// without the host lock.
		public void Sync(bool refresh, bool force);
		// The same without a refresh, when the copy was last brought up to date more than kAccountFreshMs ago: before a
		// turn picks its model (chat.send). Nothing for the master's own. Without the host lock.
		public void SyncIfStale();

		// A workspace server's copy of the master's account (docs/01 "Processes"): it asks no CLI and registers no
		// method or topic; what it learns goes to the master.
		public bool m_Replica;

		public ClaudeUsage m_Usage;            // host lock, as the rest
		public Core::String m_CliPath;         // the CLI found; empty: none
		public Core::String m_CliVersion;
		public Core::String m_SignIn;          // signed_in, signed_out; empty before the CLI was asked
		public Core::String m_AuthMethod;      // as `claude auth status` says (claude.ai, api_key, ...)
		public bool m_Refreshing;
		public bool m_Asked;                   // the CLI looked for and asked at least once since the server started
		public bool m_SigningIn;               // a sign-in window is open and watched
		public bool m_Installing;              // an install window is open and watched
		public Core::String m_Through;         // the machine whose Claude the chats run on (docs/37); empty: this one's

		private void Changed();
		private void Ask(bool force, bool mayTunnel);
		// The account of `machine`'s Claude taken as this one's (ied.chat/claude.account); false when it did not answer.
		private bool AskThrough(Core::StringView machine, bool force, Core::String& problem);
		// This machine's card says what its own CLI answered: installed, its version, signed in. Without the host lock.
		private void PutCard(bool installed, Core::StringView version, bool signedIn, Core::StringView method);
		// The master's ai.claude.account: the facts a workspace server learned taken in, a refresh when asked, the state.
		private IED::Result AccountBinding(const Serialization::DomNode& args);
		// A workspace server's: a fact (`kind`, JSON) for the master, sent from a thread of the plugin's. Inside the host lock.
		private void Learned(const char* kind, Core::StringView fact);
		private Core::Array<Core::String> Command() const;
		private Core::String UsageMethod(const IED::Request& request);
		// ai.claude.signIn: the CLI's own subscription login (`auth login --claudeai`) in a window of its own, watched until
		// `auth status` says claude.ai; then Claude is set up if it is not.
		private Core::String SignInMethod(const IED::Request& request);
		// ai.claude.install: the official installer in a PowerShell window of its own, watched until the CLI is found.
		private Core::String InstallMethod(const IED::Request& request);
		// ai.claude.setup: Add Claude models (Setup forced).
		private Core::String SetupMethod(const IED::Request& request);
		// On a thread of the plugin's: `done` asked every kClaudeWindowPollNs until it says true or kClaudeWindowWatchMs
		// pass, then `after` with whether it did.
		private void Watch(func<bool()> done, func<void(bool)> after);
		// `waiting` (signingIn, installing) set unless it already was: false when another window is open for it.
		private bool Claim(bool& waiting);
		private void Release(bool& waiting);

		private IED::PluginContext* m_Context;
		private Core::Array<Core::String> m_Learned;   // facts for the master not sent yet (a replica's)
		private bool m_Sending;
		private int64 m_SyncedMs;                      // when a replica last took the master's state
		private Core::String m_CardSent;               // the card's part as it was put last
	}
}
