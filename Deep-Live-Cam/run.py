#!/usr/bin/env python3

import os

from modules.runtime_env import configure_accelerator_runtime

configure_accelerator_runtime(os.path.dirname(os.path.abspath(__file__)))

from modules import platform_info  # noqa: E402

platform_info.print_banner()

from modules import core  # noqa: E402

if __name__ == "__main__":
    core.run()
