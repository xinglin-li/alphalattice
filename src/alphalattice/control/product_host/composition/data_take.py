"""A whole table of the market's data taken to one file, for the agent's own scripts.

It is asked as a SELECT, as `data ask` takes one, or by names or a list, fields and days, from
which `register_asked` writes the SELECT the answer shows. Either way the statements' own process
writes the file (`history.take_table`).
"""

from __future__ import annotations

from collections.abc import Sequence
from functools import cache, partial
from typing import TYPE_CHECKING, Any

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition.data_question import (
    QuestionHost,
    bring,
    factors_here,
    holdout_query_notice,
    lay_filings,
    needed,
    refused_in_words,
    said_once,
    told,
)
from alphalattice.control.product_host.composition.named_courses import register
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.research_authoring.feature_activations import (
    workspace_feature_catalog,
)
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.calls import record_price_read
from alphalattice.foundation.data_layer.register_asked import TableAsked, nearest, table_select
from alphalattice.foundation.data_layer.sql_read import price_days
from alphalattice.foundation.market_data_ops.runtime.asked_names import one_question
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.kernel.telemetry import resolved_input
from alphalattice.protocols.plugin_contract.readers import NotHeld
from alphalattice.protocols.plugin_contract.tool import Lack, told_lack

if TYPE_CHECKING:
    from .operation_route_families import WorkspaceOperationCall


@one_question()
def route(call: WorkspaceOperationCall[QuestionHost]) -> dict[str, Any]:
    """Take the table a request asks for, or say what to change."""
    request, operations = call.request, call.operations
    # One telling serves every read of this take.
    waits = cache(partial(told, operations, request.sql or ""))
    factors = cache(factors_here(operations))

    def read(statement: str) -> dict[str, Any]:
        found = history.read_sql(statement=statement, waits=waits, factors=factors)
        if found is None:
            raise DataError("the history is not open", code="data_layer.history_unavailable")
        return found

    def column(statement: str) -> list[str]:
        return [row[0] for row in read(statement)["rows"]]

    lacks: list[Lack] = []
    uses: list[Any] = []

    def unknown(name: str) -> NotHeld:
        companies = register(read)
        stand = {one.symbol.casefold(): one.symbol for one in companies}
        stand |= {one.name.casefold(): one.symbol for one in companies if one.name}
        near = nearest(name.casefold(), stand)
        return NotHeld("data_take.name_unknown", asked=name, nearest=near)

    def symbols(names: Sequence[str]) -> tuple[str, ...]:
        """Each company's symbol today, its missing prices brought as a tool's are; one that
        nothing stands of is left out and told."""
        found = bring(names, operations, call.caller, unknown)
        lacks.extend(one.lack for one in found.values() if one.lack)
        uses.extend(one.network_use for one in found.values())
        stand = [
            str(one.symbol) for one in found.values() if one.first is not None or one.lack is None
        ]
        if not stand:
            name = next(iter(found))
            raise needed(name, lacks[0], lacks)
        return tuple(dict.fromkeys(stand))

    asked = TableAsked(
        statement=request.sql,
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
            symbols=symbols,
            lists=lambda: column("SELECT DISTINCT list FROM member ORDER BY list"),
            factors=lambda: (
                workspace_feature_catalog(operations.workspace_session.workspace).factor_ids
            ),
        )
        if chosen.listed is not None:
            resolved_input("table_list", asked.listed, chosen.listed)
        if chosen.statement == asked.statement:  # a table of prices asks for no past list
            lay_filings(chosen.statement, call.caller)
        found = history.take_table(
            statement=chosen.statement,
            parquet=parquet,
            waits=waits,
            factors=factors,
            requested=chosen.requested,
        )
    except NotHeld as error:
        why = public_failure(error, "data_take.name_unknown")
        return {**refused(why), **error.said, **said_once(uses)}
    except DataError as error:
        body = refused_in_words(error)
        if error.failure.code in {"experience.sql_too_long", "experience.sql_too_large"}:
            body["detail"] += " Name fewer days or columns; nothing of the file is left."
        return body | said_once(uses)
    if found is None:
        return refused("experience.history_unavailable")
    days = chosen.price_days
    if asked.statement is not None:
        resolved_input("sql", asked.statement, chosen.statement)
        days = price_days(chosen.statement)
    record_price_read(days)
    if warning := holdout_query_notice(days, operations, call.caller):
        found["notes"] = [warning, *found["notes"]]
    path = repr(found["file"])
    opens = (
        f"import duckdb; table = duckdb.from_parquet({path})"
        if parquet
        else f"import csv; rows = csv.DictReader(open({path}, encoding='utf-8', newline=''))"
    )
    told_lacks = {"lacks": [told_lack(one) for one in lacks]} if lacks else {}
    told_uses = said_once(uses)
    return found | {"statement": chosen.statement, "open_with": opens} | told_lacks | told_uses


__all__ = ["route"]
