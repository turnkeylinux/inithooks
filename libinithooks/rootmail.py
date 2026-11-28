"""Shared root-mail forwarding configuration."""
import os
import re
import subprocess
from libinithooks import onboarding

DISABLED = '/var/lib/turnkey-onboarding/root-forward-disabled'
HELPER = '/usr/lib/inithooks/bin/secalerts.sh'


def status():
    address = onboarding.load().get('notification_choice', '')
    if not onboarding.valid_email(address):
        match = re.search(r'^root:\s*([^\s#]+)', onboarding.read_text(onboarding.ALIASES), re.M)
        address = match.group(1) if match else ''
    if not onboarding.valid_email(address):
        return {'state': 'missing_contact'}
    enabled = not os.path.exists(DISABLED)
    current = re.search(r'^root:\s*([^\n#]+)', onboarding.read_text(onboarding.ALIASES), re.M)
    current = current.group(1).strip() if current else ''
    if (enabled and current.lower() != address.lower()) or (not enabled and current not in ('', 'root')):
        return {'state': 'custom'}
    return {'state': 'enabled' if enabled else 'disabled', 'address': address}


def set_forwarding(enabled):
    current = status()
    if current['state'] in ('custom', 'missing_contact'):
        raise ValueError(current['state'])
    if (current['state'] == 'enabled') == enabled:
        return
    address = current['address']
    onboarding.notification_choice(address)
    subprocess.run([HELPER, '--root-forward', 'on' if enabled else 'off', address], check=True, timeout=45)
