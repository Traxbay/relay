"""Count lines, words and characters, like a tiny wc."""
import sys


def count(text):
    return {"lines": text.count("\n"), "words": len(text.split()), "chars": len(text)}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    text = open(argv[0], encoding="utf-8").read() if argv else sys.stdin.read()
    c = count(text)
    print(c["lines"], c["words"], c["chars"])


if __name__ == "__main__":
    main()
