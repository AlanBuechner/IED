// BUG-519: a type a header declares in a namespace, which another file's static function of the same name must not hide.
namespace Shared
{
	struct Value
	{
	public:
		public int32 m_X;
		[operator("==")] public bool Equals(const Value& other) const;
	}
}
