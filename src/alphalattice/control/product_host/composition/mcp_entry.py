"""Installed MCP entry with a private protocol descriptor."""

import os


def main() -> int:
    """Direct process stdout to diagnostics before loading the application."""
    descriptor = os.dup(1)
    try:
        os.dup2(2, 1)
        protocol = os.fdopen(descriptor, "w", encoding="utf-8", newline="\n")
    except BaseException:
        os.close(descriptor)
        raise
    with protocol:
        from alphalattice.interface.local_application.mcp_stdio import (  # lazy: after fd redirect
            run,
        )
        from alphalattice.interface.local_application.native_usage import (  # lazy: MCP dispatch
            native_host_scope,
        )

        from .entry import (  # lazy: startup diagnostics go to stderr
            _agent_host_profile,
            run_line,
            workspace_read_binding,
        )

        with native_host_scope(_agent_host_profile):
            return run(protocol, workspace_read_binding, run_line)


if __name__ == "__main__":
    raise SystemExit(main())
