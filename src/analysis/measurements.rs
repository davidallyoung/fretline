use super::{
    RATE,
    signal::{Spectrum, max},
};
use anyhow::{Context, Result, ensure};
use serde_json::{Map, Value, json};
use std::f64::consts::TAU;

const FFT: usize = 32768;
const RESOLUTION: f64 = RATE as f64 / FFT as f64;
const TOOLS: [(&str, &str, &[&str]); 3] = [
    (
        "energy_changes",
        "Candidate attacks as ms,strength. Optional frequency band, min_gap_ms (70), prominence (0.075), window_ms (32). Changes can include false peaks.",
        &["low_hz", "high_hz", "min_gap_ms", "prominence", "window_ms"],
    ),
    (
        "spectrum",
        "Hann peak Hz/amplitude pairs by center time in ms. Supply centers_ms or a grid (default every 100 ms). Optional earlier_ms subtracts a preceding spectrum to find new notes. Default window 115 ms, 40–3000 Hz, 9 peaks.",
        &[
            "centers_ms",
            "start_ms",
            "stop_ms",
            "step_ms",
            "window_ms",
            "low_hz",
            "high_hz",
            "peaks",
            "earlier_ms",
        ],
    ),
    (
        "partials",
        "Measure frequency/amplitude near harmonics of up to 12 candidate fundamentals in hz at centers_ms. Default 8 harmonics, 130 ms window and 6 Hz radius.",
        &["centers_ms", "hz", "count", "window_ms", "width_hz"],
    ),
];

pub fn supports(name: &str) -> bool {
    TOOLS.iter().any(|t| name == t.0)
}

fn is_list(name: &str) -> bool {
    matches!(name, "centers_ms" | "hz")
}

pub fn tools() -> Value {
    Value::Array(TOOLS.iter().map(|(name,description,fields)|{
        let mut properties=Map::new();
        for &field in *fields{
            let number=json!({"type":"number"});
            properties.insert(field.to_owned(),if is_list(field){json!({"type":"array","items":number,"maxItems":160})}else{number});
        }
        json!({"type":"function","name":name,"description":description,"inputSchema":{"type":"object","additionalProperties":false,"properties":properties}})
    }).collect())
}

pub fn measure(samples: &[f32], name: &str, args: &Value) -> Result<String> {
    let fields = TOOLS
        .iter()
        .find(|t| t.0 == name)
        .context("Unknown measurement")?
        .2;
    let valid = |v: &Value| v.as_f64().is_some_and(|n| n.abs() <= 1e6);
    for (key, v) in args.as_object().context("Expected measurement arguments")? {
        ensure!(
            fields.contains(&key.as_str()),
            "Unknown measurement parameter"
        );
        if is_list(key) {
            ensure!(
                v.as_array()
                    .is_some_and(|l| l.len() <= 160 && l.iter().all(valid)),
                "Invalid measurement list"
            );
        } else {
            ensure!(valid(v), "Invalid measurement parameter");
        }
    }
    if name == "energy_changes" {
        return Ok(attacks(samples, args));
    }
    ensure!(
        name != "partials" || args.get("hz").is_some(),
        "Expected frequencies"
    );
    let mut text = frequencies(samples, args, name == "partials");
    text.truncate(21000);
    Ok(text)
}

fn peaks(values: &[f64], distance: f64, prominence: f64) -> Vec<usize> {
    let mut choices: Vec<_> = (1..values.len().saturating_sub(1))
        .filter(|&i| values[i] > values[i - 1] && values[i] >= values[i + 1])
        .collect();
    choices.sort_by(|&a, &b| values[b].total_cmp(&values[a]));
    let radius = (distance.ceil() as usize).saturating_sub(1);
    let mut suppressed = vec![false; values.len()];
    choices.retain(|&i| {
        if suppressed[i] {
            return false;
        }
        suppressed[i.saturating_sub(radius)..(i + radius + 1).min(values.len())].fill(true);
        if prominence <= 0. {
            return true;
        }
        let peak = values[i];
        let left = values[..i]
            .iter()
            .copied()
            .rev()
            .take_while(|&x| x <= peak)
            .fold(peak, f64::min);
        let right = values[i + 1..]
            .iter()
            .copied()
            .take_while(|&x| x <= peak)
            .fold(peak, f64::min);
        peak - left.max(right) >= prominence
    });
    choices
}

