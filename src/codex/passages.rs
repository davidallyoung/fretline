use super::{Settings, section_count};
use crate::tablature::{FRETS, Group, Placement};
use anyhow::{Context, Result, ensure};

pub(super) const INVALID_NOTES: &str = "Codex returned invalid notes for this section.";

#[derive(Clone, Default)]
pub(super) struct Section {
    pub groups: Vec<Group>,
    pub model: Option<String>,
}

pub(super) struct Window {
    left: usize,
    right: usize,
    start: usize,
    end: usize,
}

impl Window {
    pub fn for_song(duration: usize) -> Vec<Self> {
        let total = section_count(duration as f64);
        (0..total)
            .map(|i| {
                let left = duration * i / total;
                let right = duration * (i + 1) / total;
                Self {
                    left,
                    right,
                    start: left.saturating_sub(500),
                    end: duration.min(right + 500),
                }
            })
            .collect()
    }

    pub fn extract(&self, samples: &[f32]) -> Option<Vec<f32>> {
        let frame = |ms: usize| {
            samples
                .len()
                .min(((ms * 44100) as f64 / 1000.).round_ties_even() as usize)
        };
        let core = &samples[frame(self.left)..frame(self.right)];
        if core.iter().all(|x| x.abs() < 0.0001) {
            return None;
        }
        let clip = &samples[frame(self.start)..frame(self.end)];
        let peak = clip.iter().map(|x| x.abs()).fold(0., f32::max);
        Some(clip.iter().map(|x| x * (0.9 / peak)).collect())
    }

    pub fn prompt(&self, settings: &Settings) -> String {
        let opens = settings.tuning.map(|p| p + settings.capo);
        let highest = FRETS - settings.capo;
        let duration = self.end - self.start;
        format!(
            "Transcribe this single guitar recording independently. Low to high open string
sounding MIDI pitches including the capo are {opens:?}, string 6 to 1. Fret 0 is the capo.
Highest relative fret {highest}. Duration {duration} ms. Use only the attached audio and your
own measurements of it at its original sample rate. Include each plucked or articulated
note, including repeated notes and every sounding pitch of a chord. Avoid counting
overtones or ringing sustains as new notes. Check partials for missing fundamentals.
Choose playable string and fret assignments. Aim for no more than 14 measurement calls.
Return just a JSON array in time order of integer rows
[onset_ms_from_clip_start, sounding_midi_pitch, string_1_high_to_6_low, relative_fret].
No other text or markdown. Return [] if there are no clear guitar notes."
        )
    }

    pub fn parse(&self, answer: &str, settings: &Settings) -> Result<Vec<Group>> {
        let rows: Vec<[i32; 4]> = serde_json::from_str(answer).context(INVALID_NOTES)?;
        ensure!(rows.len() <= 512, INVALID_NOTES);
        let mut groups: Vec<Group> = vec![];
        let mut previous = 0.;
        for [ms, pitch, string, fret] in rows {
            ensure!(
                ms >= 0
                    && (ms as usize) < self.end - self.start
                    && (1..=6).contains(&string)
                    && (0..=FRETS - settings.capo).contains(&fret)
                    && pitch == settings.tuning[6 - string as usize] + settings.capo + fret,
                INVALID_NOTES
            );
            let start = (self.start + ms as usize) as f64 / 1000.;
            ensure!(start >= previous, INVALID_NOTES);
            previous = start;
            if groups.last().is_none_or(|g| start - g.time > 0.04) {
                groups.push(Group {
                    time: start,
                    notes: vec![],
                });
            }
            let chord = groups.last_mut().unwrap();
            ensure!(chord.notes.iter().all(|n| n.string != string), INVALID_NOTES);
            chord.notes.push(Placement {
                string,
                fret,
                pitch,
                start,
                end: (start + 0.35).min(self.end as f64 / 1000.),
            });
        }
        stop_ringing(&mut groups);
        Ok(groups)
    }
}

fn stop_ringing(groups: &mut [Group]) {
    let mut next = [f64::INFINITY; 7];
    for group in groups.iter_mut().rev() {
        for note in &mut group.notes {
            let onset = &mut next[note.string as usize];
            note.end = note.end.min(*onset);
            *onset = note.start;
        }
    }
}

fn boundary(left: &Section, right: &Section, split: f64) -> f64 {
    let nearby = |section: &Section| {
        section
            .groups
            .iter()
            .flat_map(|g| g.notes.iter().copied())
            .filter(|n| (n.start - split).abs() <= 0.2)
            .collect::<Vec<_>>()
    };
    let before = nearby(left);
    let after = nearby(right);
    if !before.iter().any(|a| {
        after.iter().any(|b| {
            a.pitch == b.pitch
                && (a.start - b.start).abs() <= 0.05
                && (a.start < split) != (b.start < split)
        })
    }) {
        return split;
    }
    let mut times = vec![split - 0.2, split + 0.2];
    times.extend(before.iter().chain(&after).map(|n| n.start));
    times.sort_unstable_by(f64::total_cmp);
    let mut best = 0.;
    let mut cut = split;
    for pair in times.windows(2) {
        if pair[1] - pair[0] > best {
            best = pair[1] - pair[0];
            cut = (pair[0] + pair[1]) * 0.5;
        }
    }
    cut
}

pub(super) fn join(windows: &[Window], sections: &[Section]) -> Vec<Group> {
    let mut result = vec![];
    let mut left = 0.;
    for (i, (window, section)) in windows.iter().zip(sections).enumerate() {
        let mut right = window.right as f64 / 1000.;
        if let Some(next) = sections.get(i + 1) {
            right = boundary(section, next, right);
        }
        for group in &section.groups {
            let notes: Vec<_> = group
                .notes
                .iter()
                .copied()
                .filter(|n| (left..right).contains(&n.start))
                .collect();
            if let Some(note) = notes.first() {
                result.push(Group {
                    time: note.start,
                    notes,
                });
            }
        }
        left = right;
    }
    stop_ringing(&mut result);
    result
}
