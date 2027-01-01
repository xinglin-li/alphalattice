"""Persistent storage sessions and objects: every DuckDB open of this process, through one port.

`port` holds the injected driver, counts each instance open by its target, keeps the process's one
in-memory instance whose cursors serve the short in-memory computations, keeps each data root's
table schemas until that root's writer revision changes, lets its owners give up a file that is
read or replaced outside the engine, and runs the teardowns its owners register when the process
ends. The kernel imports only the standard library: the product's
DuckDB driver is installed from outside it, at each process's entry, and an open with none is
refused by name.
"""

from .port import (
    MEMORY,
    Driver,
    DriverMissing,
    StoragePort,
    TaskRelations,
    attaching,
    close,
    connect,
    cursor,
    drop,
    first,
    hold,
    host_lease_held,
    host_lease_path,
    install_driver,
    lock_byte,
    memory,
    on_outside,
    on_teardown,
    opens,
    outside,
    raw_relation,
    schema,
)
from .transactions import Transaction, transaction

__all__ = [
    "MEMORY",
    "Driver",
    "DriverMissing",
    "StoragePort",
    "TaskRelations",
    "Transaction",
    "attaching",
    "close",
    "connect",
    "cursor",
    "drop",
    "first",
    "hold",
    "host_lease_held",
    "host_lease_path",
    "install_driver",
    "lock_byte",
    "memory",
    "on_outside",
    "on_teardown",
    "opens",
    "outside",
    "raw_relation",
    "schema",
    "transaction",
]
