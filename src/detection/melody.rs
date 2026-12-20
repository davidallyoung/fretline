use super::*;

const FFT: usize = 2048;
const FRAME: usize = 160;
const MINIMUM: usize = 7;
const BANDS: usize = 201;

fn weights() -> Vec<[f32; BANDS]> {
    (0..PITCHES)
        .map(|k| {
            let fundamental = frequency((FIRST + k) as f64);
            std::array::from_fn(|b| {
                let hz = b as f64 * 16000.0 / FFT as f64;
                let partial = (hz / fundamental).round_ties_even().max(1.0);
                let width = 8.0 + 0.006 * hz;
                let error = (hz - partial * fundamental) / width;
                let baseline = (2.5 * width / fundamental).min(0.75);
                (((-0.5 * error * error).exp() - baseline) * partial.powf(-0.15)) as f32
            })
        })
        .collect()
}

pub(super) fn detect(
    samples: &[f32],
    duration: f64,
    models: &Path,
    progress: &dyn Fn(f64),
) -> Result<Vec<Note>> {
    let count = samples.len() / FRAME + 1;
    let mut scores = vec![[0.0; PITCHES]; count];
    let mut energy = vec![0f32; count];
    let weights = weights();
    let mut fft = Spectrum::new(FFT, false);
    let window = hann(1920, false);
    let first = 69.0 + 12.0 * (10.0f64 / 440.0).log2() + 19.97379;
    let offset = ((FIRST as f64 - first) * 5.0).round_ties_even() as usize - 2;
    native::Model::with(models, true, |model| {
        let batch = if model.gpu { 128 } else { 32 };
        for start in (0..count).step_by(batch) {
            let stop = (start + batch).min(count);
            let mut input = vec![0.0; (stop - start) * 1024];
            for t in start..stop {
                let center = t * FRAME;
                let left = center.saturating_sub(512);
                let right = samples.len().min(center + 512);
                let dest = (t - start) * 1024 + 512usize.saturating_sub(center);
                input[dest..dest + right - left].copy_from_slice(&samples[left..right]);
            }
            let prediction = model.predict(-1, &mut input)?;
            for t in start..stop {
                let center = t * FRAME;
                spectrum(&mut fft, samples, center, &window);
                let sum = samples[center.saturating_sub(240)..samples.len().min(center + 240)]
                    .iter()
                    .map(|s| (s * s) as f64)
                    .sum::<f64>();
                energy[t] = (sum / 480.0).sqrt() as f32;
                let mut bins = [0f32; BANDS];
                let mut level = 1e-8;
                for (b, bin) in bins.iter_mut().enumerate().skip(6) {
                    *bin = fft.bins[b].norm() as f32;
                    level += *bin as f64;
                }
                let strength: [f32; PITCHES] = std::array::from_fn(|k| {
                    let from = (t - start) * 360 + offset + 5 * k;
                    prediction[from..from + 5]
                        .iter()
                        .copied()
                        .fold(0.0, f32::max)
                });
                for k in 0..PITCHES {
                    let mut support = strength[k];
                    for (delta, scale) in [(12, 0.72), (19, 0.5), (24, 0.4)] {
                        if k + delta < PITCHES {
                            support = support.max(scale * strength[k + delta]);
                        }
                    }
                    let matched = weights[k]
                        .iter()
                        .zip(&bins)
                        .map(|(a, b)| (a * b) as f64)
                        .sum::<f64>();
                    scores[t][k] =
                        0.4 * support + 0.6 * (matched / level / 0.35).clamp(0.0, 1.0) as f32;
                }
            }
            progress(0.9 * stop as f64 / count as f64);
        }
        Ok(())
    })?;
    let mut sorted = energy.clone();
    sorted.sort_unstable_by(f32::total_cmp);
    let rank = 0.99 * (count - 1) as f64;
    let lower = sorted[rank as usize];
    let reference = (0.2 * sorted[count - 1] as f64)
        .max(lower as f64 + rank.fract() * (sorted[rank.ceil() as usize] - lower) as f64);
    for (row, e) in scores.iter_mut().zip(&energy) {
        let factor = (*e as f64 / (0.16 * reference + 1e-8)).min(1.0) as f32;
        for value in row {
            *value *= factor;
        }
    }
    Ok(events(&scores, &energy, duration))
}

