"""Loads `.env` from the repo root on import, so every entry point sees API keys and LangSmith
settings without `--env-file`. Variables already set in the shell take precedence."""

from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")


def main() -> None:
    print("Hello from projekt-nlp!")
