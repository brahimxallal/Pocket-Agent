//! Find adapters by name. Each adapter has its own options type that refuses
//! unknown fields, so a typo fails here, before anything runs.

use std::sync::Arc;

use pocket_types::{FrameSource, Indicator, InputSink};
use pocket_wire::config::{AdapterSpec, ConfigError};

use crate::{fake, nodes, s3, sim};

/// Frame sources by name.
pub const FRAMES: [&str; 4] = ["fake", "pc-capture", "s3-mjpeg", "sim"];
/// Hands by name.
pub const INPUTS: [&str; 3] = ["fake", "s3-promicro", "sim"];
/// Indicators by name.
pub const INDICATORS: [&str; 3] = ["eyes-serial", "log", "nodes-ws"];

fn unknown(seam: &str, name: &str, names: &[&str]) -> ConfigError {
    ConfigError(format!("no {seam} adapter named {name:?} (available: {})", names.join(", ")))
}

#[allow(dead_code)]
fn not_built(name: &str, feature: &str) -> ConfigError {
    ConfigError(format!("{name} needs the {feature:?} feature of pocket-adapters, which this build left out"))
}

/// The frames seam from `[frames]`.
pub fn build_frames(spec: &AdapterSpec) -> Result<Arc<dyn FrameSource>, ConfigError> {
    let at = "frames";
    Ok(match spec.use_.as_str() {
        "fake" => Arc::new(fake::FakeFrames::new(spec.options_as(at)?)?),
        "sim" => Arc::new(sim::SimFrames::new(spec.options_as(at)?)?),
        "s3-mjpeg" => Arc::new(s3::S3Frames::new(spec.options_as(at)?)?),
        #[cfg(feature = "pc-capture")]
        "pc-capture" => Arc::new(crate::pc_capture::PcCapture::new(spec.options_as(at)?)?),
        #[cfg(not(feature = "pc-capture"))]
        "pc-capture" => return Err(not_built("pc-capture", "pc-capture")),
        other => return Err(unknown(at, other, &FRAMES)),
    })
}

/// The input seam from `[input]`.
pub fn build_input(spec: &AdapterSpec) -> Result<Arc<dyn InputSink>, ConfigError> {
    let at = "input";
    Ok(match spec.use_.as_str() {
        "fake" => Arc::new(fake::FakeInput::new(spec.options_as(at)?)?),
        "sim" => Arc::new(sim::SimInput::new(spec.options_as(at)?)),
        "s3-promicro" => Arc::new(s3::S3Input::new(spec.options_as(at)?)?),
        other => return Err(unknown(at, other, &INPUTS)),
    })
}

/// One indicator from `[[indicators]]`.
pub fn build_indicator(spec: &AdapterSpec) -> Result<Arc<dyn Indicator>, ConfigError> {
    let at = "indicators";
    Ok(match spec.use_.as_str() {
        "log" => Arc::new(nodes::LogIndicator::new(spec.options_as(at)?)),
        "nodes-ws" => Arc::new(nodes::NodesWebSocket::new(spec.options_as(at)?)?),
        #[cfg(feature = "serial")]
        "eyes-serial" => Arc::new(nodes::EyesSerial::new(spec.options_as(at)?)?),
        #[cfg(not(feature = "serial"))]
        "eyes-serial" => {
            let _: nodes::EyesSerialOptions = spec.options_as(at)?;
            return Err(not_built("eyes-serial", "serial"));
        }
        other => return Err(unknown(at, other, &INDICATORS)),
    })
}
