"""Data and preparation request fields and their public descriptions."""

from typing import Literal

from pydantic import ConfigDict, Field

from alphalattice.kernel.identity import BLAKE3_PATTERN

from ..questions import PersonConfirmation
from .contracts import ProductName, RequestFieldModel


class RequestFields(RequestFieldModel):
    """Data preparation and update fields for their operations."""

    model_config = ConfigDict(use_attribute_docstrings=True)

    history_cursor: str | None = None
    """Where a list reads on: the `next_cursor` its previous page answered."""
    preparation_plan_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """The workspace preparation plan to confirm, by the hash its PLAN answered."""
    data_issue_case_token: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """The data issue, by the case token the issue list gave."""
    data_issue_evidence_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """The evidence the issue was shown with; an issue that moved is refused."""
    data_issue_option_id: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_-]{2,119}$")
    """The option chosen for the data issue, one of those it offered."""
    data_issue_option_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """The chosen option's hash as offered; a changed option is refused."""
    data_issue_grant_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """A person's recorded grant for a data decision, by its hash."""
    data_issue_symbol: str | None = Field(default=None, min_length=1, max_length=80)
    """The company whose current price exclusion the person takes back, by its symbol."""
    data_issue_quarantine_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """The exact standing exclusion selected from the issues list, when one was offered."""
    storage_plan_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """The storage clean-up plan to confirm, by the hash its PLAN answered."""
    source_name: str | None = Field(
        default=None, max_length=120, pattern=r"^[a-z][a-z0-9_-]*(\.[a-z0-9_-]+)*$"
    )
    """A data source of the workspace's own, by its name: plan the deletion of every row it
    brought, in place of the clean-up, or confirm that plan."""
    evidence_index_id: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """The Evidence retrieval index to rebuild, by the id the storage view listed."""
    input_pinned: bool | None = Field(default=None, strict=True)
    """true keeps the named evidence index from clean-up; false lets clean-up release it. A
    research input's version takes no pin (`storage.input_pin_retired`)."""
    update_plan_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """An update plan, by the hash its PLAN answered."""
    later_index_changes: bool | None = Field(default=None, strict=True)
    """true: the person's yes to this change covers the index's own later ones too, which the daily
    update then takes by itself, asking only about an unusual one."""
    table_names: str | None = Field(default=None, min_length=1, max_length=8192)
    """The companies, with commas between: for a table, symbols, or names as `data show` spells
    them (`NVDA, Coca-Cola`); for a preparation, 30 tickers or more of one other market
    (`0700.HK`)."""
    table_list: ProductName | None = Field(default=None, min_length=1, max_length=60)
    """The companies of the table by their index list as it is today: SP500, NASDAQ100, DJIA."""
    table_fields: str | None = Field(default=None, min_length=1, max_length=512)
    """The table's columns, with commas between, of `price` and `company` as `data show` lists
    them; every number of a day when absent. Symbol and day always stand first."""
    table_format: Literal["csv", "parquet"] | None = None
    """`csv`, which any Python and any spreadsheet opens, when absent; or `parquet`."""
    storage_cap_bytes: str | None = Field(default=None, min_length=1, max_length=32)
    """`auto`, or a positive whole byte cap for managed writes; changes no result identity."""
    backup_generations_kept: int | None = Field(default=None, ge=1, le=100, strict=True)
    """How many backup generations to keep: seven unless a request keeps another count."""
    person_confirmation: PersonConfirmation | None = None
    """The person's yes to this decision, asked in one line and relayed whole: `--person-said`
    their words and `--asked` your question, which the client binds to this request. Only a
    person's decision takes it, once."""
