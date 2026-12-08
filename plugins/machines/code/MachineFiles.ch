// A project's files on their way to another machine (docs/37 "Projects on other machines"): the files to send - git's
// tracked and untracked-but-not-ignored files in a repository, else every file outside the default excludes - each with
// its SHA-256 (kept in a cache by size and time, so a second send reads only what changed); the manifest that lists them;
// and packs, the blobs that carry the files the other machine lacks: a header line of segments, then their bytes. A file
// larger than a pack goes in segments across packs, in order.

include "api/Plugin.ch"

namespace Machines
{
	class SentFile
	{
		public Core::String m_Path;   // relative to the project, '/' separators
		public int64 m_Size;
		public Core::String m_Hash;   // SHA-256, hex
		public bool m_Exec;           // git's mode 100755
		public int64 m_ModifiedNs;
	}

	// One piece of a file in a pack: `m_Length` bytes of the file `m_Hash` (`m_Size` in all) from `m_Offset`.
	class PackSegment
	{
		public Core::String m_Hash;
		public int64 m_Offset;
		public int64 m_Length;
		public int64 m_Size;
	}

	// The files of `root` to send, in path order; false with `problem`.
	bool ListProjectFiles(Core::StringView root, Core::Array<SentFile*>& files, Core::String& problem);
	// Each file's size, time and SHA-256: from `cacheFile` ({version, files: {path: [size, modifiedNs, hash]}}) when its
	// size and time are those, else read; the cache written again. A file gone since it was listed is dropped.
	bool HashFiles(Core::StringView root, Core::Array<SentFile*>& files, Core::StringView cacheFile, Core::String& problem);
	// {files: [{path, size, hash, exec?}]}
	Core::String ManifestJson(const Core::Array<SentFile*>& files);
	// The files a manifest lists; false with `problem` for one that does not read or names a path that climbs out.
	bool ReadManifest(Core::StringView json, Core::Array<SentFile*>& files, Core::String& problem);
	// A path in a project as a manifest may name it: relative, '/' separators, no '.', '..' or empty parts, no drive.
	bool IsCopyPath(Core::StringView path);

	// Packs of at most c_PackBytes in `folder` holding the files of `files` whose hashes `wanted` holds (each hash once),
	// read from `root`: their paths in order, with the bytes they carry.
	bool WritePacks(Core::StringView root, const Core::Array<SentFile*>& files, const Core::HashMap<Core::String, bool>& wanted, Core::StringView folder, Core::Array<Core::String>& packs, int64& bytes, Core::String& problem);
	// A pack's segments appended to `objects`/<hash>.part; a part that is whole is checked against its hash and becomes
	// `objects`/<hash>. Packs are read in the order they were written.
	bool ReadPack(Core::StringView packPath, Core::StringView objects, Core::String& problem);

	// A file's SHA-256, read in pieces; empty when it cannot be read.
	Core::String FileHash(Core::StringView path);
	// "12.3 MB", "456 KB", "78 bytes".
	Core::String SizeText(int64 bytes);

	const int64 c_PackBytes = 8388608;
	const char* c_PackMagic = "IEDPACK1";
}
