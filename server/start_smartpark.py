"""Start the local demo and set up its admin password on first launch."""

import getpass
import os
import winreg

import uvicorn

PASSWORD_SETTING = "SMARTPARK_ADMIN_PASSWORD"


def configure_password():
    if len(os.getenv(PASSWORD_SETTING, "")) >= 12:
        return

    with winreg.CreateKeyEx(
        winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_SET_VALUE
    ) as settings:
        try:
            password, _ = winreg.QueryValueEx(settings, PASSWORD_SETTING)
        except FileNotFoundError:
            password = ""

        while not isinstance(password, str) or len(password) < 12:
            password = getpass.getpass("Choose a SmartPark admin password (12+ characters): ")
            if len(password) < 12:
                print("Use at least 12 characters.")
                continue
            if password != getpass.getpass("Confirm the password: "):
                print("Passwords did not match. Try again.")
                password = ""
                continue
            winreg.SetValueEx(settings, PASSWORD_SETTING, 0, winreg.REG_SZ, password)
            print("Admin password saved for your Windows account.")

    os.environ[PASSWORD_SETTING] = password


if __name__ == "__main__":
    try:
        configure_password()
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("SmartPark startup canceled.") from None

    uvicorn.run("backend.smartpark:app", host="127.0.0.1", port=8000)
