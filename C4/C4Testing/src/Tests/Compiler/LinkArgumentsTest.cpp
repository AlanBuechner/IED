#include "LinkArgumentsTest.h"
#include "Compiler/BuildUtils.h"
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

namespace Testing
{
	using namespace C4Compiler;
	using Arguments = std::vector<std::string>;

	void LinkArgumentsTest::LibrariesAreNamedWithTheirExtension()
	{
		TEST_ASSERT(LinkerArguments("-lws2_32") == Arguments{ "ws2_32.lib" });
		TEST_ASSERT(LinkerArguments("-ldelayimp.lib") == Arguments{ "delayimp.lib" });
		TEST_ASSERT(LinkerArguments("-lUser32.LIB") == Arguments{ "User32.LIB" });
		TEST_PASSED();
	}

	void LinkArgumentsTest::SearchFoldersAndLinkerArgumentsAreLld()
	{
		TEST_ASSERT(LinkerArguments("-LC:/a b/libs") == Arguments{ "-libpath:C:/a b/libs" });
		TEST_ASSERT(LinkerArguments("-Wl,/DEBUG") == Arguments{ "/DEBUG" });
		TEST_ASSERT((LinkerArguments("-Wl,/DEBUG,/OPT:REF") == Arguments{ "/DEBUG", "/OPT:REF" }));
		TEST_ASSERT(LinkerArguments("-Wl,/PDB:C:/out dir/app.pdb") == Arguments{ "/PDB:C:/out dir/app.pdb" });
		TEST_ASSERT(LinkerArguments("-Wl,") == Arguments{});
		TEST_PASSED();
	}

	void LinkArgumentsTest::FilesGoAsTheyAre()
	{
		TEST_ASSERT(LinkerArguments("C:/libs/foreign.lib") == Arguments{ "C:/libs/foreign.lib" });
		TEST_ASSERT(LinkerArguments("app.res") == Arguments{ "app.res" });
		TEST_ASSERT(LinkerArguments("C:/int/app.objects/a-b.obj") == Arguments{ "C:/int/app.objects/a-b.obj" });
		TEST_PASSED();
	}

	void LinkArgumentsTest::LinuxLibraryFilesGoAsFiles()
	{
		TEST_ASSERT_EQ(LinuxLinkerArgument("-lm"), std::string("-lm"));
		TEST_ASSERT_EQ(LinuxLinkerArgument("-lssl"), std::string("-lssl"));
		TEST_ASSERT_EQ(LinuxLinkerArgument("-l/work/build/bin/Torrent/Torrent.a"), std::string("/work/build/bin/Torrent/Torrent.a"));
		TEST_ASSERT_EQ(LinuxLinkerArgument("-lC:\\libs\\foreign.a"), std::string("C:\\libs\\foreign.a"));
		TEST_ASSERT_EQ(LinuxLinkerArgument("-L/opt/lib"), std::string("-L/opt/lib"));
		TEST_ASSERT_EQ(LinuxLinkerArgument("/int/a.o"), std::string("/int/a.o"));
		TEST_PASSED();
	}

	void LinkArgumentsTest::AFailedToolSaysWhyOnTheCompilersErrors()
	{
		const std::string clang = ClangPath();
		TEST_ASSERT(!clang.empty());
		std::ostringstream said;
		std::streambuf* kept = std::cerr.rdbuf(said.rdbuf());
		const bool ran = RunTool({ clang, "--c4-no-such-option" });
		std::cerr.rdbuf(kept);
		TEST_ASSERT(!ran);
		TEST_ASSERT(said.str().find("--c4-no-such-option") != std::string::npos);   // clang's own words: an unknown argument
		TEST_ASSERT(said.str().find("failed with exit code") != std::string::npos);
		TEST_PASSED();
	}
} // namespace Testing
