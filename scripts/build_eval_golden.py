#!/usr/bin/env python3
"""Regenerate the committed retrieval evaluation fixture and golden query set."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVAL_DIR = ROOT / "tests" / "eval"
FIXTURE = EVAL_DIR / "fixtures" / "handbook.md"
GOLDEN = EVAL_DIR / "golden.json"

TOPICS = [
    "Refunds",
    "Invoices",
    "Shipping",
    "Onboarding",
    "Access",
    "Backups",
    "Encryption",
    "Retention",
    "Payroll",
    "Travel",
    "Warranty",
    "Support",
    "Provisioning",
    "Monitoring",
    "Incident",
    "Vendor",
    "Licensing",
    "Training",
    "Billing",
    "Compliance",
]


def build() -> tuple[str, list[dict]]:
    lines = ["# Operations Handbook", ""]
    queries: list[dict] = []
    query_counter = 0

    for idx, topic in enumerate(TOPICS, start=1):
        code = f"TX{idx:02d}"
        days = 5 + (idx % 7)
        heading = f"Policy {idx:02d}: {topic}"
        sentences = [
            f"The {topic} standard requires {code} approval within {days} days.",
            f"For {topic}, customers must submit form {code} before the review window closes.",
            f"The {topic} team archives records using code {code} for auditing.",
            f"Any {topic} exception needs manager sign-off and reference {code}.",
            f"The {topic} escalation path resolves disputes in {days} business days.",
        ]
        query_texts = [
            f"{topic} {code} approval within {days} days",
            f"{topic} submit form {code} review window closes",
            f"{topic} archives records code {code} auditing",
            f"{topic} exception manager sign-off reference {code}",
            f"{topic} escalation path disputes {days} business days",
        ]

        lines.append(f"## {heading}")
        lines.extend(sentences)
        lines.append("")

        for sentence, query in zip(sentences, query_texts, strict=True):
            query_counter += 1
            queries.append(
                {
                    "id": f"q{query_counter:03d}",
                    "query": query,
                    "answerable": True,
                    "section": heading,
                    "expected_span": sentence,
                }
            )

    nonsense = [
        "zebrafish xylophone quokka nimbus",
        "obsidian tangerine velociraptor lattice",
        "cobalt marmalade phosphor zephyr",
        "quasar tapioca monocle fjord",
        "saffron beacon plinth kestrel",
        "umber compass thistle nimbus",
        "vortex caper gantry pelican",
        "wombat cipher saffron quill",
        "yonder marlin basalt quokka",
        "zircon pewter almond nimbus",
    ]
    for i in range(20):
        query_counter += 1
        queries.append(
            {
                "id": f"q{query_counter:03d}",
                "query": f"{nonsense[i % len(nonsense)]} variant {i}",
                "answerable": False,
                "section": None,
                "expected_span": None,
            }
        )

    return "\n".join(lines).rstrip() + "\n", queries


def main() -> None:
    fixture_text, queries = build()
    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    FIXTURE.write_text(fixture_text, encoding="utf-8")
    GOLDEN.write_text(
        json.dumps(
            {
                "description": "Golden retrieval queries for doc-nexus eval harness.",
                "fixture": "tests/eval/fixtures/handbook.md",
                "queries": queries,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {FIXTURE} and {GOLDEN} ({len(queries)} queries)")


if __name__ == "__main__":
    main()
