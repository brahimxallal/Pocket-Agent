"""Make the host's certificate and key for the node link (wss://), self-signed, P-256.

    pip install cryptography
    python make_host_cert.py --ip 192.168.1.10
    python make_host_cert.py --ip 192.168.1.10 --ip 10.0.0.5 --out ~/.pocket/node-link

Writes node-link.crt and node-link.key into --out (default ~/.pocket/node-link). The host
serves the link with both. The gate nodes get only the certificate, which they pin: pass the
same .crt to make_settings.py --host-cert. The certificate's PEM is printed on stdout; the
paths, the SHA-256 fingerprint and the host settings go to stderr.

The key never leaves this PC: it is written with owner-only permissions where the OS allows,
and nothing here prints it. Make a new pair (and reflash the nodes' settings) if the key leaks.
A changed LAN IP doesn't need a new pair: the nodes check the exact certificate, not the name,
so only their --url changes.
"""
import argparse
import datetime
import hashlib
import ipaddress
import os
import sys

try:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
except ImportError:
    print("needs the cryptography package: pip install cryptography", file=sys.stderr)
    sys.exit(2)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ip", action="append", required=True, type=ipaddress.ip_address,
                    help="the PC's LAN address the nodes connect to (repeat for several)")
    ap.add_argument("--dns", action="append", default=[], help="optional host name to add to the certificate")
    ap.add_argument("--out", default=os.path.join("~", ".pocket", "node-link"))
    ap.add_argument("--days", type=int, default=3650, help="validity; the nodes have no clock, so it is for the host's sake")
    ap.add_argument("--force", action="store_true", help="replace an existing pair")
    a = ap.parse_args()

    out = os.path.expanduser(a.out)
    os.makedirs(out, exist_ok=True)
    crt_path, key_path = os.path.join(out, "node-link.crt"), os.path.join(out, "node-link.key")
    if not a.force and (os.path.exists(crt_path) or os.path.exists(key_path)):
        print(f"{out} already has a pair; --force replaces it (and the nodes need the new cert)", file=sys.stderr)
        return 2

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"pocket node link {a.ip[0]}")])
    now = datetime.datetime.now(datetime.timezone.utc)
    san = [x509.IPAddress(ip) for ip in a.ip] + [x509.DNSName(d) for d in a.dns]
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)                     # self-issued: mbedtls trusts it as an exact pin
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=a.days))
        .add_extension(x509.SubjectAlternativeName(san), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False,
                                     data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                     crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(key, hashes.SHA256())
    )

    key_pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
    fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(key_pem)
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    with open(crt_path, "wb") as f:
        f.write(cert_pem)

    fingerprint = hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()
    sys.stdout.write(cert_pem.decode())
    print(f"certificate: {crt_path}", file=sys.stderr)
    print(f"key:         {key_path}  (stays on this PC)", file=sys.stderr)
    print(f"SHA-256:     {fingerprint}", file=sys.stderr)
    print("host: serve the node link with this pair, for example in pocket.toml under the nodes-ws indicator:",
          file=sys.stderr)
    print(f'    tls_cert = "{crt_path}"', file=sys.stderr)
    print(f'    tls_key = "{key_path}"', file=sys.stderr)
    print(f"nodes: make_settings.py --url wss://{a.ip[0]}:8790/ --host-cert {crt_path} ...", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
