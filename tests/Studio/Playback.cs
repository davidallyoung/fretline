using System.Text.Json;
using Microsoft.Playwright;

internal static class Playback
{
    private sealed record Event(double Ms, double From, double To, string Src);

    internal static async Task Measure(IPage page, Dictionary<string, object> metrics)
    {
        await page.ClickAsync("#listenMix");
        await page.ClickAsync("#restart");
        await page.WaitForFunctionAsync("""
            () => {
                const a = document.querySelector('audio');
                return a.currentSrc.endsWith('/mix') && !a.seeking && a.readyState >= 3 &&
                    a.paused && a.currentTime === 0 && a.playbackRate === 1;
            }
            """);
        await page.ClickAsync("#metronome");
        await page.EvaluateAsync("watchPlayback()");

        async Task<Event> Click(ILocator control, string expected)
        {
            await page.EvaluateAsync("event => playbackMetrics.arm(event)", expected);
            await control.ClickAsync();
            await using var result = await page.WaitForFunctionAsync("playbackMetrics.result");
            return (await result.JsonValueAsync<JsonElement>()).Deserialize<Event>(JsonSerializerOptions.Web)!;
        }

        var play = page.Locator("#play");
        metrics["play_start_ms"] = (await Click(play, "playing")).Ms;
        // One complete 4/4 bar and the next downbeat at the demo's 120 BPM.
        await page.WaitForFunctionAsync("document.querySelector('audio').currentTime > 2.15 && probe.passages.length >= 5");
        await Click(play, "pause");
        var offsets = await page.EvaluateAsync<double[]>("alignment()");
        metrics["metronome_mean_abs_ms"] = offsets.Average();
        metrics["metronome_max_abs_ms"] = offsets.Max();
        await page.ClickAsync("#metronome");

        var frets = page.Locator(".fret");
        var note = frets.Nth(await frets.CountAsync() / 2);
        double target = await note.EvaluateAsync<double>(@"el => Number(el.title.match(/([\d.]+)s/)[1])");
        var seek = await Click(note, "seeked");
        metrics["seek_ms"] = seek.Ms;
        double error = Math.Abs(seek.To - target) * 1000;
        metrics["seek_error_ms"] = error;
        if (error >= 10) throw new InvalidDataException($"Seek missed the selected fret by {error} ms.");
        await Click(play, "playing");

        double worst = 0;
        Task Advance() => page.WaitForFunctionAsync("t => document.querySelector('audio').currentTime > t + .25", target);
        foreach (var (kind, path) in new[] { ("Tab", "blob:"), ("Stem", "/mega/keys"), ("Mix", "/mix") })
        {
            await Advance();
            var change = await Click(page.Locator("#listen" + kind), "playing");
            if (!change.Src.Contains(path)) throw new InvalidDataException($"Expected {path}, got {change.Src}.");
            metrics[$"switch_{kind.ToLowerInvariant()}_ms"] = change.Ms;
            worst = Math.Max(worst, Math.Abs(change.Ms - (change.To - change.From) * 1000));
            target = change.To;
        }
        await Advance();
        await Click(play, "pause");
        metrics["switch_max_error_ms"] = worst;
        metrics["playback_wait_ms"] = await page.EvaluateAsync<double>("playbackMetrics.waiting");
    }
}
