// The HTTP side (docs/10, docs/11): GET /ws becomes a protocol session; /healthz; uploads and blobs; the web client's
// files, plugin files, /ui-kit/, /codicons/ and /vendor/; /api/auth/*. Every request's Host must be a loopback name or the bind
// address (DNS rebinding), unless the server listens on every interface; /ws, uploads and auth POSTs also check Origin.
// Everything but /healthz, /api/auth/*, the login page's files and the master's /config/ (the config API, docs/35,
// with tokens of its own: configserver/ConfigApi.ch) needs a session (AuthGate). Text bodies go gzipped to a client that
// accepts it (Http::CompressResponse).

include "Session.ch"
include "AuthGate.ch"
include "configserver/ConfigApi.ch"

namespace Ied
{
	class Front
	{
		[operator("create")] public void Init() {}
		[operator("create")] public void Init(Server* server) { this.m_Server = server; m_Gate = AuthGate(server); m_Config = ConfigApi(server); }

		// On a connection's thread.
		public void Handle(const Http::Request& request, Http::Response& response);

	private:
		private void Respond(const Http::Request& request, Http::Response& response);
		private void RespondToMaster(const Http::Request& request, Http::Response& response);
		private bool FromMaster(const Http::Request& request) const;
		// A protocol session on the upgraded socket, for `device` (named `deviceName` from its browser, docs/11 "Presence":
		// "Edge on Windows"; empty on a workspace server, which lists no clients). `local`: the client is on the server's
		// machine (welcome.local, fs.reveal).
		private void Attach(const Http::Request& request, Http::Response& response, Core::StringView device, Core::StringView deviceName, bool local);
		private bool HostAllowed(const Http::Request& request) const;
		private bool OriginAllowed(const Http::Request& request) const;
		private void Route(Core::StringView path, const Http::Request& request, Http::Response& response, Device* device);
		private void Unauthenticated(Core::StringView path, const Http::Request& request, Http::Response& response);
		private void WebSocket(const Http::Request& request, Http::Response& response, Device* device);
		private void Health(Http::Response& response);
		private void Upload(const Http::Request& request, Http::Response& response);
		private void Blob(Core::StringView id, const Http::Request& request, Http::Response& response);
		private void StaticFile(Core::StringView path, Http::Response& response);
		private void FolderFile(const FS::Path& root, Core::StringView path, Http::Response& response);
		private void PluginFile(Core::StringView wsId, Core::StringView path, Http::Response& response);
		// "/w/<wsId>/files/<path>[?download=1]": a workspace's file for its viewer, a byte range of it, or to save
		// (docs/10, WorkspaceFiles.ch).
		private void WorkspaceFile(Core::StringView wsId, Core::StringView path, const Http::Request& request, Http::Response& response);
		// "/w/<wsId>/drafts/<id>", "/drafts/<id>" on the master: a file a draft keeps (docs/10 "Drafts").
		private void DraftFile(Core::StringView wsId, Core::StringView id, const Http::Request& request, Http::Response& response);
		private void Codicon(Core::StringView file, Http::Response& response);
		private void VendorFile(Core::StringView path, Http::Response& response);
		private void SendFile(const FS::Path& file, Http::Response& response);

		private Server* m_Server;
		private AuthGate m_Gate;
		private ConfigApi m_Config;
	}

	// A path's percent escapes decoded; false for a malformed one.
	bool PercentDecode(Core::StringView text, Core::String& decoded);
	// The Content-Type of a file by its extension, in any case.
	const char* ContentTypeOf(Core::StringView extension);
	// "<name>.svg" with a name of lowercase letters, digits and '-': a codicon file name.
	bool IsCodiconFile(Core::StringView file);
	// The icon file an alias names (codicons' mapping.json: "run" draws "play"), from `icons`; empty when there is none.
	Core::String CodiconAliasFile(const FS::Path& icons, Core::StringView name);
	// Whether the array `names` holds `name`.
	bool NamesInclude(const Serialization::DomNode& names, Core::StringView name);

	// A page's Content-Security-Policy (docs/11): the web client's, the config server's page's.
	const char* c_ContentPolicy = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
		"font-src 'self' data:; connect-src 'self'; frame-src 'self' blob:; worker-src 'self' blob:; object-src 'none'; base-uri 'none'; "
		"frame-ancestors 'self'";
}
