using System.Text.RegularExpressions;
using Microsoft.Playwright;
using static Microsoft.Playwright.Assertions;

internal static class Smoke
{
    private static void Check(bool valid, string message)
    {
        if (!valid) throw new InvalidDataException(message);
    }

    internal static async Task Run(IPage page, string output, List<string> errors)
    {
        await page.SetViewportSizeAsync(1440, 990);
        await page.ClickAsync("[data-part=bass]");
        string? bass = await page.GetAttributeAsync("audio", "src");
        Check(bass?.EndsWith("/mega/bass") == true && bass == await page.GetAttributeAsync("#stem", "href"),
            "Bass preview and download differ.");
        await page.ClickAsync("[data-part=drums]");
        await Expect(page.Locator("#generate")).ToBeDisabledAsync();
        await page.ClickAsync("[data-part=keys]");
        await DownloadStem(page);
        await page.ClickAsync("#minus");
        await page.SelectOptionAsync("#tuning", new SelectOptionValue { Label = "Custom" });
        int[] tuning = [37, 44, 47, 54, 59, 63];
        for (int i = 0; i < tuning.Length; i++)
            await page.Locator("#strings select").Nth(i).SelectOptionAsync(tuning[i].ToString());
        await page.ClickAsync("#generate");
        await Workflow.Frame(page, Workflow.Rendered);
        await page.ClickAsync("#plus");
        await Expect(page.Locator("#export")).ToBeDisabledAsync();
        await page.SelectOptionAsync("#channel", "0");
        await page.SelectOptionAsync("#strings select:first-child", "38");
        await page.ClickAsync("#generate");
        await Workflow.Frame(page, Workflow.Rendered);
        await Export(page, output);
        await page.SelectOptionAsync("#tuning", new SelectOptionValue { Label = "E Standard" });
        await page.ClickAsync("#minus");
        await Reset(page);
        await Demo(page, output, errors);
        await Mobile(page, output);
        await UnclearRhythm(page);
        await Reset(page);
        Console.WriteLine("Studio controls, playback, metronome, downloads, mobile layout and reset passed.");
    }

    private static async Task DownloadStem(IPage page)
    {
        var download = await page.RunAndWaitForDownloadAsync(() => page.ClickAsync("#stem"));
        var bytes = await File.ReadAllBytesAsync((await download.PathAsync())!);
        Check(BitConverter.ToInt32(bytes, 24) == 44100 && BitConverter.ToInt16(bytes, 22) == 2,
            "Keys must be stereo 44.1 kHz.");
        var valid = await page.EvaluateAsync<bool>("""
            async encoded => {
                const bytes = Uint8Array.from(atob(encoded), c => c.charCodeAt(0));
                const context = new OfflineAudioContext(2, 44100, 44100);
                const stem = await context.decodeAudioData(bytes.buffer);
                const uri = document.querySelector('#stem').getAttribute('href').replace('/mega/keys','/mix');
                const mix = await context.decodeAudioData(await (await fetch(uri)).arrayBuffer());
                if (stem.length !== 16 * 44100 || mix.length !== stem.length) return false;
                let power = 0, different = false;
                for (let c = 0; c < 2; c++) {
                    const a = stem.getChannelData(c), b = mix.getChannelData(c);
                    let peak = 0;
                    for (let i = 0; i < a.length; i++) {
                        peak = Math.max(peak, Math.abs(a[i]));
                        different ||= Math.abs(a[i] - b[i]) > .0001;
                        power += a[i] ** 2;
                    }
                    if (peak <= 0 || peak >= 1) return false;
                }
                const db = parseInt(document.querySelector('[data-part=keys] small').textContent);
                return different && Math.abs(10 * Math.log10(power / (2 * stem.length)) - db) < 1;
            }
            """, Convert.ToBase64String(bytes));
        Check(valid, "Keys WAV length, peaks, displayed level or separation did not match.");
    }

