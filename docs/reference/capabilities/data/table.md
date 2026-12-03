# alphalattice.capabilities.data.table
Date: 2026-11-29

Removed in 0.2.10. Onboarding no longer builds a row table to check its daily bars: it reads each chunk's bars as Arrow columns and checks them with [`diagnose_daily_table`](quality.md) in `alphalattice.capabilities.data.quality`.
