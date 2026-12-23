"""Runs every claim through the AI step and the policy step."""

import hashlib
import logging
import re
from collections import defaultdict
from pathlib import Path
from typing import Protocol

from pipeline.ai import AnalysisError
from pipeline.loader import Policy
from pipeline.models import Claim, Decision, DocumentAnalysis, Result
from pipeline.pdf_check import total_is_printed
from pipeline.rules import decide, money

log = logging.getLogger(__name__)


class Analyzer(Protocol):
    def analyze(self, claim: Claim, pdf: bytes) -> DocumentAnalysis: ...


def run(
    claims: list[Claim], documents_dir: Path, policy: Policy, analyzer: Analyzer
) -> list[Result]:
    pdfs: dict[str, bytes] = {}
    analyses: dict[str, DocumentAnalysis] = {}
    failures: dict[str, str] = {}

    for number, claim in enumerate(claims, start=1):
        log.info("[%d/%d] claim %s, %s", number, len(claims), claim.id, claim.document)
        try:
            pdfs[claim.id] = (documents_dir / Path(claim.document).name).read_bytes()
            analyses[claim.id] = analyzer.analyze(claim, pdfs[claim.id])
        except OSError:
            failures[claim.id] = f"the document {claim.document or '(none)'} could not be opened"
        except AnalysisError as error:
            failures[claim.id] = f"the AI could not process the document ({error})"

    # Duplicates can only be found once all documents have been read.
    duplicates = find_duplicates(pdfs, analyses)
    results = []
    for claim in claims:
        if claim.id in failures:
            log.warning("claim %s: %s", claim.id, failures[claim.id])
            results.append(_unprocessed(claim, failures[claim.id]))
            continue
        analysis = analyses[claim.id]
        results.append(
            decide(
                claim,
                analysis,
                policy,
                duplicate_ids=duplicates.get(claim.id, []),
                total_printed=total_is_printed(pdfs[claim.id], money(analysis.total)),
            )
        )
    return results


def find_duplicates(
    pdfs: dict[str, bytes], analyses: dict[str, DocumentAnalysis]
) -> dict[str, list[str]]:
    """Map each claim id to the other claims with the same file, or with a different
    file (such as a second scan) showing the same vendor, number and total."""
    groups: dict[object, set[str]] = defaultdict(set)
    for claim_id, pdf in pdfs.items():
        groups[hashlib.sha256(pdf).hexdigest()].add(claim_id)
    for claim_id, analysis in analyses.items():
        number = _normalize(analysis.document_number)
        if number:
            groups[(_normalize(analysis.vendor), number, money(analysis.total))].add(claim_id)

    return {
        claim_id: sorted(
            {other for group in groups.values() if claim_id in group for other in group}
            - {claim_id}
        )
        for claim_id in pdfs
    }


def _unprocessed(claim: Claim, problem: str) -> Result:
    return Result(
        id=claim.id,
        category="other",
        amount_eur=claim.amount_eur or money(0),
        decision=Decision.MANUAL_REVIEW,
        reasoning=f"Not processed automatically: {problem}; the amount shown is the claimed one. "
        "Reviewer should check the whole claim by hand.",
    )


def _normalize(text: str) -> str:
    return re.sub(r"\W", "", text).casefold()
