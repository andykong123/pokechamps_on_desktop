"""Entry point for Pokémon Champions PC Launcher (and WebView2 calc overlay)."""

from __future__ import annotations

import sys


def main() -> None:
    if "--calc-overlay" in sys.argv:
        from app.calc_overlay import run_calc_overlay_process

        run_calc_overlay_process()
        return

    from app.ui.main_window import LauncherApp

    app = LauncherApp()
    app.mainloop()


if __name__ == "__main__":
    main()
