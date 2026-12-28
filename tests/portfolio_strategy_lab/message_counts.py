"""The same counted-message cases run in the Python and Workbench readers."""

COUNT_CASES = [
    ("workbench.page.tries_since_days", {"n": 0}, "0 sessions", "0 个交易日"),
    ("workbench.page.tries_since_days", {"n": 1}, "1 session", "1 个交易日"),
    ("workbench.page.tries_since_days", {"n": 2}, "2 sessions", "2 个交易日"),
    ("workbench.page.tries_since_days", {"n": 1000}, "1000 sessions", "1000 个交易日"),
    ("workbench.page.tries_since_days", {"n": "1,000"}, "1,000 sessions", "1,000 个交易日"),
    ("workbench.page.tries_since_days", {"n": "1"}, "1 session", "1 个交易日"),
    ("workbench.page.tries_since_days", {"n": "one"}, "one session", "one 个交易日"),
    ("workbench.page.loaded_count", {"n": 1, "all": 2}, "1 of 2 companies", "1 / 2 家"),
    ("workbench.page.loaded_count", {"n": 1, "all": 1}, "1 of 1 company", "1 / 1 家"),
    (
        "report.later_some",
        {"count": 1, "total": 3},
        "Out of 3 reviewed, 1 finding uses a later filing",
        "3 条发现中有 1 条引用更晚的公告",
    ),
    (
        "report.later_some",
        {"count": 3, "total": 3},
        "Out of 3 reviewed, 3 findings use later filings",
        "3 条发现中有 3 条引用更晚的公告",
    ),
    (
        "workbench.page.review_rows_delivered",
        {"d": 1, "n": 1},
        "1 of 1 row delivered",
        "1 行中已交付 1 行",
    ),
    (
        "workbench.page.review_issuers_with_document",
        {"n": 1, "w": 1},
        "1 of 1 issuer holds a document",
        "1 家发行人中 1 家持有文件",
    ),
    (
        "workbench.page.review_issuers_with_source",
        {"n": 1, "w": 1},
        "1 of 1 issuer holds a source",
        "1 个发行人中 1 个持有来源",
    ),
    ("workbench.page.ago_day", {"n": 1}, "yesterday", "昨天"),
    ("workbench.page.ago_day", {"n": 2}, "2 days ago", "2 天前"),
]
KEPT_COUNT_SENTENCE = "1 sessions"
