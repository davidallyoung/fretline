use super::{STEP, signal::*, summary};
use crate::audio;
use anyhow::Result;
use serde_json::{Map, Value, json};
use std::{collections::BTreeMap, fs, path::Path};

fn valid_key(key: &str) -> bool {
    if matches!(key, "center-solo" | "center-backing") {
        return true;
    }
    let Some((position, tone)) = key.split_once('-') else {
        return false;
    };
    matches!(position, "left" | "center" | "right")
        && matches!(
            tone,
            "low" | "high" | "low-1" | "low-2" | "high-1" | "high-2"
        )
}

fn read_part(path: &Path, frames: usize) -> Option<Vec<f32>> {
    let samples = audio::read(path).ok()?;
    if samples.len() != frames {
        return None;
    }
    let mono: Vec<_> = samples.into_iter().map(|[l, r]| (l + r) * 0.5).collect();
    (mono.iter().all(|v| v.is_finite()) && mono.iter().any(|v| v.abs() > 1e-6)).then_some(mono)
}

pub fn catalog(directory: &Path) -> Result<Map<String, Value>> {
    let mut stems = Map::new();
    let electric = directory.join("electric-guitar.wav");
    if !electric.is_file() {
        return Ok(stems);
    }
    let mut keys = vec![];
    for entry in fs::read_dir(directory)? {
        let name = entry?.file_name();
        if let Some(key) = name
            .to_str()
            .and_then(|s| s.strip_prefix("guitar-"))
            .and_then(|s| s.strip_suffix(".wav"))
            .filter(|s| valid_key(s))
        {
            keys.push(key.to_owned());
        }
    }
    if keys.is_empty() {
        return Ok(stems);
    }
    let frames = audio::read(&electric)?.len();
    let mut parts = Parts::new();
    for key in keys {
        if let Some(mono) = read_part(&directory.join(format!("guitar-{key}.wav")), frames) {
            parts.insert(key, Part::new(mono));
        }
    }
    let mut labels = BTreeMap::new();
    for method in ["guitar", "guided"] {
        let mut publish = Vec::new();
        for (key, part) in &mut parts {
            if method == "guided" {
                let path = directory.join(format!("guided-{key}.wav"));
                let Some(mono) = read_part(&path, frames) else {
                    continue;
                };
                if mono == part.samples {
                    continue;
                }
                *part = Part::new(mono);
            }
            publish.push(key.clone());
        }
        let cues = choose(&parts, (frames / STEP).clamp(1, 35));
        for key in publish {
            let primary = format!("guitar-{key}");
            let part = &parts[&key];
            let mut info = summary(&part.samples, 1);
            info["primary"] = json!(primary);
            info["label"] = if method == "guided" {
                stems[&primary]["label"].clone()
            } else {
                let side = match key.split('-').next() {
                    Some("left") => "Left",
                    Some("right") => "Right",
                    _ => "Center",
                };
                let mut label = format!("{} · {side}", part.role());
                let index = labels.entry(label.clone()).or_insert(0);
                *index += 1;
                if *index > 1 {
                    label.push_str(&format!(" {index}"));
                }
                json!(label)
            };
            info["cue"] = json!(
                (cues.get(&key).copied().unwrap_or_default() as f64 * 10. - 25.).max(0.) / 100.
            );
            stems.insert(format!("{method}-{key}"), info);
        }
    }
    Ok(stems)
}

pub(super) type Parts = BTreeMap<String, Part>;

pub(super) struct Part {
    pub samples: Vec<f32>,
    pub features: Features,
}

pub(super) struct Features {
    pub power: Vec<f64>,
    pub bands: Vec<[f64; 8]>,
    register: Vec<f64>,
}