    private static async Task Export(IPage page, string output)
    {
        async Task<string> Save(string name)
        {
            var file = await page.RunAndWaitForDownloadAsync(() => page.ClickAsync("#export"));
            var path = Path.Combine(output, name);
            await file.SaveAsAsync(path);
            return await File.ReadAllTextAsync(path);
        }
        string text = await Save("tab.txt");
        Check(text.Split('\n')[0].Contains("mix - MVSep Mega - Keys - Left") &&
            text.Contains("D2 G#2 B2 F#3 B3 Eb4") && text.Contains("Capo 1") && !text.Contains("Sounding notes"),
            "Exported part, channel, tuning, capo or note display differs.");
        string[] labels = ["Eb", "B", "F#", "B", "G#", "D"];
        string[][] rows = text.Split('\n').Where(l => l.Contains('|')).Select(l => l.Split('|')).ToArray();
        var rendered = await page.Locator(".grid").EvaluateAllAsync<string[][]>("""
            grids => {
                const result = Array.from({length: 6}, () => []);
                const center = el => el.getBoundingClientRect().top + el.getBoundingClientRect().height / 2;
                for (const grid of grids) {
                    const lines = [...grid.querySelectorAll('.line')].map(center);
                    for (const fret of grid.querySelectorAll('.fret'))
                        result[lines.findIndex(y => Math.abs(y-center(fret)) < 1)].push(fret.textContent);
                }
                return result;
            }
            """);
        Check(rows.Length > 0 && rows.Length % 6 == 0, "Expected six rows per tab block.");
        for (int i = 0; i < 6; i++)
        {
            var lines = rows.Where((_, j) => j % 6 == i);
            var exported = lines.SelectMany(l => Regex.Matches(l[1], @"\d+").Select(m => m.Value));
            Check(lines.All(l => l[0].Trim() == labels[i]) && exported.SequenceEqual(rendered[i]),
                $"Downloaded string {i + 1} differs from displayed tab.");
        }
        var frets = page.Locator(".fret");
        var middle = frets.Nth(await frets.CountAsync() / 2);
        await middle.ClickAsync();
        var centered = await middle.EvaluateAsync<bool>("""
            note => {
                const center = el => el.getBoundingClientRect().left + el.getBoundingClientRect().width/2;
                return Math.abs(center(note) - center(document.querySelector('.cursor'))) < 1;
            }
            """);
        Check(centered, "Follow cursor missed selected fret.");
        await page.ScreenshotAsync(new() { Path = Path.Combine(output, "tab.png"), FullPage = true });
        var pitches = await frets.EvaluateAllAsync<string[]>("els=>els.map(el=>el.title.split(' ')[0])");
        await page.CheckAsync("#showNotes");
        var placed = page.Locator(".pitch:not(.unplaced)");
        Check(pitches.SequenceEqual(await placed.AllTextContentsAsync()), "Show notes changed sounding pitches.");
        await placed.First.ClickAsync();
        await Expect(page.Locator("#positions")).ToContainTextAsync(pitches[0] + " at ");
        await Expect(page.Locator("#positions")).ToContainTextAsync("(tab)");
        await Expect(page.Locator(".pitch.hit").First).ToBeVisibleAsync();
        await page.Locator(".sheet").ScreenshotAsync(new() { Path = Path.Combine(output, "notes.png") });
        var annotated = (await Save("notes.txt")).Split("Sounding notes")[1].Split('\n').Skip(2)
            .Where(s => !string.IsNullOrWhiteSpace(s)).Select(s => s.Split(' ', StringSplitOptions.RemoveEmptyEntries)[1]);
        Check(annotated.SequenceEqual(await page.Locator(".pitch").AllTextContentsAsync()), "Annotated export differs.");
        await page.SetViewportSizeAsync(390, 844);
        await page.ScreenshotAsync(new() { Path = Path.Combine(output, "notes-mobile.png"), FullPage = true });
        await page.UncheckAsync("#showNotes");
        Check(await page.Locator(".pitch").CountAsync() == 0 && await frets.CountAsync() == pitches.Length,
            "Mobile Show notes failed to restore frets.");
        await page.SetViewportSizeAsync(1440, 990);
    }

    private static async Task Reset(IPage page)
    {
        await page.ClickAsync("#reset");
        await Expect(page.Locator("#title")).ToHaveTextAsync("Night Drive");
        await Workflow.Frame(page, Workflow.Rendered);
        await Expect(page.Locator("#metronome")).ToHaveAttributeAsync("aria-pressed", "false");
        await Expect(page.Locator("#rhythm")).ToContainTextAsync("120 BPM · 4/4");
    }

