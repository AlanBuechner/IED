// The owner's machines (docs/37): every IED that follows the same config server and joined (machines.enabled) is a
// machine, named by its reader token. A plugin calls a method on another machine and waits for its answer, serves
// methods the others call (in the master), adds its part to this machine's card, and moves files between machines
// through the config server's blobs. Each needs the permission `machines`; a workspace server's go through its master.
//     include "api/Machines.ch"
//     Core::String result;
//     Core::String problem;
//     if (!IED::Machines::Call(Core::StringView("laptop"), Core::StringView("ied.machines/start"), params.View(), 60000, result, problem)) ...
//     IED::Machines::Serve(Core::StringView("ied.machines/start"), [](Core::StringView from, const Serialization::DomNode& params) -> IED::Result { ... }, problem);

include "Bindings.ch"

namespace IED::Machines
{
	// Answers a method another machine calls, on a thread of its own per call: the caller's name and the call's params.
	alias Handler = func<Result(Core::StringView from, const Serialization::DomNode& params)>;

	// {enabled, state, name?, error?, version?, machines: [{name, online, lastSeenMs, card}]}: this machine's link (off,
	// connecting, online, unreachable, refused), its name, and the machines as the config server last listed them; "" with
	// `problem` when it cannot be asked.
	Core::String StateJson(Core::String& problem);
	// Calls `method` on `machine` with `paramsJson` (at most 1 MiB) and waits at most `timeoutMs` (at most 120 000) for its
	// answer: true with its result as JSON; false with `problem` - this machine not joined, the machine offline or not
	// known, no answer in time, or its refusal. Any thread; a long job answers at once and is followed by further calls.
	bool Call(Core::StringView machine, Core::StringView method, Core::StringView paramsJson, int64 timeoutMs, Core::String& resultJson, Core::String& problem);
	// Serves `method` - "<plugin id>/<name>" - to the other machines; the master's code only. Dropped when the plugin unloads.
	bool Serve(Core::StringView method, Handler handler, Core::String& problem);
	// The plugin's part of this machine's card, a JSON value under `plugins.<plugin id>` ("null" takes it out); the master's
	// code only.
	bool SetCard(Core::StringView partJson, Core::String& problem);

	// The file at `path` into the config server's blobs (at most 16 MiB, kept a day): true with its SHA-256.
	bool PutFile(Core::StringView path, Core::String& hash, Core::String& problem);
	// The blob `hash` written to `path`, checked against its hash.
	bool GetFile(Core::StringView hash, Core::StringView path, Core::String& problem);
	// `hashesJson` ([hash]): `missingJson` the array of those the config server does not hold.
	bool Missing(Core::StringView hashesJson, Core::String& missingJson, Core::String& problem);

	const int64 c_CallWaitMs = 60000;
	const int64 c_LongestCallWaitMs = 120000;
}
