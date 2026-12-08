"""Entry point for Pokémon Champions PC Launcher."""

from __future__ import annotations

from app.ui.main_window import LauncherApp


def main() -> None:
    app = LauncherApp()
    app.mainloop()


if __name__ == "__main__":
    main()
