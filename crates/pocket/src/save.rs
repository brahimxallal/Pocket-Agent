//! `pocket save`: a task that worked, as steps to do again.

use std::collections::BTreeMap;
use std::path::Path;

use anyhow::{bail, Result};
use pocket_wire::saved::{SavedTask, Step};
use serde_json::Value;

/// The steps in a task folder's trace. Typed text is not in the trace, only its
/// length, so each one becomes an input.
pub fn from_trace(folder: &Path, name: &str, about: &str) -> Result<SavedTask> {
    let text = std::fs::read_to_string(folder.join("trace.jsonl")).unwrap_or_default();
    let did: Vec<Value> = text
        .lines()
        .filter_map(|l| serde_json::from_str::<Value>(l).ok())
        .filter(|v| v["event"] == "did" && matches!(v["status"].as_str(), Some("sent" | "confirmed")))
        .collect();
    let mut t = SavedTask { name: name.into(), about: about.into(), ..Default::default() };
    let word = |v: &Value, k: &str| v[k].as_str().map(str::to_string);
    let spot = |v: &Value| v["near"].as_array().and_then(|a| Some([a.first()?.as_f64()?, a.get(1)?.as_f64()?]));
    for (i, v) in did.iter().enumerate() {
        let typing_next = did.get(i + 1).is_some_and(|n| n.get("type").is_some());
        if v.get("click").is_some() {
            if v["status"] == "sent" && !typing_next {
                continue; // it did nothing the first time
            }
            t.steps.push(Step { click: word(v, "click"), near: spot(v), right: v["right"] == true, double: v["double"] == true, ..Default::default() });
        } else if let Some(n) = v["type"].as_u64() {
            let input = format!("text{}", t.inputs.len() + 1);
            t.steps.push(Step { text: Some(format!("{{{{{input}}}}}")), ..Default::default() });
            t.inputs.insert(input, format!("{n} characters were typed here"));
        } else if v.get("press").is_some() {
            t.steps.push(Step { press: word(v, "press"), ..Default::default() });
        } else if v.get("scroll").is_some() {
            t.steps.push(Step { scroll: word(v, "scroll"), near: spot(v), notches: v["notches"].as_u64().map(|n| n as u32), ..Default::default() });
        } else if let Some(ms) = v["wait"].as_u64() {
            t.steps.push(Step { wait: Some(ms as u32), ..Default::default() });
        }
    }
    if t.steps.is_empty() {
        bail!("that task has no steps to save (no trace, or it did nothing)");
    }
    // Check it reads back as written.
    Ok(SavedTask::parse(name, &pocket_wire::saved::write(&t))?)
}

/// `--set note=hello` into a map.
pub fn inputs(set: &[String]) -> Result<BTreeMap<String, String>> {
    let mut out = BTreeMap::new();
    for s in set {
        let Some((k, v)) = s.split_once('=') else { bail!("--set takes name=value, not {s:?}") };
        out.insert(k.trim().to_string(), v.to_string());
    }
    Ok(out)
}
