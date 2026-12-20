use crate::http::Error;
use anyhow::{Result, bail, ensure};
use serde_json::{Map, Value};

const STANDARD: [i32; 6] = [40, 45, 50, 55, 59, 64];

pub fn instrument(data: &Value) -> Result<([i32; 6], i32)> {
    let invalid = "Invalid tuning or capo.";
    let mut tuning = STANDARD;
    if let Some(raw) = data.get("tuning") {
        let Ok(strings) = serde_json::from_value::<[i32; 6]>(raw.clone()) else {
            bail!(invalid)
        };
        ensure!(strings.iter().all(|p| (28..=75).contains(p)), invalid);
        tuning = strings;
    }
    let capo = data
        .get("capo")
        .map_or(Some(0), Value::as_i64)
        .unwrap_or(-1);
    ensure!((0..=12).contains(&capo), invalid);
    Ok((tuning, capo as i32))
}

#[derive(Hash, PartialEq, Eq, Clone)]
pub struct Detection {
    pub part: String,
    pub channel: String,
    pub detector: String,
}

pub struct Tab {
    pub source: Detection,
    pub tuning: [i32; 6],
    pub capo: i32,
    pub threshold: f64,
    pub positions: Vec<(f64, Option<i32>)>,
}

pub enum Request {
    Split,
    Tab(Tab),
    Demo,
}

impl Request {
    pub fn parse(data: &Value, stems: &Map<String, Value>) -> Result<Self, Error> {
        let bad = Error::bad;
        let text = |name: &str, default: &'static str| {
            data.get(name).map_or(default, |v| v.as_str().unwrap_or(""))
        };
        if text("model", "mega") != "mega" {
            return Err(bad("Only MVSep Mega is supported."));
        }
        let detector = text("detector", "chords");
        if !matches!(detector, "chords" | "melody") {
            return Err(bad("Choose a note detection mode."));
        }
        let threshold = data
            .get("threshold")
            .map_or(Some(0.), Value::as_f64)
            .unwrap_or(-1.);
        if !matches!(threshold, 0.0 | 0.5 | 0.6) {
            return Err(bad("Choose an available note filter."));
        }
        let (tuning, capo) = instrument(data).map_err(|_| bad("Invalid tuning or capo."))?;
        let channel = text("channel", "both");
        let part = text("part", "guitar");
        let mode = text("mode", "");
        if !matches!(channel, "both" | "0" | "1") || !matches!(mode, "split" | "tab") {
            return Err(bad("Invalid analysis request."));
        }
        if mode == "tab" && !stems.contains_key(part) {
            return Err(bad("Choose a separated track first."));
        }
        if mode == "split" && !stems.is_empty() {
            return Err(Error::conflict(
                "These stems are already available. Reload to refresh the list.",
            ));
        }
        let mut positions = Vec::new();
        if let Some(list) = data.get("positions") {
            let mut prev = -1.;
            for pair in list
                .as_array()
                .ok_or_else(|| bad("Expected a list of neck position changes."))?
            {
                if pair.as_array().is_none_or(|p| p.len() != 2) {
                    return Err(bad("Each neck position needs a time and a fret."));
                }
                let msg = "Choose valid fret ranges in time order.";
                let (time, fret): (f64, Option<i32>) =
                    serde_json::from_value(pair.clone()).map_err(|_| bad(msg))?;
                if !(0.0..=600.).contains(&time)
                    || time <= prev
                    || fret.is_some_and(|f| !(0..=21 - capo).contains(&f))
                {
                    return Err(bad(msg));
                }
                positions.push((time, fret));
                prev = time;
            }
        }
        if mode == "split" {
            return Ok(Self::Split);
        }
        Ok(Self::Tab(Tab {
            source: Detection {
                part: part.into(),
                channel: channel.into(),
                detector: detector.into(),
            },
            tuning,
            capo,
            threshold,
            positions,
        }))
    }
}
