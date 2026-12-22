//! `pocket ai`: does the model answer, and can it see?
//!
//! Sends one small picture with a random number on it and asks what the number
//! is. Nothing of the PC's screen goes out, no board is needed, and the key is
//! never printed.

use std::io::Cursor;
use std::sync::Arc;
use std::time::Instant;

use anyhow::{anyhow, bail, Result};
use bytes::Bytes;
use image::{Rgb, RgbImage};
use pocket_brain::{model, Model, PocketOptions};
use pocket_wire::config::PocketConfig;
use serde_json::Value;

const ASK: &str = "What number is on this picture? Answer with JSON only: {\"number\": \"the digits\"}";

fn picture(number: u32) -> Result<Bytes> {
    let mut img = RgbImage::from_pixel(320, 180, Rgb([245, 245, 245]));
    pocket_adapters::font::draw(&mut img, 60, 60, &number.to_string(), [20, 20, 20], 8);
    let mut out = Cursor::new(Vec::new());
    image::codecs::jpeg::JpegEncoder::new_with_quality(&mut out, 90).encode_image(&img)?;
    Ok(Bytes::from(out.into_inner()))
}

/// The digits in the model's answer, however it wrote them.
fn digits(v: &Value) -> String {
    match v.get("number") {
        Some(Value::String(s)) => s.chars().filter(char::is_ascii_digit).collect(),
        Some(n) => n.to_string(),
        None => String::new(),
    }
}

/// Ask `name` twice: the first call opens the connection, the second shows the usual wait.
pub async fn one(m: &Arc<dyn Model>, name: &str) -> Result<(bool, f64, f64)> {
    let mut took = [0.0; 2];
    let mut right = true;
    for t in &mut took {
        let number = rand::random::<u32>() % 9000 + 1000;
        let pic = picture(number)?;
        let t0 = Instant::now();
        let v = m.json("test", name, ASK, &[pic]).await.map_err(|e| anyhow!("{e}"))?;
        *t = t0.elapsed().as_secs_f64();
        right &= digits(&v) == number.to_string();
    }
    Ok((right, took[0], took[1]))
}

pub async fn run(cfg: &PocketConfig) -> Result<bool> {
    if cfg.brain.use_ != "pocket" {
        bail!("this config uses the {} brain, which has its own link; `pocket ai` tests [brain] use = \"pocket\"", cfg.brain.use_);
    }
    let o: PocketOptions = cfg.brain.options_as("brain").map_err(|e| anyhow!("{e}"))?;
    let m = model::make(&o.provider, &o.provider_options).map_err(|e| anyhow!("{e}"))?;
    let mut names: Vec<&str> = if o.mode == "careful" { vec![&o.planner, &o.executor, &o.grounder, &o.checker] } else { vec![&o.model, &o.grounder, &o.checker] };
    names.push(if o.looker.is_empty() { &o.checker } else { &o.looker });
    let mut seen = Vec::new();
    names.retain(|n| !seen.contains(n) && { seen.push(*n); true });
    let mut ok = true;
    for n in names {
        match one(&m, n).await {
            Ok((true, first, next)) => println!("{n}: answered in {first:.2} s, then {next:.2} s, and read the number on the test picture"),
            Ok((false, first, next)) => {
                println!("{n}: answered in {first:.2} s, then {next:.2} s, but misread the test picture. Does this model take pictures?");
                ok = false;
            }
            Err(e) => {
                println!("{n}: no answer. {e}");
                ok = false;
            }
        }
    }
    println!("{}", if ok { "The link to the AI works." } else { "The link to the AI does not work yet." });
    Ok(ok)
}
