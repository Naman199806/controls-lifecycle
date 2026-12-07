"""Catalog bootstrap: seed lifecycle facts for common parts, every one through human review.

    python -m scripts.catalog_bootstrap --vendor rockwell --limit 20            # dry run: plan + cost
    python -m scripts.catalog_bootstrap --vendor rockwell --limit 20 \
        --max-spend-usd 2 --yes-spend                                          # real, capped batch

Runbook: docs/runbooks/catalog-bootstrap.md. Nothing here writes the shared catalog: each result
becomes an ``extraction`` proposal (quote + source) in the review queue via the worker's
``refresh_lifecycle_into_review`` job.
"""
