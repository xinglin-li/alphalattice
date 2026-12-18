"""Pool cited findings against the answer key and name uncovered findings."""

from __future__ import annotations


def citations(finding: dict) -> tuple:
    return (*finding["supporting_span_handles"], *finding["contradicting_span_handles"])


def fraction(hits: int, total: int) -> dict:
    return {"hits": hits, "total": total, "rate": hits / total if total else None}


def _cited_excerpts(finding: dict, proved: dict) -> list[dict]:
    return [
        {"relation": relation, "excerpt": proved.get(handle, {}).get("excerpt")}
        for relation in ("supporting", "contradicting")
        for handle in finding[f"{relation}_span_handles"]
    ]


def precision_input(publication: str, unadjudicated: list[dict], adverse, proved) -> dict:
    """Project just the named publication's unadjudicated findings and cited excerpts."""
    findings = {row["finding_handle"]: row for row in adverse}
    cases = []
    for row in unadjudicated:
        finding = findings[row["finding_handle"]]
        cases.append(
            {
                "issuer": row["issuer"],
                "finding_handle": row["finding_handle"],
                "claim": finding["summary"],
                "spans": _cited_excerpts(finding, proved),
            }
        )
    return {"publication_hash": publication, "clean_findings": cases}


def pooled_precision(
    adverse,
    proved,
    planted,
    judgments,
    *,
    cites_plant,
):
    """Count key-covered findings and retain every uncovered finding by issuer."""
    correct = false = 0
    unadjudicated = []
    for finding in adverse:
        cited = [proved.get(handle) or {"span_handle": handle} for handle in citations(finding)]
        for issuer in sorted(set(finding["affected_entities"])):
            finding_handle = finding["finding_handle"]
            if any(cites_plant(plant, issuer, cited) for plant in planted.get(issuer, ())):
                correct += 1
                continue
            verdicts = {
                judgment["verdict"]
                for span in cited
                if span.get("entity_id") == issuer
                and span.get("start_line") is not None
                and span.get("end_line") is not None
                for judgment in judgments.get((issuer, span.get("revision_label")), ())
                if judgment["start_line"] <= span["end_line"]
                and span["start_line"] <= judgment["end_line"]
            }
            if "REAL" in verdicts:
                if len(verdicts) > 1:
                    raise ValueError("quality.adjudication_conflict")
                correct += 1
            elif verdicts:
                false += 1
            else:
                unadjudicated.append(
                    {
                        "issuer": issuer,
                        "finding_handle": finding_handle,
                        "claim": finding["summary"],
                        "verdict": "UNADJUDICATED",
                        "cited_spans": [
                            {
                                "span_handle": span["span_handle"],
                                "document": span.get("revision_label"),
                                "start_line": span.get("start_line"),
                                "end_line": span.get("end_line"),
                            }
                            for span in cited
                        ],
                    }
                )
    measure = fraction(correct, correct + false) | dict(
        correct=correct, false=false, unadjudicated=len(unadjudicated)
    )
    return measure, unadjudicated
