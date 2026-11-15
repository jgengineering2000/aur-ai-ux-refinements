#!/usr/bin/env -S python3 -S
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Jonathan George
"""focus: the hook and CLI entry. The code is focus_hook.py beside this file (sys.path[0], symlinks resolved), imported
so the interpreter's own bytecode cache serves it: a script run directly is compiled on every call. Help: focus.py --help."""
import sys

import focus_hook

if __name__ == "__main__":
    sys.exit(focus_hook.main())
