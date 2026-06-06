"""Symbols tools: parse_python, find_imports, find_call_sites."""

from __future__ import annotations

import ast
from pathlib import Path

from pydantic import BaseModel, Field

from evidiff.runtime.registry import ToolSpec, SideEffect, RiskLevel, AgentState


class ParsePythonInput(BaseModel):
    file_path: str = ""
    source: str = ""


class ParsePythonOutput(BaseModel):
    valid: bool = False
    error: str = ""
    ast_dump: str = ""


class FindImportsInput(BaseModel):
    repo_root: str = "."
    module_name: str = ""


class ImportInfo(BaseModel):
    file: str = ""
    line: int = 0
    module: str = ""
    names: list[str] = Field(default_factory=list)
    raw: str = ""


class FindImportsOutput(BaseModel):
    imports: list[ImportInfo] = Field(default_factory=list)
    total_found: int = 0


class FindCallSitesInput(BaseModel):
    repo_root: str = "."
    function_name: str = ""
    module_name: str = ""


class CallSiteInfo(BaseModel):
    file: str = ""
    line: int = 0
    function: str = ""
    args: list[str] = Field(default_factory=list)
    raw: str = ""


class FindCallSitesOutput(BaseModel):
    call_sites: list[CallSiteInfo] = Field(default_factory=list)
    total_found: int = 0


async def parse_python(args: ParsePythonInput) -> ParsePythonOutput:
    """Parse Python source and return AST info."""
    try:
        source = args.source
        if not source and args.file_path:
            source = Path(args.file_path).read_text()
        ast.parse(source)
        return ParsePythonOutput(valid=True, ast_dump="valid")
    except SyntaxError as e:
        return ParsePythonOutput(valid=False, error=str(e))
    except Exception as e:
        return ParsePythonOutput(valid=False, error=str(e))


async def find_imports(args: FindImportsInput) -> FindImportsOutput:
    """Find all imports of a module in the repo."""
    repo = Path(args.repo_root)
    imports = []

    if not repo.exists():
        return FindImportsOutput(imports=[], total_found=0)

    for py_file in repo.rglob("*.py"):
        if ".venv" in str(py_file) or "__pycache__" in str(py_file):
            continue
        try:
            source = py_file.read_text()
            tree = ast.parse(source)
        except Exception:
            continue

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if args.module_name in alias.name:
                        imports.append(ImportInfo(
                            file=str(py_file.relative_to(repo)),
                            line=node.lineno,
                            module=alias.name,
                            names=[alias.asname or alias.name],
                            raw=f"import {alias.name}",
                        ))
            elif isinstance(node, ast.ImportFrom):
                if node.module and args.module_name in node.module:
                    names = [alias.name for alias in node.names]
                    imports.append(ImportInfo(
                        file=str(py_file.relative_to(repo)),
                        line=node.lineno,
                        module=node.module,
                        names=names,
                        raw=f"from {node.module} import {', '.join(names)}",
                    ))

    return FindImportsOutput(imports=imports, total_found=len(imports))


async def find_call_sites(args: FindCallSitesInput) -> FindCallSitesOutput:
    """Find all call sites of a function in the repo."""
    repo = Path(args.repo_root)
    call_sites = []

    if not repo.exists():
        return FindCallSitesOutput(call_sites=[], total_found=0)

    for py_file in repo.rglob("*.py"):
        if ".venv" in str(py_file) or "__pycache__" in str(py_file):
            continue
        try:
            source = py_file.read_text()
            tree = ast.parse(source)
        except Exception:
            continue

        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func_name = ""
                if isinstance(node.func, ast.Name):
                    func_name = node.func.id
                elif isinstance(node.func, ast.Attribute):
                    func_name = node.func.attr

                if args.function_name in func_name:
                    args_list = []
                    for arg in node.args:
                        if isinstance(arg, ast.Name):
                            args_list.append(arg.id)
                        elif isinstance(arg, ast.Constant):
                            args_list.append(repr(arg.value))
                    call_sites.append(CallSiteInfo(
                        file=str(py_file.relative_to(repo)),
                        line=node.lineno,
                        function=func_name,
                        args=args_list,
                        raw=f"{func_name}({', '.join(args_list)})",
                    ))

    return FindCallSitesOutput(call_sites=call_sites, total_found=len(call_sites))


symbols_tools: list[ToolSpec] = [
    ToolSpec(
        name="symbols.parse_python",
        namespace="symbols",
        description="Parse Python source and validate syntax",
        input_model=ParsePythonInput,
        output_model=ParsePythonOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.MAP_IMPACT],
    ).with_impl(parse_python),
    ToolSpec(
        name="symbols.find_imports",
        namespace="symbols",
        description="Find all imports of a module in the repo",
        input_model=FindImportsInput,
        output_model=FindImportsOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.MAP_IMPACT, AgentState.EXTRACT_RULES],
    ).with_impl(find_imports),
    ToolSpec(
        name="symbols.find_call_sites",
        namespace="symbols",
        description="Find all call sites of a function in the repo",
        input_model=FindCallSitesInput,
        output_model=FindCallSitesOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.MAP_IMPACT, AgentState.EXTRACT_RULES],
    ).with_impl(find_call_sites),
]
