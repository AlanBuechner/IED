"""The build description C4.exe reads with --projects (C4/docs/language/15-projects.md): the root program and
every C4 module it depends on, each with its sources, include folders, defines and dependencies, and `reflect = "off"`
for one whose declarations stay out of runtime reflection (C4 D-89). A module's sources and
include folders expand its ${variables}, as every manifest string does (${toolchain.dir}/C4Api: a toolchain's headers).
A module's include folders also hold those of the native libraries it depends on (native.py), for its extern headers."""

import os
from dataclasses import dataclass

from .. import fsutil, graph


@dataclass(frozen=True)
class Module:
	name: str
	sources: tuple       # absolute files or folders
	includes: tuple      # absolute folders
	depends: tuple
	defines: dict
	reflect: bool = True # its declarations registered with runtime reflection


def _unexpanded(project, text):
	return text


def _no_native_includes(project):
	return ()


def module_for(workspace, project, configuration, expand=_unexpanded, test=False, system="windows", native_includes=_no_native_includes):
	override = project.config_overrides.get(configuration.name)
	for_system = project.system_overrides.get(system)
	defines = dict(project.defines)
	if override:
		defines.update(override.defines)
	if for_system:
		defines.update(for_system.defines)
	defines[configuration.name.upper()] = "1"
	defines["PROJECT_NAME"] = project.name
	# The project's folder as a string literal, '/' separators: a module finds its own files (a package's shaders) in a
	# checkout or an install, where __FILE__ is only relative to its source folder.
	defines["PROJECT_DIR"] = '"' + fsutil.norm(project.dir) + '"'
	depends = tuple(d.name for d in (workspace.find_project(n) for n in graph.edges(project, test)) if d.is_c4)
	return Module(
		name=project.name,
		sources=tuple(_absolute(project.dir, expand(project, s)) for s in project.sources),
		includes=tuple(_absolute(project.dir, expand(project, i)) for i in project.includes) + tuple(native_includes(project)),
		depends=depends,
		defines=defines,
		reflect=project.reflect != "off",
	)


def modules_for(workspace, root, configuration, expand=_unexpanded, test=False, system="windows", native_includes=_no_native_includes):
	"""`expand(project, text)`: `text` with that project's ${variables}. `test`: a test harness's, each project also
	depending on its dev_depends. `system` picks [project.system.<name>]'s. `native_includes(project)`: the header
	folders of the native libraries that project depends on."""
	return [module_for(workspace, p, configuration, expand, test, system, native_includes) for p in graph.c4_modules(workspace, root, test)]


def _absolute(base, path):
	return fsutil.norm(path if os.path.isabs(path) else os.path.join(base, path))


def _quote(text):
	return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _list(items):
	return "[" + ", ".join(_quote(i) for i in items) + "]"


def render(root_name, modules):
	lines = ["# Written by nuke for every build; see C4/docs/language/15-projects.md.", f"root = {_quote(root_name)}", ""]
	for module in modules:
		lines += [
			"[[project]]",
			f"name = {_quote(module.name)}",
			f"sources = {_list(module.sources)}",
			f"includes = {_list(module.includes)}",
			f"depends = {_list(module.depends)}",
		]
		if not module.reflect:
			lines.append('reflect = "off"') # written only when off, so every other description reads as before
		lines += ["[project.defines]"]
		lines += [f"{name} = {_quote(value)}" for name, value in module.defines.items()]
		lines.append("")
	return "\n".join(lines)


# What C4.exe takes from a source folder (C4Lib's SourceManager, IsC4Source): a game's Content folder holds its assets too.
C4_SOURCE_EXTENSIONS = (".cf", ".ch")


def _is_c4_source(path):
	return os.path.splitext(path)[1].lower() in C4_SOURCE_EXTENSIONS


def tracked_files(modules):
	"""Every file a compile of `modules` reads from the workspace: a source folder's C4 files, each source file, and
	every file of an include folder (native headers too)."""
	files = []
	for module in modules:
		for path in module.sources:
			files.extend([f for f in fsutil.files_under(path) if _is_c4_source(f)] if os.path.isdir(path) else [path])
		for path in module.includes:
			files.extend(fsutil.files_under(path) if os.path.isdir(path) else [path])
	return sorted(set(files))
