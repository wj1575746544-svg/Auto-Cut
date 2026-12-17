"""Keep generated files out of source trees."""

import os
from pathlib import Path


def external_output(value):
    selected = Path(os.path.abspath(Path(value).expanduser()))
    resolved = selected.resolve()
    source = Path(__file__).resolve().parents[1]
    source_checkout = (source / "pyproject.toml").is_file()
    for path in (selected, resolved):
        if (source_checkout and path.is_relative_to(source)) or any(
            (parent / ".git").exists() for parent in (path, *path.parents)
        ):
            raise ValueError(f"Specify an output location outside the repository: {selected}")
    return selected
