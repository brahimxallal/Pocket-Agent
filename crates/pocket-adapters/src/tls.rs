//! TLS for the board link (client) and the node link (server), with rustls and ring.
//!
//! The board is trusted one of two ways: its certificate pinned by SHA-256, or
//! a private CA file with the host name checked. Never neither, and never both:
//! a config with both would trust whichever the code happened to pick.

use std::fmt;
use std::path::Path;
use std::sync::Arc;

use rustls::client::danger::{HandshakeSignatureValid, ServerCertVerified, ServerCertVerifier};
use rustls::crypto::{verify_tls12_signature, verify_tls13_signature, CryptoProvider};
use rustls::pki_types::pem::PemObject;
use rustls::pki_types::{CertificateDer, PrivateKeyDer, ServerName, UnixTime};
use rustls::{ClientConfig, DigitallySignedStruct, RootCertStore, ServerConfig, SignatureScheme};
use sha2::{Digest, Sha256};
use subtle::ConstantTimeEq;

/// The crypto provider every config here uses: ring (fast to build). The
/// boards and nodes speak mbedtls with P-256, so the post-quantum key
/// exchange that ring lacks would never be picked anyway.
#[allow(deprecated)]
pub fn provider() -> Arc<CryptoProvider> {
    Arc::new(rustls::crypto::ring::default_provider())
}

/// Lowercase hex SHA-256 of a DER certificate, as `cert_sha256` takes it.
pub fn cert_sha256(der: &[u8]) -> String {
    hex::encode(Sha256::digest(der))
}

/// Parse a pin: 64 hex digits, colons allowed between them.
pub fn parse_pin(pin: &str) -> Result<[u8; 32], String> {
    let clean: String = pin.chars().filter(|c| *c != ':').collect();
    let mut out = [0u8; 32];
    if clean.len() != 64 || hex::decode_to_slice(&clean, &mut out).is_err() {
        return Err("cert_sha256 must be the 64 hex digits of the board certificate's SHA-256".into());
    }
    Ok(out)
}

/// Accepts exactly one certificate: the one whose DER hashes to the pin.
/// The handshake signature is still checked against that certificate's key,
/// so only the holder of the pinned certificate's private key gets through.
pub struct PinVerifier {
    sha256: [u8; 32],
    provider: Arc<CryptoProvider>,
}

impl fmt::Debug for PinVerifier {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "PinVerifier({})", hex::encode(self.sha256))
    }
}

impl PinVerifier {
    pub fn new(sha256: [u8; 32], provider: Arc<CryptoProvider>) -> Self {
        PinVerifier { sha256, provider }
    }
}

impl ServerCertVerifier for PinVerifier {
    fn verify_server_cert(
        &self,
        end_entity: &CertificateDer<'_>,
        _intermediates: &[CertificateDer<'_>],
        _server_name: &ServerName<'_>,
        _ocsp: &[u8],
        _now: UnixTime,
    ) -> Result<ServerCertVerified, rustls::Error> {
        let got: [u8; 32] = Sha256::digest(end_entity.as_ref()).into();
        if bool::from(got.ct_eq(&self.sha256)) {
            Ok(ServerCertVerified::assertion())
        } else {
            Err(rustls::Error::General("board certificate does not match cert_sha256".into()))
        }
    }

    fn verify_tls12_signature(
        &self,
        message: &[u8],
        cert: &CertificateDer<'_>,
        dss: &DigitallySignedStruct,
    ) -> Result<HandshakeSignatureValid, rustls::Error> {
        verify_tls12_signature(message, cert, dss, &self.provider.signature_verification_algorithms)
    }

    fn verify_tls13_signature(
        &self,
        message: &[u8],
        cert: &CertificateDer<'_>,
        dss: &DigitallySignedStruct,
    ) -> Result<HandshakeSignatureValid, rustls::Error> {
        verify_tls13_signature(message, cert, dss, &self.provider.signature_verification_algorithms)
    }

    fn supported_verify_schemes(&self) -> Vec<SignatureScheme> {
        self.provider.signature_verification_algorithms.supported_schemes()
    }
}

/// Read every certificate in a PEM file.
pub fn load_certs(path: &Path) -> Result<Vec<CertificateDer<'static>>, String> {
    let certs: Result<Vec<_>, _> = CertificateDer::pem_file_iter(path)
        .map_err(|e| format!("{}: {e}", path.display()))?
        .collect();
    let certs = certs.map_err(|e| format!("{}: {e}", path.display()))?;
    if certs.is_empty() {
        return Err(format!("{}: no certificate in the file", path.display()));
    }
    Ok(certs)
}

/// The error for a config that sets both ways of trusting the board.
pub const BOTH: &str = "set cert_sha256 (pin) or ca_file for the board's TLS, not both";

/// The client side of the board link, and the name to present.
pub fn client_config(
    host: &str,
    cert_sha256: Option<&str>,
    ca_file: Option<&str>,
) -> Result<(Arc<ClientConfig>, ServerName<'static>), String> {
    let provider = provider();
    let builder = ClientConfig::builder_with_provider(provider.clone())
        .with_safe_default_protocol_versions()
        .map_err(|e| e.to_string())?;
    if ca_file.is_some() && cert_sha256.is_some() {
        return Err(BOTH.into());
    }
    if let Some(ca) = ca_file {
        let mut roots = RootCertStore::empty();
        for c in load_certs(Path::new(ca))? {
            roots.add(c).map_err(|e| format!("{ca}: {e}"))?;
        }
        let name = ServerName::try_from(host.to_string()).map_err(|e| format!("host {host:?}: {e}"))?;
        return Ok((Arc::new(builder.with_root_certificates(roots).with_no_client_auth()), name));
    }
    let Some(pin) = cert_sha256 else {
        return Err("set cert_sha256 (pin) or ca_file for the board's TLS".into());
    };
    let pin = parse_pin(pin)?;
    let cfg = builder
        .dangerous()
        .with_custom_certificate_verifier(Arc::new(PinVerifier::new(pin, provider)))
        .with_no_client_auth();
    // The pin is exact, so the name is only for SNI; an IP sends none.
    let name = ServerName::try_from(host.to_string())
        .unwrap_or_else(|_| ServerName::try_from("pocket-board").expect("a valid DNS name"));
    Ok((Arc::new(cfg), name))
}

/// The server side of the node link, from the PEM pair make_host_cert.py writes.
pub fn server_config(cert_pem: &Path, key_pem: &Path) -> Result<Arc<ServerConfig>, String> {
    let certs = load_certs(cert_pem)?;
    let key = PrivateKeyDer::from_pem_file(key_pem).map_err(|e| format!("{}: {e}", key_pem.display()))?;
    let cfg = ServerConfig::builder_with_provider(provider())
        .with_safe_default_protocol_versions()
        .map_err(|e| e.to_string())?
        .with_no_client_auth()
        .with_single_cert(certs, key)
        .map_err(|e| format!("{}: {e}", cert_pem.display()))?;
    Ok(Arc::new(cfg))
}