impl Features {
    pub fn new(samples: &[f32]) -> Self {
        let mut fft = Spectrum::new(STEP, false);
        let mut energy = Vec::new();
        let mut bands = Vec::new();
        let mut register = Vec::new();
        for block in samples.chunks(STEP) {
            energy.push(power(block) / STEP as f64);
            fft.read(block, 0);
            let mut row = [0.; 8];
            let mut peak = 8;
            let mut band = 0;
            for (k, bin) in fft.bins[..=STEP / 2].iter().enumerate() {
                if (8..95).contains(&k) && bin.norm_sqr() > fft.bins[peak].norm_sqr() {
                    peak = k;
                }
                if band < 7 && k == 10 << band {
                    band += 1;
                }
                row[band] += bin.norm_sqr();
            }
            bands.push(row);
            register.push((peak * 10) as f64);
        }
        Self {
            power: energy,
            bands,
            register,
        }
    }
}

impl Part {
    pub fn new(samples: Vec<f32>) -> Self {
        let features = Features::new(&samples);
        Self { samples, features }
    }
    fn role(&self) -> &'static str {
        let power = &self.features.power;
        let threshold = 0.02 * max(power);
        let active: Vec<_> = (0..power.len())
            .filter(|&i| power[i] > threshold)
            .map(|i| i as f64)
            .collect();
        let first = percentile(&active, 0.05) / power.len() as f64;
        let last = percentile(&active, 0.95) / power.len() as f64;
        let duty = active.len() as f64 / power.len() as f64;
        if (active.iter().filter(|&&i| i < 30.).count() as f64) > 0.4 * power.len().min(30) as f64
            && first < 0.12
            && duty < 0.5
        {
            return "Intro guitar";
        }
        if first > 0.8 {
            return "Outro guitar";
        }
        let pitches: Vec<_> = active
            .iter()
            .map(|&i| self.features.register[i as usize])
            .collect();
        let register = percentile(&pitches, 0.5);
        if register >= 280. || last - first < 0.28 && register >= 200. {
            "Lead guitar"
        } else if duty < 0.25 {
            "Additional guitar"
        } else if register < 200. {
            "Rhythm guitar"
        } else {
            "Strummed guitar"
        }
    }
}

pub(super) fn choose(parts: &Parts, length: usize) -> BTreeMap<String, usize> {
    let mut choices = BTreeMap::new();
    let Some(first) = parts.values().next() else {
        return choices;
    };
    let mut total = vec![0.; first.features.power.len()];
    for part in parts.values() {
        for (v, p) in total.iter_mut().zip(&part.features.power) {
            *v += p;
        }
    }
    for (key, part) in parts {
        let power = &part.features.power;
        let peak = max(power);
        if power.len() < length || peak < 1e-12 {
            continue;
        }
        let mut shape = vec![];
        let mut typical = [0.; 8];
        let mut score = vec![];
        for (i, band) in part.features.bands.iter().enumerate() {
            let mut row = band.map(|v| v.sqrt().sqrt());
            let norm = dot(&row, &row).sqrt() + 1e-9;
            let db = 10. * (power[i] / (peak + 1e-15) + 1e-10).log10();
            let strength = ((db + 26.) / 18.).clamp(0., 1.);
            for (x, t) in row.iter_mut().zip(&mut typical) {
                *x /= norm;
                *t += *x * strength;
            }
            shape.push(row);
            score.push((power[i] / (total[i] + 1e-12)).min(1.).sqrt() * strength);
        }
        let size = dot(&typical, &typical).sqrt() + 1e-9;
        let active: Vec<_> = power.iter().map(|&v| f64::from(v > peak * 0.01)).collect();
        let support = rolling(&active, 100, false);
        for (i, s) in score.iter_mut().enumerate() {
            *s *= support[i] * (dot(&typical, &shape[i]) / size).powi(2);
        }
        let mut best = f64::NEG_INFINITY;
        let mut start = 0;
        for (i, window) in score.windows(length).enumerate() {
            let sum = window.iter().sum::<f64>();
            if sum > best {
                best = sum;
                start = i;
            }
        }
        choices.insert(key.clone(), start);
    }
    choices
}
