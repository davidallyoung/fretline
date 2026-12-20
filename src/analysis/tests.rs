use super::*;
use crate::audio;
use std::f64::consts::TAU;
use std::fs::File;

fn tone(hz: f64, i: usize) -> f32 {
    (TAU * hz * i as f64 / RATE as f64).sin() as f32
}

#[test]
fn demo_pulse_and_tonality() -> Result<()> {
    let temp = tempfile::tempdir()?;
    let path = temp.path().join("demo.wav");
    let mut source = include_bytes!("../../assets/NightDrive.br").as_slice();
    brotli::BrotliDecompress(&mut source, &mut File::create(&path)?)?;
    let info = describe(&audio::read(&path)?, true)?;
    assert_eq!(info["duration"], 16.);
    assert_eq!(info["level"], -13.5);
    assert_eq!(info["wave"].as_array().unwrap().len(), 1200);
    assert_eq!(
        info["tonality"],
        json!({"key":7,"alternate":16,"tentative":false})
    );
    let beats: Vec<_> = (0..32).map(|i| i as f64 * 0.5).collect();
    assert_eq!(
        info["rhythm"],
        json!({"bpm":120.0,"signature":"4/4","downbeat":0,"beats":beats})
    );
    Ok(())
}

#[test]
fn silence_has_no_key_or_pulse() -> Result<()> {
    let info = describe(&vec![[0.; 2]; 4 * RATE], true)?;
    assert_eq!(info["level"], -120.);
    assert!(info["tonality"].is_null() && info["rhythm"].is_null());
    assert!(describe(&[], false).is_err());
    Ok(())
}

#[test]
fn major_and_minor_transpositions() {
    for root in 0..24 {
        let (third, sixth, seventh) = if root < 12 { (4, 9, 11) } else { (3, 8, 10) };
        let mut song = vec![];
        for note in [0, third, 7, 12, 5, sixth, 12, 7, seventh, 2, 7, third, 0, 0] {
            let hz = 440. * 2f64.powf((root % 12 + note - 21) as f64 / 12.);
            song.extend((0..RATE / 2).map(|i| tone(hz, i)));
        }
        assert_eq!(tonality::estimate(&song).unwrap()["key"], root);
    }
}

fn clicks(times: &[f64], meter: usize) -> Vec<f32> {
    let mut samples = vec![0.; ((times.last().unwrap() + 0.25) * RATE as f64).round() as usize];
    for (index, &time) in times.iter().enumerate() {
        let start = (time * RATE as f64).round() as usize;
        let strength = if meter > 0 && index % meter == 1 {
            0.9
        } else {
            0.28
        };
        for j in 0..RATE / 20 {
            samples[start + j] =
                strength * tone(880., j) * (-80. * j as f64 / RATE as f64).exp() as f32;
        }
    }
    samples
}

fn check_times(info: &Value, expected: &[f64]) {
    let beats = info["beats"].as_array().unwrap();
    assert_eq!(beats.len(), expected.len());
    for (beat, &time) in beats.iter().zip(expected) {
        assert!((beat.as_f64().unwrap() - time).abs() <= 0.020);
    }
}

#[test]
fn pickup_and_meter() {
    for (bpm, meter) in [(96., 3), (150., 4), (110., 5), (120., 7)] {
        let times: Vec<_> = (0..24).map(|i| 0.37 + i as f64 * 60. / bpm).collect();
        let info = rhythm::estimate(&clicks(&times, meter)).unwrap();
        assert!((info["bpm"].as_f64().unwrap() - bpm).abs() <= 0.2);
        assert_eq!(info["signature"], format!("{meter}/4"));
        assert_eq!(info["downbeat"], 1);
        check_times(&info, &times);
    }
}

#[test]
fn drifting_tempo_without_accents() {
    let times: Vec<_> = (0..24)
        .scan(0., |time, i| {
            *time += 0.49 + 0.04 * i as f64 / 23.;
            Some(*time)
        })
        .collect();
    let info = rhythm::estimate(&clicks(&times, 0)).unwrap();
    assert!(info["signature"].is_null());
    check_times(&info, &times);
}

#[test]
fn spatial_masks_suppress_bleed() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let source: Vec<_> = (0..RATE + 71)
        .map(|i| {
            let [a, b, c] = [220., 330., 440.].map(|hz| 0.2 * tone(hz, i));
            [a + b + 0.3 * c, 0.3 * a + b + c]
        })
        .collect();
    audio::write_float(&dir.path().join("electric-guitar.wav"), &source)?;
    let progress = std::cell::RefCell::new(vec![]);
    split(dir.path(), &|_, p| progress.borrow_mut().push(p))?;
    let progress = progress.into_inner();
    assert_eq!(progress[0], 0.);
    assert_eq!(progress.last(), Some(&1.));
    assert!(progress.is_sorted());
    for (name, hz) in [("left", 220.), ("center", 330.), ("right", 440.)] {
        let path = dir.path().join(format!("{name}.wav"));
        let spec = hound::WavReader::open(&path)?.spec();
        assert_eq!((spec.channels, spec.bits_per_sample), (2, 16));
        assert_eq!(spec.sample_format, hound::SampleFormat::Int);
        let part = audio::read(&path)?;
        assert_eq!(part.len(), source.len());
        let mut error = 0.;
        let mut energy = 0.;
        for (i, [l, r]) in part.into_iter().enumerate() {
            assert_eq!(l, r);
            let expected = 0.2 * tone(hz, i);
            error += (l - expected).powi(2);
            energy += expected.powi(2);
        }
        assert!(
            error / energy < 0.01,
            "{name} reconstruction error {}",
            error / energy
        );
    }
    Ok(())
}

