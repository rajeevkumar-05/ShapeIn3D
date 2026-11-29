"""``python -m shapein3d.parts blocks`` and ``python -m shapein3d.parts check <folder>``; see ``shapein3d.parts._cli``.

Importing this module runs nothing; only running it as the main module does.
"""

from shapein3d.parts._cli import main

if __name__ == "__main__":
    raise SystemExit(main())
