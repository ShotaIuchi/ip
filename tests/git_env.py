"""The environment for the git that the tests run.

Not a test module (unittest's discovery loads only test*.py); the tests import it after putting this directory on the path.
"""

from __future__ import annotations

import os


def isolated_git_env(home: str) -> dict[str, str]:
    """The environment for the git these tests run: none of the person's or the system's git settings (a signing, hook or
    excludes setting there breaks or bends the scratch repositories, or hides files from a listing), no GIT_* variable or
    shell start-up file from outside, and a fixed author. `home` is an empty directory that stands in for HOME and
    XDG_CONFIG_HOME, so the default excludes file (~/.config/git/ignore) is not read either."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_") and key not in ("BASH_ENV", "ENV")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", HOME=home, XDG_CONFIG_HOME=home,
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
    return env
