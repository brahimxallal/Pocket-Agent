//! The safety core of the Pocket V3 host: the floor, node approvals, the gate
//! between the brain and the hands, and the actor that runs a batch honestly.

pub mod actions;
pub mod approval;
pub mod floor;
pub mod gate;
pub mod guards;
pub mod screen;
pub mod words;

pub use actions::{chunks, mapped, plan_rect, ActOptions, Actor, BatchResult, Outcome, PointerCheck, ONE_RISKY, UNSUPPORTED};
pub use approval::{answer_mac, ask_code, ask_digest, new_ask_id, verify_answer};
pub use floor::{
    floor_reason, glob_match, has_word, KeyState, CLOSING_KEYS, KEY_ALIASES, RISKY_WORDS,
};
pub use guards::{GuardOptions, Guards};
pub use screen::{needs_around, screen_reason};
pub use gate::{
    ask_line, AllowAll, Decision, Gate, GateOptions, Icons, Planned, Rules, Screen, UnlabeledClicks,
    Verdict,
};
