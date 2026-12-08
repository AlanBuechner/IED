// A PDF stream's filters (ISO 32000-1 section 7.4): FlateDecode, LZWDecode, ASCII85Decode, ASCIIHexDecode and RunLengthDecode
// - the ones content streams are written with. Older files (PDF 1.2, as many papers of the 1990s are) wrap their text in
// LZW and ASCII85; image filters (DCT, JPX, CCITT, JBIG2) carry no text and are not read.

include "bedrock.ch"

namespace WebFetch
{
	// `data` decoded by the filter `name` (its full name or its abbreviation) into `out`; false for a filter not read or data it
	// cannot decode. `earlyChange` is LZWDecode's EarlyChange parameter (1 unless DecodeParms says 0).
	bool PdfDecodeFilter(Core::StringView name, const Core::Array<uint8>& data, int32 earlyChange, Core::Array<uint8>& out);

	bool PdfFlateDecode(const Core::Array<uint8>& data, Core::Array<uint8>& out);
	bool PdfLzwDecode(const Core::Array<uint8>& data, int32 earlyChange, Core::Array<uint8>& out);
	bool PdfAscii85Decode(const Core::Array<uint8>& data, Core::Array<uint8>& out);
	bool PdfAsciiHexDecode(const Core::Array<uint8>& data, Core::Array<uint8>& out);
	bool PdfRunLengthDecode(const Core::Array<uint8>& data, Core::Array<uint8>& out);
}
