#!/usr/bin/python3
"""Configure forwarding of local root mail to the security contact."""
import os
import re
import subprocess

from libinithooks import rootmail
from libinithooks.dialog_wrapper import Dialog

DISABLED = '/var/lib/turnkey-onboarding/root-forward-disabled'
HELPER = '/usr/lib/inithooks/bin/secalerts.sh'


def main():
    dialog = Dialog('TurnKey Linux - Reconfigure')
    state = rootmail.status()
    if state['state'] == 'missing_contact':
        dialog.msgbox('System mail forwarding', 'Set a security contact first using Reconfigure.')
        return
    if state['state'] == 'custom':
        dialog.msgbox('System mail forwarding', 'The root mail alias has a custom configuration. Edit /etc/aliases to change it.')
        return
    address = state['address']
    enabled = state['state'] == 'enabled'
    if enabled:
        text = (f'This server forwards system mail to {address}. Depending on your settings, '
                'this may include security update reports, backup failure notices, and low disk space alerts.\n\n'
                'If you turn off forwarding, these messages will stay in the server’s local mailbox.')
        action, label = 'off', 'Turn off'
    else:
        text = f'System mail stays in the server’s local mailbox.\n\nForward it to {address}?'
        action, label = 'on', 'Enable'
    if dialog.yesno('System mail forwarding', text, label, 'Back'):
        try:
            rootmail.set_forwarding(action == 'on')
        except (OSError, subprocess.SubprocessError):
            dialog.error('Could not change system mail forwarding. Check the local mail service and try again.')


if __name__ == '__main__':
    main()
