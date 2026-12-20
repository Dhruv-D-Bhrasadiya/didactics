import argparse
from agents.pipeline import execute_full_pipeline


def main():
    parser = argparse.ArgumentParser(
        description="Generate a full LeetCode explanation & Manim video using LangChain + Gemini."
    )
    parser.add_argument("problem_number", type=int, help="LeetCode problem number (e.g., 142)")
    parser.add_argument(
        "--lang",
        type=str,
        default="python",
        choices=["python", "java", "c", "c++", "javascript"],
        help="Target programming language for solutions (default: python)",
    )
    parser.add_argument(
        "--quality",
        choices=["ql", "qm", "qh", "qk"],
        default="qh",
        help="Manim render quality (default: high)",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=3,
        help="Maximum solver-validation and animation-review attempts (default: 3)",
    )
    args = parser.parse_args()

    artifacts = execute_full_pipeline(
        args.problem_number,
        language=args.lang,
        quality=args.quality,
        max_retries=args.max_retries,
    )
    print("\nPipeline Complete! Generated Artifacts:")
    for k, v in artifacts.items():
        print(f" - {k}: {v}")


if __name__ == "__main__":
    main()
