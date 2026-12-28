"""The running book of a strategy's file: which judged bytes run, and what they opened with."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal, Self

from pydantic import Field

from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    PortfolioEntryBook,
    PortfolioUpdatePublication,
    RunningBook,
    reindex_entry_book,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_day import (
    FileDayAnswer,
    Learnt,
    NoAnswer,
)
from alphalattice.kernel.identity import BLAKE3_PATTERN


class PortfolioFileCheckpoint(RunningBook):
    """A file's starting state, beside `PortfolioDecisionCheckpoint` and of another kind.

    It names no model, because there is none: a reader that needs one meets this kind, never a
    model's checkpoint with its fields left empty.
    """

    kind: Literal["PortfolioFileCheckpoint"] = "PortfolioFileCheckpoint"
    activated_at: datetime
    strategy_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    """What a person reads."""
    file_hash: str = Field(pattern=BLAKE3_PATTERN)
    """The judged bytes, which the workspace keeps."""
    entry: str = Field(min_length=1)
    """The try they were judged under. A day that runs adds none."""
    opening_hash: str = Field(pattern=BLAKE3_PATTERN)
    """The judge's run whose last book opens this one."""
    universe: str = Field(min_length=1)
    parts: int = Field(ge=1)
    ranks_across: bool = Field(default=False, exclude_if=lambda value: not value)
    """Whether it was judged with its names ranked across the whole list it names, and not inside
    their industries: its days are given to it so."""
    largest_name: float = Field(gt=0, le=1)
    ordered_listing_ids: tuple[str, ...] = Field(min_length=1)
    listing_labels: tuple[str, ...]
    initial_book: PortfolioEntryBook
    learned: Learnt | None = None
    """What a file that learns had learned by then; None for one that does not."""
    source_hashes: tuple[str, ...] = Field(min_length=1)
    lineage_root_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    previous_checkpoint_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)

    def model_post_init(self, context: object) -> None:
        """Require the file's own number of parts, each with its cash, on one axis of names: a
        model's book, or one of other parts, opens nothing here."""
        axis, book = self.ordered_listing_ids, self.initial_book
        if (
            axis != tuple(sorted(set(axis)))
            or len(self.listing_labels) != len(axis)
            or len(book.weights) != len(axis)
            or len(book.part_cash) != self.parts
            or self.activated_at.utcoffset() is None
        ):
            raise ValueError("portfolio_update.file_checkpoint_invalid")

    @property
    def strategy(self) -> str:
        """The strategy its file became when it was put to run."""
        return self.strategy_id

    @property
    def runs_bytes(self) -> str:
        """The judged file."""
        return self.file_hash

    @property
    def decides(self) -> tuple[date, date]:
        """From its first entry on: no model ends it."""
        return self.initial_book.schedule.entry_session, date.max

    def runs(self, day: FileDayAnswer, *, position: int) -> bool:
        """Whether `day` is this file's own answer for the part due at `position`, on its axis.

        Args:
            day: A sealed answer.
            position: The day's place since the book was empty, which was place zero.
        """
        return (
            (day.file_hash, day.entry) == (self.file_hash, self.entry)
            and day.part == position % self.parts
            and day.listings <= set(self.ordered_listing_ids)
            and (day.learned is None) == (self.learned is None)
        )

    def learned_by(self, before: object) -> Learnt | None:
        """What the file had learned by the day after `before`, the day's input the last
        publication holds: what this file was asked with then, else what this book opened with."""
        its_own = (self.file_hash, self.entry)
        if isinstance(before, FileDayAnswer) and (before.file_hash, before.entry) == its_own:
            return before.learned
        return self.learned

    def on_todays_names(self, labels: Mapping[str, str], *, source_hash: str) -> Self:
        """This running book on an axis that also has `labels`' names, or itself when it has them.

        Args:
            labels: The list's names today, each with its symbol.
            source_hash: The version of the list they come from.

        Returns:
            The same line's next checkpoint; what is held does not change.
        """
        before = self.ordered_listing_ids
        axis = tuple(sorted({*before, *labels}))
        if axis == before:
            return self
        symbols = dict(zip(before, self.listing_labels, strict=True)) | dict(labels)
        fields = {name: getattr(self, name) for name in type(self).model_fields}
        return type(self).create(
            **fields
            | {
                "ordered_listing_ids": axis,
                "listing_labels": tuple(symbols[name] for name in axis),
                "initial_book": reindex_entry_book(self.initial_book, before, axis),
                "source_hashes": (self.content_hash, source_hash),
                "lineage_root_hash": self.history_hash,
                "previous_checkpoint_hash": self.content_hash,
            }
        )


@dataclass(frozen=True, slots=True)
class OldAnswer:
    """What a file's book stands on once its file has stopped answering."""

    sessions: int
    """How many sessions in a row it gave no answer."""
    since: date
    """The first of them."""
    answered: date | None
    """The session whose answer the book still holds; None when it is the judged run's last."""
    cause: NoAnswer
    """What the file did wrong on the last of them."""


def old_answer(
    running: RunningBook, newest_first: Iterable[PortfolioUpdatePublication]
) -> OldAnswer | None:
    """What a file's book stands on when its last session had no answer, else None; a model's book
    has none, and none of its publications is read for it.

    Args:
        running: The checkpoint the book runs on, which says whether a file decides it.
        newest_first: Its publications back from the one that is read, taken only as far as the
            file's last answer.
    """
    if not isinstance(running, PortfolioFileCheckpoint):
        return None
    unanswered: list[tuple[date, NoAnswer]] = []
    answered: date | None = None
    for value in newest_first:
        if (proposal := value.pending_proposal) is None:
            continue
        day = proposal.input
        assert isinstance(day, FileDayAnswer)  # a file's book is decided by nothing else
        formed = proposal.schedule.formation_session
        if unanswered and unanswered[-1][0] == formed:
            continue  # published again
        if day.no_answer is None:
            answered = formed
            break
        unanswered.append((formed, day.no_answer))
    if not unanswered:
        return None
    return OldAnswer(
        sessions=len(unanswered),
        since=unanswered[-1][0],
        answered=answered,
        cause=unanswered[0][1],
    )


__all__ = ["OldAnswer", "PortfolioFileCheckpoint", "old_answer"]
