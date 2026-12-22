//! Pocket V3 adapters: what fills the frames, input and indicator seams.
//!
//! - `s3`: the S3 capture board over pinned HTTPS (frames and HID input)
//! - `nodes`: the gate nodes over wss://, the wired eyes node, a log
//! - `sim`: a simulated PC screen, to try things with no board
//! - `pc_capture`: this PC's own screen (feature "pc-capture")
//! - `fake`: a still screen and recording hands
//!
//! `registry` builds any of them from a pocket.toml `use = "..."` section.

pub mod fake;
pub mod font;
pub mod multipart;
pub mod nodes;
#[cfg(feature = "pc-capture")]
pub mod pc_capture;
pub mod registry;
pub mod s3;
pub mod sim;
pub mod tls;


pub use registry::{build_frames, build_indicator, build_input};
