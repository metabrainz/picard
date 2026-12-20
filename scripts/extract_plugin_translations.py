#!/usr/bin/env python3
"""Backward-compatible wrapper for plugin translation extraction."""

import sys

from picard.cli import build_root_parser


if __name__ == '__main__':
    args = build_root_parser().parse_args(['plugins', 'translations', 'extract', *sys.argv[1:]])
    sys.exit(args.run_command(args))
