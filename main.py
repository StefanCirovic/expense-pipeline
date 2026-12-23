"""Command line entry point: python main.py"""

import argparse
import logging
import os
import sys
from collections import Counter
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types

from pipeline.ai import GeminiAnalyzer, RateLimiter, ServiceUnavailable
from pipeline.loader import load_claims, load_policy, save_results
from pipeline.runner import run

ROOT = Path(__file__).parent
DEFAULT_MODEL = "gemini-flash-lite-latest"
DEFAULT_RPM = 12  # below the free limit of about 15 requests per minute
REQUEST_TIMEOUT_MS = 90_000


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Review expense claims with AI.")
    parser.add_argument("--claims", type=Path, default=ROOT / "data/claims.csv")
    parser.add_argument("--documents", type=Path, default=ROOT / "data/documents")
    parser.add_argument("--policy", type=Path, default=ROOT / "policy.toml")
    parser.add_argument("--output", type=Path, default=ROOT / "results.csv")
    parser.add_argument("--no-cache", action="store_true", help="ask the AI again for every claim")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    logging.getLogger("pipeline").setLevel(logging.INFO)
    load_dotenv(ROOT / ".env")

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        print("GEMINI_API_KEY is not set. Copy .env.example to .env and add your key.")
        return 1

    policy = load_policy(args.policy)
    analyzer = GeminiAnalyzer(
        client=genai.Client(
            api_key=api_key,
            # The -latest model names exist only in v1beta.
            http_options=types.HttpOptions(api_version="v1beta", timeout=REQUEST_TIMEOUT_MS),
        ),
        model=os.getenv("GEMINI_MODEL") or DEFAULT_MODEL,
        policy=policy,
        limiter=RateLimiter(float(os.getenv("GEMINI_RPM") or DEFAULT_RPM)),
        cache_dir=None if args.no_cache else ROOT / ".cache",
    )
    try:
        results = run(load_claims(args.claims), args.documents, policy, analyzer)
    except ServiceUnavailable as error:
        print(f"\nStopped, the AI service cannot be used: {error}")
        print(
            "results.csv was not changed. Finished claims are cached, so the next run continues from here."
        )
        return 1

    save_results(args.output, results)
    counts = Counter(result.decision for result in results)
    summary = ", ".join(f"{count} {decision}" for decision, count in counts.most_common())
    print(f"\nSaved {len(results)} results to {args.output} ({summary})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
