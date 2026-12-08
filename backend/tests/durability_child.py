"""Child process for test_durability: process stored measurements and die (os._exit) after
`kill_after` chain steps, in the middle of a batch, before its transaction commits."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from twin.api.services import Settings
from twin.bootstrap import build_services
from twin.chain import Chain


def main() -> None:
    db, exchanger, rom_root, kill_after = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
    svc = build_services(
        Settings(db_path=Path(db), exchanger_dir=Path(exchanger), rom_root=Path(rom_root))
    )
    original = Chain.step
    count = 0

    def dying_step(self, state, meas):  # type: ignore[no-untyped-def]
        nonlocal count
        count += 1
        if count == kill_after:
            os._exit(9)
        return original(self, state, meas)

    Chain.step = dying_step  # type: ignore[method-assign]
    svc.worker.load()
    svc.worker.process_available()
    os._exit(0)


if __name__ == "__main__":
    main()
