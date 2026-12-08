// Commands other machines run on this one (docs/37 "Projects on other machines"), in the master: each a job, in a copy a
// send made (MachineCopies.ch) or in a project this machine exposes (machines.projects), run by the system's shell with
// its output kept (the last c_JobOutputBytes) - so a long build is a series of short calls, its output read as it comes:
//     ied.machines/start  {key | project, command, cwd?, env?, timeoutS?}  -> {job, folder}
//     ied.machines/wait   {job, after, waitMs}  -> {state, exitCode?, output, next, dropped?, ms}  state running, exited,
//                                                  stopped or timedout; output from byte `after` of everything it printed
//     ied.machines/stop   {job}
// Only the machine that started a job reads or stops it. An ended job is forgotten after c_JobKeptMs.

include "MachineCopies.ch"

namespace Machines
{
	// The folder an exposed project named `name` is at, from machines.projects' JSON; empty when none is named so, with
	// the names there are in `names`.
	Core::String ExposedProject(Core::StringView settingJson, Core::StringView name, Core::String& names);
	// `text` cut to at most `most` bytes from `from`, never inside a UTF-8 character; `next` where it ends.
	Core::String OutputSlice(Core::StringView text, int64 from, int64 most, int64& next);

	// The master's: the methods above, served to the other machines.
	void ServeJobs(IED::PluginContext& context);

	const int64 c_JobOutputBytes = 4194304;
	const int64 c_JobSliceBytes = 262144;
	const int64 c_JobKeptMs = 1800000;
	const int64 c_JobDefaultSeconds = 1200;
	const int64 c_JobMostSeconds = 3600;
}
