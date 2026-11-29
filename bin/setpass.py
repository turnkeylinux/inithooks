#!/usr/bin/python3
# Copyright (c) 2010 Alon Swartz <alon@turnkeylinux.org>
"""Set account password

Arguments:
    username      username of account to set password for

Options:
    -p --pass=    if not provided, will ask interactively
    --pass-stdin  read a password from standard input
    --prompt-fd=  prompt without changing the account, then write to this fd
"""

import sys
import getopt
import os
import subprocess
import signal
from typing import NoReturn


def fatal(
    msg: str | subprocess.TimeoutExpired | subprocess.CalledProcessError,
) -> NoReturn:
    print(f"Error: {msg}", file=sys.stderr)
    sys.exit(1)


def usage(msg: str | getopt.GetoptError = "") -> NoReturn:
    if msg:
        print(f"Error: {msg}", file=sys.stderr)
    print(f"Syntax: {sys.argv[0]} <username> [options]", file=sys.stderr)
    print(__doc__, file=sys.stderr)
    sys.exit(1)


def main():
    if sys.argv[1:] == ["--supports-password-sync"]:
        return
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        opts, args = getopt.gnu_getopt(
            sys.argv[1:], "hp:", ["help", "pass=", "pass-stdin", "prompt-fd="]
        )
    except getopt.GetoptError as e:
        usage(e)

    if len(args) != 1:
        usage()

    username = args[0]
    password = ""
    read_stdin = False
    prompt_fd = None
    for opt, val in opts:
        if opt in ("-h", "--help"):
            usage()
        elif opt in ("-p", "--pass"):
            password = val
        elif opt == "--pass-stdin":
            read_stdin = True
        elif opt == "--prompt-fd":
            try:
                prompt_fd = int(val)
            except ValueError:
                usage("Invalid prompt file descriptor")

    if sum((bool(password), read_stdin, prompt_fd is not None)) > 1:
        usage("Choose one password input method")
    if prompt_fd is not None and prompt_fd < 3:
        usage("Prompt output requires a private file descriptor")

    if read_stdin:
        password = sys.stdin.read()
        if not password.endswith("\n"):
            fatal("Password input must end with a newline")
        password = password[:-1]

    if not password and not read_stdin:
        from libinithooks.dialog_wrapper import Dialog

        d = Dialog("TurnKey GNU/Linux - First boot configuration")
        password = d.get_password(
            f"{username.capitalize()} Password",
            f"Please enter new password for the {username} account.",
        )

    if not password:
        fatal("Password cannot be empty")
    if (read_stdin or prompt_fd is not None) and any(
        char in password for char in ("\n", "\r", "\0")
    ):
        fatal("Password cannot contain a newline or NUL")
    if prompt_fd is not None:
        try:
            with os.fdopen(os.dup(prompt_fd), "w", encoding="utf-8") as stream:
                stream.write(password)
        except OSError as e:
            fatal(f"Unable to return prompted password: {e}")
        return
    sync_hook = "/usr/lib/inithooks/bin/setpass-sync"
    has_sync_hook = os.path.exists(sync_hook)
    if has_sync_hook and any(char in password for char in ("\n", "\r", "\0")):
        fatal("Password synchronization cannot use a newline or NUL")
    command = ["chpasswd"]
    std_input = ":".join([username, password])

    try:
        subprocess.run(command, input=std_input + "\n", text=True, check=True)
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as e:
        fatal(e)

    if has_sync_hook:
        try:
            subprocess.run([sync_hook, username], input=password + "\n", text=True, check=True)
        except (OSError, subprocess.CalledProcessError) as e:
            fatal(f"System password changed, but password synchronization failed: {e}")


if __name__ == "__main__":
    main()
