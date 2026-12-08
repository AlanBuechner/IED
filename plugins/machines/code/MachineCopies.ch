// The copies other machines send this one (docs/37 "Projects on other machines"), in the master: each in
// <plugin state>/copies/<from>/<key>/, with a record beside it (<key>.json: {version, files: {path: [size, modifiedNs,
// hash]}}) of what the last send wrote there - so the next send moves only what changed, and a file a send no longer
// lists is removed only when a send wrote it (a build's output stays). The methods other machines call:
//     ied.machines/plan     {key, name, manifest}   -> {missing: [hash] | missingBlob, files, folder}   the manifest a
//                                                  blob ({files: [...]}); a list past c_MissingInlineBytes a blob too
//     ied.machines/apply    {key, manifest, packs}  -> {id}                         writing it runs on its own thread
//     ied.machines/applied  {id, waitMs}            -> {done, written, kept, removed, folder} or {done: false}

include "MachineFiles.ch"
include "api/Machines.ch"

namespace Machines
{
	class CopyCounts
	{
		public int64 m_Written;
		public int64 m_Kept;
		public int64 m_Removed;
	}

	// A copy's key as a send names it: 1 to 120 letters, digits and . _ -, not starting with '.'.
	bool IsCopyKey(Core::StringView key);
	// The folder of the copy `from` sent under `key`.
	Core::String CopyFolder(Core::StringView state, Core::StringView from, Core::StringView key);
	// The hashes of `files` the copy at `folder` lacks: neither written there by a send and unchanged since, in path order.
	Core::Array<Core::String> MissingHashes(Core::StringView folder, const Core::Array<SentFile*>& files);
	// The copy made `files`: each file not there already written from `objects`/<hash>, or from where the copy holds those
	// bytes now; what the last send wrote and this one no longer lists removed; the record written. False with `problem`.
	bool ApplyCopy(Core::StringView folder, const Core::Array<SentFile*>& files, Core::StringView objects, CopyCounts& counts, Core::String& problem);

	// [hash] as JSON.
	Core::String MissingJson(const Core::Array<Core::String>& hashes);

	// The master's: the methods above, served to the other machines.
	void ServeCopies(IED::PluginContext& context);

	// A plan's missing list larger than this goes as a blob: a relayed answer is at most 1 MiB.
	const int64 c_MissingInlineBytes = 262144;
}
