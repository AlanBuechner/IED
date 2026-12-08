// The client side of the control channel (docs/10 "Local control channel"): one JSON-RPC 2.0 request per line to the
// user's ied-server.

include "bedrock.ch"

namespace Launch
{
	const int32 c_ConnectMs = 2000;
	const int32 c_AnswerMs = 30000;

	// A response: the whole response line when it has a result (ResultField and the like read its `result`), or why
	// there is none.
	class Reply
	{
		public bool m_Ok;
		public Core::String m_Result;
		public Core::String m_Error;
	}

	// The pipe `control` names, or this user's server's when it is empty.
	Core::String ControlName(Core::StringView control);
	// A JSON-RPC 2.0 request line.
	Core::String RequestLine(Core::StringView method, Core::StringView paramsJson);
	// A response line read into a Reply.
	Reply ParseReply(Core::StringView line);
	// One string member of a reply's result; empty when it has none.
	Core::String ResultField(const Reply& reply, const char* name);
	// One number member of a reply's result; 0 when it has none.
	int64 ResultInt(const Reply& reply, const char* name);
	// One boolean member of a reply's result; false when it has none.
	bool ResultFlag(const Reply& reply, const char* name);

	// One request on an open connection.
	Reply Ask(Net::LocalStream& stream, Core::StringView method, Core::StringView paramsJson);
	// The same, waiting at most `timeoutMs` for the answer.
	Reply AskWithin(Net::LocalStream& stream, Core::StringView method, Core::StringView paramsJson, int32 timeoutMs);
}
