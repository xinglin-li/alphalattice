"""A whole table of the market's data taken to one file, for the agent's own scripts.

It is asked as a SELECT, as `data ask` takes one, or by names or a list, fields and days, from
which `register_asked` writes the SELECT the answer shows. Either way the statements' own process
writes the file (`history.take_table`).
"""

from __future__ import annotations

from functools import cache, partial
from typing import TYPE_CHECKING, Any

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition.data_question import (
    QuestionHost,
    refused_in_words,
    told,
)
from alphalattice.control.product_host.composition.named_courses import register
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.research_authoring.feature_activations import (
    workspace_feature_catalog,
)
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.register_asked import TableAsked, table_select

if TYPE_CHECKING:
    from .operation_route_families import WorkspaceOperationCall


def route(call: WorkspaceOperationCall[QuestionHost]) -> dict[str, Any]:
    """Take the table a request asks for, or say what to change."""
    request, operations = call.request, call.operations
    waits = cache(partial(told, operations))  # one telling serves every read of this take

    def read(statement: str) -> dict[str, Any]:
        found = history.read_sql(statement=statement, waits=waits)
        if found is None:
            raise DataError("the history is not open", code="data_layer.history_unavailable")
        return found

    def column(statement: str) -> list[str]:
        return [row[0] for row in read(statement)["rows"]]

    asked = TableAsked(
        statement=request.experience_statement,
        names=request.table_names,
        listed=request.table_list,
        fields=request.table_fields,
        first_day=request.first_day,
        last_day=request.last_day,
    )
    parquet = request.table_format == "parquet"
    try:
        chosen = table_select(
            asked,
            companies=lambda: {one.symbol: one for one in register(read)},
            lists=lambda: column("SELECT DISTINCT list FROM member ORDER BY list"),
            factors=lambda: (
                workspace_feature_catalog(operations.workspace_session.workspace).factor_ids
            ),
        )
        found = history.take_table(
            statement=chosen.statement, parquet=parquet, waits=waits, requested=chosen.requested
        )
    except DataError as error:
        body = refused_in_words(error)
        if error.failure.code in {"experience.sql_too_long", "experience.sql_too_large"}:
            body["detail"] += " Name fewer days or columns; nothing of the file is left."
        return body
    if found is None:
        return refused("experience.history_unavailable")
    path = repr(found["file"])
    opens = (
        f"import duckdb; table = duckdb.from_parquet({path})"
        if parquet
        else f"import csv; rows = csv.DictReader(open({path}, encoding='utf-8', newline=''))"
    )
    return found | {"statement": chosen.statement, "open_with": opens}


__all__ = ["route"]
