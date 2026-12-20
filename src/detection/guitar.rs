use super::*;
use crate::analysis::signal::reflect;
use std::collections::VecDeque;

const BANDS: usize = 354;
const FFT: usize = 4096;

fn features(
    samples: &[f32],
    frames: &[f32],
    attacks: &[f32],
    start: usize,
    size: usize,
) -> (Vec<f32>, Vec<f32>) {
    let mut fft = Spectrum::new(FFT, false);
    let window = hann(2048, false);
    let phase = hann(1536, false);
    let mut spectral = vec![[0f32; BANDS]; size];
    let mut power = vec![0f32; size];
    let mut polyphony = vec![0f32; size];
    let frequencies: Vec<_> = (0..BANDS)
        .map(|b| (frequency(16.0 + b as f64 / 3.0) * FFT as f64 / RATE).min((FFT / 2 - 1) as f64))
        .collect();
    for t in 0..size {
        spectrum(&mut fft, samples, (start + t) * HOP, &window);
        for (b, &f) in frequencies.iter().enumerate() {
            let i = f as usize;
            let energy =
                (1.0 - f.fract()) * fft.bins[i].norm() + f.fract() * fft.bins[i + 1].norm();
            spectral[t][b] = (1.0 + 10.0 * energy).ln() as f32;
            power[t] += spectral[t][b];
        }
        power[t] /= BANDS as f32;
        let row = (start + t) * KEYS;
        polyphony[t] = frames[row..row + KEYS]
            .iter()
            .map(|v| (v - 0.28).max(0.0))
            .sum();
    }

    let mut basic = vec![0f32; size * PITCHES * 48];
    let mut extra = vec![0f32; size * PITCHES * 64];
    let centers = [0.5f64, 1., 2., 3., 4., 5., 6., 7., 8.]
        .map(|h| (36.0 * h.log2()).round_ties_even() as isize);
    let mut previous = [Complex64::default(); PITCHES * 5];
    let mut drift = [0f64; PITCHES * 5];
    let harmonics: Vec<_> = (0..PITCHES * 5)
        .map(|i| {
            let freq = frequency((FIRST + i / 5) as f64) * (1 + i % 5) as f64;
            let bin = (freq * FFT as f64 / RATE).round_ties_even() as usize;
            (
                bin,
                Complex64::from_polar(1.0, -2.0 * PI * HOP as f64 / RATE * freq),
            )
        })
        .collect();
    let mut means = [0.0; PITCHES];
    let mut poly_mean = 0.0;
    for t in 0..size {
        let frame = t as isize;
        let poly = |i| polyphony[reflect(i, size)] as f64;
        if t == 0 {
            poly_mean = (-60..60).map(poly).sum();
        } else {
            poly_mean += poly(frame + 59) - poly(frame - 61);
        }
        spectrum(&mut fft, samples, (start + t) * HOP, &phase);
        let row = (start + t) * KEYS + OFFSET;
        let current = &frames[row..row + PITCHES];
        let max_activity = current.iter().copied().fold(0.0, f32::max);
        let max_onset = attacks[row..row + PITCHES]
            .iter()
            .copied()
            .fold(0.0, f32::max);
        let sum = current.iter().sum::<f32>();
        let past = t.saturating_sub(3);
        for k in 0..PITCHES {
            let key = OFFSET + k;
            let pitch = FIRST + k;
            let slot = t * PITCHES + k;
            let activity = |i| frames[(start + reflect(i, size)) * KEYS + key] as f64;
            if t == 0 {
                means[k] = (-30..30).map(activity).sum();
            } else {
                means[k] += activity(frame + 29) - activity(frame - 31);
            }
            let values = &mut basic[slot * 48..][..48];
            values[..8].copy_from_slice(&[
                power[t] / 3.0,
                power[t] - power[t.saturating_sub(2)],
                polyphony[t],
                (poly_mean / 120.0) as f32,
                (means[k] / 60.0) as f32,
                frames[(start + t) * KEYS + key.saturating_sub(12)],
                frames[row + k + 12],
                frames[row + k] - activity(past as isize) as f32,
            ]);
            let center = (3 * (pitch - 16)) as isize;
            let mut pos = 8;
            for &delta in &centers {
                for i in -1..=1 {
                    values[pos] =
                        spectral[t][(center + delta + i).rem_euclid(BANDS as isize) as usize] / 4.0;
                    pos += 1;
                }
            }
            for &delta in &centers[1..] {
                let b = (center + delta) as usize;
                values[pos] = (spectral[t][b] - spectral[past][b]) / 4.0;
                pos += 1;
            }
            values[pos..].copy_from_slice(&[
                2.0 * frames[row + k],
                2.0 * attacks[row + k],
                max_activity,
                max_onset,
                5.0 * sum / PITCHES as f32,
            ]);
            let extended = &mut extra[slot * 64..][..64];
            extended[..48].copy_from_slice(values);
            for h in 0..5 {
                let i = k * 5 + h;
                let (bin, rotation) = harmonics[i];
                let peak = fft.bins[bin];
                let angle = if t == 0 {
                    0.0
                } else {
                    (peak * rotation * previous[i].conj()).arg()
                };
                extended[48 + h] = (angle / PI) as f32;
                extended[53 + h] = (angle - drift[i]).abs().min(1.0) as f32;
                extended[58 + h] = (1.0 + 10.0 * peak.norm()).ln() as f32 / 4.0;
                previous[i] = peak;
                drift[i] = angle;
            }
            extended[63] = (pitch as f32 - 56.0) / 30.0;
        }
    }
    (basic, extra)
}

