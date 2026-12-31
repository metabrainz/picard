# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2025 Philipp Wolfer
# Copyright (C) 2026 Laurent Monin
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License
# as published by the Free Software Foundation; either version 2
# of the License, or (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program; if not, see <https://www.gnu.org/licenses/>.


"""Colored terminal output for Picard CLI commands.

Provides structured output with optional ANSI color support, automatic
TTY detection, and semantic display methods for consistent formatting
across all CLI subcommands.
"""

import sys


class CliOutput:
    """Output wrapper for CLI commands with optional color support.

    Provides:
    - Basic output: print, info, success, error, warning, nl
    - Style helpers: bold, dim, italic, red, green, yellow, blue, magenta, cyan
    - Semantic display: d_name, d_version, d_url, d_path, d_command, etc.
    - User interaction: yesno prompts
    """

    # ANSI color codes - universal colors that work on both light and dark terminals
    RESET = '\033[0m'
    BOLD = '\033[1m'
    DIM = '\033[2m'
    ITALIC = '\033[3m'

    # Colors with good contrast on both light and dark backgrounds
    RED = '\033[31m'
    GREEN = '\033[32m'
    YELLOW = '\033[33m'
    BLUE = '\033[34m'
    MAGENTA = '\033[35m'
    CYAN = '\033[36m'

    def __init__(self, stdout=None, stderr=None, color=None):
        """Initialize output wrapper.

        Args:
            stdout: Output stream for normal messages (default: sys.stdout)
            stderr: Output stream for errors (default: sys.stderr)
            color: Enable color output. None = auto-detect from TTY,
                   True = force color, False = disable color.
        """
        self.stdout = stdout or sys.stdout
        self.stderr = stderr or sys.stderr
        # Auto-detect color support if not specified
        if color is None:
            self.color = hasattr(self.stdout, 'isatty') and self.stdout.isatty()
        else:
            self.color = color

    def _colorize(self, text, *codes):
        """Apply color codes to text if color is enabled."""
        if not self.color or not codes:
            return text
        return ''.join(codes) + str(text) + self.RESET

    # --- Basic output ---

    def print(self, msg=''):
        """Print normal output."""
        print(msg, file=self.stdout)

    def nl(self, count=1):
        """Print blank line(s)."""
        for _unused in range(count):
            print('', file=self.stdout)

    def success(self, msg):
        """Print success message with checkmark."""
        if self.color:
            print(f'{self.GREEN}✓{self.RESET} {msg}', file=self.stdout)
        else:
            print(f'✓ {msg}', file=self.stdout)

    def error(self, msg):
        """Print error message to stderr."""
        if self.color:
            print(f'{self.RED}✗{self.RESET} {msg}', file=self.stderr)
        else:
            print(f'✗ {msg}', file=self.stderr)

    def warning(self, msg):
        """Print warning message to stderr."""
        if self.color:
            print(f'{self.YELLOW}⚠{self.RESET} {msg}', file=self.stderr)
        else:
            print(f'⚠ {msg}', file=self.stderr)

    def info(self, msg):
        """Print info message with indent."""
        print(f'  {msg}', file=self.stdout)

    # --- Color helpers ---

    def bold(self, text):
        """Make text bold."""
        return self._colorize(text, self.BOLD)

    def dim(self, text):
        """Make text dim/gray."""
        return self._colorize(text, self.DIM)

    def italic(self, text):
        """Make text italic."""
        return self._colorize(text, self.ITALIC)

    def red(self, text):
        """Make text red."""
        return self._colorize(text, self.RED)

    def green(self, text):
        """Make text green."""
        return self._colorize(text, self.GREEN)

    def yellow(self, text):
        """Make text yellow."""
        return self._colorize(text, self.YELLOW)

    def blue(self, text):
        """Make text blue."""
        return self._colorize(text, self.BLUE)

    def magenta(self, text):
        """Make text magenta."""
        return self._colorize(text, self.MAGENTA)

    def cyan(self, text):
        """Make text cyan."""
        return self._colorize(text, self.CYAN)

    # --- Semantic display methods ---

    def d_id(self, identifier):
        """Display identifier (plugin_id, profile_id, etc.)."""
        return self._colorize(identifier, self.BOLD)

    def d_name(self, name):
        """Display human-readable name."""
        return self._colorize(name, self.BOLD)

    def d_version(self, version):
        """Display version number."""
        return self._colorize(version, self.CYAN)

    def d_status_enabled(self, text='enabled'):
        """Display enabled status."""
        return self._colorize(text, self.GREEN)

    def d_status_disabled(self, text='disabled'):
        """Display disabled status."""
        return self._colorize(text, self.DIM)

    def d_url(self, url):
        """Display URL."""
        return self._colorize(url, self.CYAN)

    def d_path(self, path):
        """Display file path."""
        return self._colorize(str(path), self.DIM)

    def d_arrow(self):
        """Display transition arrow (before → after)."""
        return self._colorize('→', self.YELLOW)

    def d_number(self, num):
        """Display important number."""
        return self._colorize(str(num), self.BOLD)

    def d_date(self, date):
        """Display date/time."""
        return self._colorize(date, self.DIM)

    def d_uuid(self, uuid):
        """Display a UUID (dim, not prominent)."""
        return self._colorize(uuid, self.DIM)

    def d_warning(self, text):
        """Display warning text in red."""
        return self._colorize(text, self.RED)

    def d_command(self, text):
        """Display a full command to copy/paste (e.g., picard-cli plugins install foo)."""
        return self._colorize(text, self.CYAN + self.BOLD)

    def d_option(self, text):
        """Display a CLI option/flag reference (e.g., --reinstall, --ref)."""
        return self._colorize(text, self.BOLD)

    # --- Semantic display methods for engine results ---

    def d_status_ok(self, text):
        """Display something done, matched or good (a status, a high score)."""
        return self._colorize(text, self.GREEN)

    def d_status_pending(self, text):
        """Display something pending or middling (a status, a middling score)."""
        return self._colorize(text, self.YELLOW)

    def d_status_failed(self, text):
        """Display something failed or bad (a status, a low score)."""
        return self._colorize(text, self.RED)

    def d_mb_entity(self, entity):
        """Display the type of a MusicBrainz entity (release, recording, ...)."""
        return self._colorize(entity, self.CYAN)

    def d_added(self, text):
        """Display added or new text (in a diff)."""
        return self._colorize(text, self.GREEN)

    def d_removed(self, text):
        """Display removed text (in a diff)."""
        return self._colorize(text, self.RED)

    def d_replaced(self, text):
        """Display the old value of a changed text (in a diff), as a plugin shows its old commit."""
        return self._colorize(text, self.DIM)

    def d_mark(self, mark):
        """Display the mark of the applied or current entry in a list."""
        return self._colorize(mark, self.GREEN + self.BOLD)

    def d_input_prompt(self, prompt):
        """Display the prompt of an interactive console."""
        return self._colorize(prompt, self.BOLD)

    def d_busy(self, text):
        """Display the busy indicator of a command that takes time."""
        return self._colorize(text, self.DIM)

    # --- User interaction ---

    def d_prompt(self, question, default='N'):
        """Format a yes/no prompt with colorized question and options."""
        if default.upper() == 'Y':
            options = f"[{self._colorize('Y', self.BOLD)}/n]"
        else:
            options = f"[y/{self._colorize('N', self.BOLD)}]"
        return f"{self._colorize(question, self.YELLOW)} {options}: "

    def yesno(self, question, default='N'):
        """Ask a yes/no question and return True if yes, False otherwise."""
        response = input(self.d_prompt(question, default)).strip().lower()
        return response in {'y', 'yes'}
