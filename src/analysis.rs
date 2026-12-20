mod catalog;
mod continuity;
mod guidance;
pub mod measurements;
mod rhythm;
mod sections;
pub(crate) mod signal;
mod spatial;
mod tonality;

pub use catalog::catalog;
pub use spatial::split;

use anyhow::{Result, ensure};
use serde_json::{Value, json};

const RATE: usize = 44_100;
const STEP: usize = RATE / 10;
const SIZE: usize = 4096;
const HOP: usize = SIZE / 4;

fn summary(samples: &[f32], channels: usize) -> Value {
    let frames = samples.len() / channels;
    let mut energy = 0.;
    let mut peaks = Vec::with_capacity(1200);
    for block in samples.chunks(frames.div_ceil(1200) * channels) {
        let mut peak = 0f32;
        for &x in block {
            peak = peak.max(x.abs());
            energy += (x * x) as f64;
        }
        peaks.push(peak as f64);
    }
    let level = (100. * (energy / samples.len() as f64).max(1e-12).log10()).round_ties_even() / 10.;
    let maximum = signal::max(&peaks).max(0.001);
    for v in &mut peaks {
        *v = (*v / maximum * 1000.).round_ties_even() / 1000.;
    }
    json!({"duration":frames as f64/RATE as f64,"wave":peaks,"level":level})
}

pub fn describe(samples: &[[f32; 2]], mix: bool) -> Result<Value> {
    ensure!(!samples.is_empty(), "Empty audio.");
    let mut result = summary(samples.as_flattened(), 2);
    if mix {
        let mono: Vec<_> = samples.iter().map(|[l, r]| (l + r) * 0.5).collect();
        result["tonality"] = tonality::estimate(&mono).unwrap_or_default();
        result["rhythm"] = rhythm::estimate(&mono).unwrap_or_default();
    }
    Ok(result)
}

#[cfg(test)]
mod tests;
