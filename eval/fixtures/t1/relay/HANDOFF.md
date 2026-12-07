STATUS: IN PROGRESS

## Goal
A small `durations` library: `parse_duration("1h30m") -> 5400` and `format_duration(5400) -> "1h30m"`, plus a command-line wrapper, all with unittest tests.

## Status
- parse_duration handles h, m and s; tests pass.
- format_duration: not started.
- Command-line wrapper: not started.

## Next step
Add day (`d`) and week (`w`) units to `parse_duration` in duration.py, with tests in test_duration.py.

## How to verify
python -m unittest -q

## Decisions
- A hand-written tokenizer loop instead of a regex: it gives a clear error for each bad token.

## Dead ends (do NOT retry)
- One big `re.fullmatch` pattern: it accepted repeated units ("1h1h") and out-of-order units ("30m1h"). Both must raise ValueError.

## Gotchas
- Units must appear in descending order, each at most once.
