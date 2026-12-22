//! What a gate node signs. An answer counts only when its mac is
//! HMAC-SHA256(approval key, "pocket-v3/answer|<id>|yes|no|<digest>"), made
//! with the key that only the gate nodes hold. <digest> is the first 16 hex of
//! SHA-256("<code>\n<line>\n<why>") over the text the node was sent, so an
//! answer to a prompt someone rewrote on the way doesn't count.

use hmac::{Hmac, Mac};
use sha2::{Digest, Sha256};

type HmacSha256 = Hmac<Sha256>;

/// What the node's MAC covers besides the id: the exact text it showed.
pub fn ask_digest(code: &str, line: &str, why: &str) -> String {
    let h = Sha256::digest(format!("{code}\n{line}\n{why}").as_bytes());
    hex::encode(h)[..16].to_string()
}

fn message(ask_id: &str, ok: bool, digest: &str) -> String {
    format!(
        "pocket-v3/answer|{ask_id}|{}|{digest}",
        if ok { "yes" } else { "no" }
    )
}

/// The MAC a gate node sends with its answer, lowercase hex.
pub fn answer_mac(key: &[u8], ask_id: &str, ok: bool, digest: &str) -> String {
    let mut m = HmacSha256::new_from_slice(key).expect("HMAC takes any key length");
    m.update(message(ask_id, ok, digest).as_bytes());
    hex::encode(m.finalize().into_bytes())
}

/// True when `mac` (hex, any case) is the right answer MAC. Constant-time compare.
pub fn verify_answer(key: &[u8], ask_id: &str, ok: bool, digest: &str, mac: &str) -> bool {
    let Ok(raw) = hex::decode(mac.trim()) else {
        return false;
    };
    let mut m = HmacSha256::new_from_slice(key).expect("HMAC takes any key length");
    m.update(message(ask_id, ok, digest).as_bytes());
    m.verify_slice(&raw).is_ok()
}

/// An ask id: 16 random hex characters.
pub fn new_ask_id() -> String {
    use rand::RngCore;
    let mut b = [0u8; 8];
    rand::thread_rng().fill_bytes(&mut b);
    hex::encode(b)
}

/// The 4-letter code a node shows: made from the id, the batch and the frame.
pub fn ask_code(ask_id: &str, lines: &[String], seq: u32, crc: u32) -> String {
    let h = Sha256::digest(format!("{ask_id}|{}|{seq}|{crc}", lines.join("|")).as_bytes());
    hex::encode(h)[..4].to_uppercase()
}
