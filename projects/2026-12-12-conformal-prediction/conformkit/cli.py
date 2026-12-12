"""Command-line entry point (commands are added in a later step)."""

import argparse


def build_parser() -> argparse.ArgumentParser:
    return argparse.ArgumentParser(prog="conformkit", description=__doc__)


def main(argv=None) -> int:
    build_parser().parse_args(argv)
    return 0
