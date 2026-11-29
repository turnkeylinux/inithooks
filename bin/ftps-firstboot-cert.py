#!/usr/bin/python3
"""Keep a newly built FTP service offline until its first certificate exists."""

import os
from pathlib import Path
import subprocess
import sys

LINK = Path('/etc/ssl/private/pure-ftpd.pem')
CERT = '/etc/ssl/private/cert.pem'
PENDING = '/etc/ssl/private/turnkey-ftps-pending.pem'
MARKER = Path('/var/lib/inithooks/ftps-certificate-pending')


def replace_link(link, target):
    temporary = link.with_name(f'.{link.name}.{os.getpid()}')
    os.symlink(target, temporary)
    try:
        os.replace(temporary, link)
    finally:
        temporary.unlink(missing_ok=True)


def prepare(link=LINK, marker=MARKER):
    if os.path.lexists(PENDING):
        raise RuntimeError('FTP pending certificate path already exists; preserve it and resolve setup')
    if link.exists() and not link.is_symlink():
        raise RuntimeError('FTP certificate path is not a managed symlink')
    if link.is_symlink() and os.readlink(link) not in (CERT, PENDING):
        raise RuntimeError('FTP certificate symlink is customized')
    # Stopping an already inactive unit is harmless; an unknown service state
    # must not leave an old-cert daemon alive while the image is prepared.
    subprocess.run(['systemctl', 'stop', 'pure-ftpd'], check=True)
    marker.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    try:
        os.write(fd, b'pending\n')
        os.fsync(fd)
    finally:
        os.close(fd)
    replace_link(link, PENDING)


def ready(marker=MARKER):
    return marker.is_file() and marker.read_text() == 'ready\n'


def mark_ready(marker=MARKER):
    fd = os.open(marker, os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW)
    try:
        os.write(fd, b'ready\n')
        os.fsync(fd)
    finally:
        os.close(fd)


def validate_certificate(cert=CERT, key='/etc/ssl/private/cert.key'):
    def public_key(args):
        return subprocess.run(args, check=True, capture_output=True).stdout.strip()

    certificate = public_key(['openssl', 'x509', '-pubkey', '-noout', '-in', cert])
    separate_key = public_key(['openssl', 'pkey', '-pubout', '-in', key])
    embedded_key = public_key(['openssl', 'pkey', '-pubout', '-in', cert])
    if not certificate or certificate != separate_key or certificate != embedded_key:
        raise RuntimeError('FTP certificate and private keys do not match')


def activate(link=LINK, marker=MARKER):
    if not marker.is_file():
        return
    if not ready(marker):
        raise RuntimeError('FTP instance certificate has not been validated')
    if not link.is_symlink() or os.readlink(link) not in (PENDING, CERT):
        raise RuntimeError('FTP certificate symlink changed; preserve it and resolve setup')
    if os.readlink(link) == PENDING:
        replace_link(link, CERT)
    status = subprocess.run(['systemctl', 'is-enabled', 'pure-ftpd'],
                            capture_output=True, text=True)
    state = status.stdout.strip().splitlines()[-1:]  # SysV services report enabled/disabled.
    if status.returncode == 0 and state == ['enabled']:
        subprocess.run(['systemctl', 'restart', 'pure-ftpd'], check=True)
    elif state not in (['disabled'], ['masked']):
        raise RuntimeError('Cannot determine whether Pure-FTPd is enabled')
    marker.unlink()


def main():
    try:
        if sys.argv[1:] == ['prepare']:
            prepare()
        elif sys.argv[1:] == ['pending']:
            return 0 if MARKER.is_file() else 1
        elif sys.argv[1:] == ['ready']:
            return 0 if ready() else 1
        elif sys.argv[1:] == ['mark-ready']:
            mark_ready()
        elif sys.argv[1:] == ['validate']:
            validate_certificate()
        elif sys.argv[1:] == ['activate']:
            activate()
        else:
            raise RuntimeError('Expected prepare, pending, ready, validate, mark-ready or activate')
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f'FTPS first-boot certificate: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
