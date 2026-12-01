#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Backward-compatible wrapper for plugin translation extraction."""

import sys

from picard.plugin3.translations import main


if __name__ == '__main__':
    sys.exit(main())
