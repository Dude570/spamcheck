"""Allow running SpamCheck with: python3 -m spamcheck"""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
