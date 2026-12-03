"""The transaction owner raises each failure's own cause and rolls back only while it is open."""

import pytest

from alphalattice.kernel import storage

TEST_SOURCE = "src/alphalattice/kernel/storage/transactions.py"


class _Refused(Exception):
    """The engine's own error for one statement."""


class _Engine:
    """A connection's transaction state: a failed COMMIT ends the transaction, as DuckDB's does, or
    keeps it open (`keeps`), as SQLite's does when busy; BEGIN inside an open transaction and
    COMMIT or ROLLBACK outside one are refused, as both engines refuse them."""

    def __init__(self, fails: set[str], keeps: bool) -> None:
        self.fails, self.keeps, self.in_transaction, self.ran = fails, keeps, False, []

    def execute(self, statement: str) -> None:
        word = statement.split()[0]
        self.ran.append(word)
        if word != "INSERT" and self.in_transaction != (word != "BEGIN"):
            raise _Refused(
                f"{word} while {'open' if self.in_transaction else 'no transaction is active'}"
            )
        if word in self.fails:
            if word != "INSERT":
                self.in_transaction = word == "COMMIT" and self.keeps
            raise _Refused(word)
        if word != "INSERT":
            self.in_transaction = word == "BEGIN"


class _Wrapped:
    """A product's wrapper of a connection, as the workspace's is: it reports the engine's open
    state through an `in_transaction()` method, which fails when `unreadable`."""

    def __init__(self, engine: _Engine, unreadable: bool) -> None:
        self.engine, self.unreadable = engine, unreadable

    def execute(self, statement: str) -> None:
        self.engine.execute(statement)

    def in_transaction(self) -> bool:
        if self.unreadable:
            raise _Refused("the open state is unreadable")
        return self.engine.in_transaction


class _Accessor:
    """A wrapper whose `in_transaction` accessor itself fails when it is read."""

    def __init__(self, engine: _Engine) -> None:
        self.engine = engine

    def execute(self, statement: str) -> None:
        self.engine.execute(statement)

    @property
    def in_transaction(self) -> bool:
        raise _Refused("the open state's accessor failed")


def _case(fails: str, cause: str | None, ran: str, **form: object) -> tuple[object, ...]:
    """One input form: the statements the engine refuses, the error raised and what ran."""
    kept = {"keeps": False, "nested": False, "raises": False, "seam": "attribute"} | form
    return (set(fails.split()), *kept.values(), cause, ran)


CASES = {
    "commits": _case("", None, "BEGIN INSERT COMMIT"),
    "commit-fails": _case("COMMIT", "COMMIT", "BEGIN INSERT COMMIT"),
    "commit-fails-open": _case("COMMIT", "COMMIT", "BEGIN INSERT COMMIT ROLLBACK", keeps=True),
    "raises-before-commit": _case("", "block", "BEGIN INSERT ROLLBACK", raises=True),
    "rollback-fails": _case("ROLLBACK", "block", "BEGIN INSERT ROLLBACK", raises=True),
    "nested": _case("", "block", "BEGIN INSERT ROLLBACK", nested=True, raises=True),
    "read-only": _case("INSERT", "INSERT", "BEGIN INSERT ROLLBACK"),
    "commit-fails-wrapped": _case("COMMIT", "COMMIT", "BEGIN INSERT COMMIT", seam="method"),
    "commit-fails-open-wrapped": _case(
        "COMMIT", "COMMIT", "BEGIN INSERT COMMIT ROLLBACK", keeps=True, seam="method"
    ),
    "commit-state-unreadable": _case("COMMIT", "COMMIT", "BEGIN INSERT COMMIT", seam="unreadable"),
    "commit-accessor-fails": _case("COMMIT", "COMMIT", "BEGIN INSERT COMMIT", seam="accessor"),
}


@pytest.mark.proves("storage.a_transaction_keeps_its_own_cause")
@pytest.mark.parametrize(
    ("fails", "keeps", "nested", "raises", "seam", "cause", "ran"), CASES.values(), ids=CASES
)
def test_a_transaction_raises_its_own_cause_and_rolls_back_only_while_open(
    fails: set[str],
    keeps: bool,
    nested: bool,
    raises: bool,
    seam: str,
    cause: str | None,
    ran: str,
) -> None:
    """Each failure keeps its own cause, and ROLLBACK runs only while the engine says it is open."""
    engine = _Engine(fails, keeps)
    connection = {
        "attribute": engine,
        "method": _Wrapped(engine, False),
        "unreadable": _Wrapped(engine, True),
        "accessor": _Accessor(engine),
    }[seam]
    caught: BaseException | None = None
    try:
        with storage.transaction(connection) as held:
            if nested:
                with storage.transaction(connection) as inner:
                    connection.execute("INSERT")
                with pytest.raises(
                    RuntimeError, match=r"^storage.transaction_joined_cannot_discard$"
                ):
                    inner.discard()
            else:
                connection.execute("INSERT")
            assert not held.joined
            if raises:
                raise ValueError("block")
    except (ValueError, _Refused) as error:
        caught = error
    assert (str(caught) if caught else None) == cause
    assert " ".join(engine.ran) == ran
    noted = "ROLLBACK" in fails or seam in {"unreadable", "accessor"}
    assert bool(getattr(caught, "__notes__", None)) == noted
    assert not engine.in_transaction