struct Evidence {
    onsets: Vec<f32>,
    sustain: Vec<f32>,
    shared: Vec<f32>,
    check: Vec<f32>,
}

pub(super) fn detect(
    samples: &[f32],
    frames: &[f32],
    attacks: &[f32],
    duration: f64,
    models: &Path,
    progress: &dyn Fn(f64),
) -> Result<Vec<Note>> {
    let count = frames.len() / KEYS;
    let zeros = || vec![0.0; count * PITCHES];
    let mut evidence = Evidence {
        onsets: zeros(),
        sustain: zeros(),
        shared: zeros(),
        check: zeros(),
    };
    native::Model::with(models, false, |model| {
        for start in (0..count).step_by(512) {
            let stop = (start + 512).min(count);
            let left = start.saturating_sub(96);
            let size = (stop + 96).min(count) - left;
            let (mut basic, mut extra) = features(samples, frames, attacks, left, size);
            let a = model.predict(0, &mut basic)?;
            let b = model.predict(1, &mut basic)?;
            let c = model.predict(2, &mut extra)?;
            for i in start * PITCHES..stop * PITCHES {
                let j = i - left * PITCHES;
                evidence.onsets[i] = (a[j] + b[j]) / 2.0;
                evidence.shared[i] = a[j].min(b[j]);
                evidence.check[i] = c[j];
                let j = j + size * PITCHES;
                evidence.sustain[i] = (a[j] + b[j]) / 2.0;
            }
            progress(stop as f64 / count as f64);
        }
        Ok(())
    })?;
    Ok(events(samples, frames, attacks, duration, evidence))
}

fn temporal_max(values: &[f32], radius: usize) -> Vec<f32> {
    let mut result = vec![0.0; values.len()];
    for k in 0..PITCHES {
        let mut queue = VecDeque::new();
        let mut next = k;
        for i in (k..values.len()).step_by(PITCHES) {
            while queue.front().is_some_and(|&j| j + radius * PITCHES < i) {
                queue.pop_front();
            }
            while next <= i + radius * PITCHES && next < values.len() {
                while queue.back().is_some_and(|&j| values[next] >= values[j]) {
                    queue.pop_back();
                }
                queue.push_back(next);
                next += PITCHES;
            }
            result[i] = values[queue[0]];
        }
    }
    result
}

fn repicks(starts: &mut [f32], frames: &[f32], attacks: &[f32], strong: &[f32], voices: &[usize]) {
    let count = voices.len();
    for t in MIN_FRAMES + 1..count {
        let row = t * PITCHES;
        let Some(previous) = (t.saturating_sub(18)..t - MIN_FRAMES).rev().find(|&prev| {
            voices[prev] >= 3
                && (0..PITCHES).any(|k| strong[prev * PITCHES + k] >= 0.5 && starts[row + k] >= 0.5)
        }) else {
            continue;
        };
        for k in 0..PITCHES {
            if strong[previous * PITCHES + k] < 0.5
                || (t - MIN_FRAMES + 1..(t + MIN_FRAMES).min(count))
                    .any(|j| starts[j * PITCHES + k] > 0.0)
            {
                continue;
            }
            let peak = (t - 3..(t + 4).min(count))
                .map(|j| attacks[j * KEYS + k + OFFSET])
                .fold(0.0, f32::max);
            let support = (t..(t + 6).min(count))
                .map(|j| frames[j * KEYS + k + OFFSET])
                .fold(0.0, f32::max);
            if peak >= 0.4 && support >= 0.15 {
                starts[row + k] = (peak / 2.0).min(0.4);
            }
        }
    }
}

