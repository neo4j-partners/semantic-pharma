#!/usr/bin/env bash
# Make the PHARMA_OPS_SVC key pair: RSA 2048, private key in PKCS8 with no passphrase.
#
# The layout copies pharma_q1_svc: ~/.pharma-keys/pharma_ops_svc/ at mode 700,
# rsa_key.p8 at mode 600 and rsa_key.pub at mode 644. PHARMA_OPS_KEY_DIR moves
# the directory, which the offline tests use. The script refuses to overwrite
# a key that exists and refuses a directory inside this checkout. It prints
# only the public key's SHA256 fingerprint, in the form DESC USER shows as
# RSA_PUBLIC_KEY_FP. It never prints the key body. It sends nothing anywhere.
#
#   bash scripts/live/make_ops_key.sh < /dev/null
#
# Exit codes: 0 made, 3 refused. A refusal before the key is made changes nothing.
set -euo pipefail
umask 077

DIR="${PHARMA_OPS_KEY_DIR:-$HOME/.pharma-keys/pharma_ops_svc}"
PRIVATE="$DIR/rsa_key.p8"
PUBLIC="$DIR/rsa_key.pub"

refuse() {
    echo "make_ops_key: $1; nothing changed" >&2
    exit 3
}

case "$DIR" in
/*) ;;
*) refuse "the key directory must be an absolute path" ;;
esac

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)"
case "$DIR/" in
"$REPO"/*) refuse "the key directory is inside the checkout" ;;
esac

if [[ -e "$PRIVATE" || -e "$PUBLIC" ]]; then
    refuse "a key already exists in the key directory"
fi

mkdir -p "$DIR"
chmod 700 "$DIR"
case "$(cd "$DIR" && pwd -P)/" in
"$REPO"/*) refuse "the key directory resolves inside the checkout" ;;
esac

WORK="$(mktemp -d "$DIR/.make-ops-key.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 \
    -out "$WORK/rsa_key.p8" 2>/dev/null
openssl pkey -in "$WORK/rsa_key.p8" -pubout -out "$WORK/rsa_key.pub" 2>/dev/null
chmod 600 "$WORK/rsa_key.p8"
chmod 644 "$WORK/rsa_key.pub"

# mv -n never replaces a file, so a key made meanwhile by another run survives.
mv -n "$WORK/rsa_key.p8" "$PRIVATE"
mv -n "$WORK/rsa_key.pub" "$PUBLIC"
if [[ -e "$WORK/rsa_key.p8" || -e "$WORK/rsa_key.pub" ]]; then
    echo "make_ops_key: another run made a key at the same time; check $DIR" >&2
    exit 3
fi

DIGEST="$(openssl pkey -pubin -in "$PUBLIC" -outform DER \
    | openssl dgst -sha256 -binary | openssl enc -base64 -A)"
echo "SHA256:$DIGEST"
