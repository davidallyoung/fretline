# Practicing with Fretline

[Back to Fretline](../README.md) · [Metronome](#practice-with-the-metronome) · [Fingerings](#check-the-transcription) · [Key guide](#check-the-key) · [Playback](#compare-by-ear)

## Find the part

1. A fresh installation opens **Night Drive**, a generated 16-second demo. MVSep Mega places the synthesized riff in **Keys**. Wait for its tab, click a fret to seek and use the speed menu to slow down playback.
2. Choose **Load song** or drop an MP3, WAV, FLAC or M4A into the page. For an authorized YouTube download, choose **YouTube**, paste a single video URL and click **Import audio**. The limits are 300 MB and ten minutes.
3. Click **Separate tracks** to run MVSep Mega. Select an instrument to solo it. Each row displays its waveform scaled to its own peak and average level in dBFS. **Full mix** switches playback for comparison without changing the selected tab source. Use the WAV link to save both channels. Tabs are generated only on request for your song.

## Set up the tab

1. Choose a tuning preset or select **Custom** to set the open strings from low to high. Set a capo if needed.
2. Choose **Single line** for an isolated melody or **Chords** for simultaneous pitches. Left and Right start in Single line. Choose **Generate tab**. The tab reads high to low with fret numbers relative to the capo. Time markers are in seconds. A new tuning reuses the notes for the selected channel. Export TXT before changing songs or leaving the page. The export uses one column per attack group with timestamps by block.
3. If you still see stray notes, try **Balanced** (confidence ≥ 0.5) or **Strong only** (≥ 0.6). The filter can also hide quiet notes. Switch back to **All detections** for the original note candidates.

## Practice with the metronome

The player shows estimated BPM at original speed and the time signature before separation. Turn on **Metronome** and press Play to hear clicks on the detected beats. A higher click marks the start of each bar. The click follows playback speed and seeking across Mix, Stem and Tab. It stays out of the downloaded audio.

Adjust **Track volume** and **Click volume** independently during playback. Turn the track down to 0% to practice with just the click while the tab keeps moving. The speaker button mutes both without changing either slider. Click volume goes up to twice the default gain at 200%. Both settings carry over between songs until you reload the page, when they return to 80% for the track and 100% for the click.

Click the BPM and time signature to make corrections. Changing just the meter keeps the detected beat times. Changing the BPM or choosing **Set beat one** creates an evenly spaced click. To align it, pause and seek to a downbeat before opening the settings. **Use estimate** restores the detected timing. These settings reset when you open a song.

The analyzer looks for a pulse between 60 and 200 BPM and repeating accents in 3/4, 4/4, 5/4 or 7/4. It estimates one prevailing meter. Syncopation, tempo changes and compound rhythms can lead to half or double tempo or misplaced accents. An unclear meter gives unaccented clicks. If the pulse is unclear too, choose **Set BPM & meter** to enter it manually.

## Check the transcription

For a solo, try **Single line**. In that mode or on **Electric guitar**, Auto favors fretted notes around the middle of the neck for single attacks and keeps small pitch steps on the same string when practical. Chords still favor low frets and open strings. YouTube imports contain only audio, so the original fingering is uncertain.

To match a visible hand position, click a fret and choose **Neck position from here**. For example, **Frets 7–10** favors that range from the selected attack group until the next change. Click a later fret and choose **Auto** to end the preference. Click a timestamp to jump back or × to remove a change. Fret numbers are relative to the capo. The search can reach outside a preferred range to keep notes playable. Changes reuse detections and stay with this stem, channel, tuning and capo until you switch songs or reload. **Export TXT** includes the resulting frets.

### See and export sounding notes

Turn on **Show notes** above the tab to see each detected pitch and octave below the strings. Select a note or fret to seek to its attack and see all positions for that pitch in your tuning. For example, E4 in standard tuning with no capo can be played on the open first string or at fret 5 on the second string. The positions are for one note at a time. Check that the rest of the chord still fits.

Dashed notes passed the note filter but have no assigned fret. You can still see them even when the whole part is out of range. **Tab** playback plays only the assigned frets. With **Show notes** on, **Export TXT** adds a time-ordered list of sounding notes, including unplaced ones, after the tab.

### Check the key

The estimated key comes from the full mix and stays fixed across stems, tuning changes and capo placements. **Key guide** lets you compare against another major or natural minor scale or turn the check off. The percentage counts displayed notes in that scale, including repeats. Gold underlines identify outside notes. The guide never shifts or discards pitches. Bends, passing notes, blues inflections and modulations can all fall outside the scale. Even 100% can hide the wrong rhythm, octave or melody.

### Compare by ear

Click a fret to seek to its detected attack. Switch **Stem**, **Tab** and **Mix** to compare at the same position. Tab synthesizes each sounding pitch from the displayed string, fret and capo. It approximates sustain, cuts off a string on its next attack and represents bends as steps. Follow uses the audio clock. The tab displays individual attack times even when a strum shares a column in the text export.

If notes fall below your lowest string, check the stem for octave errors and leakage before trying a lower tuning. For example, Drop C makes C2 and D2 playable. A playable arrangement does not establish the recording's original tuning.
