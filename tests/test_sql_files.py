"""Every SQL file is valid DuckDB-dialect SQL and the layers run in numeric order."""

from __future__ import annotations

import pytest
import sqlglot
from sqlglot import exp

from fifo_cost_tracker import runner


@pytest.mark.parametrize("path", runner.all_sql_files(), ids=lambda p: p.name)
def test_sql_file_parses_with_sqlglot_duckdb(path):
    statements = sqlglot.parse(path.read_text(), read="duckdb")
    statements = [s for s in statements if s is not None]
    assert statements, f"{path.name} has no statements"


def test_layers_are_numbered_and_run_in_order():
    names = [p.name for p in runner.layer_files()]
    assert names == [
        "10_staging.sql",
        "20_layers.sql",
        "30_issues.sql",
        "40_fifo_match.sql",
        "50_landed_alloc.sql",
        "60_issue_cost.sql",
        "70_rollforward.sql",
        "80_bridge.sql",
    ]


def test_assertion_files_are_read_only_selects():
    for path in runner.assertion_files():
        statements = [s for s in sqlglot.parse(path.read_text(), read="duckdb") if s]
        assert len(statements) == 1, path.name
        assert isinstance(statements[0], exp.Query), path.name


def test_fifo_match_is_a_range_overlap_join_not_a_loop():
    text = (runner.SQL_DIR / "40_fifo_match.sql").read_text()
    tree = sqlglot.parse(text, read="duckdb")[0]
    on = next(tree.find_all(exp.Join)).args["on"].sql(dialect="duckdb")
    assert "cum_start < l.cum_end" in on and "l.cum_start < i.cum_end" in on
    assert "RECURSIVE" not in text.upper()