    private static async Task Demo(IPage page, string output, List<string> errors)
    {
        await Expect(page.Locator("#stem")).ToHaveAttributeAsync("href", "/audio/demo/mega/keys");
        await Expect(page.Locator("#codexBar")).ToBeHiddenAsync();
        await Expect(page.Locator("#summary")).ToContainTextAsync("MVSep Mega");
        var frets = page.Locator(".fret");
        int matched = await frets.EvaluateAllAsync<int>("""
            notes => ['E3','B3','E4','G4'].filter((pitch, i) =>
                notes.some(n => n.title.startsWith(pitch + ' ') && Math.abs(+n.title.match(/([\d.]+)s/)[1] - i*.25) < .08)).length
            """);
        Check(matched >= 3, "Night Drive opening pitches did not match.");
        await page.ClickAsync("#guide");
        await Expect(page.Locator("#help")).ToContainTextAsync("Copyright and responsible use");
        await page.Locator("#help").ScreenshotAsync(new() { Path = Path.Combine(output, "guide.png") });
        await page.Keyboard.PressAsync("Escape");
        await Metronome(page, output);

        var original = await frets.AllTextContentsAsync();
        const string opening = "els=>els.slice(0,4).map(el=>el.title)";
        var titles = await frets.EvaluateAllAsync<string[]>(opening);
        await frets.First.ClickAsync();
        await page.SelectOptionAsync("#position", "7");
        await Workflow.Frame(page, Workflow.Rendered);
        Check(Enumerable.SequenceEqual(titles, await frets.EvaluateAllAsync<string[]>(opening)) &&
            !original.Take(4).SequenceEqual((await frets.AllTextContentsAsync()).Take(4)),
            "Position should change frets and preserve pitches.");
        await frets.Nth(8).ClickAsync();
        await page.SelectOptionAsync("#position", "auto");
        await Workflow.Frame(page, Workflow.Rendered);
        var remove = page.Locator("#changes button[aria-label]");
        await Expect(remove).ToHaveCountAsync(2);
        await page.Locator("#changes button").First.ClickAsync();
        await Expect(page.Locator("#position")).ToHaveValueAsync("7");
        await page.Locator(".sheet").ScreenshotAsync(new() { Path = Path.Combine(output, "neck.png") });
        await page.SetViewportSizeAsync(390, 844);
        await page.Locator(".sheet").ScreenshotAsync(new() { Path = Path.Combine(output, "neck-mobile.png") });
        Check(await page.EvaluateAsync<bool>("document.body.scrollWidth <= innerWidth"), "Neck controls overflow.");
        await remove.Last.ClickAsync();
        await Workflow.Frame(page, Workflow.Rendered);
        await remove.ClickAsync();
        await Workflow.Frame(page, Workflow.Rendered);
        Check(original.SequenceEqual(await frets.AllTextContentsAsync()), "Removing neck changes left altered frets.");
        await page.SetViewportSizeAsync(1440, 990);
        await page.ClickAsync("#restart");

        await page.ClickAsync("#youtube");
        await Expect(page.Locator("#linkDialog")).ToContainTextAsync("authorize the download");
        await page.Locator("#linkDialog").ScreenshotAsync(new() { Path = Path.Combine(output, "import.png") });
        await page.FillAsync("#link", "https://www.youtube.com/playlist?list=example");
        var rejected = await page.RunAndWaitForResponseAsync(
            () => page.ClickAsync("#linkForm button[type=submit]"), r => r.Url.EndsWith("/load"));
        Check(rejected.Status == 400, "Playlist should be rejected.");
        errors.Remove($"400 {rejected.Url}");
        await Expect(page.Locator("#notice")).ToContainTextAsync("one YouTube video");
        await Expect(page.Locator("#export")).ToBeEnabledAsync();
        if (Environment.GetEnvironmentVariable("FRETLINE_TEST_YOUTUBE") is { Length: > 0 } link)
        {
            await page.ClickAsync("#youtube");
            await page.FillAsync("#link", link);
            var imported = await page.RunAndWaitForResponseAsync(
                () => page.ClickAsync("#linkForm button[type=submit]"), r => r.Url.EndsWith("/load"),
                new() { Timeout = 315000 });
            if (!imported.Ok)
                throw new InvalidDataException($"YouTube import returned {imported.Status} {await imported.TextAsync()}");
            var track = await imported.JsonAsync() ?? throw new InvalidDataException("No YouTube track.");
            string id = track.GetProperty("id").GetString()!;
            string title = track.GetProperty("title").GetString()!;
            double seconds = track.GetProperty("mix").GetProperty("duration").GetDouble();
            Check(!string.IsNullOrWhiteSpace(title) && seconds is >= 1 and <= 600, "Invalid imported recording.");
            await Expect(page.Locator("#split")).ToBeVisibleAsync();
            await Expect(page.Locator("#title")).ToHaveTextAsync(title);
            await page.WaitForFunctionAsync("""
                ({id,seconds}) => {
                    const audio = document.querySelector('audio');
                    return audio.currentSrc.endsWith('/audio/' + id + '/mix') &&
                        audio.readyState >= 1 && Math.abs(audio.duration - seconds) < .05;
                }
                """, new { id, seconds });
            Console.WriteLine($"Imported and loaded {seconds:F3} seconds of YouTube audio.");
            await Expect(page.Locator("#meta")).ToContainTextAsync("YouTube");
            await page.ClickAsync("#split");
            await Expect(page.Locator("#generate")).ToBeEnabledAsync(new() { Timeout = 180000 });
            await page.ClickAsync("#generate");
            await Workflow.Frame(page, Workflow.Rendered);
            Check((await page.GetAttributeAsync("#stem", "href"))?.StartsWith($"/audio/{id}/mega/") == true,
                "Generated tab used a different track.");
            await Reset(page);
        }
    }

