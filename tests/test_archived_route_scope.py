"""Check that an archived page draft is inert and has no implicit host globals."""
import ast
import builtins
from pathlib import Path
import symtable


DRAFT = (Path(__file__).resolve().parents[1] / "src/tools/serratus_explorer"
         / "_dev_from_article_workspace/_new_routes.py")


def test_archived_draft_does_not_run_at_import():
    source = DRAFT.read_text(encoding="utf-8")
    module = ast.parse(source)
    assert ast.get_docstring(module)
    _, draft = module.body
    assert isinstance(draft, ast.FunctionDef) and not draft.decorator_list
    assert not draft.args.defaults and not any(draft.args.kw_defaults)
    assert len([n for n in draft.body if isinstance(n, ast.FunctionDef)]) == 3
    pending = [symtable.symtable(source, str(DRAFT), "exec")]
    while pending:
        scope = pending.pop()
        pending.extend(scope.get_children())
        for symbol in scope.get_symbols():
            if symbol.is_global() and symbol.is_referenced():
                assert hasattr(builtins, symbol.get_name()), symbol.get_name()
