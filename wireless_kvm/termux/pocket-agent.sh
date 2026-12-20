#!/data/data/com.termux/files/usr/bin/sh
# Foreground only. The env file is data: never source or eval operator text.
set -eu
CDPATH=
LC_ALL=C
export LC_ALL
BIND_ROUTE=
ALLOW_HOST=
PORT=8767
LAYOUT=
ENGINE=1
ENGINE_RAW_POINTS=0
TARGET_OS=unknown
PROFILE=normal
URL=
TAILSCALE_PROXY=
PIN_CERTIFICATE=0
AUTONOMY=
AUTONOMY_MAX_ACTIONS=
AUTONOMY_MAX_SECONDS=
AUTONOMY_STOP_ON_LOOP=
JEV_KEY_FILE=
JEV_SEND_SCREENS=0
PROTOCOL_COMPATIBILITY=0
TRANSPORT=http
WORKFLOW_SAVE_DIR=
CORPUS_ROOT=
TYPING_SECRET_DIR=
TYPING_SECRETS=

fail() {
    printf '%s\n' "Pocket Agent launcher refused: $1" >&2
    exit 2
}

matches() {
    printf '%s\n' "$1" | grep -Eq "$2"
}

has_dotdot() {
    case "/$1/" in
        */../*) return 0 ;;
        *) return 1 ;;
    esac
}

take_wake_lock() {
    termux-wake-lock || fail 'wake lock unavailable'
}

load_settings() {
    settings="$HOME/.config/pocket-agent/env"
    [ ! -L "$settings" ] || fail 'env must not be a symlink'
    [ -f "$settings" ] || fail 'missing ~/.config/pocket-agent/env'
    seen='|'
    CR=$(printf '\r')
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%"$CR"}
        case "$line" in ''|\#*) continue ;; esac
        case "$line" in *=*) ;; *) fail 'expected KEY=value' ;; esac
        key=${line%%=*}
        value=${line#*=}
        case "$seen" in *"|$key|"*) fail 'duplicate setting' ;; esac
        seen="$seen$key|"
        case "$key" in
            WORKFLOW_SAVE_DIR|CORPUS_ROOT|TYPING_SECRET_DIR)
                [ -z "$value" ] || { matches "$value" '^/[A-Za-z0-9_./ -]+$' && ! has_dotdot "$value"; } \
                    || fail 'capability directory must be an absolute path'
                case "$key" in
                    WORKFLOW_SAVE_DIR) WORKFLOW_SAVE_DIR=$value ;;
                    CORPUS_ROOT) CORPUS_ROOT=$value ;;
                    TYPING_SECRET_DIR) TYPING_SECRET_DIR=$value ;;
                esac ;;
            TYPING_SECRETS)
                [ -z "$value" ] || matches "$value" '^[a-z0-9][a-z0-9_-]{0,31}(,[a-z0-9][a-z0-9_-]{0,31})*$' \
                    || fail 'invalid credential names'
                TYPING_SECRETS=$value ;;
            TRANSPORT)
                case "$value" in http|stdio) TRANSPORT=$value ;;
                    *) fail 'TRANSPORT must be http or stdio' ;; esac ;;
            BIND_ROUTE)
                if [ -n "$value" ]; then
                    matches "$value" '^([0-9]{1,3}\.){3}[0-9]{1,3}$|^[0-9A-Fa-f]*:[0-9A-Fa-f:]+$' \
                        || fail 'BIND_ROUTE must be a literal peer IP'
                fi
                BIND_ROUTE=$value ;;
            ALLOW_HOST)
                # The HTTP server performs exact DNS/IP validation. Never eval.
                [ "${#value}" -le 253 ] && matches "$value" '^[A-Za-z0-9][A-Za-z0-9.:-]*$|^::[0-9A-Fa-f:]*$' \
                    || fail 'ALLOW_HOST must be a host without scheme, wildcard or spaces'
                ALLOW_HOST=$value ;;
            PORT)
                matches "$value" '^[1-9][0-9]{0,4}$' || fail 'PORT must be 1..65535'
                [ "$value" -le 65535 ] || fail 'PORT must be 1..65535'
                PORT=$value ;;
            LAYOUT)
                case "$value" in us|fr) LAYOUT=$value ;; *) fail 'LAYOUT must be us or fr' ;; esac ;;
            ENGINE)
                case "$value" in 0|1) ENGINE=$value ;; *) fail 'ENGINE must be 0 or 1' ;; esac ;;
            ENGINE_RAW_POINTS)
                case "$value" in 0|1) ENGINE_RAW_POINTS=$value ;;
                    *) fail 'ENGINE_RAW_POINTS must be 0 or 1' ;; esac ;;
            TARGET_OS)
                case "$value" in windows|linux|macos|android|ios|unknown) TARGET_OS=$value ;;
                    *) fail 'invalid TARGET_OS' ;; esac ;;
            PROFILE)
                case "$value" in robotic|normal|human) PROFILE=$value ;; *) fail 'invalid PROFILE' ;; esac ;;
            URL)
                matches "$value" '^https://([A-Za-z0-9][A-Za-z0-9.-]*|\[[0-9A-Fa-f:]+\])(:[1-9][0-9]{0,4})?$' \
                    || fail 'URL must be an HTTPS origin without credentials, path or query'
                hostport=${value#https://}
                case "$hostport" in
                    \[*\]:*)
                        url_port=${hostport##*\]:}
                        [ "$url_port" -le 65535 ] || fail 'URL port must be 1..65535' ;;
                    \[*\]) ;;
                    *:*)
                        url_port=${hostport##*:}
                        [ "$url_port" -le 65535 ] || fail 'URL port must be 1..65535' ;;
                esac
                URL=$value ;;
            TAILSCALE_PROXY)
                if [ -n "$value" ]; then
                    matches "$value" '^http://(127\.0\.0\.1|\[::1\]):[1-9][0-9]{0,4}$' \
                        || fail 'TAILSCALE_PROXY must be a loopback HTTP proxy with a port'
                    [ "${value##*:}" -le 65535 ] || fail 'TAILSCALE_PROXY port must be 1..65535'
                fi
                TAILSCALE_PROXY=$value ;;
            PIN_CERTIFICATE)
                case "$value" in 0|1) PIN_CERTIFICATE=$value ;;
                    *) fail 'PIN_CERTIFICATE must be 0 or 1' ;; esac ;;
            AUTONOMY)
                case "$value" in off|full) AUTONOMY=$value ;; *) fail 'AUTONOMY must be off or full' ;; esac ;;
            AUTONOMY_MAX_ACTIONS)
                matches "$value" '^[1-9][0-9]{0,8}$' || fail 'AUTONOMY_MAX_ACTIONS must be a positive integer'
                AUTONOMY_MAX_ACTIONS=$value ;;
            AUTONOMY_MAX_SECONDS)
                matches "$value" '^[1-9][0-9]{0,8}$' || fail 'AUTONOMY_MAX_SECONDS must be positive integer seconds'
                AUTONOMY_MAX_SECONDS=$value ;;
            AUTONOMY_STOP_ON_LOOP)
                case "$value" in 0|1) AUTONOMY_STOP_ON_LOOP=$value ;;
                    *) fail 'AUTONOMY_STOP_ON_LOOP must be 0 or 1' ;; esac ;;
            JEV_KEY_FILE)
                # Only forward a path; never open the credential file here.
                [ -z "$value" ] || { matches "$value" '^/[A-Za-z0-9_./ -]+$' && ! has_dotdot "$value"; } \
                    || fail 'invalid JEV_KEY_FILE path'
                JEV_KEY_FILE=$value ;;
            JEV_SEND_SCREENS)
                case "$value" in 0|1) JEV_SEND_SCREENS=$value ;;
                    *) fail 'JEV_SEND_SCREENS must be 0 or 1' ;; esac ;;
            JEV_ICON_CANDIDATES)
                # Allow an old disabled setting without retaining the experiment.
                [ "$value" = 0 ] || fail 'icon candidate strategy was removed' ;;
            PROTOCOL_COMPATIBILITY)
                case "$value" in 0|1) PROTOCOL_COMPATIBILITY=$value ;;
                    *) fail 'PROTOCOL_COMPATIBILITY must be 0 or 1' ;; esac ;;
            *) fail 'unknown setting' ;;
        esac
    done < "$settings"
    [ -n "$LAYOUT" ] && [ -n "$URL" ] \
        || fail 'LAYOUT and URL are required'
    if [ "$TRANSPORT" != stdio ]; then
        [ -n "$BIND_ROUTE" ] || fail 'BIND_ROUTE is required when TRANSPORT=http'
    fi
    if [ "$ENGINE_RAW_POINTS" = 1 ]; then
        [ "$ENGINE" = 1 ] || fail 'ENGINE_RAW_POINTS requires ENGINE=1'
    fi
    if [ -n "$WORKFLOW_SAVE_DIR" ]; then
        [ "$ENGINE" = 1 ] || fail 'WORKFLOW_SAVE_DIR requires ENGINE=1'
    fi
    if [ -n "$TYPING_SECRETS" ]; then
        [ "$TRANSPORT" = stdio ] || fail 'credential grants require TRANSPORT=stdio'
        [ -n "$TYPING_SECRET_DIR" ] || fail 'TYPING_SECRETS requires TYPING_SECRET_DIR'
        names=$TYPING_SECRETS
        seen_names='|'
        while [ -n "$names" ]; do
            name=${names%%,*}
            case "$seen_names" in *"|$name|"*) fail 'duplicate credential name' ;; esac
            seen_names="$seen_names$name|"
            case "$names" in *,*) names=${names#*,} ;; *) names= ;; esac
        done
    fi
    if [ -n "$AUTONOMY_MAX_ACTIONS$AUTONOMY_MAX_SECONDS" ] || [ "$AUTONOMY_STOP_ON_LOOP" = 1 ]; then
        [ "$AUTONOMY" = full ] || fail 'autonomy limits require explicit AUTONOMY=full'
    fi
    if [ -n "$JEV_KEY_FILE" ] || [ "$JEV_SEND_SCREENS" = 1 ]; then
        [ -n "$JEV_KEY_FILE" ] && [ "$JEV_SEND_SCREENS" = 1 ] \
            || fail 'Jev requires JEV_KEY_FILE and JEV_SEND_SCREENS=1 together'
    fi
}

launch() {
    cd -- "$(dirname -- "$0")/../.." || fail 'bundle directory'
    set -- python -m wireless_kvm.remote
    if [ "$TRANSPORT" = stdio ]; then
        set -- "$@" --stdio --layout "$LAYOUT" --url "$URL"
    else
        set -- "$@" --bind-route "$BIND_ROUTE" --port "$PORT" --layout "$LAYOUT" --url "$URL"
        if [ -n "$ALLOW_HOST" ]; then set -- "$@" --allow-host "$ALLOW_HOST"; fi
    fi
    if [ "$PROTOCOL_COMPATIBILITY" = 1 ]; then set -- "$@" --protocol-compatibility; fi
    if [ -n "$TAILSCALE_PROXY" ]; then set -- "$@" --tailscale-proxy "$TAILSCALE_PROXY"; fi
    if [ "$PIN_CERTIFICATE" = 1 ]; then set -- "$@" --pin-certificate; fi
    if [ "$ENGINE" = 1 ]; then
        set -- "$@" --engine --target-os "$TARGET_OS" --profile "$PROFILE"
        if [ "$ENGINE_RAW_POINTS" = 1 ]; then set -- "$@" --engine-raw-points; fi
        if [ -n "$WORKFLOW_SAVE_DIR" ]; then set -- "$@" --workflow-save-dir "$WORKFLOW_SAVE_DIR"; fi
    fi
    if [ -n "$AUTONOMY" ]; then set -- "$@" --autonomy "$AUTONOMY"; fi
    if [ -n "$AUTONOMY_MAX_ACTIONS" ]; then set -- "$@" --autonomy-max-actions "$AUTONOMY_MAX_ACTIONS"; fi
    if [ -n "$AUTONOMY_MAX_SECONDS" ]; then set -- "$@" --autonomy-max-seconds "$AUTONOMY_MAX_SECONDS"; fi
    if [ "$AUTONOMY_STOP_ON_LOOP" = 1 ]; then set -- "$@" --autonomy-stop-on-loop; fi
    if [ "$JEV_SEND_SCREENS" = 1 ]; then
        set -- "$@" --jev-key-file "$JEV_KEY_FILE" --jev-send-screens
    fi
    if [ -n "$CORPUS_ROOT" ]; then set -- "$@" --corpus-root "$CORPUS_ROOT"; fi
    if [ -n "$TYPING_SECRETS" ]; then
        set -- "$@" --typing-secret-dir "$TYPING_SECRET_DIR"
        names=$TYPING_SECRETS
        while [ -n "$names" ]; do
            name=${names%%,*}
            set -- "$@" --typing-secret "$name"
            case "$names" in *,*) names=${names#*,} ;; *) names= ;; esac
        done
    fi
    exec "$@"
}

load_settings
if [ "$TRANSPORT" != stdio ]; then
    take_wake_lock
    trap 'termux-wake-unlock >/dev/null 2>&1 || true' EXIT
fi
launch