    private static async Task Metronome(IPage page, string output)
    {
        Task Play() => page.ClickAsync("#play");
        Task Until(double time) => page.WaitForFunctionAsync("t => document.querySelector('audio').currentTime > t", time);
        Task<double[][]> Clicks() => page.EvaluateAsync<double[][]>("probe.clicks.map(c => [c.time, c.peak])");
        var toggle = page.Locator("#metronome");
        await page.ClickAsync("#restart");
        await page.WaitForFunctionAsync("document.querySelector('audio').currentSrc.endsWith('/mix') && !document.querySelector('audio').seeking");
        await toggle.ClickAsync();
        await page.EvaluateAsync("probe.listen()");
        await Play();
        await Until(2.15);
        await Play();
        await page.WaitForFunctionAsync("probe.passages.length >= 5 && probe.currentTime > probe.clicks[4].time + .65");
        var beats = await Clicks();
        Check(beats.Length == 5 && beats.Zip(beats.Skip(1)).All(pair => Math.Abs(pair.Second[0] - pair.First[0] - .5) < .06)
            && Math.Min(beats[0][1], beats[4][1]) > 1.1 * beats[1..4].Max(c => c[1]), "Incorrect 120 BPM accents or pause.");
        await page.SelectOptionAsync("#rate", ".5");
        await Play();
        await Until(3.1);
        await toggle.ClickAsync();
        await Until(3.6);
        await Play();
        beats = await Clicks();
        Check(beats.Length == 7 && Math.Abs(beats[6][0] - beats[5][0] - 1) < .06, "Half-speed click spacing changed.");
        Check((await page.EvaluateAsync<double[]>("alignment(7)")).Length == 7, "Missing beat alignment samples.");
        await page.SelectOptionAsync("#rate", "1");
        await page.Locator("audio").EvaluateAsync("el=>el.currentTime=1.2");
        await page.ClickAsync("#rhythm");
        await page.FillAsync("#bpm", "150");
        await page.SelectOptionAsync("#signature", "3/4");
        await page.CheckAsync("#alignBeat");
        await page.Locator("#rhythmDialog").ScreenshotAsync(new() { Path = Path.Combine(output, "metronome.png") });
        await page.ClickAsync("#rhythmForm button[type=submit]");
        await Expect(page.Locator("#rhythm")).ToContainTextAsync("150 BPM · 3/4");
        await page.ClickAsync("#restart");
        await page.EvaluateAsync("probe.listen()");
        await toggle.ClickAsync();
        await Play();
        await Until(1.33);
        await Play();
        beats = await Clicks();
        Check(beats.Length == 4 && Math.Abs(beats[3][0] - beats[0][0] - 1.2) < .06 &&
            Math.Min(beats[0][1], beats[3][1]) > 1.1 * Math.Max(beats[1][1], beats[2][1]),
            "Incorrect manual 3/4 click pattern.");
        double regular = beats[1][1], accent = beats[0][1];
        var click = page.Locator("#metronomeVolume");
        var track = page.Locator("#volume");
        await Expect(click).ToHaveValueAsync("100");
        await click.PressAsync("End");
        await Expect(page.Locator("#clickPercent")).ToHaveTextAsync("200%");
        await page.Locator(".rhythmRow").ScreenshotAsync(new() { Path = Path.Combine(output, "click-volume.png") });
        await page.EvaluateAsync("probe.resetClicks()");
        await Play();
        await page.WaitForFunctionAsync("probe.clicks.length && probe.currentTime > probe.clicks[0].time + .045");
        await click.PressAsync("Home");
        await Expect(page.Locator("#clickPercent")).ToHaveTextAsync("0%");
        await Until(2.16);
        await click.PressAsync("PageUp");
        await Until(2.6);
        await Play();
        beats = await Clicks();
        Check(beats.Length == 2 && Math.Abs(beats[0][1] / regular - 2) < .05 && Math.Abs(beats[1][1] / accent - .2) < .02,
            "Expected double-volume, silent and 20% click playback.");
        await Expect(track).ToHaveValueAsync("80");
        await track.PressAsync("Home");
        await page.ClickAsync("#restart");
        await page.EvaluateAsync("probe.song.gain.value = 1; probe.resetClicks()");
        await Play();
        await Until(.55);
        await page.ClickAsync("#mute");
        await Until(.99);
        await page.ClickAsync("#mute");
        await Until(1.36);
        await Play();
        beats = await Clicks();
        Check(beats.Length == 3 && Math.Abs(beats[1][1] / regular - .2) < .02, "Click-only playback or mute failed.");
        await page.EvaluateAsync("clearInterval(probe.timer)");
        await toggle.ClickAsync();
        await track.PressAsync("PageUp");
        await track.PressAsync("PageUp");
        await page.Locator(".player").ScreenshotAsync(new() { Path = Path.Combine(output, "track-volume.png") });
        await Play();
        await Until(1.8);
        double ratio = await page.EvaluateAsync<double>("""
            () => {
                const peak = node => {
                    const samples = new Float32Array(node.fftSize);
                    node.getFloatTimeDomainData(samples);
                    return Math.max(...samples.slice(-8192).map(Math.abs));
                };
                return peak(probe.output) / peak(probe.music);
            }
            """);
        await Play();
        Check(Math.Abs(ratio - .2) < .02, "Track gain should measure 20%.");
        await page.ClickAsync("#rhythm");
        await page.ClickAsync("#autoRhythm");
        await Expect(page.Locator("#rhythm")).ToContainTextAsync("120 BPM · 4/4");
        await page.ClickAsync("#restart");
    }

