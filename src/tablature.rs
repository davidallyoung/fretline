use crate::detection::Note;
use serde::Serialize;
use serde_json::{Value, json};
use std::collections::{HashMap, HashSet};

pub(crate) const FRETS: i32 = 24;
const SPAN: i32 = 5;
type Shift = (f64, Option<i32>);

#[derive(Clone, Copy, Debug, PartialEq, Serialize)]
pub struct Placement {
    pub string: i32,
    pub fret: i32,
    pub pitch: i32,
    pub start: f64,
    pub end: f64,
}
#[derive(Clone, Debug, Default, Serialize)]
pub struct Group {
    pub time: f64,
    pub notes: Vec<Placement>,
}

#[allow(clippy::too_many_arguments)]
pub fn make_tab(
    events: &[Note],
    part: &str,
    channel: &str,
    tuning: &[i32],
    capo: i32,
    threshold: f64,
    detector: &str,
    positions: &[Shift],
    primary: bool,
) -> Value {
    let notes: Vec<_> = events
        .iter()
        .filter(|n| n.confidence >= threshold)
        .cloned()
        .collect();
    let lead = primary || part == "electric-guitar" || detector == "melody";
    let groups = assign(&notes, tuning, capo, lead, positions);
    let floor = tuning.iter().min().unwrap() + capo;
    let low = notes.iter().map(|n| n.pitch).filter(|p| *p < floor);
    let mut missing = HashMap::new();
    for n in &notes {
        *missing
            .entry((n.pitch, n.start.to_bits(), n.end.to_bits()))
            .or_insert(0usize) += 1;
    }
    for p in groups.iter().flat_map(|g| &g.notes) {
        *missing
            .get_mut(&(p.pitch, p.start.to_bits(), p.end.to_bits()))
            .unwrap() -= 1;
    }
    let mut unplaced = Vec::new();
    for n in &notes {
        let count = missing
            .remove(&(n.pitch, n.start.to_bits(), n.end.to_bits()))
            .unwrap_or_default();
        for _ in 0..count {
            unplaced.push(json!({"pitch":n.pitch,"start":n.start,"end":n.end}));
        }
    }
    json!({"groups":groups,"dropped":unplaced.len(),"unplaced":unplaced,"frets":FRETS,
           "below":low.clone().count(),"lowest":low.min(),"filtered":events.len()-notes.len(),
           "settings":[tuning,capo,channel,part,threshold,"mega",detector,positions]})
}

#[derive(Default, Clone)]
struct Shape {
    cost: f64,
    notes: Vec<Placement>,
    low: i32,
    high: i32,
}

fn fret_cost(fret: i32, capo: i32, solo: bool, preferred: Option<i32>) -> f64 {
    if let Some(start) = preferred {
        let d = 0.max(start - fret).max(fret - start - 3) as f64;
        (1.5 * d).min(6.0) + 0.08 * d + 0.02 * fret as f64
    } else if solo {
        let physical = fret + capo;
        0.02 * fret as f64
            + 0.35 * 0.max(6 - physical).max(physical - 12) as f64
            + f64::from(fret == 0)
    } else {
        0.08 * fret as f64
    }
}