fn attacks(samples: &[f32], args: &Value) -> String {
    const STEP: usize = 132;
    let get = |key: &str, default| args[key].as_f64().unwrap_or(default);
    let size = (RATE as f64 * get("window_ms", 32.).clamp(8., 180.) / 1000.) as usize;
    let low = (get("low_hz", 0.) * size as f64 / RATE as f64).ceil() as usize;
    let stop = (((get("high_hz", 9000.) * size as f64 / RATE as f64).floor() + 1.) as usize)
        .min(size / 2 + 1);
    let count = samples.len().saturating_sub(size % 2).div_ceil(STEP) + 1;
    let mut fft = Spectrum::new(size, true);
    let mut history = [(); 4].map(|_| vec![0.; stop]);
    let mut flux = vec![0.; count.saturating_sub(4)];
    for i in 0..count {
        fft.read(samples, (i * STEP) as isize - (size / 2) as isize);
        for (bin, previous) in fft.bins.iter().zip(&mut history[i % 4]).skip(low) {
            let value = bin.norm().sqrt();
            if i >= 4 {
                flux[i - 4] += (value - *previous).max(0.);
            }
            *previous = value;
        }
    }
    let scale = max(&flux).max(1e-10);
    flux.iter_mut().for_each(|v| *v /= scale);
    let distance = (get("min_gap_ms", 70.) * 0.001 * RATE as f64 / STEP as f64).max(1.);
    let mut times = peaks(&flux, distance, get("prominence", 0.075));
    times.sort_unstable();
    let rows: Vec<_> = times
        .into_iter()
        .take(400)
        .map(|i| {
            format!(
                "{:.1},{:.2}",
                ((i + 2) * STEP * 1000) as f64 / RATE as f64,
                flux[i]
            )
        })
        .collect();
    format!("ms, strength\n{}", rows.join(" "))
}

fn spectrum(fft: &mut Spectrum, samples: &[f32], ms: f64, window: f64) -> Vec<f64> {
    let center = (ms * RATE as f64 / 1000.) as isize;
    let half = (window * RATE as f64 / 2000.).round_ties_even() as isize;
    let start = (center - half).max(0) as usize;
    let end = ((center + half).max(0) as usize).min(samples.len());
    let size = end.saturating_sub(start);
    if size < 2 {
        return vec![0.; FFT / 2 + 1];
    }
    fft.bins.fill(Default::default());
    for (i, &v) in samples[start..end].iter().enumerate() {
        fft.bins[i].re = v as f64 * (0.5 - 0.5 * (TAU * i as f64 / (size - 1) as f64).cos());
    }
    fft.forward();
    fft.bins[..=FFT / 2]
        .iter()
        .map(|z| z.norm() * 40000. / size as f64)
        .collect()
}

fn peak(bins: &[f64], i: usize) -> String {
    let delta =
        0.5 * (bins[i - 1] - bins[i + 1]) / (bins[i - 1] + bins[i + 1] - 2. * bins[i]).min(-1e-12);
    format!(
        "{:.1}/{:.1}",
        (i as f64 + delta.clamp(-1., 1.)) * RESOLUTION,
        bins[i]
    )
}

fn frequencies(samples: &[f32], args: &Value, partials: bool) -> String {
    let duration = samples.len() as f64 * 1000. / RATE as f64;
    let get = |key: &str, default| args[key].as_f64().unwrap_or(default);
    let list = |key: &str| {
        args[key]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(Value::as_f64)
    };
    let window = get("window_ms", if partials { 130. } else { 115. }).clamp(12., 450.);
    let start = get("start_ms", 50.).clamp(0., duration);
    let stop = get("stop_ms", duration).clamp(0., duration);
    let step = get("step_ms", 100.).max(5.);
    let mut centers: Vec<_> = list("centers_ms").collect();
    if centers.is_empty() {
        centers.extend(
            (0..160)
                .map(|i| start + i as f64 * step)
                .take_while(|&x| x < stop),
        );
    }
    let mut rows = vec![];
    let mut fft = Spectrum::new(FFT, false);
    for ms in centers.into_iter().filter(|t| (0.0..=duration).contains(t)) {
        let mut bins = spectrum(&mut fft, samples, ms, window);
        if partials {
            let width = (get("width_hz", 6.).clamp(1., 36.) / RESOLUTION)
                .round_ties_even()
                .max(1.) as usize;
            let count = get("count", 8.).clamp(1., 30.) as usize;
            for hz in list("hz").take(12) {
                let mut amps = vec![];
                for n in 1..=count {
                    let i = (hz * n as f64 / RESOLUTION).round_ties_even() as usize;
                    if i <= width || i + width >= bins.len() - 1 {
                        break;
                    }
                    let mut k = i - width;
                    for j in i - width + 1..=i + width {
                        if bins[j] > bins[k] {
                            k = j;
                        }
                    }
                    amps.push(peak(&bins, k));
                }
                rows.push(format!("{ms:.1} {hz:.2} {}", amps.join(" ")));
                if rows.len() == 160 {
                    return rows.join("\n");
                }
            }
        } else {
            let earlier = get("earlier_ms", 0.);
            if earlier > 0. {
                let previous = spectrum(&mut fft, samples, ms - earlier, window);
                for (v, p) in bins.iter_mut().zip(previous) {
                    *v = (*v - p).max(0.);
                }
            }
            let low = get("low_hz", 40.);
            let high = get("high_hz", 3000.);
            let count = get("peaks", 9.).clamp(1., 30.) as usize;
            let top: Vec<_> = peaks(&bins, (1000. / window / RESOLUTION).max(2.), 0.)
                .into_iter()
                .filter(|&i| (low..=high).contains(&(i as f64 * RESOLUTION)) && bins[i] > 0.05)
                .take(count)
                .map(|i| peak(&bins, i))
                .collect();
            rows.push(format!("{ms:.1} {}", top.join(" ")));
        }
    }
    rows.join("\n")
}