    private static async Task Mobile(IPage page, string output)
    {
        await page.SetViewportSizeAsync(390, 844);
        await Expect(page.Locator("#volume")).ToHaveValueAsync("20");
        await page.PressAsync("#volume", "ArrowRight");
        await Expect(page.Locator("output[for=volume]")).ToHaveTextAsync("21%");
        await Expect(page.Locator("#metronomeVolume")).ToHaveValueAsync("20");
        await page.PressAsync("#metronomeVolume", "ArrowRight");
        await Expect(page.Locator("#clickPercent")).ToHaveTextAsync("25%");
        await page.ClickAsync("#rhythm");
        var dialog = page.Locator("#rhythmDialog");
        await dialog.ScreenshotAsync(new() { Path = Path.Combine(output, "metronome-mobile.png") });
        Check(await dialog.EvaluateAsync<bool>("el => el.scrollWidth <= el.clientWidth"), "Mobile beat dialog overflows.");
        await page.ClickAsync("#cancelRhythm");
    }

    private static async Task UnclearRhythm(IPage page)
    {
        const int size = 44100 * 2 * 4;
        using var bytes = new MemoryStream();
        using var writer = new BinaryWriter(bytes);
        writer.Write("RIFF"u8);
        writer.Write(36 + size);
        writer.Write("WAVEfmt "u8);
        writer.Write(16);
        writer.Write((short)1);
        writer.Write((short)1);
        writer.Write(44100);
        writer.Write(88200);
        writer.Write((short)2);
        writer.Write((short)16);
        writer.Write("data"u8);
        writer.Write(size);
        writer.Write(new byte[size]);
        await page.SetInputFilesAsync("#file", new FilePayload
            { Name = "silence.wav", MimeType = "audio/wav", Buffer = bytes.ToArray() });
        await Expect(page.Locator("#rhythm")).ToContainTextAsync("Set BPM", new() { Timeout = 30000 });
        await Expect(page.Locator("#metronome")).ToBeDisabledAsync();
        await page.ClickAsync("#rhythm");
        await page.FillAsync("#bpm", "90");
        await page.SelectOptionAsync("#signature", "6/8");
        await page.ClickAsync("#rhythmForm button[type=submit]");
        await Expect(page.Locator("#rhythm")).ToContainTextAsync("90 BPM · 6/8");
        await page.ClickAsync("#metronome");
        await Expect(page.Locator("#metronome")).ToHaveAttributeAsync("aria-pressed", "true");
    }
}