fn phase_locked(samples: &[f32], time: usize, pitch: usize, window: &[f32]) -> bool {
    let offset = time * HOP + 220;
    let Some(segment) = samples.get(offset..offset + 3308) else {
        return false;
    };
    let step = Complex64::from_polar(1.0, -2.0 * PI * frequency(pitch as f64) / RATE);
    let mut phase = 0.0;
    let mut min = f64::INFINITY;
    let mut max = f64::NEG_INFINITY;
    for (frame, data) in segment.windows(window.len()).step_by(HOP).enumerate() {
        let mut lower = Complex64::default();
        let mut upper = Complex64::default();
        let mut carrier = step.powu((frame * HOP) as u32);
        for (x, w) in data.iter().zip(window) {
            let sample = carrier * (x * w) as f64;
            lower += sample;
            upper += sample * carrier;
            carrier *= step;
        }
        if upper.norm() >= 0.5 * lower.norm() {
            return false;
        }
        let angle = (upper * lower.conj() * lower.conj()).arg();
        phase += (angle - phase + PI).rem_euclid(2.0 * PI) - PI;
        min = min.min(phase);
        max = max.max(phase);
        if max - min >= 0.15 {
            return false;
        }
    }
    true
}

fn events(
    samples: &[f32],
    frames: &[f32],
    attacks: &[f32],
    duration: f64,
    evidence: Evidence,
) -> Vec<Note> {
    let Evidence {
        onsets,
        sustain,
        shared,
        check,
    } = evidence;
    let count = onsets.len() / PITCHES;
    let raw: Vec<_> = attacks
        .chunks_exact(KEYS)
        .flat_map(|row| row[OFFSET..OFFSET + PITCHES].iter().copied())
        .collect();
    let transient = temporal_max(&raw, 2);
    let mut nearby = temporal_max(&onsets, 3);
    let repeated = temporal_max(&onsets, 160);
    let mut confidence = temporal_max(&check, 2);
    let mut total = vec![0.0; count];
    for i in 0..onsets.len() {
        nearby[i] = (nearby[i] - 0.45).max(0.0);
        total[i / PITCHES] += nearby[i];
        confidence[i] = (shared[i] + confidence[i]) / 2.0;
    }
    let mut starts = vec![0.0; onsets.len()];
    let mut strength = vec![0.0; count + 2];
    for k in 0..PITCHES {
        for t in 0..count {
            let i = t * PITCHES + k;
            let other = (1.8 * (total[t] - nearby[i])).min(2.0);
            let boost = other * (0.1 + repeated[i]) + transient[i] - 0.5;
            let onset = onsets[i];
            strength[t + 1] =
                (onset / (onset + (1.0 - onset) * (-boost).exp())).max(0.5 * check[i]) as f64;
        }
        for peak in peaks(&strength, 0.25, MIN_FRAMES, 0.0) {
            let i = (peak - 1) * PITCHES + k;
            starts[i] = onsets[i];
        }
    }
    let strong = temporal_max(&starts, 3);
    let voices: Vec<_> = strong
        .chunks_exact(PITCHES)
        .map(|row| row.iter().filter(|&&v| v >= 0.5).count())
        .collect();
    for (i, start) in starts.iter_mut().enumerate() {
        let k = i % PITCHES;
        let count = voices[i / PITCHES];
        let related =
            |d: usize| k >= d && strong[i - d] >= 0.5 || k + d < PITCHES && strong[i + d] >= 0.5;
        let strummed = count >= 2 && transient[i] >= 0.6;
        if count == 0 && confidence[i] < 0.2
            || !strummed && *start < 0.5 && confidence[i] < 0.5 && (related(12) || related(19))
        {
            *start = 0.0;
        }
    }
    let detected: Vec<_> = starts.iter().map(|&v| v > 0.0).collect();
    repicks(&mut starts, frames, attacks, &strong, &voices);
    let window = hann(6 * HOP, false);
    let mut notes = Vec::new();
    for k in 0..PITCHES {
        let mut limit = count;
        for t in (0..count).rev() {
            let i = t * PITCHES + k;
            if starts[i] <= 0.0 {
                continue;
            }
            if k >= 12 && strong[i - 12] >= 0.5 && phase_locked(samples, t, FIRST + k - 12, &window)
            {
                continue;
            }
            let strength = if detected[i] {
                confidence[i]
            } else {
                starts[i]
            };
            if strength == 0.0 {
                continue;
            }
            let mut end = (t + MIN_FRAMES).min(limit);
            while (end..(end + 3).min(limit)).any(|j| sustain[j * PITCHES + k] >= 0.35) {
                end += 1;
            }
            notes.push(Note {
                pitch: (FIRST + k) as i32,
                start: t as f64 * SECONDS,
                end: duration.min(end as f64 * SECONDS),
                confidence: strength as f64,
            });
            limit = t;
        }
    }
    notes.sort_by(|a, b| a.start.total_cmp(&b.start));
    notes
}
