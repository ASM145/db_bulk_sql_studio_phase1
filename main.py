import sys


def main():
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QApplication
    from app.main_window import MainWindow
    from app.ui.theme import build_global_stylesheet

    app = QApplication(sys.argv)
    app.setApplicationName("DB Bulk SQL Studio")
    app.setOrganizationName("Local")
    app.setFont(QFont("Segoe UI", 10))
    app.setStyleSheet(build_global_stylesheet())
    window = MainWindow()
    window.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    if len(sys.argv) > 1:
        from app.cli import main as cli_main
        raise SystemExit(cli_main())
    main()
