"""`python -m itu_sdk ...` runs the `itu` CLI; works even when the `itu` command isn't on PATH yet."""

import sys

from itu_sdk.cli.main import main

sys.exit(main())
