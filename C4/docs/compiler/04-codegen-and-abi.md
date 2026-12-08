# 04 - Code generation and ABI

The backend (`C4Lib/src/Backend/CodeGen/`) turns the HIR trees lowering produced (a `LoweredProgram`,
[03-hir.md](03-hir.md#what-a-program-lowers-programlowering)) plus the model's layout facts into the program's
`llvm::Module`s (vendored LLVM 22.1, opaque pointers). It is a "dumb emitter" by design: it never resolves a
name, an overload or a type, and it never decides what is lowered. If codegen needs a semantic fact the HIR node does
not carry, the fix is to put the fact on the node (or in the `LoweredProgram`), not to compute it here.

## Components

Every component is a 1:1 `.h/.cpp` pair; `CodeGen.h` is the umbrella.

| Component | Lifetime | Responsibility |
|---|---|---|
| `ProgramEmitter` | one compile | Emits a `LoweredProgram` in the assembly order below. Entry: `Emit(model, program, settings, pool, error)`, after `ProgramLowering::Run`; `Backend/ProgramBackend` runs both for C4.exe and scripts. It checks that the code it emitted names no function with a body that lowering did not lower. |
| `PartitionSet` | one compile | The program's modules (D-81): partition 0 and a split program's others, where each function and global goes (`ProgramPlacement`), every tree emitted into its partition with the partitions at once, each partition's own census counters, the static locals partition 0 declares for its GC roots. |
| `StartupEmitter` | one compile | The code around main in partition 0: `__c4_global_init`'s and `__c4_thread_start`'s rounds (a constant start as the global's data, `StartAsData`), a script's `__c4_script_init` and first-use starts, the `@main` wrapper, the GC statistics printer. |
| `ReflectionEmitter` | one compile | The thunks made locals only the image names, each reflected function's invoke entry and each type's, the reflection image (in partition 0, or a split program's module of its own, D-82) and `__c4_reflect_init`. |
| `ImportEmitter` | one compile | Each partition's `available_externally` copies of the small functions it calls from the others (`ImportPlanner`). |
| `ModuleContext` | one module | The module; the single C4 -> LLVM type map (`Lower`); struct creation/filling (`StructFor`, `FillStruct`); function signatures (`GetOrCreateFunction`, `SignatureOf`); global storage (`GlobalAddress`); runtime entry points (`RuntimeFunction`). Owns the `Abi` brick and the object-model emitters below. |
| `Abi` | one compile | THE calling-convention brick: which types are by-value aggregates, register vs hidden pointer, sret, the LLVM param/return types at a boundary. What differs between conventions it asks the module's `TargetAbi`. |
| `TargetAbi` (`C4Lib/src/Target/`) | the process | What the target decides (R11, see [Targets](#targets-targetabi)): one immutable implementation per system, picked once per build (`CpuTarget::Abi`, `ModuleContext::Target`). |
| `IRContext` | one function | The `IRBuilder`, slot allocas, `this`, entry-block temporaries, the block being emitted (`BlockServices`: where a call unwinds, its funclet), and the ONE call brick (`Call`: funclet bundle + invoke). Truthiness rule. |
| `FunctionEmitter` | one function | Entry block, slot allocas, parameter binding, emits the body's MIR, zeroes the slots no declaration starts, emits nested functions as siblings. |
| `MirEmitter` | one function | The function's MIR ([06-mir.md](06-mir.md)): every reachable block, its statements through the `ExprEmitter`, its terminator (branch, switch, return, the staged return, a once region's guard); a region where its expression names it. |
| `EhLowering` | one function | The target's exception scheme (`TargetAbi::Exceptions`): `FuncletLowering` (cleanuppad, catchswitch, catchpad) or `LandingPadLowering` (landingpad, the runtime's personality); unwind steps' blocks made on first need, handlers' entries, throw, rethrow. |
| `ExprEmitter` (+ `ExprOperatorEmitter.cpp`: operators and conversions) | one function | Rvalue nodes -> SSA values; lvalue -> address resolution (incl. base sub-objects); loads/stores incl. SIMD lanes; conversions (object pointers move to the target sub-object); checked casts; the one store helper (`GcStore`). Creates blocks only for ternary and short-circuit joins. |
| `CallEmitter` | one call | Hidden parameters in MSVC order, each argument per `Abi`, the callee (direct, virtual through the receiver's vptr, indirect through a funcptr), the result unpacked to its C4 type. Constructor calls share it. |
| `AsmEmitter` | one `Asm` statement | a call of `llvm::InlineAsm` (Intel or AT&T dialect, side effects unless `pure`, stack alignment unless `nostack`, `memory(none)` / `memory(read)` for `nomem` / `readonly`); outputs extracted and stored into their slots; `noreturn` ends in `unreachable`. File-scope `asm` is module assembly (`ProgramEmitter::EmitFileAssembly`), each block wrapped in `.intel_syntax noprefix` / `.att_syntax prefix` unless it is AT&T. |
| `ObjectEmitter` | one expression | `new T(...)`, `new T[n]`, `T(...)` temporaries, `__init_list<T>` arrays, `delete p`: storage, vptrs, then the constructor or the field fill. |
| `VtableEmitter` | one compile | Vtables of complete objects (one per vptr location), this-adjusting thunks, `c4_purecall` for unimplemented slots, and the vptr sites of any type (`StoreVptrs`, `ZeroImage` for statics). |
| `RttiEmitter` | one compile | MSVC RTTI: TypeDescriptors (by decorated name), ClassHierarchyDescriptors with their base class arrays, CompleteObjectLocators. |
| `EhTables` | one compile | ThrowInfo / CatchableTypeArray per thrown type; the catchpad operands of a clause. |
| `MsvcNames` | - | MSVC decorated type names (`.H`, `.?AVFoo@Ns@@`, `.PEAX`), the identity RTTI and EH compare. |
| `PeTables` | - | Image-relative offsets and shared / private read-only tables for RTTI and EH. |
| `AliasClass` | one compile | The strict-aliasing class (D-64) of a type and of an access: bytes, bool, 16-, 32-, 64-bit integers, float, double, pointer; an object, array, vector or union is its parts' class when they share one, else bytes; an access through a union member of another class is bytes. |
| `AliasTags` | one compile | The `!tbaa` nodes of the module (root `C4 TBAA`, `bytes` the parent of every other class) and an access tag per class; off with `-fno-strict-aliasing`. |
| `DebugInfo` | one compile (`-g` only) | The CodeView description of the module through `DIBuilder`: the compile unit and files, a subprogram per written function, parameters and locals at their slots, the C4 types, globals, and the line of each statement (see below). |

## Assembly order (`ProgramEmitter::Emit`)

`Emit` is one call per step: `PartitionSet::Prepare` (1), `DeclareWrittenFunctions` (2), `PartitionSet::Emit` of
every lowered tree (4), the shared vtables of a `--script-host` build, the `TestHarnessEmitter` (6) or
`StartupEmitter::EmitEntryPoint` (7), `StartupEmitter::EmitStarts` (5), `MaterializeGlobals` (3), the
`ReflectionEmitter` (thunks finished, the image), the check that everything named was lowered, the imports of a split
program, `InferNoUnwind` (see [Exceptions](#exceptions)), `FinishModules` (8, 9) and the verifier (10).

1. **Types.** Lower every object/union to a named struct, created opaque (so recursive and incomplete types
   are legal) and filled from the model's field offsets.
2. **Function declarations.** `GetOrCreateFunction` for every record written as it is, so forward calls,
   mutual recursion and runtime / interop names (declared once, by their record) work. Template-made and
   compiler-written functions are declared on first reference. Declaration and body share one signature
   builder, so their types are identical.
3. **Globals.** Storage for a global is made when code first names it; after global initialization
   (step 5) every top-level variable gets its storage, whether or not code names it (reflection registers
   each). `[link("sym")]` variables
   become external declarations of `sym` with no storage (two declarations of one symbol share it, as do
   two function declarations of one foreign function). A function-pointer global starts at the `@F` lowering
   resolved its initializer to (`LoweredProgram::functionPointerStarts`); codegen resolves no name.
4. **Bodies.** Every tree lowering kept, in its order, each in its partition: the written bodies, the
   template-made and compiler-written functions they need (D-16: a class-template member nothing needs was never
   lowered), the thunks. Lowering already lowered everything the code names - calls, function addresses,
   constructors, finalizers, vtable entries, EH copy and destroy functions
   ([03-hir.md](03-hir.md#what-a-program-lowers-programlowering)); a function codegen names that lowering did not lower
   is an internal error (`PartitionSet::NamedButNotLowered`, after every step but the imports).
5. **Global initialization**: `__c4_global_init` (`StartupEmitter`, the rounds lowered by
   `Backend/Lowering/GlobalStarts` from `Backend/HIR/GlobalInit`), registered in `@llvm.global_ctors` (priority
   65535, after C++ static constructors), calls the rounds `__c4_global_init_round<n>` in order. Every global and
   static member that does not fold to a constant starts in a round, in declaration order (units in build order,
   each by source position), each in its own defining unit and declaring scope, through the same `DeclLowerer` code
   as a local (`StartGlobal`); one that needs destruction is followed by an `AtExit`. A template instance first made
   by a round's code has its static data members started by the next round. Not emitted when nothing starts at run
   time. Then `MaterializeGlobals` gives every global its storage, and the reflection image is emitted with its
   registering constructor (`ReflectionEmitter`, priority 65534: before every other static constructor; a split
   program's image in a module of its own, D-82).
6. **Test harness** (`-test`, see below).
7. **Entry point.** Emit `@main` forwarding to the user's entry (`main_0` etc.), mirroring its
   `argc/argv` parameters and returning its value; a `void` entry returns 0. A `-test` build needs none.
8. **GC roots** (`GcRoots.cpp`). `__c4_gc_roots`: `{address, size, pointers}` of every global, static member and
   static local whose type may hold a managed pointer (`TypeHandle::MayHoldPointers`), ended by `{null, 0, null}`;
   `pointers` is the storage type's pointer map (R16, `PointerMap::Of`, a `c4.pointer_map` constant), null when the
   type has none or the storage is not on a word boundary, so the runtime reads it whole. `__c4_gc_thread_roots`
   writes the same three fields for each thread_local. It is emitted last, so the static locals the bodies created
   are listed.
9. **Vector alignment and the target.** `AlignVectorAccesses` gives each load and store of a vector whose size is
   not a power of two the alignment C4 guarantees; `ApplyTarget` (`TargetAttributes.cpp`) gives every function the
   module defines the build's `target-cpu` and `target-features` (D-62, from `ProgramModel::Target`), as clang
   does, so the optimizer, the inliner and the object writer all use the build's processor. A function annotated
   `[target(...)]` then gets the build's features with its own on (`ApplyFunctionTargets`, `CpuTarget::With`).
   **Debug information** (`-g`): `DebugInfo::Finish` completes the metadata (the subprograms, variables and
   globals were described as their functions and globals were emitted).
10. **Verify.** `verifyModule`; on a failure `verifyFunction` per function, so the diagnostic names the culprit
    (`Compiler/IrVerification`). A build that optimizes its partitions alone (`--incremental`) leaves the
    module unverified here (`ProgramBackend::VerifyLater`) and verifies each partition as it is assembled, on its
    thread; a partition an earlier build assembled has the same bitcode and needs no second look.

## Type mapping (`ModuleContext::Lower`)

| C4 type | LLVM type |
|---|---|
| `bool` | `i1` |
| `int8..int64`, `uint8..uint64`, `char`, `char16`, `char32`, `snorm*`, `unorm*` | `iN` of the storage width (signedness lives in the model and selects `sdiv`/`udiv`, `ashr`/`lshr`, extensions) |
| `float` / `double` | `float` / `double` |
| `T*`, `T&`, `funcptr<...>` | opaque `ptr` |
| `func<R(A)>` | `{ ptr code, ptr environment }` |
| `T[N]` | `[N x T]` |
| class / struct / interface | named struct with each piece at its model offset: own vptr, base sub-objects (nested structs), fields; statics excluded, each anonymous-union region one slot |
| union | `[N x i8]` |
| enum | its underlying integer |
| pure packed vector / packed sub-vector | `<N x T>` |
| `__init_list<T>` | `{ ptr data, i64 size }` (the `std::initializer_list` layout) |

Opaque-pointer consequences: every load/store/GEP names its element type from the HIR node's concrete type,
and pointer "casts" emit nothing - except conversions between pointers to related objects, which move the
address by the base's offset (`ClassHierarchy::PointerDelta`) and keep `null` as `null`. A global or
`static` whose type has vptrs is created with a packed constant image of its zeroed bytes plus the vtable
pointers, so its LLVM value type differs from `Lower(T)`; every access goes through byte GEPs anyway.

Normalized integers (`snormN`/`unormN`, D-38): `CodeGen/NormalizedConversion` encodes a float (clamp,
scale, `llvm.rint`, with NaN to 0), decodes to a float (encoding / scale, a snorm clamped at -1), converts
between normalized types by value, and clamps an integer into the encoding range. `ModuleContext::
NumberConstant` encodes normalized constants the same way. Arithmetic never reaches codegen on the encoding:
the usual arithmetic conversions make it float arithmetic in HIR.

## Targets (`TargetAbi`)

Everything that differs between the targets a build can have is one question to the build's `TargetAbi`
(`Target/TargetAbi.h`, R11), an interface with one implementation per system: `WindowsX64Target` (MSVC-shaped, the
built-in shape of the object model) and `LinuxX64Target` (D-86), in `Target/WindowsX64Target.cpp` and
`Target/LinuxX64Target.cpp`. `TargetAbi::For(system)` gives the one instance of each; a build picks it once from its
`CpuTarget` (`--target`, `CpuTarget::Abi`), a module from the system it is made for (`ModuleContext::Target`). An
emitter asks it instead of branching on the system, so another target (ARM64) is one more implementation.

| Question | Asked by | Windows x64 | Linux x64 |
|---|---|---|---|
| `Triple`, `DataLayout`, `ConfigureModule` | `ModuleContext`, foreign and runtime compiles | `x86_64-pc-windows-msvc`, `m:w` | `x86_64-unknown-linux-gnu`, `m:e`, PIC and PIE levels |
| `Convention` | `ExprEmitter::EmitVa` (the `va_arg` expansion) | `Win64` | `SystemV` |
| `AggregateRegisters` (`Target/AggregateRegisters`) | `Abi::RegisterType` | 1, 2, 4 or 8 bytes as one integer | eightbyte classes up to 16 bytes |
| `VectorPassesInMemory`, `MemberReturnsObjectsInMemory`, `SretBeforeThis`, `MemoryArgumentsOnStack` | `Abi` | no, yes, no, no | wider than a register, no, yes, yes (`byval`) |
| `Exceptions` | `MirEmitter` (which `EhLowering`) | `Funclets` (`FuncletLowering`) | `LandingPads` (`LandingPadLowering`) |
| `Personality` | `ModuleContext::Personality` | `__CxxFrameHandler3` | `__c4_personality_v0` |
| `AnchorTables` | a finished partition, a script module | nothing (image-relative) | `PeTables::AnchorAtFields` |
| `DebugInfoFormat`, `SeparateDebugFile`, `DebugFileLinkArguments` | `DebugInfo`, `ProgramOutput::Link` | CodeView, a `.pdb` (`/DEBUG /PDB /PDBALTPATH`) | DWARF 5 in the program |
| `ConstructorsInInitArray`, `Relocation` | `ObjectEmission` (the target machine) | no, default | `.init_array`, `PIC_` |
| `ExecutableExtension`, `SharedLibraryExtension` | the default `-o`, `Toolchain`, the script host library | `.exe`, `.dll` | none, `.so` |
| `Sysroot`, `SysrootRecord`, `ForeignSourceFlags`, `RuntimeSourceFlags`, `BuildsRuntimeSource`, `RuntimeObjectFolder` | `CompileForeignSource`, `RuntimeObjects` | the MSVC and SDK kit, `-mstackrealign` | the Linux sysroot, `-fPIC` |
| `ScriptHostLinkArguments`, `Link` | `ProgramOutput::Link` | `C4Script.lib` delay-loaded; lld-link against libcmt | `C4Script.so` with `$ORIGIN`; clang's g++ driver and ld.lld against glibc, the runtime lazily |

The RTTI and EH tables and their names (`RttiEmitter`, `EhTables`, `MsvcNames`, `PeTables`) are MSVC's on both
targets: the Linux runtime reads the same tables (only their references are anchored differently), so a clause catches
the same types everywhere. C4Testing `Target.Abi` and `Target.Aggregates` check each answer.

## Windows x64 ABI

On Windows (`WindowsX64Target`) the triple is `x86_64-pc-windows-msvc`, and the rules must match clang byte for byte
so C4 objects link with clang-compiled C/C++ in both directions. All of it lives in `Abi` (the register sizes in
`Win64AggregateRegisters`):

- Scalars (ints, floats, pointers, funcptrs) pass and return in their own register.
- A by-value aggregate (object, union or array) of exactly **1, 2, 4 or 8 bytes** passes and returns as one
  integer of that width.
- Any other aggregate size passes by **hidden pointer** (the caller materializes a temporary and passes
  its address) and returns via **sret** (a hidden out-pointer, LLVM return type `void`).
- References lower to pointers; a reference return is a pointer return, never sret.
- A pure packed vector and a `packed T[N]` pass and return as their `<N x T>` vector, as clang passes `__m128`,
  `__m256` and `__m512`: LLVM's Win64 convention passes a vector argument by hidden reference and returns it in
  XMM0 / YMM0 / ZMM0 when the target has the register, split into XMM registers when it does not. That is why one
  program has one target (D-62): the host, its foreign objects and its scripts must agree on it.
- Hidden parameters (`Abi::SignatureOf`, the one source for declarations, prologues, call sites and
  thunks):
  - **Member function** (a method of a C4 type): `[this] [sret?] [params...]`, and **every** object or
    union return goes through sret, whatever its size (the MSVC member convention). This is what lets C++
    call methods of C4 objects through an interface, and C4 call C++ virtuals.
  - **Extension method** (incl. CBind's bindings of C++ methods, which call `extern "C"` wrappers):
    `[sret?] [this] [params...]` with the free-function return rules - the receiver is an ordinary
    leading argument of a C function.
  - **Free / static function, funcptr call:** `[sret?] [params...]`.
- `FunctionEmitter` reinterprets register-passed aggregates back into the object slot. A hidden-pointer
  parameter's slot IS the caller's temporary (`FunctionEmitter::HeldParameters`), marked `noalias` and
  `dead_on_return`: as in MSVC the callee owns that memory and destroys the object, and every caller passes
  a temporary of its own for the call (a materialized copy, or the value built in it), never storage it reads
  again. A `volatile` parameter is still copied into a slot of its own. The sret pointer is `IRContext::Sret()`.
- An aggregate rvalue that is a call returning in memory or a `T(...)` construction is built where it goes
  (copy elision, `ExprEmitter::BuildsInPlace` / `EmitInPlace`): `return` builds it at the function's own
  `Sret()`, a declaration `T v = ...` in `v`'s slot (unless `v` is `volatile`), a hidden-pointer argument or an
  rvalue bound to a reference parameter in the temporary passed (`CallEmitter::BuiltInPlace`; not for a linked
  C++ callee, whose initializer lists are rebuilt). Any other call gets a temporary whose `llvm.lifetime` spans
  the call and the read of the result, so calls that never run together share one stack slot (BUG-363). A
  result read through its address later (`materialize`) keeps a temporary of its own for the whole function.
- `-mstackrealign` is always passed to clang.

The model is the size authority (`Type::GetSize`); `Abi` only classifies. Interop tests under
`assets/IsolatedTest/Interop/` (by-value aggregates of each size class, struct-by-pointer, C++ references,
init lists, COM) are the oracle for this section.

## System V ABI (Linux, D-86)

Under `--target linux-x64` the triple is `x86_64-unknown-linux-gnu` (`LinuxX64Target`, the TargetAbi of the build's
`CpuTarget`), and `Abi` follows the System V x86-64 convention as clang does, so C4 objects link with clang's C:

- An aggregate of up to 16 bytes is classified an eightbyte at a time from its LLVM storage type
  (`SystemVAggregateRegisters`): an eightbyte
  holding only floats is SSE (`float`, `<2 x float>` or `double`), any other INTEGER (an integer of the bytes it
  holds); `RegisterType` is that one type or a struct of the two, which LLVM passes in one or two registers.
  An unaligned field, an x87 or 128-bit float, or more than 16 bytes puts it in memory: a hidden pointer, marked
  `byval` (a copy on the stack) for a `[link]`ed C function, and an sret return. C4's own functions take the
  hidden pointer as it is, so a C function reached through a function pointer takes such an aggregate only up to
  16 bytes.
- A packed vector passes in a vector register when one holds it (16 bytes, 32 with AVX, 64 with AVX-512F), else
  in memory as clang passes `__m256` without AVX, and it always returns as its vector, which LLVM splits into XMM
  registers.
- Itanium's hidden parameters: the sret pointer comes before `this`, and a member function returns a small
  object in registers (MSVC's member rule for every object is Windows only).
- Register-passed aggregates cross through a temporary sized for the larger of the object and its registers
  (`Abi::CoercionSlot`), so neither side reads past the other.
- `va_list` is a pointer to the System V list (`{ gp_offset, fp_offset, overflow_arg_area, reg_save_area }`), which
  `va_start` and `va_copy` place in the frame, so it passes to C's `vprintf` as it is; `va_arg` is expanded as
  clang expands it (`ExprEmitter::SystemVVaArg`), never LLVM's `va_arg` instruction, which x86-64 lowers wrongly
  at `-O0`. A scalar or an aggregate comes from the registers its eightbytes came in while they are left, else from the stack, as a larger aggregate does.
- Objects are position independent (`Reloc::PIC_`, the module's PIE level), constructors go in `.init_array`,
  debug information is DWARF 5, and `-mstackrealign` is Windows only.

## Objects, vtables and construction

The object model follows the MSVC x64 ABI ([../language/05-objects.md](../language/05-objects.md)). The
model owns the facts, in two bricks shared by HIR and codegen so they cannot disagree:

- `Model/Types/ClassHierarchy` - where each base sub-object sits (`LocateBase`, `PointerDelta`), the
  sub-object walk (`ForEachSubobject`, `Subobjects` in base-class-array order with ambiguity), field
  lookup across bases (`FindField`), and the base-list rules (`CheckBaseList`, `CheckInterfaceMembers`).
- `Model/Types/VirtualTables` - slots identified by name plus parameter types (`PrimarySlots`: the
  primary base's slots in order, then new virtuals), every vptr of a type (`VptrLocations`), the method a
  slot runs in a complete object (`FinalOverrider`, with its sub-object offset), and how a call dispatches
  (`DispatchFor`: which vptr, which slot).

Emission:

- A complete object of type `T` has one vtable per vptr location: an internal global
  `__c4_vtable_<type symbol>_<vptr offset>` (named for the type as every program names it, so a script uses its
  host's, [runtime/04](../runtime/04-scripting.md)) holding `{ CompleteObjectLocator*, entries... }`; the vptr
  points at entry 0, so the locator is `vtable[-1]` as in MSVC. A `--script-host` build emits the vtables of every
  class with virtual methods, made or not. Entry `i` is the final overrider of slot `i`. When the overrider's `this` is a different
  sub-object than the vptr's (an interface implemented by the class), the entry is a thunk
  `c4.thunk.<fn>.<delta>` that moves `this` and tail-calls the method. A slot with no implementation calls
  `c4_purecall` (prints "pure virtual method called", exits 1).
- HIR moves a virtual call's receiver to the sub-object whose vptr holds the slot; `CallEmitter` loads
  that vptr from the same `this` it passes (the receiver is evaluated once) and calls entry `index`.
- Every vptr of an object is written where the object comes into existence: stack slots at function
  entry, `new` and `T(...)` before the constructor runs, globals and `static` locals through their
  constant initializer. Nested members and array elements are included (`VtableEmitter::VptrSites`).
- A load of a whole polymorphic object through a pointer, `this` or a base view rewrites the copy's vptrs
  to its static type's tables (slicing); a store through those keeps the destination's vptrs.
- RTTI (`RttiEmitter`): `TypeDescriptor` `??_R0<name>@8` (linkonce_odr, writable, null `type_info`
  vftable: matching compares the address or the decorated name), `ClassHierarchyDescriptor` + base class
  array (every sub-object, MSVC order and attributes), `CompleteObjectLocator` (signature 1, image-relative).
  `C4Runtime/RttiRuntimeC.c` walks them for `is` / `as` / `dynamic_cast`
  (`c4_instance_of`, `c4_dynamic_cast`): complete object from the locator, then the base class array.

## Node emission

| HIR | Emission |
|---|---|
| `Constant` | `ConstantInt` / `ConstantFP`; `null` is `ConstantPointerNull`; string literals are private NUL-terminated globals deduped by content |
| `Load` / `Store` | element-typed load/store with its alias tag (see [Strict aliasing](#strict-aliasing-tbaa)); `Lane`: load vector + `extractelement` / `insertelement` + store; `Swizzle` run: gather/scatter lanes into a `<K x T>`; unpacked runs store field by field; `IndexOp`: getter / setter call |
| `IntrinsicOp` | int vs float chosen by OPERAND type; signedness from the model type |
| `Convert` | ext/trunc/fp conversions/`ptrtoint`/`inttoptr`, normalized encode/decode/clamp; between pointers to related objects `select(p == null, p, p + delta)`; between packed vectors the same instructions on vectors, chosen by the lane types (a bool lane converts unsigned), or a `bitcast` for `keepsBits` (reinterpret_cast between vectors or between numbers of one size) |
| `Simd` | `SimdEmitter.cpp` (D-62): min / max as `fcmp` + `select` for floats (the SSE rule) and `llvm.smin/umin/...` for integers; `llvm.fabs`, `llvm.abs`, `llvm.sqrt`, `llvm.floor`, `llvm.ceil`, `llvm.round`, `llvm.trunc`, `llvm.fmuladd`, `llvm.fma`; `select`; `llvm.vector.reduce.or/and` for any / all, a `bitcast` of the mask for bitmask; `shufflevector` for shuffle, concat and splat; float reductions as a halving tree of shuffles (padded with the identity), integer ones as `llvm.vector.reduce.*`; element-aligned loads and stores, `llvm.masked.load/store/gather` |
| `Call` | `CallEmitter`: direct, indirect through a funcptr, or virtual through the receiver's vptr; hidden params and aggregate args/returns per `Abi::Signature`; created by `IRContext::Call`, which makes it an `invoke` whenever an enclosing cleanup or try must see an exception |
| `DynamicCast` | `c4_dynamic_cast(p, TypeDescriptor)` or `c4_instance_of(...) != 0` |
| `Ternary`, `&&`, `||` | three blocks + PHI, insert point left at the join |
| `New` | `c4_alloc_typed(size, align, type)` (zeroed; `type` the type's census record, `CensusTypes`) or, for placement, the given storage zeroed with a store; every vptr; constructor (through `CallEmitter`) with `this` = the new pointer or positional field fill; `c4_gc_register_finalizer` with the type's full destruction when it has one (never for placement) |
| `Relocate` | `memmove` of the object's bytes, then the source zeroed with its own vptrs |
| `Delete` | `c4_free(p)` - the runtime runs the registered finalizer once, then frees; a plain call (an exception escaping a finalizer is fatal) |
| `Construct` | zero-init, every vptr, constructor or field fill (`ObjectEmitter::ConstructAt`): where the value goes when it is built in place, else in an entry-block temporary whose value it yields |
| `InitList` | entry-block element array + `{ptr, size}` aggregate |
| `For`/`While`/`If`/`Switch`, `Goto` / `Label`, `Defer`, `Return`, try/catch, `Once` | MIR blocks and terminators ([06-mir.md](06-mir.md)): the builder makes the blocks, the exits that run the cleanups they leave and the unwind steps; the emitter makes a branch, a switch or a return of each terminator |
| static locals | module globals (value persists across calls), initialized with their vptrs |

The end of a body (MIR's `FallOff`) returns from a void function and returns 0 from `main`; any other function
that returns a value cannot get there (D-55, checked on the MIR), so it is `unreachable`.

## Scope exit and unwinding

Everything that must happen when a scope is left - a `defer`, a value local's `delete` (HIR emits it as a
defer), a `finally` (HIR lowers it as a defer around the try statement) - is a **cleanup**. The MIR builder
elaborates every exit ([06-mir.md](06-mir.md#building-mirbuilder)); the emitter emits what it built:

- **Normal exits.** Running off a block, and every jump - `break`, `continue`, `fallthrough`, `goto` - run a
  copy of each cleanup they leave in place, and leave each catch handler they leave with its catch's end (a
  `catchret` into the next block, or `c4_eh_end_catch`). A cleanup's copy sees exactly the scopes outside it.
- **Return.** The value is computed first, staged in an entry-block slot (or the sret pointer) because SSA
  values do not survive a `catchret`, then the return branches to the function's one way out: a chain of
  blocks, one per cleanup or handler it crosses, each built once with only the scopes outside it, ending in the
  one block that loads the staged value and returns. A return with nothing to clean up returns at once.
- **Exceptional exits.** A block's unwind step is its innermost scope's: a cleanup's exception copy (a
  `cleanuppad` on Windows, run with only the scopes below it and an unwind floor of its own, then `cleanupret` to
  the step below), a try's dispatch, a once region's abandon, or a handler's end - an exception raised inside a
  handler unwinds to the same place the try's catchswitch does, which is how clang structures MSVC funclets
  (Linux ends the catch on the way, [Landing pads](#landing-pads-linux-d-86)). The target's `EhLowering` makes a
  step's blocks the first time a call needs them.
- **Calls.** `IRContext::Call` is the only place a call instruction is created. It adds the `funclet`
  bundle when the insert point is inside a catchpad or a cleanup pad, and emits an `invoke` whenever the
  callee may throw and an unwind target exists. Runtime calls that cannot reach user code (`c4_alloc`,
  finalizer registration, `c4_free`, the `va_*` intrinsics) are plain calls; every runtime function the
  compiler declares is `nounwind`. After the whole program is emitted, `InferNoUnwind` turns the invokes of
  callees that cannot unwind into calls (see [Exceptions](#exceptions)).
- **Slots.** A slot is zeroed (with its vptrs) where its declaration runs, or initialized there; a slot no
  declaration starts (a temporary the lifecycle reads, a drop flag) is zeroed once in the entry block
  (`IRContext::ZeroUndeclaredSlots`, from `MirBody::declared`), so no local ever holds stack garbage and none is
  zeroed twice. Code after a `return` or `throw` that no label makes live is not emitted (only blocks control
  reaches are).
- **Temporaries.** Every alloca - slots, sret buffers, materialized arguments, construct temporaries,
  init-list arrays, the return slot, throw buffers - is created at the top of the entry block. An alloca
  anywhere else is a dynamic stack allocation that grows on each loop iteration and breaks clang's frame
  proof under `-mstackrealign`.

## Exceptions

C4 exceptions use the same native Windows EH that clang emits for C++ on MSVC:

- `throw v` stores the value in an entry-block buffer and calls `_CxxThrowException(&v, ThrowInfo)`
  through the call brick (an invoke inside any cleanup or try).
- Every definition gets personality `__CxxFrameHandler3` up front (an exception-free function ignores it), and
  `ApplyTarget` gives every definition an unwind table (`setUWTableKind(Default)`; `addFnAttr(UWTable)` makes the
  attribute with kind None, no table), as clang does on Windows x64: a fault caught by a `__try` (a script host's
  guarded call), a C++ exception, a debugger or a profiler unwinds through frames that cannot throw themselves,
  and a frame without one breaks the walk (BUG-368).
- A try is a `catchswitch` whose unwind destination is whatever the try itself would unwind to; each clause
  is a `catchpad` `[TypeDescriptor, adjectives, slot]`: adjectives `8` for a reference clause, `1` for a
  const referent or pointee, and `catch (...)` is `[null, 64, null]`. The frame handler copies the value
  (or stores the address, by reference) into the slot. A handler is left with `catchret`.
- Bare `throw;` is the funclet rethrow `_CxxThrowException(null, null)` inside the active catchpad.
- `EhTables::ThrowInfo(T)`: the CatchableTypeArray lists `T` and every unambiguous base sub-object (offset
  in the PMD, the base's size), or for an object pointer every base pointer plus `void*` (simple types,
  adjusted by the PMD); a pointer to const sets the ThrowInfo const attribute. TypeDescriptors are
  `RttiEmitter`'s, named by `MsvcNames`, so C++ and C4 exceptions match across the interop boundary.
- The exception object's lifecycle is the type's own (`EhTables::ThrowInfo` gets an `ObjectLifecycle`):
  each CatchableType's copy function is the copy of that type or base (member convention: `this`, source),
  0 where the bytes suffice, and the ThrowInfo destructor is the type's full destruction.
- A `noexcept` function's body runs inside a catch-all (MIR's catch-all dispatch, `MirBuilder::BuildNoexceptBody`)
  whose handler calls `c4_noexcept_violation` (fatal message, exit 1). Its function is `nounwind`, and a call
  to it is a plain `call`, never an `invoke`.
- **Nounwind inference** (`UnwindInference.cpp`), over every partition once the program is emitted: a
  function can unwind when it calls through a pointer, calls a declaration no partition defines that is not
  `nounwind`, or calls a function of the program that can unwind (a fixed point over the call graph; a
  partition's local functions are its own). The rest are marked `nounwind` wherever they are defined or
  declared, each invoke of one becomes a call that continues in its own block, and the cleanup pads only
  those invokes reached are deleted. LLVM's function-attrs infers the same inside one module once it
  optimizes; this sees the whole of a split program and runs at `-O0` too. It rests on the runtime's
  declarations saying what they do: the prelude and Bedrock mark every `[link]` runtime function `noexcept`
  except the ones that run C4 code in the caller's thread (`reflect_function_invoke`,
  `reflect_method_invoke`, `c4_reflect_unload_source`, the `c4s_*` script host); finalizers, exit
  destructors and the collector's callbacks run behind catch-alls that make an escaping exception fatal
  ([runtime/01](../runtime/01-memory-and-gc.md)). In the IED server it turns 48,000 of 50,300 invokes into
  calls.
- `EHRuntime.cpp` installs a terminate handler: an uncaught exception is reported (`c4_fatal_report`: the
  message, the thread and the throw's stack, which the handler runs on before it unwinds) and exits 1. Both
  fatal paths report through `c4_report_uncaught_exception`, a function of its own a debugger can stop on.

TypeDescriptor names reproduce MSVC's name back-references (`MsvcNames`): a repeated identifier is its
index in the name's table, and a template-id is mangled with a table of its own that then counts as one
name (`Pair<Box<int32>, Box<int32>>` is `.?AU?$Pair@U?$Box@H@@U1@@@`), so a C++ clause for a template type
matches the C4 one. Windows only.

### Landing pads (Linux, D-86)

On Linux the same MIR unwind steps lower to landing pads (`LandingPadLowering`) on libgcc's unwinder, with the
runtime's personality `__c4_personality_v0` (`C4Runtime/ExceptionsPosix.c`); the tables are the same
`EhTables` ThrowInfo and catchable types, so a clause catches what it catches on Windows:

- An exception raised in a block lands at its unwind step's `landingpad`, whose clauses are the TypeDescriptors of
  every dispatch on the way out, innermost first, up to a `catch (...)` (a null clause), and `cleanup` when a
  cleanup, an abandon or a handler's end is on the way. It saves the exception and the selector, then takes each
  step in turn (`StepBlock`): a cleanup's exception copy runs (with only the scopes outside it, as its cleanuppad
  does on Windows), a handler ends its catch, a dispatch compares the selector with `llvm.eh.typeid.for` of each
  clause and branches to the first that matches. Below the last step it `resume`s.
- A handler begins with `c4_eh_begin_catch(exception, TypeDescriptor, adjectives, slot)`, which makes the copy
  the frame handler makes on Windows (by reference, a simple type's bits with a pointer adjusted, an object by
  its copy function), and every way out of it calls `c4_eh_end_catch`, which destroys the exception unless
  `throw;` (`c4_eh_rethrow`) sent it on.
- `throw v` stores the value in an exception `c4_eh_allocate` makes (the stack unwinds before a handler runs,
  so it cannot stay in the frame; the collector scans it as a root) and raises it with `c4_eh_throw(object,
  ThrowInfo)`. With no handler the report holds the stack of the throw, as on Windows.
- An ELF image has no `__ImageBase`: once a partition is assembled, the target's `AnchorTables`
  (`PeTables::AnchorAtFields`) makes each 32-bit table reference relative to its own field, and the runtime reads both
  forms through `c4_table_ref` (`RttiTablesC.h`).
- A C++ exception (libstdc++'s) is caught by C4 only with `catch (...)`, and a C4 exception by C++ likewise:
  the two personalities do not share types, unlike MSVC's on Windows.

## GC emission

The runtime contract is in [../runtime/01-memory-and-gc.md](../runtime/01-memory-and-gc.md). Codegen's side:

1. **Stores.** Every typed store goes through `ExprEmitter::GcStore`. The collector needs no barrier, so it
   is a plain store; a future generational or concurrent collector adds its barrier there.
2. **Allocation.** `new` -> `c4_alloc_precise(size, align, type)` for a type with a pointer map (below,
   `CensusTypes::HasPointerMap`; `new T[n]` of one: `c4_alloc_precise_array`, `ObjectEmitter::Shape`), `c4_alloc_typed` for one whose every word may hold a pointer, or
   `c4_alloc_typed_noscan` for a type that holds no pointers (`TypeHandle::MayHoldPointers`); `type` is the type's
   record (`CensusTypes`, one private
   `c4_gc_type { name, nativeBytes, pointers, words, array, firstElementWords }` per type in the module): its
   QualifiedName (`T[]` for `new T[n]`); for a type that holds native memory (`NativeMemory::Holds`), an internal
   `__c4_native_bytes.<name>` function that returns `native_bytes_of` the object (or of a counted array's elements);
   and its pointer map (R16, `PointerMap::Of` in `PointerMaps.cpp`), a private `c4.pointer_map` constant of `i64`
   words whose bit i says whether the object's word at byte 8i may hold a managed pointer, walked from the layout:
   bases at their offsets, fields at theirs, every member of a union or an anonymous union (a word counts when any
   reading of it may be a pointer), fixed arrays element by element, a pointer, reference or `func` whole, nothing
   for a vptr, a function pointer or a pointer-free type. A type whose every word may hold one, or whose layout is not
   known or no whole number of words, has none (`pointers` null, `words` 0): the collector scans it whole, which reads
   the same. An array's record maps one element (`array` 1, `firstElementWords` the words of a counted array's count)
   and the runtime repeats it. A closure's environment is allocated the same way (`FuncEmitter::HeapEnvironment`).
   Lowering lowers each such counter function once
   (`ProgramReach`, `NativeBytes::LowerCensusFunction`) for the types code allocates (`BodyNeeds`), and each partition
   that allocates one defines its own copy from that tree (`PartitionSet::DefineCensusCounters`). The runtime notes the
   record only while a census runs; finalizer registration when `[operator("delete")]` exists.
   `new T[n]` (`ObjectEmitter::EmitNewArray`, `ArrayStorage`): one allocation of `n * sizeof(T)` bytes (at least
   one, so the pointer to the first element is always inside it). When the elements need destruction an `int64`
   element count comes first, padded to `T`'s alignment, and after HIR's `initialize` block has started every
   element the finalizer `__c4_array_finalizer_<delete>_<per element>_<count bytes>` is registered on the
   allocation: it reads the count and runs the innermost element's delete on each element, last first (a
   `T[2]` element is two `T`). The elements get their vptrs (a loop over the count) before they start.
3. **Explicit free.** `delete` -> `c4_free`.
4. **Roots.** `__c4_gc_roots` for global storage, each range with its pointer map (assembly step 8); everything
   else is found by the runtime, which captures the register file and then scans the stack conservatively, so
   pointers that optimized code keeps only in callee-saved registers are roots too (no per-slot anchors are needed).
   With stack maps (the default; `-fno-stack-maps` turns them off) a C4 frame is read by its stack map instead: section
   "Stack maps" below.
5. **Value locals** are not GC objects: their `create`/`delete` are RAII, emitted as scope-exit defers by HIR.

6. **Statistics.** With `-gc-stats`, `StartupEmitter::InstallGcStatsPrinter` adds a last-priority global
   constructor that calls `c4_gc_install_default_stats_printer()`, so the printer is in place before `main`.

## Stack maps

R16 phase 3, **on by default** (`-fstack-maps`; `-fno-stack-maps` turns it off; `ProgramBackend::UseStackMaps`): the
collector reads a C4 frame waiting in a call only at the places its stack map names for that call, so an address left
in a dead slot or register of the frame keeps nothing alive. The runtime's side is
[runtime/01 "Stacks"](../runtime/01-memory-and-gc.md#stacks).

- **The same IR.** Stack maps only mark the module (`c4.stack_maps`, `ModuleContext::UseStackMaps` -> `MarkForStackMaps`):
  emission and the optimizer see what they see without it, every pointer in address space 0. The collector never moves
  an object, so a call need not tell LLVM which pointers may move - only where the live ones are while it runs.
- **Records** (`Compiler/StackMaps`, `InsertStatepoints`, after the optimizer in `ObjectEmission`'s `Assemble`, so every
  path - partitions, `-c`, the Dist merge - has them). Each call that may collect gets its record, and each function with
  one `gc "c4"`, a GCStrategy under which no pointer is a managed one (LLVM spills nothing for a relocation that never
  comes). A record is a `deopt` operand bundle, which code generation lowers as a statepoint by itself
  (`LowerCallSiteWithDeoptBundle`) with each operand where it is - a register, the slot the register allocator spilled
  it to, a constant (`use-registers-for-deopt-values`, set once for the process before its first code generation). The list (`Compiler/StackMapRecords`):
  - the count of words of the values live across the call, then those words (`Compiler/StackMapValues`, by liveness over
    the SSA values: computed before the call, read after it) that may hold a heap object's address - a pointer; a 64-bit
    integer that may carry one (an argument, a load, a call's result, `ptrtoint`, a part of an aggregate or vector, and
    what adds to, masks or chooses among those; not a counter, a size or a converted float); a vector or aggregate of
    those, split into words before the call - but no constant and no stack slot's or global's address. Liveness runs over
    each object's base: a use of an address made from a value (a field's, an integer offset by a constant) counts as a
    use of that value, which is what the record names - the collector keeps an object for any address inside it, and code
    generation keeps the base across the call and makes the field's address again after it (named themselves, those
    addresses would each want a register at the call: more callee-saved registers, and "ran out of registers" where
    the register allocator would rematerialize them there);
  - then stack slots, each with its word count (bit 31: read every word, past 1024 words) and a 32-bit mask per 32
    words: the frame's slots that may hold a pointer where they are live (`Compiler/StackMapSlots`: a slot reached only by
    its own loads, stores, copies and lifetime markers where a later load reads it before a store over all of it, any
    other at every call), and a slot of its own for a pointer or 64-bit integer live across a call in a loop that does
    not use it, stored once where the value is made. LLVM weighs a statepoint's operands as uses (`CalcSpillWeights`), so
    such a value named itself would look used at every call of the loop, and the register allocator would keep it in
    registers and move it around each call instead of spilling it once before the loop (the GC benchmark's allocation
    loop: six moves a call). At `-O0` every value goes through a slot of its own (an aggregate's lists its words and
    masks as a frame slot's): the fast register allocator cannot spill a statepoint's register operands, and ran out of
    registers at a call many values live across. The slots are made in the calls' order, so a build is the same every
    time.
  - At `-O0` a call is recorded without a statepoint: FastISel hands every statepoint to SelectionDAG, which made `-O0`'s
    code generation a quarter slower on one thread, but lowers an `llvm.experimental.stackmap` itself. Each function's
    records list only slots then, so one stackmap in its entry block names its slot table (each slot with its words and
    masks, `c_SlotTableId`), and after each call a stackmap of a 32-bit mask per 32 slots of the table
    (`c_CallRecordId`; for an invoke at the start of its normal destination, when the invoke is its only way in). The
    printer reads the table first and writes the records in the same format. A machine pass once the code is laid out
    (`Compiler/StackMapPlacement`, added to every pipeline after StackMapLiveness) moves each record to right after its
    call, past the result's copies and reloads the register allocator put between them, so its label is the call's
    return address; and where Windows code generation puts a nop after a call (before an epilogue or an exception state's
    change), after a record's or a statepoint's label instead of before it. A call whose slots are not all static, or
    whose value has no slot, keeps its statepoint.
  - What it changes for a program: an object is kept while the code may still read it. A local the code no longer reads
    keeps nothing, even before its function returns (as in C# or Go), so a program that needs an object past its last
    use keeps it reachable - a script host its `Scripting::Script` while it calls the script's code
    ([runtime/04 section 5](../runtime/04-scripting.md#5-reload-and-unload)); ScriptTest `Callbacks` had let it go.
  - Calls left without a record, whose frame is read whole: a call that cannot collect - of a C library function
    (TargetLibraryInfo knows it) or an intrinsic, or of a function of the module none of whose calls can, directly or
    through the module's other functions (a declaration of another partition or the runtime may: C4's runtime allocates);
    a frame waits in one only while another thread collects, and the walk reads it whole then - a call inside a Windows
    funclet (its slots are the parent frame's), inline assembly, a variadic call (a statepoint loses Windows' variadic
    double in both registers), a call that never returns, one that may become a sibling call (marked `tail`, and the
    function returns nothing or what it returns, through no-op casts and a branch to a block that only returns, which
    code generation copies back), `returns_twice`, one passing a `byval` aggregate (its copy is in the caller's
    outgoing area, which no record names), and one whose result is a vector wider than a vector register by the
    function's processor features (16 bytes, 32 with AVX, 64 with AVX-512F; a field of a result too): it comes back in
    several registers, which LLVM's statepoint lowering cannot take (`Math::DVector3` without AVX; every function's
    reflection invoke thunk calls its function that way). Invokes have records, with landing pads and with funclets. The Bedrock benchmark
    has 4450 records at `-O0` (9009 when every call had one) and 4903 at `-O2` (5327).
- **Objects.** Code generation writes the records in C4's own format (`Compiler/StackMapFormat`: the `c4` strategy's
  `GCMetadataPrinter`), not LLVM's, whose 12 bytes a location (three of them a listed slot, at every call that lists it)
  made the IED server's executable 5.2 times as large (107 of its 133 MB). Each object's map is a header and its
  functions' addresses (the linker relocates them), then function by function its slots, each once (register, offset,
  words, masks: LEB128), and its records: a return offset, the values (a register, or a word in memory - a spill slot,
  or a stack argument's own slot, which LLVM names Direct) and a bit per slot of the function, set for those listed; a
  record LLVM gave something the format cannot say tells the runtime to read the frame whole. A COFF object's section
  is `.c4smap`; an ELF object's `c4_stackmaps` is writable (it holds absolute function addresses a position-independent
  program relocates), kept by `--gc-sections` (`SHF_GNU_RETAIN`) and bracketed by the linker's `__start_`/`__stop_`
  symbols. A program with stack maps links the runtime built with `C4_STACK_MAPS`
  (`EnsureRuntimeObjects`, a folder of its own; `GC/GCStack*` only there). With `-fno-stack-maps` the output is byte for
  byte what it was before stack maps (objects at `-O0`, `-O2` and `-O2 -g` of the benchmarks and test programs, both
  targets).
- **Measured** (2026-11-24, the same compiler with and without stack maps, `-O2`, medians of alternating rounds; an A/A
  run of one program against itself for the noise): Windows (61 rounds; math 101) - the Bedrock benchmark's kernels -2%
  to +3% (A/A -4% to +7%), math per vector and batch -2% to 0% (A/A -3% to 0%), gemm 0%, the GC benchmark's frames -1%
  and 0% (stop-the-world, concurrent); Linux (in Docker on the same machine, 31 rounds, two runs) the map
  kernels -46% to +16% (the same program against itself in the same rounds -28% to +7%), the others -8% to +3% (A/A -8%
  to +11%: the machine was busy), gemm 0%, the GC frames -1% to +3%. Code +1.6% instructions (the IED
  server's `.text` +3.8%); the stack map is data beside it, in C4's format the IED server's 2.0 MB (its executable
  27.8 MB, 25.3 MB without stack maps: +9.6%) and the GC benchmark's 80 KB (2.65 MB against 2.54 MB: +4%). Compile time
  (alternating builds from empty build folders): with 16 threads (21 rounds) `-O0` 0% (the Bedrock benchmark) and +1%
  (Bedrock's tests), `-O2` 0% and 0%; on one thread (11 rounds, the compiler's CPU time on one pinned core) `-O0` +5-7%
  and +8-9%, where records as statepoints cost +21% and +28%. What is left is spread thin: the slot stores and the
  records in blocks SelectionDAG selects anyway (a block ending in an invoke or in what FastISel cannot do: as many fall
  back with stack maps as without), the GC passes of each function with records, and writing the map. The
  design before (managed pointers in address
  space 1, RewriteStatepointsForGC spilling and reloading each live value around each call, `nobuiltin` C library calls)
  cost map_int_remove +49%, map_text_find +34%, json_read +13% and the GC frames +23% on Windows, map_text_find +86% and
  the GC frames +31-34% on Linux: the address space cost the optimizer its null and integer folds, the relocations a spill
  and a reload per value per call.
- Tests: C4Testing `Compiler.StackMaps`; IsolatedTest `MemoryGC/StackMaps` (20 of 20 dead targets go at `-O0` and `-O2`
  with stack maps; 18 of 20 without); every suite runs with them (the default), and `RunTests.ps1 -NoStackMaps` runs the
  corpus without them on Windows, `run_linux.py --no-stack-maps` (with and without `-O2`) on Linux.

## Test harness (`-test`)

When `runTests` is set the driver emits a synthetic `main` from the model's test registry (never by
re-scanning annotations):

1. global `[test_setup]`;
2. free `[test]` functions sorted by group path;
3. per class (alphabetical): the class's static setup, its tests by group path, its static teardown;
4. global `[test_teardown]`;
5. `c4_test_summary(NULL)`, then return `c4_test_fail_count()` (failed assertions) as the exit code.

Each case is wrapped in `c4_test_begin(name, file, line)` / `c4_test_case_done(name, ms)`. Symbols are
resolved from the recorded base names (`TestFoo` -> `TestFoo_0`, `Counter_TestLocal_0`), preferring the
declaring unit for same-named file-scope statics. A user `main`, if present, is not called. **Partial:** the
harness passes a NULL file and 0 ms, so failures do not show `file:line` and timings are empty; `-test-json`
is not wired. See [../runtime/03-testing.md](../runtime/03-testing.md).

## LLVM API traps (keep these)

Each of these cost a crash or an invalid-IR assert in the vendored LLVM:

1. **`Function::Create` leaves the function empty.** `getEntryBlock()` is `front()` and faults on an empty
   function. Create the entry block first (`FunctionEmitter` and the `@main` wrapper do).
2. **A pointer constant is `ConstantPointerNull`, never `ConstantInt`.** Emitting `null` through the integer
   path produces an invalid operand. Truthiness of a pointer compares against `ConstantPointerNull`
   (`IRContext` has the one truthiness rule).
3. **Pick float vs int instructions from the operand type, not the result type.** A comparison's result is
   `i1` even for float operands.
4. **A ternary needs blocks.** Create then/else/join, emit each arm with its own insert point, PHI in the
   join, and leave the insert point at the join. `&&`/`||` use the same shape.
5. **Binary operands must already share one LLVM type.** HIR inserts `ConvertNode`s; codegen trusts them and
   never assumes a width.
6. **Never assume the builder's insert point.** Every emitter sets it before creating instructions; this
   removes the "instruction landed in the wrong block" bug class.
7. **Funclet exits are special.** Inside a catch or cleanup funclet, leave with `catchret` / `cleanupret`,
   not a plain branch or `ret`; calls inside a funclet need the funclet operand bundle.
8. **Use `poison`, not `undef`,** as the placeholder operand of `shufflevector` and partial vector builds.

## Static storage (`StaticStorage`)

- **`Once`** (a static local's start): a guard `{ i32 state, i32 owner }` named `static.once.<fn>.<name>`.
  The fast path is an acquire load of `state` compared with 1 (done). Otherwise `c4_once_begin(guard)`
  decides: 1 = this thread runs the body (the others wait on a condition variable), 0 = another thread
  finished it. The body runs under an `Abandon` cleanup (`CleanupEntry::Kind::Abandon`: only an unwinding
  exception makes it) that calls `c4_once_abandon(guard)`; a body that completes calls `c4_once_end(guard)`.
  Re-entering a running guard from its own thread is a fatal error in the runtime.
- **`AtExit`**: `c4_at_exit(destroyer, address)`. The destroyer `__c4_exit_<delete>_<count>` is an internal
  `void(ptr)` that calls the type's delete on each element, last first (a loop for an array). The runtime
  keeps the registrations in a list run from one `atexit` hook, last registered first; each destroy runs in
  `c4_run_exit_destroy` (C++), which turns an escaping exception into a fatal error.
- A static slot whose HIR `Slot::initial` is set (a start that only stores a constant) is a global that
  starts holding it (`ModuleContext::ConstantOf`); it gets no guard.
- A `Block` step of a `Sequence` is emitted by the region emitter in place (`RegionServices::EmitNestedBlock`),
  so expression values can be built with loops (an array copy, a braced array, omitted array elements).

## func values (`FuncEmitter`)

A `func<R(A)>` is called like a member function of signature `R(A)` whose `this` is the environment
(`FuncEmitter::CodeType`; MSVC member order: environment, then the sret pointer, then the arguments - so
an object return always goes through sret). `MakeFunc` builds the pair:

- from a closure that captures: the closure's call method, with a GC copy of the closure (`c4_alloc_typed`, or
  `c4_alloc_typed_noscan` for a pointer-free closure; the closure type's delete registered as finalizer);
- from a closure whose only capture is one pointer: `<call>_onepointer`, an adapter that rebuilds the
  closure `{ pointer }` on its own stack and calls the call method - no allocation;
- from a funcptr (a function, a capture-less lambda): `__c4_func_thunk_<signature>`, which calls the
  funcptr held as the environment with the free-function convention, storing a register-returned object
  into the member convention's sret;
- from null: zero.

`func == null`, `!f` and `if (f)` test the code pointer.

## Debug information (`-g`)

`ProgramBackend::EnableDebugInfo` makes each `ModuleContext` own a `DebugInfo` (`CodeGen/DebugInfo`) for the compile;
without it nothing below is emitted.

- **Module.** The target's format (`TargetAbi::DebugInfoFormat`: the `CodeView` and `CodeViewGHash` module flags, or
  `Dwarf Version` 5 on Linux), the `Debug Info Version` flag and one compile unit (producer `C4 x.y.z`).
  Each source unit is a `DIFile` from its absolute path (`ProgramModel::SourcePaths`; an in-memory source uses
  its display name).
- **Functions.** A function written in C4 (its record has a body) gets a subprogram named as the program
  spells it (`Ns::Free`, `Type::Method`), with its signature, at its body's line. Compiler-written functions
  (the `@main` wrapper, global init rounds, thunks, EH helpers) get none. So that the program's `main` keeps its
  lines, the `@main` wrapper's call of it is `noinline` (with or without `-g`): inlined into the wrapper it would
  have none, and a debugger's breakpoints would bind to an out-of-line copy that never runs.
- **Lines.** Every HIR node carries `origin`, the start of the statement it was lowered for:
  `HIRFunction::NewNode` stamps it from `HIRFunction::location`, which `StmtLowerer::LowerStmt` sets per
  statement and restores after it. The MIR builder gives each statement and terminator the line its statement had
  (`MirStatement::at`), and `MirEmitter` sets the builder's location from it (`IRContext::At`), so every
  instruction of a statement, its calls included, carries the statement's line. A
  statement from another file (a template's body) is in a lexical block of that file. A catch handler's entry
  (its catchpad) is at the `catch` (`TryNode::CatchClause::origin`), and so is its caught value.
- **Variables.** After the parameter stores, `DeclareVariables` describes `this` (stored to a `this.addr`
  slot, since it arrives in a register), each parameter, and each local slot the program wrote, at the line
  where it was declared (`Slot::declared`). Compiler temporaries are named `__...` (`__once`,
  `__index_value`, `__checked_cast`, `__cast_receiver`) and are not described.
- **Types.** Primitives with their encoding (a `char8` is named `char`, which makes it CodeView's narrow
  character, so a debugger shows a `char8*` as text), pointers, references, aliases (typedefs), arrays and
  swizzle lanes (arrays of their element), enums with their values, objects as structs with their bases and
  fields and unions with their fields (each cached before its fields, so a field may point back at its type),
  a `funcptr` as a pointer to its signature, and a `func` as `{ code, environment }`.
- **Globals.** `MaterializeGlobals` describes every global and static member once, named as the program
  spells it (`Ns::g`, `Type::s`), at its declaration.
- **Optimized locations.** From `-O1` on the optimizer turns a variable's slot into `#dbg_value` locations that
  change along the function (a register, a constant, nothing). LLVM writes a CodeView variable with any constant
  location as one `S_CONSTANT` for the whole function and drops its other ranges, so after the pipeline
  `DropPartialConstantLocations` (`Compiler/CodeViewLocations`) removes the constant locations of a variable that
  also has another one, or whose constants disagree: it keeps its register and stack ranges, and the stretches
  where it was a constant read as optimized away. A variable that is one constant throughout stays `S_CONSTANT`.

The object is compiled from IR with the metadata, and on Windows the link passes the target's
`DebugFileLinkArguments` (`/DEBUG`), so lld writes the `.pdb` beside the exe; a Linux program keeps its DWARF. C4Testing `Semantic.DebugInfo` checks the metadata and `Compiler.CodeViewLocations` the
constant locations; `Dap.Optimized` debugs an `-O3` program; ToolsTest `DebugInfoFlag` reads a real
`.pdb`; IsolatedTest `-DebugInfo` builds the corpus with `-g`.

## Strict aliasing (`!tbaa`)

D-64 gives LLVM type-based alias information: `ExprEmitter::AccessOf(loc, type)` is a `MemoryAccess` (volatile, and
the tag of the access's class), and `Load` / `GcStore` put the tag on the instruction (`Attach`). Tagged:

- every load and store of a location, whole objects included (a copy of an object whose fields are all floats is a
  `float` access, so InstCombine's split of it keeps the right tag), and the vector load and store of a lane, a run
  or a dynamic lane (the class of the vector's lanes);
- `simd_load` / `simd_store`, their masked forms and gathers (the class of the lanes).

Untagged, so they may touch any memory: zeroing and initializing a fresh slot, vptr loads and stores, `va_arg`,
atomics, call arguments and results, `memcpy` / `memmove` (relocation). A union member is found through the
location: a `Field` of a named union or of an anonymous union region, also behind an array element
(`IndexedArray`). The tags are scalar access tags (`!{!t, !t, i64 0}`); struct-path tags are not needed for the
pointer reloads they remove, and all pointers share one class.

C4Testing `Semantic.AliasTags` checks the classes; IsolatedTest `Types/StrictAliasing*` runs punning that is
allowed (unions, bytes, `memcpy`, bit casts) where the optimizer cannot see that pointers are equal; ToolsTest
`StrictAliasingFlag` checks `-fno-strict-aliasing`.

## Not implemented here yet

- Any C4-side optimization pass (deliberately none; revisit only if a benchmark shows C4 slower than C++).
- Additional targets (ARM64): one more `TargetAbi` implementation, with its convention's `AggregateRegisters` - **Planned**.
- A record for a call inside a Windows funclet (its slots are the parent frame's, which its record cannot name): such
  a call is left without one and its frame is read whole - **Open**.
