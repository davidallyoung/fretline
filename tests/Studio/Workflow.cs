using System.Diagnostics;
using System.Net;
using System.Net.Http.Json;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.Playwright;

internal static class Workflow
{
    internal const string Rendered = "!document.getElementById('export').disabled && document.querySelectorAll('.fret').length > 0";

    private static void Check(bool valid, string message)
    {
        if (!valid) throw new InvalidDataException(message);
    }

    internal static async Task<double> Frame(IPage page, string condition)
    {
        await page.WaitForFunctionAsync($"({condition}) || !document.getElementById('load').disabled && document.querySelector('#notice:not([hidden])')",
            options: new() { Timeout = 240_000 });
        if (await page.IsVisibleAsync("#notice")) throw new InvalidDataException(await page.InnerTextAsync("#notice"));
        return await page.EvaluateAsync<double>("() => new Promise(done => requestAnimationFrame(() => done(performance.now())))");
    }

    private static string Fingerprint(JsonNode data)
    {
        static JsonNode? Canonical(JsonNode? value) => value switch
        {
            JsonObject obj => new JsonObject(obj.OrderBy(kv => kv.Key, StringComparer.Ordinal)
                .Select(kv => KeyValuePair.Create(kv.Key, Canonical(kv.Value)))),
            JsonArray array => new JsonArray(array.Select(Canonical).ToArray()),
            _ => value?.DeepClone()
        };
        return Convert.ToHexStringLower(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(Canonical(data))));
    }

    private static async Task<JsonNode> Get(HttpClient client, string path) =>
        await client.GetFromJsonAsync<JsonNode>(path) ?? throw new InvalidDataException($"Empty JSON at {path}");

    internal static async Task CheckDemo(IPage page, HttpClient client, Dictionary<string, object> metrics)
    {
        Check((bool)(await Get(client, "/ready"))["ready"]!, "Expected a ready demo.");
        Check(await page.InnerTextAsync("#title") == "Night Drive", "Expected an isolated Night Drive studio.");
        string device = (string)(await Get(client, "/demo"))["device"]!;
        string demo = Fingerprint(await Get(client, "/status/demo"));
        if (metrics.ContainsKey("demo"))
            Check(demo == (string)metrics["demo"] && device == (string)metrics["device"], "Restored demo or device changed.");
        metrics["device"] = device;
        metrics["demo"] = demo;
    }

    internal static async Task Run(IPage page, HttpClient client, Dictionary<string, object> metrics, string mix, string? output, bool repeat)
    {
        async Task Action(string name, string control, string condition, string route)
        {
            await page.EvaluateAsync("""
                id => {
                    const el = document.getElementById(id);
                    el.addEventListener(id === 'file' ? 'change' : 'click',
                        () => window.actionStart = performance.now(), {capture: true, once: true});
                }
                """, control);
            if (control == "file") await page.SetInputFilesAsync("#file", mix);
            else await page.ClickAsync("#" + control);
            double end = await Frame(page, condition);
            var stats = await page.EvaluateAsync<JsonElement>("""
                route => {
                    const requests = performance.getEntriesByType('resource').filter(e => e.startTime >= actionStart);
                    const matches = path => requests.filter(e => new URL(e.name).pathname.startsWith(path));
                    const polls = matches('/status/');
                    const wait = new URL(location.href).searchParams.get('wait');
                    if (polls.some(e => new URL(e.name).searchParams.get('wait') !== wait))
                        throw Error('Studio polling did not use the requested wait mode');
                    return {start: actionStart, calls: matches(route).length, count: polls.length,
                        last: polls.at(-1)?.responseEnd};
                }
                """, route);
            Check(stats.GetProperty("calls").GetInt32() == 1, $"Expected one {route} request during {name}.");
            double elapsed = end - stats.GetProperty("start").GetDouble();
            metrics[name + "_ms"] = elapsed;
            int polls = stats.GetProperty("count").GetInt32();
            if (polls > 0)
            {
                metrics[name + "_polls"] = polls;
                metrics[name + "_last_response_to_frame_ms"] = end - stats.GetProperty("last").GetDouble();
            }
            Console.WriteLine($"{name} took {elapsed:F1} ms");
        }

        async Task<string> ImportAndSplit(string prefix)
        {
            await Action(prefix + "import", "file", "document.querySelector('#split:enabled:not([hidden])')", "/load");
            Check(await page.InnerTextAsync("#title") == "mix" && (await page.InnerTextAsync("#rhythm")).Contains("120 BPM"),
                "Uploaded mix should preserve 120 BPM.");
            await Action(prefix + "split", "split", "!document.getElementById('generate').disabled", "/run/");
            string path = await page.GetAttributeAsync("#stem", "href") ?? "";
            Check(path.EndsWith("/mega/keys", StringComparison.Ordinal), "Expected the Keys stem.");
            return path;
        }

        string link = await ImportAndSplit("");
        string key = link.Split('/')[2];
        string status = "/status/" + key;
        await Action("tab", "generate", Rendered, "/run/");
        var first = await Get(client, status);
        Check((int)first["tab"]!["settings"]![1]! == 0, "Expected no capo on first tab.");
        await page.ClickAsync("#plus");
        Check(await page.IsDisabledAsync("#export"), "Stale tab remained after changing capo.");
        await Action("capo", "generate", Rendered, "/run/");
        var second = (await Get(client, status))["tab"]!;
        Check((int)second["settings"]![1]! == 1, "Expected capo on first fret.");
        int groups = second["groups"]!.AsArray().Sum(g => g!["notes"]!.AsArray().Count);
        Check(await page.Locator(".fret").CountAsync() == groups, "Rendered fret count differs from API.");
        await Playback.Measure(page, metrics);

        using var request = new HttpRequestMessage(HttpMethod.Post, "/run/" + key)
        {
            Content = JsonContent.Create(new { mode = "tab", part = "keys", threshold = .5 }),
            Headers = { { "X-Fretline", "local" } }
        };
        var timer = Stopwatch.StartNew();
        using var response = await client.SendAsync(request);
        Check(response.StatusCode == HttpStatusCode.Accepted, "Cached tab request rejected.");
        while (true)
        {
            var result = await Get(client, status);
            if (result["ready"]?.GetValue<bool>() == true)
            {
                metrics["cached_api_ms"] = timer.Elapsed.TotalMilliseconds;
                Check(JsonNode.DeepEquals(result["tab"], first["tab"]), "Cached tab changed.");
                break;
            }
            Check(result["error"] == null && timer.Elapsed.TotalSeconds < 10, result.ToString());
        }
        byte[] wav = await client.GetByteArrayAsync(link);
        Check(wav.AsSpan(0, 4).SequenceEqual("RIFF"u8) && wav.AsSpan(8, 4).SequenceEqual("WAVE"u8), "Invalid WAV.");
        using var range = new HttpRequestMessage(HttpMethod.Get, link);
        range.Headers.Range = new(32, 63);
        using var partial = await client.SendAsync(range);
        var bytes = await partial.Content.ReadAsByteArrayAsync();
        Check(partial.StatusCode == HttpStatusCode.PartialContent && bytes.AsSpan().SequenceEqual(wav.AsSpan(32, 32)),
            "WAV range mismatch.");
        Check(groups > 0 && first["versions"]!["mega"]!.AsObject().Count == 13, "Expected notes and 13 stems.");
        ReferenceHost.CompareTab(first["tab"]!, second);
        metrics["status"] = Fingerprint(first);
        metrics["capo"] = Fingerprint(second);
        metrics["keys"] = Convert.ToHexStringLower(SHA256.HashData(wav));
        metrics["groups"] = second["groups"]!.AsArray().Count;
        metrics["stems"] = first["versions"]!["mega"]!.AsObject().Count;
        if (repeat)
        {
            string next = await ImportAndSplit("repeat_");
            Check(next != link, "Second split must use a fresh upload.");
            var repeated = await Get(client, "/status/" + next.Split('/')[2]);
            Check(JsonNode.DeepEquals(first["versions"], repeated["versions"]), "Second split changed its stems.");
            byte[] secondKeys = await client.GetByteArrayAsync(next);
            Check(wav.AsSpan().SequenceEqual(secondKeys), "Second split changed the Keys WAV.");
        }
        if (output == null) return;
        await page.ScreenshotAsync(new() { Path = Path.Combine(output, "studio.png"), FullPage = true });
        await page.SetViewportSizeAsync(390, 844);
        Check(await page.EvaluateAsync<bool>("document.body.scrollWidth <= innerWidth"), "Mobile layout overflows.");
        await page.ScreenshotAsync(new() { Path = Path.Combine(output, "mobile.png"), FullPage = true });
    }
}
