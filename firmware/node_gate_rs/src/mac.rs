//! The answer MAC: HMAC-SHA256(key = 32-byte approval key,
//!                             msg = "pocket-v3/answer|" + id + "|" + ("yes" | "no") + "|" + digest),
//! lowercase hex. `digest` is the ask's 16-hex text digest (`ask_digest`).
//! host_check/answer_mac.py in the C firmware computes the same thing.

use hmac::{Hmac, Mac};
use sha2::{Digest, Sha256};

pub const KEY_LEN: usize = 32;
pub const MAC_HEX_LEN: usize = 64;
pub const DIGEST_LEN: usize = 16;

const HEX: &[u8; 16] = b"0123456789abcdef";

fn hex_into(bytes: &[u8], out: &mut [u8]) {
    for (i, b) in bytes.iter().enumerate() {
        out[i * 2] = HEX[(b >> 4) as usize];
        out[i * 2 + 1] = HEX[(b & 15) as usize];
    }
}

/// First 16 hex characters of SHA-256(code "\n" line "\n" why), over the text as received.
/// The MAC covers it, so an answer only counts for the exact text the node was sent.
pub fn ask_digest(code: &[u8], line: &[u8], why: &[u8]) -> String {
    let mut h = Sha256::new();
    h.update(code);
    h.update(b"\n");
    h.update(line);
    h.update(b"\n");
    h.update(why);
    let d = h.finalize();
    let mut out = [0u8; DIGEST_LEN];
    hex_into(&d[..DIGEST_LEN / 2], &mut out);
    String::from_utf8_lossy(&out).into_owned()
}

/// The 64-hex answer MAC, or None if the message would not fit the C firmware's 96-byte buffer
/// (an id or digest longer than the protocol allows).
pub fn answer_mac(key: &[u8; KEY_LEN], id: &str, ok: bool, digest: &str) -> Option<String> {
    let verdict = if ok { "yes" } else { "no" };
    let msg_len = "pocket-v3/answer|".len() + id.len() + 1 + verdict.len() + 1 + digest.len();
    if msg_len >= 96 {
        return None;
    }
    let mut m = <Hmac<Sha256> as Mac>::new_from_slice(key).ok()?;
    m.update(b"pocket-v3/answer|");
    m.update(id.as_bytes());
    m.update(b"|");
    m.update(verdict.as_bytes());
    m.update(b"|");
    m.update(digest.as_bytes());
    let mac = m.finalize().into_bytes();
    let mut out = [0u8; MAC_HEX_LEN];
    hex_into(&mac, &mut out);
    Some(String::from_utf8_lossy(&out).into_owned())
}

/// Known-answer check: the same vectors host_check/answer_mac.py prints
/// (k0 = bytes 0x00..0x1f, k1 = 32 x 0xff). True when all match.
#[cfg(any(feature = "hmac-selftest", test))]
pub fn selftest() -> bool {
    // (key index, id, ok, text digest, expected mac), from `answer_mac.py --c`.
    const VECTORS: [(usize, &str, bool, &str, &str); 4] = [
        (0, "0123456789abcdef", true, "54efb71151efc610", "14df952a7740bd5f1adbc7124239d2632e75545f0055f8b2631a1e83676ac233"),
        (0, "0123456789abcdef", false, "54efb71151efc610", "e553c4864d8617126e3494d55359af306a046e10bfcd2fd482b437805d7766a8"),
        (1, "fedcba9876543210", true, "bc77747558ffbbff", "29bc13fd56b88ffa49f4cfe8d2847b221047dec96f6e28759e161e06cf9210c2"),
        (1, "00000000000000ff", false, "2affc8ebd3964e69", "689df08d271c343d5bd4d18be30b90c5a444f4e0f9826663cf484245090d5cd9"),
    ];
    // The digests above come from these prompts; checking them covers ask_digest too.
    const PROMPTS: [(&str, &str, &str); 4] = [
        ("7F3A", "press ctrl+w", "closes a window or app"),
        ("7F3A", "press ctrl+w", "closes a window or app"),
        ("00AB", "click 512 300", ""),
        ("ZZ99", "type <5 characters>", "x"),
    ];
    let mut keys = [[0u8; KEY_LEN]; 2];
    for i in 0..KEY_LEN {
        keys[0][i] = i as u8;
        keys[1][i] = 0xFF;
    }
    let mut all = true;
    for (i, ((k, id, ok, digest, want), (c, l, w))) in VECTORS.iter().zip(PROMPTS.iter()).enumerate() {
        let d_ok = ask_digest(c.as_bytes(), l.as_bytes(), w.as_bytes()) == *digest;
        let m_ok = answer_mac(&keys[*k], id, *ok, digest).as_deref() == Some(*want);
        if !(d_ok && m_ok) {
            log::error!(target: "gate-mac", "vector {i} failed");
        }
        all &= d_ok && m_ok;
    }
    log::info!(target: "gate-mac", "self-test {} ({} vectors)", if all { "passed" } else { "FAILED" }, VECTORS.len());
    all
}

#[cfg(not(any(feature = "hmac-selftest", test)))]
pub fn selftest() -> bool {
    true
}