fn path(scores: &[[f32; PITCHES]]) -> Vec<usize> {
    const STATES: usize = PITCHES + 1;
    let mut previous = vec![[0u8; STATES]; scores.len()];
    let mut best = [0.0; STATES];
    let mut costs = [[0.0; STATES]; STATES];
    for (i, row) in costs.iter_mut().enumerate() {
        for (j, cost) in row.iter_mut().enumerate() {
            *cost = if i == j {
                0.0
            } else if i == PITCHES || j == PITCHES {
                1.8
            } else {
                1.8 + (i.abs_diff(j) as f64 * 0.14).min(1.8)
            };
        }
    }
    for (t, scores) in scores.iter().enumerate() {
        let mut next = [0.0; STATES];
        let peak = scores.iter().copied().fold(0.0, f32::max);
        for i in 0..STATES {
            let mut value = f64::NEG_INFINITY;
            for (j, score) in best.iter().enumerate() {
                let candidate = score - costs[i][j];
                if candidate > value {
                    value = candidate;
                    previous[t][i] = j as u8;
                }
            }
            next[i] = value
                + if i < PITCHES {
                    scores[i] as f64
                } else if peak < 0.05 {
                    0.8
                } else {
                    0.24
                };
        }
        best = next;
    }
    let mut state = (0..STATES)
        .min_by(|&a, &b| best[b].total_cmp(&best[a]))
        .unwrap();
    let mut path = vec![0; scores.len()];
    for t in (0..scores.len()).rev() {
        path[t] = state;
        state = previous[t][state] as usize;
    }
    path
}

fn events(scores: &[[f32; PITCHES]], energy: &[f32], duration: f64) -> Vec<Note> {
    let count = energy.len();
    let path = path(scores);
    let envelope: Vec<f64> = (0..count)
        .map(|t| {
            (-2..=2)
                .map(|i| energy[t.saturating_add_signed(i).min(count - 1)] as f64 / 5.0)
                .sum()
        })
        .collect();
    let rises: Vec<_> = (0..count - 5)
        .map(|t| ((envelope[t + 5] + 1e-8) / (envelope[t] + 1e-8)).ln())
        .collect();
    let mut attacks = vec![false; count];
    for peak in peaks(&rises, 2.5f64.ln(), MINIMUM, 0.0) {
        let t = peak + 3;
        let max = |v: &[f64]| v.iter().copied().fold(0.0, f64::max);
        attacks[t] = max(&envelope[t..(t + 7).min(count)])
            > 10f64.powf(0.25) * max(&envelope[t.saturating_sub(14)..t - 1]);
    }
    let mut notes = Vec::new();
    let mut left = 0;
    while left < count {
        let note = path[left];
        let mut right = left + 1;
        while right < count && path[right] == note {
            right += 1;
        }
        if note != PITCHES {
            let mut start = left;
            for stop in left + MINIMUM..=right {
                if stop < right && (stop + MINIMUM > right || !attacks[stop]) {
                    continue;
                }
                let confidence = scores[start..stop]
                    .iter()
                    .map(|frame| frame[note] as f64)
                    .sum::<f64>()
                    / (stop - start) as f64;
                if confidence >= 0.35 {
                    notes.push(Note {
                        pitch: (FIRST + note) as i32,
                        start: start as f64 / 100.0,
                        end: duration.min(stop as f64 / 100.0),
                        confidence,
                    });
                }
                start = stop;
            }
        }
        left = right;
    }
    notes
}
