import argparse

from duration import parse_duration

ap = argparse.ArgumentParser(description="Convert durations to seconds")
ap.add_argument("durations", nargs="+")
args = ap.parse_args()
# TODO: print each one
