"""Closes the on-screen keyboard when it is open, and presses nothing when it is not.
Usage: python3 scripts/android/hide_keyboard.py

MyPanditji (rounds 4-8): testers pressed Back to hide the keyboard. When the keyboard had
already closed (after Enter, or after the app closed it), that Back left the screen and the
tester lost what they were doing (Rajeev, Sneha, Shalini). In round 8, 44 of the 61 Backs were
pressed with no keyboard open. This asks the phone first, as crawl.py's hide_keyboard does.
adb goes through scripts/android/shim/adb, so the trace still writes hideKeyboard."""
import subprocess

shown = "mInputShown=true" in subprocess.run(["adb", "shell", "dumpsys", "input_method"],
                                             capture_output=True, text=True).stdout
if shown:
    subprocess.run(["adb", "shell", "input", "keyevent", "KEYCODE_BACK"])
    print("keyboard closed")
else:
    print("no keyboard was open: nothing was pressed")