fn shapes(
    chord: &mut [&Note],
    tuning: &[i32],
    capo: i32,
    solo: bool,
    preferred: Option<i32>,
) -> Vec<Shape> {
    chord.sort_by(|a, b| b.confidence.total_cmp(&a.confidence));
    let mut seen = HashSet::new();
    let mut beam = vec![Shape::default()];
    for n in chord.iter().filter(|n| seen.insert(n.pitch)) {
        let options: Vec<_> = tuning
            .iter()
            .enumerate()
            .filter_map(|(i, base)| {
                let fret = n.pitch - base - capo;
                (0..=FRETS - capo).contains(&fret).then_some(Placement {
                    string: 6 - i as i32,
                    fret,
                    pitch: n.pitch,
                    start: n.start,
                    end: n.end,
                })
            })
            .collect();
        if options.is_empty() {
            continue;
        }
        let mut next = Vec::new();
        for shape in beam {
            next.push(Shape {
                cost: shape.cost + 25.0 + 30.0 * n.confidence,
                ..shape.clone()
            });
            for p in &options {
                if shape.notes.iter().any(|s| s.string == p.string) {
                    continue;
                }
                let low = if p.fret > 0 && (shape.low == 0 || p.fret < shape.low) {
                    p.fret
                } else {
                    shape.low
                };
                let high = shape.high.max(p.fret);
                if high - low > SPAN {
                    continue;
                }
                let crossings = shape
                    .notes
                    .iter()
                    .filter(|s| (s.pitch - n.pitch) * (s.string - p.string) > 0)
                    .count();
                let cost = shape.cost + fret_cost(p.fret, capo, solo, preferred) + crossings as f64;
                let mut notes = shape.notes.clone();
                notes.push(*p);
                next.push(Shape {
                    notes,
                    low,
                    high,
                    cost,
                });
            }
        }
        next.sort_by(|a, b| a.cost.total_cmp(&b.cost));
        next.truncate(48);
        beam = next;
    }
    beam.retain(|s| !s.notes.is_empty());
    for s in &mut beam {
        s.cost += 0.max(s.high - s.low - 3).pow(2) as f64;
        s.notes.sort_by_key(|p| p.string);
    }
    beam
}

#[derive(Default)]
struct Path {
    cost: f64,
    position: Option<f64>,
    ringing: Vec<Placement>,
    group: Group,
    previous: usize,
}
impl Path {
    fn extend(
        &self,
        previous: usize,
        time: f64,
        shape: &Shape,
        solo: bool,
        shifting: bool,
    ) -> Path {
        let mut cost = shape.cost;
        let urgency = if shifting {
            0.0
        } else {
            (1.0 - (time - self.group.time) / 0.8).max(0.0)
        };
        if let ([prev], [current]) = (&self.group.notes[..], &shape.notes[..])
            && solo
            && (prev.pitch - current.pitch).abs() <= 2
            && prev.string != current.string
        {
            cost += urgency;
        }
        let mut position = self.position;
        if shape.low > 0 {
            let center = (shape.low + shape.high) as f64 / 2.0;
            if let Some(last) = position {
                cost += urgency
                    * 0.65
                    * ((center - last).abs() - if solo { 3.0 } else { 2.0 }).max(0.0);
            }
            position = Some(center);
        }
        let mut ringing = shape.notes.clone();
        for held in &self.ringing {
            if held.end <= time || shape.notes.iter().any(|p| p.pitch == held.pitch) {
                continue;
            }
            let too_far = shape.low > 0
                && held.fret > 0
                && (held.fret < shape.high - SPAN || held.fret > shape.low + SPAN);
            if too_far || shape.notes.iter().any(|p| p.string == held.string) {
                cost += (40.0 * (held.end - time)).min(8.0);
            } else {
                ringing.push(*held);
            }
        }
        ringing.sort_by_key(|p| p.string);
        Path {
            cost: self.cost + cost,
            position,
            ringing,
            group: Group {
                time,
                notes: shape.notes.clone(),
            },
            previous,
        }
    }
}

