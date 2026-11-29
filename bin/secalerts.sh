#!/bin/bash -e

fatal() { echo "fatal [$(basename $0)]: $@" 1>&2; exit 1; }
info() { echo "info [$(basename $0)]: $@"; }

usage() {
cat<<EOF
Syntax: $(basename $0) email
Configure security alert emails
EOF
exit 1
}

configure_alias() {
    info "$FUNCNAME"
    user=$1
    email=$2
    cfg=/etc/aliases
    touch $cfg
    if grep -q "^${user}:" "$cfg"; then
        escaped=$(printf '%s' "$email" | sed 's/[\\/&]/\\&/g')
        sed -i "s/^${user}:.*/${user}:    ${escaped}/" "$cfg"
    else
        printf "%s:    %s\n" "$user" "$email" >> "$cfg"
    fi
    newaliases
}

configure_cronapt() {
    info "$FUNCNAME"
    key=$1
    val=$2
    cfg="/etc/cron-apt/config"
    [ -e "$cfg" ] || return 0
    grep -q ^${key}= $cfg || (echo "$key=\"$val\"" >> $cfg; return)
    sed -i "s/^${key}=.*/$key=\"$val\"/" $cfg
}

send_enabled_notification() {
    info "$FUNCNAME"
    recipient=$1
    subject="[$(hostname)] system alerts and notifications enabled"
    mail -s "$subject" $recipient <<EOF
This server is configured to send you system alerts and notifications.
For more information, see:
https://www.turnkeylinux.org/security-alerts

--
$(turnkey-version)
EOF
}

enable_security_alerts() {
    info "$FUNCNAME"
    email=$1

    f=/etc/apt/apt.conf.d/01turnkey
    [ -e "$f" ] && turnkey_version=$(sed "s/.*(\(.*\)).*/\1/" $f)
    [ -n "$turnkey_version" ] || turnkey_version=$(turnkey-version)

    script=/etc/cron.daily/enable_secalerts
    retry_helper="$(dirname "$0")/secalerts-retry"
    umask 077
    {
        printf '#!/bin/bash -e\n'
        printf '%q https://hub.turnkeylinux.org/api/server/secalerts/ --connect-timeout 5 --max-time 15 --data-urlencode %q --data-urlencode %q --silent --output /dev/null || exit 0\n' "$retry_helper" "email=$email" "turnkey_version=$turnkey_version"
        printf 'rm -f -- "$0"\n'
    } > "$script"
    chmod 700 "$script"
    $script
}

if [[ "${1:-}" == "--root-forward" && "$#" == 3 ]]; then
    if [[ "$2" == "off" ]]; then
        configure_alias root root
        mkdir -p /var/lib/turnkey-onboarding
        touch /var/lib/turnkey-onboarding/root-forward-disabled
    elif [[ "$2" == "on" ]]; then
        configure_alias root "$3"
        rm -f /var/lib/turnkey-onboarding/root-forward-disabled
    else
        usage
    fi
    exit 0
fi

if [[ "$#" != "1" && !( "$#" == "2" && "$2" == "--newsletter-only" ) ]]; then
    usage
fi

email=$1

if [[ "${2:-}" == "--newsletter-only" ]]; then
    enable_security_alerts "$email"
    exit 0
fi

[ -e /var/lib/turnkey-onboarding/root-forward-disabled ] || configure_alias "root" "$email"
configure_cronapt "MAILON" "upgrade"
configure_cronapt "MAILTO" "root"
"$(dirname "$0")/turnkey-onboarding" notifications --email "$email"
[ -e /var/lib/turnkey-onboarding/root-forward-disabled ] || send_enabled_notification "root"