#[test]
fn reject_mono_copies_and_phantom_center() -> Result<()> {
    let temp = tempfile::tempdir()?;
    let dir = temp.path();
    for gain in [0., 0.7, 1., -1.] {
        let recording: Vec<_> = (0..RATE)
            .map(|i| {
                let x = 0.2 * tone(220., i);
                [x, x * gain]
            })
            .collect();
        audio::write_float(&dir.join("electric-guitar.wav"), &recording)?;
        split(dir, &|_, _| {})?;
        assert_eq!(std::fs::read_dir(dir)?.count(), 1);
    }
    let panned: Vec<_> = (0..RATE)
        .map(|i| [0.2 * tone(110., i), 0.2 * tone(440., i)])
        .collect();
    audio::write_float(&dir.join("electric-guitar.wav"), &panned)?;
    split(dir, &|_, _| {})?;
    assert!(dir.join("left.wav").is_file() && dir.join("right.wav").is_file());
    assert!(!dir.join("center.wav").exists());
    Ok(())
}

#[test]
fn catalog_groups_guided_parts_but_uses_independent_cues() -> Result<()> {
    let temp = tempfile::tempdir()?;
    let folder = temp.path();
    let save =
        |name: &str, a: &[[f32; 2]]| audio::write_float(&folder.join(format!("{name}.wav")), a);
    let backing: Vec<_> = (0..18 * RATE).map(|i| [tone(140., i); 2]).collect();
    let lead: Vec<_> = (0..18 * RATE)
        .map(|i| [if i > 12 * RATE { tone(440., i) } else { 0. }; 2])
        .collect();
    let guided: Vec<_> = (0..18 * RATE)
        .map(|i| [if i < 6 * RATE { tone(440., i) } else { 0. }; 2])
        .collect();
    save("electric-guitar", &backing)?;
    save("guitar-left-high", &lead)?;
    save("guided-left-high", &guided)?;
    save("guitar-right-low", &backing)?;
    save("guided-right-low", &backing)?;
    save("guitar-left-high-1", &backing[1..])?;
    save("guitar-unknown", &backing)?;
    let entries = catalog(folder)?;
    assert_eq!(entries.len(), 3);
    let primary = &entries["guitar-left-high"];
    let alt = &entries["guided-left-high"];
    assert_eq!(primary["label"], "Lead guitar · Left");
    assert_eq!(primary["label"], alt["label"]);
    assert_eq!(alt["primary"], "guitar-left-high");
    assert_eq!(
        entries["guitar-right-low"]["label"],
        "Rhythm guitar · Right"
    );
    assert!(primary["cue"].as_f64().unwrap() > 11.);
    assert!(alt["cue"].as_f64().unwrap() < 6.);
    Ok(())
}

#[test]
fn changing_guitar_timbres_create_sections() -> Result<()> {
    let temp = tempfile::tempdir()?;
    let stereo: Vec<_> = (0..18 * RATE)
        .map(|i| {
            if (6 * RATE..12 * RATE).contains(&i) {
                [880., 1100.].map(|hz| 0.15 * tone(hz, i))
            } else {
                [220., 330.].map(|hz| 0.04 * tone(hz, i))
            }
        })
        .collect();
    audio::write_float(&temp.path().join("electric-guitar.wav"), &stereo)?;
    split(temp.path(), &|_, _| {})?;
    let parts = catalog(temp.path())?;
    assert_eq!(
        parts
            .keys()
            .filter(|key| key.starts_with("guitar-"))
            .count(),
        4
    );
    assert_eq!(parts["guided-left-high"]["primary"], "guitar-left-high");
    for key in parts.keys() {
        let wav = hound::WavReader::open(temp.path().join(format!("{key}.wav")))?;
        let spec = wav.spec();
        assert_eq!((spec.channels, spec.bits_per_sample), (1, 32));
        assert_eq!(spec.sample_format, hound::SampleFormat::Float);
        assert_eq!(wav.duration() as usize, stereo.len());
    }
    Ok(())
}

#[test]
fn codex_measurements_and_argument_limits() -> Result<()> {
    use measurements::*;
    let sinusoid: Vec<_> = (0..RATE).map(|i| tone(440., i)).collect();
    assert_eq!(tools().as_array().unwrap().len(), 3);
    assert!(supports("spectrum") && !supports("read"));
    let strongest = measure(
        &sinusoid,
        "spectrum",
        &json!({"centers_ms":[300],"peaks":1}),
    )?;
    assert!(strongest.contains("440.0/"));
    let harmonics = measure(
        &sinusoid,
        "partials",
        &json!({"hz":[220],"centers_ms":[300]}),
    )?;
    assert!(harmonics.contains("440.0/"));
    let mut impulse = vec![0.; RATE];
    impulse[RATE / 2] = 1.;
    assert!(measure(&impulse, "energy_changes", &json!({}))?.contains(",1.00"));
    for (name, args) in [
        ("read", json!({})),
        ("spectrum", json!({"path":"file"})),
        ("spectrum", json!({"centers_ms":vec![0;161]})),
        ("partials", json!({"hz":["440"]})),
        ("partials", json!({"hz":[1e7]})),
    ] {
        assert!(measure(&sinusoid, name, &args).is_err());
    }
    Ok(())
}
