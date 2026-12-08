// IED kept up to date on every machine (docs/37 "IED on every machine"), in the master: `ied.machines/update` updates
// this machine's IED as its install allows - a checkout's (install.json names a source): `git pull --ff-only` there,
// then developer mode's install build (the ied.developer.install binding, docs/28); a release's (install.json has
// `dist`, docs/21): the installer of the Gitea server it came from - and relaunches IED onto it (IED::RelaunchServer).
// It answers at once with the job; the job's steps go on the card's part `update` (with what this build is, so another
// machine can tell a newer one), so every machine's page follows it. machines.autoUpdate updates by itself, while
// nothing runs here, once another machine of the same kind of install announces a newer build.
//     ied.machines/update        {dryRun?}  -> {job} or {plan} (dryRun: the steps it would take); refused with why
//     ied.machines/updateState   {}         -> {build: {..., autoWhy?}, job?, log}
// The page's own methods: ied.machines/updateMachine {machine, dryRun?} (this machine's directly, another's through the
// relay) and ied.machines/updateInfo {} (this machine's build and job).

include "api/Plugin.ch"
include "api/Machines.ch"

namespace Machines
{
	// What this IED was installed as, and whether it can update itself (docs/37 "Joining": the card's `install`).
	class InstallInfo
	{
		public Core::String m_Kind;       // checkout, dist, source or unknown
		public Core::String m_Commit;     // the commit it was built from
		public int64 m_BuildMs;           // when that build was made: the commit's time (checkout, source), the release's (dist)
		public Core::String m_Version;    // a release's version
		public Core::String m_Source;     // a checkout install's source checkout
		public Core::String m_Server;     // a release's Gitea server and owner, and its product
		public Core::String m_Owner;
		public Core::String m_Product;
		public Core::String m_Why;        // why it cannot update itself; empty when it can
	}

	// One step of an update: a command (argv in cwd, with env), the install build, or the relaunch.
	class UpdateStep
	{
		public Core::String m_Kind;       // check (a release: its URL in m_Argv), pull, installer, install, relaunch
		public Core::String m_Title;      // "git pull --ff-only", "nuke install-ied", "the release's installer", "relaunch"
		public Core::Array<Core::String> m_Argv;
		public Core::String m_Cwd;
		public Core::Array<Core::String> m_Env;   // "NAME=value"
	}

	// What `home` holds (its install.json, or a checkout itself), read without asking git: m_BuildMs from the record.
	InstallInfo ReadInstall(Core::StringView home);
	// The steps of an update of `info` on Windows or elsewhere; empty when it cannot update (m_Why).
	Core::Array<UpdateStep> PlanUpdate(const InstallInfo& info, Core::StringView home, bool windows);
	// The release installer's URL on its server: <server>/api/packages/<owner>/generic/<product>/latest/install.<ps1|sh>.
	Core::String InstallerUrl(const InstallInfo& info, bool windows);
	// The server's latest release.json: <server>/api/packages/<owner>/generic/<product>/latest/release.json.
	Core::String ReleaseUrl(const InstallInfo& info);
	// The version of the release `releaseJson` (latest's release.json) when it is newer than `info`'s - another version
	// and commit, built later; empty with `why` ("already up to date: ...", or why it does not read) when it is not.
	Core::String NewerRelease(Core::StringView releaseJson, const InstallInfo& info, Core::String& why);
	// An ISO 8601 time ("2026-11-21T10:04:05+00:00", "...Z", fractions ignored) as Unix ms; -1 when it is not one.
	int64 IsoTimeMs(Core::StringView text);
	// Of the machines in `listJson` (StateJson's `machines`) other than `self`, the one whose card announces a newer build
	// of the same kind of install than `kind` built at `buildMs` from `commit`; empty when none does.
	Core::String NewerBuildAnnounced(Core::StringView listJson, Core::StringView self, Core::StringView kind, Core::StringView commit, int64 buildMs);

	// A run of an update: its steps' progress, as the card and updateState say it.
	class UpdateJob
	{
		public Core::String m_Id;
		public Core::String m_From;       // the machine that asked; "auto" for machines.autoUpdate
		public Core::String m_State;      // running, succeeded (updated; relaunching), current (nothing newer), failed
		public Core::String m_Step;       // the step running or that failed
		public Core::String m_Message;    // how it ended
		public int64 m_StartedMs;
		public int64 m_EndedMs;
	}

	class Updates
	{
		[operator("create")] public void Init(IED::PluginContext* context, Core::StringView home);

		// ied.machines/update: the job that runs (started now when none does), or the plan with `dryRun`; false with
		// `problem` when this install cannot update itself.
		public bool Start(Core::StringView from, bool dryRun, Core::String& answerJson, Core::String& problem);
		// {build: {...}, job?: {...}, log: [line]}
		public Core::String StateJson();
		// The card's part: {update: {install, commit?, buildMs?, version?, can, why?, auto, job?}}.
		public Core::String CardJson();
		// The card part put again (after a change of the job or of machines.autoUpdate).
		public void PutCard();
		// machines.autoUpdate: looks once whether to update by itself now; true when it started one (else the reason is
		// updateState's autoWhy).
		public bool AutoTurn();

	private:
		private void Run(const Core::Array<UpdateStep>& steps);
		private bool RunCommand(const UpdateStep& step, Core::String& problem);
		private bool RunInstall(Core::String& problem);
		private Core::String CheckRelease(Core::StringView url, Core::String& state, Core::String& why);
		private void Say(Core::StringView line);
		private void SayLines(Core::StringView text);
		private void Step(Core::StringView step);
		private void End(Core::StringView state, Core::StringView message);
		private void WriteJob(IED::JsonWriter& json);
		private void WriteBuildFields(IED::JsonWriter& json, bool autoOn);
		private void ReadLastJob();
		private void WriteLastJob();
		private bool AutoOn();
		// Why machines.autoUpdate does not update now; "" once it has started.
		private Core::String AutoWhyNot();

		private IED::PluginContext* m_Context;
		private Core::String m_Home;
		private InstallInfo m_Info;
		private Threading::Mutex m_Lock;
		private UpdateJob* m_Job;                  // the last one; null before any
		private Core::Array<Core::String> m_Log;   // its last c_UpdateLogLines lines
		private int64 m_Jobs;
		private Core::String m_AutoTried;          // the newer build autoUpdate tried last ("<machine> <buildMs>"): never twice
		private Core::String m_AutoWhy;            // why autoUpdate did not update at its last look
		private Core::String m_CardSent;
	}

	// The master's: ied.machines/update and /updateState served to the other machines, the page's methods, the card's
	// part and machines.autoUpdate's thread.
	void ServeUpdates(IED::PluginContext& context);

	const int64 c_UpdateLogLines = 200;
	const int64 c_UpdateCommandMs = 1800000;   // a pull, or a release's installer: 30 min
	const int64 c_AutoUpdateFirstMs = 10000;   // the first look, soon after IED starts
	const int64 c_AutoUpdateEveryMs = 60000;
	const int64 c_UpdateCallMs = 30000;
}
