mod guitar;
mod melody;
mod native;
use crate::analysis::signal::{Spectrum, hann};
use anyhow::Result;
use ort::{session::Session, value::TensorRef};
use rustfft::num_complex::Complex64;
use serde::{Deserialize, Serialize};
use std::{
    collections::HashMap,
    f64::consts::PI,
    path::{Path, PathBuf},
    sync::Mutex,
};

const RATE: f64 = 22050.0;
const HOP: usize = 256;
const SECONDS: f64 = HOP as f64 / RATE;
const MIN_FRAMES: usize = 6;
const FIRST: usize = 28;
const PITCHES: usize = 66;
const KEYS: usize = 88;
const OFFSET: usize = FIRST - 21;

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Note {
    pub start: f64,
    pub end: f64,
    pub pitch: i32,
    pub confidence: f64,
}

pub fn detect(
    mono: &[f32],
    part: &str,
    detector: &str,
    models: &Path,
    progress: &dyn Fn(&str, f64),
) -> Result<Vec<Note>> {
    let update = |p: f64| progress("Detecting notes", p);
    update(0.0);
    let peak = mono.iter().map(|s| s.abs()).fold(0.0, f32::max);
    let duration = mono.len() as f64 / 44100.0;
    let melody = detector == "melody";
    if peak < 0.0001 || (melody && duration < 0.07) {
        update(1.0);
        return Ok(Vec::new());
    }
    let mono = mono.iter().map(|x| x * (0.92 / peak)).collect::<Vec<_>>();
    let notes = if melody {
        melody::detect(&resample(&mono, 160, 441), duration, models, &update)?
    } else {
        let guitar = matches!(
            part,
            "guitar" | "acoustic-guitar" | "electric-guitar" | "left" | "center" | "right"
        );
        let samples = resample(&mono, 1, 2);
        let (frames, attacks) = activations(&samples, models, &|p| {
            update(if guitar { 0.6 * p } else { p })
        })?;
        if guitar {
            guitar::detect(&samples, &frames, &attacks, duration, models, &|p| {
                update(0.6 + 0.39 * p)
            })?
        } else {
            chords(&frames, &attacks, duration)
        }
    };
    update(1.0);
    Ok(notes)
}

fn frequency(pitch: f64) -> f64 {
    440.0 * 2f64.powf((pitch - 69.0) / 12.0)
}
fn spectrum(fft: &mut Spectrum, samples: &[f32], center: usize, window: &[f32]) {
    fft.bins.fill(Complex64::default());
    for (i, &w) in window.iter().enumerate() {
        if let Some(&x) = samples.get((center + i).wrapping_sub(window.len() / 2)) {
            fft.bins[i].re = (x * w) as f64;
        }
    }
    fft.forward();
}

pub(crate) fn resample(input: &[f32], up: usize, down: usize) -> Vec<f32> {
    let scale = up.max(down);
    let half = 10 * scale;
    let kernel: Vec<_> = (0..=2 * half)
        .map(|t| {
            let i = t as f64 - half as f64;
            let phase = PI * i / scale as f64;
            let sinc = if t == half { 1.0 } else { phase.sin() / phase };
            let square = 25.0 * (1.0 - (i / half as f64).powi(2));
            let (mut term, mut sum, mut n) = (1.0, 1.0, 1.0);
            while term > 1e-16 {
                term *= square / (4.0 * n * n);
                sum += term;
                n += 1.0;
            }
            sinc * sum
        })
        .collect();
    let sum = kernel.iter().sum::<f64>();
    let taps: Vec<_> = kernel
        .iter()
        .map(|x| (x / sum) as f32 * up as f32)
        .collect();
    (0..(input.len() * up).div_ceil(down))
        .map(|i| {
            let center = i * down;
            let first = center.saturating_sub(half).div_ceil(up);
            let last = input.len().min((center + half) / up + 1);
            (first..last)
                .map(|j| taps[center + half - j * up] * input[j])
                .sum()
        })
        .collect()
}

fn activations(
    samples: &[f32],
    models: &Path,
    progress: &dyn Fn(f64),
) -> Result<(Vec<f32>, Vec<f32>)> {
    const WIDTH: usize = 43844;
    const MARGIN: usize = 15;
    const STEP: usize = 172 - 2 * MARGIN;
    static SESSION: Mutex<Option<(PathBuf, Session)>> = Mutex::new(None);
    let path = models.join("nmp.onnx");
    let mut slot = SESSION.lock().unwrap_or_else(|e| e.into_inner());
    if slot.as_ref().is_none_or(|(file, _)| *file != path) {
        let session = Session::builder()?
            .with_intra_threads(2)?
            .commit_from_file(&path)?;
        *slot = Some((path, session));
    }
    let session = &mut slot.as_mut().unwrap().1;
    let count = samples.len().div_ceil(HOP);
    let mut frames = vec![0f32; count * KEYS];
    let mut attacks = vec![0f32; frames.len()];
    let mut window = vec![0f32; WIDTH];
    for start in (0..count).step_by(STEP) {
        let left = start.saturating_sub(MARGIN) * HOP;
        let pad = MARGIN.saturating_sub(start) * HOP;
        let len = (WIDTH - pad).min(samples.len() - left);
        window.fill(0.0);
        window[pad..pad + len].copy_from_slice(&samples[left..left + len]);
        let input = TensorRef::from_array_view(([1, WIDTH, 1], &window[..]))?;
        let outputs = session.run(ort::inputs![input])?;
        let stop = (start + STEP).min(count);
        for (name, out) in [
            ("StatefulPartitionedCall:1", &mut frames),
            ("StatefulPartitionedCall:2", &mut attacks),
        ] {
            let (_, data) = outputs[name].try_extract_tensor::<f32>()?;
            out[start * KEYS..stop * KEYS]
                .copy_from_slice(&data[MARGIN * KEYS..(MARGIN + stop - start) * KEYS]);
        }
        progress(0.95 * stop as f64 / count as f64);
    }
    Ok((frames, attacks))
}

