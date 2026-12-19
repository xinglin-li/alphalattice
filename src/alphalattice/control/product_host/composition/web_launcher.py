"""Run the Local Web Host at its installed process entry."""

if __name__ == "__main__":
    from runpy import run_module

    run_module("alphalattice.control.product_host.serving", run_name="__main__", alter_sys=True)
