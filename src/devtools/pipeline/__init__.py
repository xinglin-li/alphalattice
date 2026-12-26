"""The delivery pipeline: its one definition (config/pipeline.toml), its stages and their rows."""

USER_SCRIPTS = frozenset(
    {
        "bind_local_web_data_workspace.py",
        "bind_local_web_research_inputs.py",
        "build_local_web_ui.py",
        "create_gpu_environment.py",
        "create_retrieval_environment.py",
        "install_retrieval_pack.py",
        "materialize_claude_host.py",
        "materialize_evidence_cro_authority.py",
        "model_sandbox.py",
        "native_research.py",
        "publish_simple_signed_score.py",
        "run_alphalattice.py",
        "run_canonical_alpha_development.py",
        "run_current_universe_onboarding.py",
        "run_factor_research_pipeline.py",
        "run_feature_observation_clock_panel.py",
        "run_full_universe_whitelist.py",
        "run_local_portfolio_web.py",
        "run_monthly_alpha_refit_research.py",
        "run_public_portfolio_research.py",
        "run_research_experiment.py",
        "run_sector_research_development.py",
        "subset_chinese_font.py",
        "u0_probe.py",
        "playwright.ps1",
    }
)