pub fn assign(
    events: &[Note],
    tuning: &[i32],
    capo: i32,
    lead: bool,
    positions: &[Shift],
) -> Vec<Group> {
    let mut notes: Vec<_> = events.iter().collect();
    notes.sort_by(|a, b| a.start.total_cmp(&b.start));
    let mut history = vec![Path::default()];
    let mut paths = 0..1;
    let mut shifts = positions.iter().peekable();
    let mut preferred = None;
    let mut rest = &mut notes[..];
    while let Some(first) = rest.first() {
        let time = first.start;
        let size = rest.partition_point(|n| n.start <= time + 0.040);
        let (chord, tail) = rest.split_at_mut(size);
        rest = tail;
        let mut shifting = false;
        while let Some(shift) = shifts.next_if(|shift| shift.0 <= time) {
            preferred = shift.1;
            shifting = true;
            paths.end = paths.start + 1;
        }
        let solo = lead && size == 1;
        let mut best: Vec<Path> = Vec::new();
        for shape in shapes(chord, tuning, capo, solo, preferred) {
            for i in paths.clone() {
                let p = history[i].extend(i, time, &shape, solo, shifting);
                if let Some(old) = best
                    .iter_mut()
                    .find(|s| s.position == p.position && s.ringing == p.ringing)
                {
                    if p.cost < old.cost {
                        *old = p;
                    }
                } else {
                    best.push(p);
                }
            }
        }
        if !best.is_empty() {
            best.sort_by(|a, b| a.cost.total_cmp(&b.cost));
            let start = history.len();
            history.extend(best.into_iter().take(12));
            paths = start..history.len();
        }
    }
    let mut groups = Vec::new();
    let mut i = paths.start;
    while i != 0 {
        groups.push(std::mem::take(&mut history[i].group));
        i = history[i].previous;
    }
    groups.reverse();
    groups
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde::Deserialize;
    #[derive(Deserialize)]
    struct Passage {
        events: Vec<Note>,
        part: String,
        channel: String,
        tuning: Vec<i32>,
        capo: i32,
        threshold: f64,
        detector: String,
        positions: Vec<Shift>,
        primary: bool,
    }
    #[derive(Deserialize)]
    struct Fixture {
        case: Passage,
        expected: Value,
    }
    fn normalize(value: &mut Value) {
        match value {
            Value::Number(n) => *value = json!(n.as_f64().unwrap()),
            Value::Array(a) => a.iter_mut().for_each(normalize),
            Value::Object(o) => o.values_mut().for_each(normalize),
            _ => {}
        }
    }
    #[test]
    #[ignore = "requires Basic Pitch, guitar and CREPE models"]
    fn repicks_model_parity() -> anyhow::Result<()> {
        let models = crate::directory("FRETLINE_MODELS", ".models");
        let dir = tempfile::tempdir()?;
        let wav = dir.path().join("electric-guitar.wav");
        let input = std::fs::File::open("tests/Contracts/Fixtures/repicks-guitar.wav.br")?;
        std::io::copy(
            &mut brotli::Decompressor::new(input, 8192),
            &mut std::fs::File::create(&wav)?,
        )?;
        let mono = crate::audio::mono(&wav, "both")?;
        let mut expected: Value =
            serde_json::from_str(include_str!("../tests/Contracts/Fixtures/saved.json"))?;
        for detector in ["chords", "melody"] {
            let notes =
                crate::detection::detect(&mono, "electric-guitar", detector, &models, &|_, _| {})?;
            let mut actual = make_tab(
                &notes,
                "electric-guitar",
                "both",
                &[40, 45, 50, 55, 59, 64],
                0,
                0.0,
                detector,
                &[],
                false,
            );
            normalize(&mut actual);
            normalize(&mut expected[detector]);
            assert_eq!(actual, expected[detector], "{detector}");
        }
        Ok(())
    }
    #[test]
    fn original_passages() {
        let fixtures: Vec<Fixture> =
            serde_json::from_str(include_str!("../tests/tablature/passages.json")).unwrap();
        assert_eq!(fixtures.len(), 64);
        for (
            i,
            Fixture {
                case: p,
                mut expected,
            },
        ) in fixtures.into_iter().enumerate()
        {
            let mut actual = make_tab(
                &p.events,
                &p.part,
                &p.channel,
                &p.tuning,
                p.capo,
                p.threshold,
                &p.detector,
                &p.positions,
                p.primary,
            );
            normalize(&mut actual);
            normalize(&mut expected);
            assert_eq!(actual, expected, "Passage {i}");
        }
    }
}
