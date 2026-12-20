using System.Net;
using Microsoft.Playwright;

var options = args.Chunk(2).ToLookup(pair => pair[0], pair => WebUtility.HtmlEncode(pair[1]));
var title = options["--title"].Single();
var output = Directory.CreateDirectory(WebUtility.HtmlDecode(options["--output"].Single()));
var (name, rows) = (options.Contains("--step"), options.Contains("--before"), options.Contains("--after")) switch
{
    (true, false, false) => ("changes", Row("", options["--step"])),
    (false, true, true) => ("architecture", Row("Before", options["--before"]) + Row("After", options["--after"])),
    _ => throw new ArgumentException("Supply --step entries or both --before and --after entries.")
};
const string style = """
body { margin:0; background:#121317; color:#fafafa; font:21px/1.35 "Segoe UI",sans-serif; }
main { padding:36px 42px 42px; }
header, h2 { color:#ff936d; font-size:17px; font-weight:700; letter-spacing:2px; text-transform:uppercase; }
h1 { font-size:36px; line-height:1.2; margin:9px 0 0; }
h2 { margin:27px 0 -4px; }
section:first-of-type h2 { color:#bdbec9; }
section:last-of-type h2 { color:#ff936d; }
.flow { display:flex; gap:44px; margin-top:21px; }
article { position:relative; flex:1; min-width:0; padding:21px; border-radius:14px;
          background:#212329; border:1px solid #42444c; }
article + article::before { content:"→"; position:absolute; left:-45px; width:44px;
          text-align:center; top:50%; transform:translateY(-50%); color:#ff936d; font-size:32px; }
section:last-of-type article:last-child { background:#33241f; border-color:#d77753; }
h3 { font-size:23px; margin:0; }
p { color:#d0d1da; margin:9px 0 0; }
main { overflow-wrap:anywhere; }
""";
var path = Path.Combine(output.FullName, name + ".png");
using var playwright = await Playwright.CreateAsync();
await using var browser = await playwright.Chromium.LaunchAsync(new() { Channel = "chrome" });
var page = await browser.NewPageAsync(new() { ViewportSize = new() { Width = 1200, Height = 800 }, DeviceScaleFactor = 1.5f });
await page.SetContentAsync($"<style>{style}</style><main><header>Fretline</header><h1>{title}</h1>{rows}</main>");
await page.Locator("main").ScreenshotAsync(new() { Path = path });
Console.WriteLine(path);

static string Row(string label, IEnumerable<string> items)
{
    if (items.Count() is < 2 or > 4 || items.Any(i => string.IsNullOrWhiteSpace(i.Split('|')[0])))
        throw new ArgumentException("Use two to four named cards per row.");
    var heading = label == "" ? "" : $"<h2>{label}</h2>";
    var cards = items.Select(item =>
    {
        var parts = item.Split('|', 2);
        var note = parts.Length == 1 ? "" : $"<p>{parts[1]}</p>";
        return $"<article><h3>{parts[0]}</h3>{note}</article>";
    });
    return $"<section>{heading}<div class=flow>{string.Concat(cards)}</div></section>";
}