fn peaks(values: &[f64], height: f64, distance: usize, prominence: f64) -> Vec<usize> {
    let mut candidates = Vec::new();
    let mut i = 1;
    while i + 1 < values.len() {
        if values[i] >= height && values[i] > values[i - 1] {
            let left = i;
            while i + 1 < values.len() && values[i + 1] == values[i] {
                i += 1;
            }
            if i + 1 < values.len() && values[i + 1] < values[i] {
                candidates.push((left + i) / 2);
            }
        }
        i += 1;
    }
    candidates.sort_by(|&a, &b| values[a].total_cmp(&values[b]));
    let mut blocked = vec![false; values.len()];
    let mut selected = Vec::new();
    for i in candidates.into_iter().rev() {
        if blocked[i] {
            continue;
        }
        blocked[i.saturating_sub(distance - 1)..(i + distance).min(values.len())].fill(true);
        let falls = |step: isize| {
            let mut j = i.wrapping_add_signed(step);
            while j < values.len() && values[j] <= values[i] {
                if values[j] <= values[i] - prominence {
                    return true;
                }
                j = j.wrapping_add_signed(step);
            }
            false
        };
        if prominence == 0.0 || falls(-1) && falls(1) {
            selected.push(i);
        }
    }
    selected.sort_unstable();
    selected
}

fn chords(frames: &[f32], attacks: &[f32], duration: f64) -> Vec<Note> {
    let count = frames.len() / KEYS;
    let mut notes = Vec::new();
    let mut strengths = HashMap::new();
    for key in OFFSET..OFFSET + PITCHES {
        let pitch = key as i32 + 21;
        let activity = |i: usize| frames[i * KEYS + key];
        let values: Vec<_> = attacks
            .chunks_exact(KEYS)
            .map(|row| row[key] as f64)
            .collect();
        let mut peaks = peaks(&values, 0.55, MIN_FRAMES, 0.2).into_iter().peekable();
        let mut t = 0;
        while t < count {
            if activity(t) < 0.3 {
                t += 1;
                continue;
            }
            let left = t;
            t += 1;
            let mut right = t;
            while t < count && t - right < 5 {
                if activity(t) >= 0.3 {
                    right = t + 1;
                }
                t += 1;
            }
            if right - left < MIN_FRAMES {
                continue;
            }
            while peaks.next_if(|i| *i + 4 < left).is_some() {}
            let mut starts = Vec::new();
            while let Some(i) = peaks.next_if(|i| *i <= right - MIN_FRAMES) {
                starts.push(i);
            }
            if starts.is_empty() || starts[0] >= left + MIN_FRAMES {
                starts.insert(0, left);
            }
            if starts.len() == 2 && starts[1] - starts[0] <= 13 {
                let between = (left.max(starts[0])..starts[1]).map(activity);
                if between.clone().fold(0.0, f32::max)
                    - between.rev().take(3).fold(f32::INFINITY, f32::min)
                    < 0.05
                {
                    starts.pop();
                }
            }
            starts.push(right);
            for pair in starts.windows(2) {
                let (start, stop) = (pair[0], pair[1]);
                let from = left.max(start);
                let values_in_note = (from..stop).map(activity);
                let strength = values_in_note.clone().sum::<f32>() / (stop - from) as f32;
                if strength < 0.4
                    || values[start] < 0.5 && values_in_note.fold(0.0, f32::max) < 0.58
                {
                    continue;
                }
                if strength < 0.46
                    && (start.saturating_sub(3)..=start + 3).any(|j| {
                        strengths
                            .get(&(pitch - 12, j))
                            .is_some_and(|s: &f32| *s as f64 > strength as f64 + 0.2)
                    })
                {
                    continue;
                }
                strengths.insert((pitch, start), strength);
                notes.push(Note {
                    pitch,
                    start: start as f64 * SECONDS,
                    end: duration.min(stop as f64 * SECONDS),
                    confidence: strength as f64,
                });
            }
        }
    }
    notes.sort_by(|a, b| a.start.total_cmp(&b.start));
    notes
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn no_model_needed_for_silence() {
        let mut stages = Vec::new();
        for detector in ["chords", "melody"] {
            let progress = std::cell::Cell::new(0.0);
            assert!(
                detect(
                    &[0.0; 4096],
                    "electric-guitar",
                    detector,
                    Path::new("missing"),
                    &|_, p| progress.set(p)
                )
                .unwrap()
                .is_empty()
            );
            stages.push(progress.get());
        }
        assert_eq!(stages, [1.0, 1.0]);
    }
    #[test]
    fn peaks_tie_break_and_plateau() {
        assert_eq!(peaks(&[0., 1., 1., 1., 0., 1., 0.], 0.5, 4, 0.2), [5]);
        assert_eq!(peaks(&[0., 1., 1., 1., 0.], 0.5, 4, 0.2), [2]);
    }
}
