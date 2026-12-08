#include "Compiler/BuildUtils.h"

#if defined(_WIN32)

#include <iostream>
#include <string>
#include <vector>
#include <windows.h>

namespace C4Compiler
{
	// The tool's output and errors are read through one pipe and written to this process's std::cerr: what the tool wrote to handles
	// it inherited would reach this process's console alone, which a build server (C4 --serve-on) has none of - a failed link said
	// nothing of why.
	bool RunTool(const std::vector<std::string>& args)
	{
		std::wstring cmdLine;
		for (size_t i = 0; i < args.size(); ++i)
		{
			if (i > 0) cmdLine += L" ";
			cmdLine += L"\"";
			for (unsigned char c : args[i])
				cmdLine += (wchar_t)c;
			cmdLine += L"\"";
		}

		std::wstring mutableCmd = cmdLine;

		HANDLE outputRead = INVALID_HANDLE_VALUE, outputWrite = INVALID_HANDLE_VALUE;
		SECURITY_ATTRIBUTES sa = {};
		sa.nLength = sizeof(sa);
		sa.bInheritHandle = TRUE;
		if (!CreatePipe(&outputRead, &outputWrite, &sa, 0))
		{
			std::cerr << "error: Failed to open a pipe for the tool's output (code " << GetLastError() << ")" << std::endl;
			return false;
		}
		SetHandleInformation(outputRead, HANDLE_FLAG_INHERIT, 0);   // the tool gets the writing end alone: its exit ends the reading

		STARTUPINFOW si = {};
		si.cb = sizeof(si);
		si.dwFlags = STARTF_USESTDHANDLES;
		si.hStdInput = GetStdHandle(STD_INPUT_HANDLE);
		si.hStdOutput = outputWrite;
		si.hStdError = outputWrite;
		PROCESS_INFORMATION pi = {};
		if (!CreateProcessW(nullptr, mutableCmd.data(), nullptr, nullptr, TRUE, CREATE_NO_WINDOW, nullptr, nullptr, &si, &pi))
		{
			std::cerr << "error: Failed to start process (code " << GetLastError() << ")" << std::endl;
			CloseHandle(outputRead);
			CloseHandle(outputWrite);
			return false;
		}
		CloseHandle(pi.hThread);
		CloseHandle(outputWrite);

		std::string output;
		char buffer[4096];
		DWORD got = 0;
		while (ReadFile(outputRead, buffer, sizeof(buffer), &got, nullptr) && got > 0)
			output.append(buffer, got);
		CloseHandle(outputRead);
		if (!output.empty())
		{
			std::cerr << output;
			if (output.back() != '\n') std::cerr << std::endl;
		}

		DWORD waitResult = WaitForSingleObject(pi.hProcess, INFINITE);
		if (waitResult == WAIT_FAILED)
		{
			std::cerr << "error: Failed to wait for process" << std::endl;
			CloseHandle(pi.hProcess);
			return false;
		}

		DWORD exitCode = 0;
		GetExitCodeProcess(pi.hProcess, &exitCode);
		CloseHandle(pi.hProcess);

		if (exitCode != 0)
		{
			std::cerr << "error: " << args[0] << " failed with exit code " << exitCode << std::endl;
			return false;
		}
		return true;
	}

	bool RunToolWithOutput(const Core::Vector<Core::String>& args, int& exitCode,
		std::string& outStdout, std::string& outStderr)
	{
		outStdout.clear();
		outStderr.clear();
		exitCode = -1;

		HANDLE outRead = INVALID_HANDLE_VALUE, outWrite = INVALID_HANDLE_VALUE;
		HANDLE errRead = INVALID_HANDLE_VALUE, errWrite = INVALID_HANDLE_VALUE;
		SECURITY_ATTRIBUTES sa = {};
		sa.nLength = sizeof(sa);
		sa.bInheritHandle = TRUE;
		if (!CreatePipe(&outRead, &outWrite, &sa, 0)) { outStderr = "FAIL pipe1"; return false; }
		if (!CreatePipe(&errRead, &errWrite, &sa, 0)) { CloseHandle(outRead); CloseHandle(outWrite); outStderr = "FAIL pipe2"; return false; }

		std::wstring cmdLine;
		for (size_t i = 0; i < args.Count(); ++i)
		{
			if (i > 0) cmdLine += L" ";
			cmdLine += L"\"";
			for (unsigned char c : std::string(args[i].c_str()))
				cmdLine += (wchar_t)c;
			cmdLine += L"\"";
		}
		std::wstring mutableCmd = cmdLine;

		STARTUPINFOW si = {};
		si.cb = sizeof(si);
		si.dwFlags = STARTF_USESTDHANDLES;
		si.hStdOutput = outWrite;
		si.hStdError = errWrite;

		PROCESS_INFORMATION pi = {};
		DWORD spawnErr = 0;
		if (!CreateProcessW(nullptr, mutableCmd.data(), nullptr, nullptr, TRUE, CREATE_NO_WINDOW,
			nullptr, nullptr, &si, &pi))
		{
			spawnErr = GetLastError();
			CloseHandle(outRead); CloseHandle(outWrite);
			CloseHandle(errRead); CloseHandle(errWrite);
			std::string narrow;
			for (wchar_t c : cmdLine) narrow += (char)c;
			outStderr = "CreateProcessW failed (Win32 error " + std::to_string(spawnErr) + ") cmd=" + narrow;
			return false;
		}
		CloseHandle(pi.hThread);
		CloseHandle(outWrite);
		CloseHandle(errWrite);

		auto readAll = [](HANDLE h, std::string& out) {
			char buf[4096]; DWORD n = 0;
			while (ReadFile(h, buf, sizeof(buf), &n, nullptr) && n > 0)
				out.append(buf, n);
		};
		readAll(outRead, outStdout);
		readAll(errRead, outStderr);
		CloseHandle(outRead);
		CloseHandle(errRead);

		DWORD waitResult = WaitForSingleObject(pi.hProcess, INFINITE);
		DWORD code = 0;
		if (waitResult != WAIT_FAILED)
			GetExitCodeProcess(pi.hProcess, &code);
		CloseHandle(pi.hProcess);
		exitCode = static_cast<int>(code);
		return true;
	}
} // namespace C4Compiler

#endif
